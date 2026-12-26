"""Веб-страница чата: каркас, статика и баннер пустой базы."""

from datetime import UTC, datetime

from app.api.deps import AuthContext, get_auth
from app.api.health import KbStats
from app.db.models import User, UserSession
from app.main import create_app
from app.web import router as web_router
from fastapi.testclient import TestClient


async def _ready_stats():
    return KbStats(total=1, indexed=1, chunks=10)


async def _empty_stats():
    return KbStats()


def _app():
    app = create_app()
    user = User(
        id=1,
        email="student@urfu.ru",
        password_hash="hash",
        consent_at=datetime.now(UTC),
        consent_version="2026-11-25",
        created_at=datetime.now(UTC),
    )
    session = UserSession(
        id=1,
        user_id=1,
        token_hash=b"token",
        csrf_token="csrf",
        created_at=datetime.now(UTC),
        last_seen_at=datetime.now(UTC),
        expires_at=datetime.now(UTC),
    )
    app.dependency_overrides[get_auth] = lambda: AuthContext(user=user, session=session)
    return app


def test_chat_page_renders_shell(monkeypatch):
    monkeypatch.setattr(web_router, "load_kb_stats", _ready_stats)
    client = TestClient(_app())

    response = client.get("/")

    assert response.status_code == 200
    assert "Начните диалог" in response.text
    assert "Задайте вопрос — ассистент ответит по базе знаний и покажет источники." in response.text
    assert "Чем помочь с проектом?" not in response.text
    assert 'id="examples"' not in response.text
    assert "Что такое Scrum" not in response.text
    assert 'id="chat-list"' in response.text
    assert 'href="/static/app.css"' in response.text
    assert 'src="/static/chat.js"' in response.text
    assert 'src="/static/theme.js"' in response.text
    assert 'id="theme-toggle"' in response.text
    assert 'content="light dark"' in response.text
    assert 'data-timezone="Asia/Yekaterinburg"' in response.text
    assert 'id="kb-banner"' in response.text
    assert "База знаний пока не проиндексирована" in response.text
    assert '<meta name="csrf-token" content="csrf">' in response.text
    assert 'href="/profile"' in response.text
    assert "student@urfu.ru" in response.text
    assert 'class="composer-field"' in response.text
    assert 'id="send-button"' in response.text
    assert 'id="scroll-indicator"' in response.text
    assert 'id="stop-button"' not in response.text
    assert "send-icon-arrow" in response.text
    assert "send-icon-stop" in response.text


def test_empty_kb_shows_banner(monkeypatch):
    monkeypatch.setattr(web_router, "load_kb_stats", _empty_stats)
    client = TestClient(_app())

    response = client.get("/")

    assert response.status_code == 200
    assert 'id="kb-banner"' in response.text
    assert 'data-ready="1"' in response.text


def test_static_assets_are_served():
    client = TestClient(_app())

    css = client.get("/static/app.css")
    js = client.get("/static/chat.js")
    theme = client.get("/static/theme.js")

    assert css.status_code == 200
    assert css.headers["content-type"].startswith("text/css")
    assert ".sidebar.collapsed .theme-toggle" not in css.text
    assert "#menu-collapse { display: none; }" in css.text
    assert ".scroll-indicator {" in css.text
    assert "scrollbar-width: none" in css.text
    indicator_rule = css.text.split(".scroll-indicator {", 1)[1].split("}", 1)[0]
    assert "var(--brand-solid)" in indicator_rule
    assert "--scrollbar-thumb" not in css.text
    assert js.status_code == 200
    assert "javascript" in js.headers["content-type"]
    assert "postMessage" in js.text
    assert theme.status_code == 200
    assert "javascript" in theme.headers["content-type"]
    assert "localStorage" in theme.text


def test_chat_js_has_rating_and_lazy_history_handlers():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    script = (root / "app" / "web" / "static" / "chat.js").read_text(encoding="utf-8")

    assert "Лайк" in script
    assert "Дизлайк" in script
    assert "rating-icon" in script
    assert "<svg" in script
    assert "/rating" in script
    # Снятие оценки повторным нажатием, кнопки «Отправить»/«Отменить» и
    # кнопка «Комментарий», открывающая окно комментария.
    assert "Оценка снята" in script
    assert "Отменить" in script
    assert "rating-comment-actions" in script
    assert "rating-comment-button" in script
    assert "loadOlder" in script
    assert "before_seq" in script
    assert "Загрузить ещё" in script
    assert "csrf-token" in script
    assert "/auth?next=" in script


