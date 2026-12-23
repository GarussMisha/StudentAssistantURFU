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
    assert "Чем помочь с проектом?" in response.text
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
