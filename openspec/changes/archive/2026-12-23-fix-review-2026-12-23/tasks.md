# Tasks

## 1. RAG, чанкинг и стриминг

- [x] 1.1 `app/rag/chunking.py`: гарантированный прогресс `_split_text`,
      длинные слова, склейка хвоста только в пределах лимита; тесты.
- [x] 1.2 `app/rag/rewrite.py`: возврат к исходному вопросу при превышении
      `REWRITE_MAX_CHARS`; тест.
- [x] 1.3 `app/rag/answer.py`: единый `meta` стрима/нестрима, безопасный
      сентинел, проверка отмены перед вызовами LLM, остановка до первого токена,
      закрытие потока LLM; тесты стриминга.

## 2. Ingest, CLI и eval

- [x] 2.1 `app/services/kb_ingest.py`: dry-run не удаляет Qdrant; запрет
      `--recreate-collection --doc`; обновление метаданных при `SKIP`; уборка
      точек/чанков/`md` упавших и дублирующих документов; `failed` при ошибке
      Qdrant; удаление мёртвой `UPDATE_HASHES`; `--verify` с несовместимыми
      флагами; тесты.
- [x] 2.2 `scripts/ingest.py`: освобождение index/БД во вложенных `finally`;
      тесты CLI.
- [x] 2.3 `eval/report.py`: выбор первого repeat-прогона; `citation_semantic_miss`
      в multi-turn; тесты.

## 3. API, сессии, потоки

- [x] 3.1 `app/api/messages.py`: проверка владения чатом до запуска потока;
      терминальное событие для удалённого чата; тесты.
- [x] 3.2 `app/api/ask.py`: `/api/ask` через `LLMScheduler`.
- [x] 3.3 `app/services/streams.py`: устранение потери пробуждения при отмене;
      тесты.
- [x] 3.4 `app/api/auth.py`, `app/services/auth.py`, `app/services/throttle.py`,
      `app/services/passwords.py`: Argon2 в threadpool, проверка длины пароля до
      хеширования, троттлинг смены пароля; тесты.
- [x] 3.5 `app/api/chats.py`: корректный ответ при конкурентном удалении в
      `/stop`; тесты.

## 4. Ошибки, пробники, профиль

- [x] 4.1 `app/main.py`, `app/api/errors.py`, `app/core/request_id.py`: русские
      ошибки API, точный `_is_api`, сериализация validation, отсутствие двойного
      логирования; тесты.
- [x] 4.2 `app/api/probes.py`, `app/api/health.py`: один клиент и lock на ключ,
      закрытие клиента, актуальный docstring; тесты.
- [x] 4.3 `app/api/auth.py`, `app/services/sessions.py`: CSRF-cookie с `secure`;
      `cleanup_expired` без коммита в транзакции логина; тесты.
- [x] 4.4 `app/services/conversations.py`: условие обрезки заголовка по спеке;
      тесты.
- [x] 4.5 `app/api/profile.py`: даты в `APP_TIMEZONE`; тесты.

## 5. Веб-чат

- [x] 5.1 `profile.js`: `401` → `/auth?next=…` в смене пароля и удалении истории.
- [x] 5.2 `chat.js`: защита `stopGeneration` от гонок с `done` и `meta`.
- [x] 5.3 `chat.js`: безопасные live-ссылки без двойного экранирования и
      разметки в `href`.
- [x] 5.4 `chat.js`: обработка сетевых ошибок рейтингов и истории, восстановление
      кнопки в `finally`; CRLF через границу чанков SSE.
- [x] 5.5 `app.css`: тема доступна в свёрнутом сайдбаре, `#menu-collapse` скрыта
      на мобильном.
- [x] 5.6 Спека `web-chat`: уточнить серверный рендер формы входа; тесты
      `test_web_chat.py`; `node --check`.

## 6. Деплой и документация

- [x] 6.1 `Dockerfile`: копировать `README.md` до `uv sync`; спека `deployment`.
- [x] 6.2 `scripts/deploy.sh`: pull всех закреплённых образов с остановкой при
      ошибке, `build --no-cache`; тесты сценария деплоя.
- [x] 6.3 `APP_VERSION=dev` в `.env.example`, `docker-compose.yml`,
      `app/core/config.py`; спека `deployment`.
- [x] 6.4 `README.md`: описание `<meta name="csrf-token">`.
- [x] 6.5 `tests/test_eval_http.py`: заголовки/тело запроса, не-200, отсутствие
      `done`, обрыв SSE.
- [x] 6.6 `AGENTS.md`: синхронизировать ruff-правила и `src`.

## 7. Проверка и завершение

- [x] 7.1 Полный `pytest` (455 passed, 125 skipped без TEST_*), `ruff check`,
      `node --check`, `openspec validate fix-review-2026-12-23 --strict`.
- [x] 7.2 Обновить `docs/current-state.md`.
- [x] 7.3 Финальное ревью субагентом `reviewer`, исправление 🔴-находок.
- [x] 7.4 Повторное ревью после исправлений: блокеров нет; синхронизировать
      дельту `knowledge-base` и заархивировать change.