def test_chat_js_renders_reasoning_and_live_markdown():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    script = (root / "app" / "web" / "static" / "chat.js").read_text(encoding="utf-8")
    css = (root / "app" / "web" / "static" / "app.css").read_text(encoding="utf-8")

    # Блок размышлений: свёрнут по умолчанию, обычный текст, меньше и прозрачнее ответа.
    assert "Размышление модели" in script
    assert "addReasoningBlock" in script
    assert "appendReasoning" in script
    assert "details.hidden = true" in script
    assert ".reasoning {" in css
    assert "font-size: 13px" in css
    assert "opacity: 0.8" in css
    assert ".reasoning-text {" in css
    assert "white-space: pre-wrap" in css

    # Live-Markdown: экранирование до разметки, троттлинг, история из reasoning_md.
    assert "renderMarkdownLite" in script
    assert "queueLiveRender" in script
    assert "cancelLiveRender" in script
    assert "escapeHtml" in script
    assert "reasoning_md" in script


def test_chat_js_limit_notice_survives_rerender_and_stop_guard():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    script = (root / "app" / "web" / "static" / "chat.js").read_text(encoding="utf-8")

    # П. 33 review-action-plan: уведомление о потолке чата и блокировка ввода
    # должны переживать перерисовку — setLimitReached() вызывается после
    # openChat()/newChat(), которые сбрасывают потолок через resetLimit().
    branch = script.split('error.code === "chat_limit_reached"', 1)[1]
    branch = branch.split("restoreQuestion(text)", 1)[0]
    assert "setLimitReached()" in branch
    # Перерисовка не сбрасывает потолок: openChat получает keepLimit,
    # финальный setLimitReached() восстанавливает состояние после
    # синхронного resetLimit() в newChat().
    assert "openChat(chatIdAtStart, { keepLimit: true })" in branch
    assert branch.rindex("setLimitReached()") > branch.index("newChat()")

    # Защита от повторного клика «стоп»: пока идёт запрос остановки,
    # второй клик игнорируется (один POST /stop, одна пометка); флаг
    # сбрасывается в finally, аборт — только своего стрима. После await
    # проверяем, что ответ не завершился и state всё ещё наш.
    stop_fn = script.split("async function stopGeneration()", 1)[1]
    stop_fn = stop_fn.split("function submit", 1)[0]
    assert "if (!state.busy || state.stopping) return;" in stop_fn
    assert "state.stopping = true;" in stop_fn
    assert "state.stopping = false;" in stop_fn
    assert "} finally {" in stop_fn
    assert "assistant.finished" in stop_fn
    assert "state.currentAssistant !== assistant" in stop_fn
    assert "state.metaWaiter" in stop_fn
    assert "state.controller === controller" in stop_fn
    # Ручная остановка уже удалённого из другой вкладки чата: POST /stop → 404
    # не должен оставлять UI в удалённом чате и открывать его по таймеру; 204
    # при исчезнувшем чате после loadChats тоже сбрасывает удалённый чат.
    assert "response && response.status === 404" in stop_fn
    assert "leaveDeletedChat(chatId, assistant, state.currentQuestion)" in stop_fn
    assert "state.chatId === chatId && !state.chats.some((chat) => chat.id === chatId)" in stop_fn
    assert "leaveDeletedChat(chatId, null, state.currentQuestion)" in stop_fn
    assert 'showToast("Чат удалён", "ok")' in stop_fn


def test_chat_page_has_delete_chat_modal(monkeypatch):
    from pathlib import Path

    monkeypatch.setattr(web_router, "load_kb_stats", _ready_stats)
    client = TestClient(_app())

    response = client.get("/")

    assert response.status_code == 200
    html = response.text
    assert 'id="delete-chat-modal"' in html
    assert "Удалить чат?" in html
    assert 'id="delete-chat-confirm"' in html
    assert "data-delete-close" in html
    assert 'aria-modal="true"' in html
    # newChat() перезаписывает innerHTML ленты, поэтому модалка вне #messages.
    template = (
        Path(__file__).resolve().parents[1] / "app" / "web" / "templates" / "chat.html"
    ).read_text(encoding="utf-8")
    assert template.index('id="delete-chat-modal"') > template.index("</main>")


