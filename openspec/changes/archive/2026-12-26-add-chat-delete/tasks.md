# Tasks

## 1. Бэкенд: удаление одного чата

- [x] 1.1 `app/services/conversations.py`: добавить
  `delete_chat(chat_id, user_id, *, on_chat=None) -> None` — владение проверяется
  `SELECT Chat ... FOR UPDATE` по `id` и `user_id` (чужой/отсутствующий чат →
  `ChatNotFound`, строка блокируется до коммита), `on_chat(chat_id)` вызывается
  только после успешной проверки и блокировки, затем жёсткое `delete(Chat)` с
  коммитом (каскад сообщений и оценок). В `finish_message` заменить блокировку
  `with_for_update(of=Message)` на два шага: `SELECT Chat JOIN Message ... FOR UPDATE
  OF chats`, затем `SELECT Message ... FOR UPDATE` — сериализация с удалением в
  порядке `Chat → Message` (без дедлоков и без устаревшего joined-ряда в READ
  COMMITTED). Проверка: тесты в `tests/test_conversations.py`
  на удаление своего чата, отказ для чужого/несуществующего/повторного без остановки
  чужого стрима и вызова `on_chat`, каскад сообщений и оценок, а также
  `finish_message` после удаления чата → `ChatNotFound`.
- [x] 1.2 `app/api/chats.py`: эндпоинт `DELETE /api/chats/{chat_id}` (`204` без тела,
  `404 not_found`, зависимость `require_csrf`, остановка и `detach` стрима через
  `on_chat`). Проверка: тесты API в `tests/test_chat_api.py` (или
  `tests/test_chat_delete.py`) на `204`, `404` для чужого/несуществующего/повторного,
  `401` без сессии, `403` без CSRF, каскад сообщений и оценок, остановку активного
  стрима и событие `error` с кодом `chat_deleted` для потока удалённого чата.
- [x] 1.3 `uv run python -m pytest tests/test_conversations.py tests/test_chat_api.py
  tests/test_history_delete.py` и `uv run python -m ruff check app tests` — зелёные.

## 2. Фронтенд: меню чата и подтверждение удаления

- [x] 2.1 `app/web/templates/chat.html`: добавить скрытую модалку подтверждения
  `#delete-chat-modal` **вне `#messages`** (иначе её удалит
  `els.messages.innerHTML = startScreenHtml` в `newChat()`): заголовок «Удалить чат?»,
  название чата и предупреждение о необратимости, кнопки «Отмена»/«Удалить»,
  `role="dialog"`, `aria-modal`. Проверка: тест в `tests/test_web_chat.py` на наличие
  разметки модалки и её расположение вне `#messages`.
- [x] 2.2 `app/web/static/chat.js`: `renderChats` строит `.chat-row` с кнопкой
  `.chat-item` и соседней `.chat-menu-button` («⋯», доступное имя
  `aria-label="Действия с чатом: <название чата>"`, `aria-haspopup="menu"`,
  `aria-expanded`); фиксированное меню-портал в `body` с
  пунктом «Удалить чат» (стрелки/`Home`/`End` перемещают фокус по пунктам),
  закрытие по клику вне/`Escape`/`Tab`/уходу фокуса/скроллу/ресайзу/перерисовке;
  модалка подтверждения с блокировкой на время запроса, `DELETE /api/chats/{id}` с
  CSRF, обработка `204`/`401`/`404`/прочих ошибок, локальная блокировка удаления
  текущего генерирующего чата; возврат фокуса после закрытия модалки на кнопку «⋯»
  этой строки (при перерисовке списка — на строку списка или «Новый чат»).
  Проверка:
  `node --check app/web/static/chat.js` и тест в `tests/test_web_chat.py` на наличие
  обработчиков и строк.
- [x] 2.3 `app/web/static/chat.js`: обработать `error` с кодом `chat_deleted` в
  `postMessage` до общего `failStream`, а также `404` и `204` с исчезнувшим после
  `loadChats` чатом от `POST /stop` в `stopGeneration` и `404` в `openChat`, через
  общий сброс `leaveDeletedChat`: убрать пузыри, вызвать `newChat()`, вернуть
  вопрос в поле, показать toast «Чат удалён», обновить список и не планировать
  `openChat` удалённого чата. Проверка: тест в `tests/test_web_chat.py` + ручной
  сценарий удаления из другой вкладки во время генерации (включая нажатую
  «Остановить»).
- [x] 2.4 `app/web/static/app.css`: стили `.chat-row`, `.chat-menu-button` (видима
  всегда, размер ≥ 28px, контраст ≥ 4.5:1), `.chat-menu`/`.chat-menu-item`
  (`z-index` выше сайдбара и ниже модалки), toast поверх подложки модалки
  (`z-index` 70 > 60), поправить подсветку активной строки;
  проверить отсутствие обрезки меню в `.chat-list` и работу в мобильной шторке (375px).
  Проверка: тест в `tests/test_web_chat.py` на новые правила CSS, ручная проверка
  светлой/тёмной темы и узкого экрана.
- [x] 2.5 `uv run python -m pytest tests/test_web_chat.py` — зелёный; ручной смоук на
  локальном стенде: меню «⋯», подтверждение, удаление активного и неактивного чата,
  ошибка/отмена.

## 3. Итоговая проверка и документация

- [x] 3.1 `uv run python -m pytest`, `uv run python -m ruff check app tests scripts eval`,
  `node --check app/web/static/chat.js`, `node --check app/web/static/profile.js`,
  `openspec validate add-chat-delete --strict` — всё зелёное.
- [x] 3.2 Обновить `docs/current-state.md` (что добавлено и чем проверено); при
  необходимости — `AGENTS.md` (краткое состояние). Проверка: запись соответствует
  итоговому Diff и результатам проверок.

## Workflow follow-up

- До объявления завершения — ревью-субагент `reviewer` по правилам `AGENTS.md`.
- После приёмки — архивирование изменения (`openspec archive add-chat-delete`) со
  слиянием дельт в `conversations`, `api-contracts` и `web-chat`.