def test_chat_js_has_delete_chat_menu_and_confirmation():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    script = (root / "app" / "web" / "static" / "chat.js").read_text(encoding="utf-8")

    # Строка чата: кнопка открытия и соседняя кнопка «⋯» с доступным именем.
    assert "chat-row" in script
    assert "chat-menu-button" in script
    assert 'menuButton.textContent = "⋯"' in script
    assert "`Действия с чатом: ${chat.title}`" in script
    assert 'menuButton.setAttribute("aria-haspopup", "menu")' in script
    assert 'menuButton.setAttribute("aria-expanded", "false")' in script

    # Меню — портал в body, фиксированное, с пунктом «Удалить чат» и закрытием.
    assert "document.body.append(menu)" in script
    assert 'menu.setAttribute("role", "menu")' in script
    assert 'item.setAttribute("role", "menuitem")' in script
    assert 'item.textContent = "Удалить чат"' in script
    assert "closeChatMenu({ restoreFocus: true })" in script
    close_fn = script.split("function closeChatMenu(", 1)[1].split("function openChatMenu(", 1)[0]
    assert close_fn.index("chatMenuEl = null;") < close_fn.index("removeChild(menu)")
    assert "if (menu.parentNode) menu.parentNode.removeChild(menu);" in close_fn
    assert "const dismissChatMenu = () => {" in script
    assert (
        "window.addEventListener(\"scroll\", dismissChatMenu, { capture: true, passive: true })"
        in script
    )
    assert 'window.addEventListener("resize", dismissChatMenu, { passive: true })' in script
    assert "function restoreMenuFocusAfterRender(menuChatId)" in script
    assert "const menuChatId = chatMenuChatId;" in script
    assert "restoreMenuFocusAfterRender(menuChatId);" in script
    assert 'menu.addEventListener("focusout"' in script
    assert 'event.key === "ArrowDown"' in script
    assert 'event.key === "ArrowUp"' in script
    assert 'event.key === "Home"' in script
    assert 'event.key === "End"' in script

    # Подтверждение: DELETE с CSRF, обработка 204/404/401/ошибок и блокировка busy.
    assert "async function confirmDeleteChat()" in script
    assert "fetch(`/api/chats/${chat.id}`, {" in script
    assert 'method: "DELETE"' in script
    assert 'headers: { "X-CSRF-Token": csrfToken() }' in script
    assert "if (handleUnauthorized(response)) return;" in script
    assert "response.status === 204" in script
    assert "response.status === 404" in script
    assert 'showToast("Чат удалён", "ok")' in script
    assert 'showToast("Не удалось удалить чат")' in script
    assert "state.deleteInFlight" in script
    assert "state.deleteReturnFocus" in script
    assert 'els.deleteModal.hidden = false' in script
    assert '"Дождитесь ответа или остановите генерацию"' in script
    assert 'els.deleteModal?.querySelectorAll("[data-delete-close]")' in script

    # Доступность модалки: фон становится inert, Tab удерживается в диалоге,
    # после ошибки фокус возвращается на кнопку «Удалить», а после удаления
    # неактивного чата — на строку списка или «Новый чат».
    assert "els.app.inert = true" in script
    assert "els.app.inert = false" in script
    assert "function deleteModalFocusable()" in script
    assert 'event.key === "Tab"' in script
    assert "function focusAfterChatRemoved()" in script
    assert "if (!wasActive) focusAfterChatRemoved();" in script
    assert "(els.deleteConfirm || $(\".modal\", els.deleteModal))?.focus();" in script
    assert "if (trigger && trigger.isConnected) trigger.focus();" in script
    assert "else focusAfterChatRemoved();" in script

    # openChat при 404 (чат удалён из другой вкладки) тоже уходит через сброс,
    # а не показывает экран «Не удалось загрузить историю».
    open_fn = script.split("async function openChat(chatId", 1)[1]
    open_fn = open_fn.split("function newChat()", 1)[0]
    assert "if (error instanceof HttpError && error.status === 404)" in open_fn
    assert 'const reopenQuestion = state.chatId === chatId ? state.currentQuestion : "";' in open_fn
    assert "leaveDeletedChat(chatId, null, reopenQuestion);" in open_fn
    assert 'showToast("Чат удалён", "ok");' in open_fn
    assert "function renderChatListError() {\n    closeChatMenu();" in script

    # chat_deleted и 404 от /stop используют общий сброс: стартовый экран,
    # возврат вопроса, toast и обновление списка.
    branch = script.split('streamError.code === "chat_deleted"', 1)[1]
    branch = branch.split("failStream(assistant, text, streamError.message", 1)[0]
    assert "leaveDeletedChat(deletedId, assistant, text)" in branch
    assert 'showToast("Чат удалён", "ok")' in branch
    assert "return;" in branch
    helper = script.split("function leaveDeletedChat(", 1)[1]
    helper = helper.split("function focusAfterChatRemoved", 1)[0]
    assert "cancelLiveRender()" in helper
    assert "assistant.wrap.remove()" in helper
    assert "state.chats = state.chats.filter" in helper
    assert "newChat()" in helper
    assert "restoreQuestion(question)" in helper


def test_chat_css_has_delete_chat_menu_styles():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    css = (root / "app" / "web" / "static" / "app.css").read_text(encoding="utf-8")

    assert ".chat-row {" in css
    assert ".chat-row.active { background: var(--brand-soft); }" in css
    assert ".chat-item.active { color: var(--brand); font-weight: 600; }" in css
    button_rule = css.split(".chat-menu-button {", 1)[1].split("}", 1)[0]
    assert "min-width: 32px" in button_rule
    assert "min-height: 32px" in button_rule
    menu_rule = css.split(".chat-menu {", 1)[1].split("}", 1)[0]
    assert "position: fixed" in menu_rule
    assert "z-index: 40" in menu_rule
    item_rule = css.split(".chat-menu-item {", 1)[1].split("}", 1)[0]
    assert "color: var(--danger)" in item_rule
    assert ".chat-menu-item:hover" in css
    toast_rule = css.split(".toast-container {", 1)[1].split("}", 1)[0]
    assert "z-index: 70" in toast_rule
    backdrop_rule = css.split(".modal-backdrop {", 1)[1].split("}", 1)[0]
    assert "z-index: 60" in backdrop_rule


def test_web_static_handles_expired_session_and_network_errors():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    profile_script = (root / "app" / "web" / "static" / "profile.js").read_text(encoding="utf-8")
    chat_script = (root / "app" / "web" / "static" / "chat.js").read_text(encoding="utf-8")
    spec = (root / "openspec" / "specs" / "web-chat" / "spec.md").read_text(encoding="utf-8")

    assert "function redirectToAuth()" in profile_script
    assert "/auth?next=" in profile_script
    assert profile_script.count("if (handleUnauthorized(response)) return;") == 2
    assert "форма не перезагружается" not in spec
    assert "серверный рендер перерисовывает страницу" in spec

    # Live-ссылки: URL не экранируется повторно, ссылки вынесены в плейсхолдеры.
    assert "escapeHtml(safeLinkUrl(url))" not in chat_script
    assert "applyInlineEmphasis(linkText)" in chat_script
    assert "links.length - 1" in chat_script

    # Сетевые ошибки рейтингов и догрузки истории обрабатываются, кнопка
    # возвращается в рабочее состояние в finally.
    assert "Не удалось сохранить оценку. Проверьте соединение" in chat_script
    assert "Не удалось загрузить историю. Проверьте соединение" in chat_script
    assert "state.historyButton.disabled = true" in chat_script
    assert "state.historyButton.disabled = false" in chat_script

    # CRLF нормализуется в накопительном буфере, а не в отдельном чанке.
    assert "buffer = (buffer + decoder.decode(value, { stream: true }))" in chat_script
    assert "buffer = (buffer + decoder.decode()).replace(" in chat_script
