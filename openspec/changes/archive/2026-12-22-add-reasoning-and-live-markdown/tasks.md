# Tasks

## 1. Бэкенд: размышления модели — от стрима до БД

- [x] 1.1 `app/rag/llm.py`: `LLMPiece(text, reasoning="")`; `LLMClient.stream` →
  `AsyncIterator[LLMPiece]`; `LangChainLLM.stream` через `openai.AsyncOpenAI`
  (`stream=True`, извлечение `delta.content` и `delta.reasoning_content`); параметры
  (temperature, top_p, max_tokens, timeout) из настроек; инъекция `stream_client` для
  тестов; `aclose()` — закрытие клиента при остановке (`shutdown_rag_service()`).
  `complete()` остаётся на `ChatOpenAI`. Прямая зависимость `openai` в
  `pyproject.toml`.
- [x] 1.2 `app/rag/answer.py`: `RagReasoningDelta`; `_stream_llm` → `LLMPiece`;
  grounded- и ungrounded-пути пробрасывают reasoning до первого текстового дельта
  (накопление — в `StreamHandle.partial_reasoning` на уровне API);
  `RagStreamEvent = RagDelta | RagReasoningDelta | RagCompleted`.
- [x] 1.3 `app/services/streams.py`: `StreamHandle.partial_reasoning`.
- [x] 1.4 БД: `Message.reasoning_md` в `app/db/models.py` + миграция
  `0004_message_reasoning` (down_revision `0003_accounts_and_ratings`).
- [x] 1.5 `app/services/conversations.py`: `finish_message(..., reasoning_md=...)`.
- [x] 1.6 `app/api/messages.py`: SSE-событие `reasoning` и сохранение `reasoning_md`;
  `app/api/chats.py`: `reasoning_md` в `message_payload` и при остановке.

## 2. Фронтенд

- [x] 2.1 `app/web/static/chat.js`: клиентский рендерер Markdown (сначала экранирование,
  подмножество зеркалит `app/web/markdown.py`), live-рендер `delta` с троттлингом;
  обработчик события `reasoning`; блок «Размышление модели» в `addAssistantBubble` и
  `renderMessage` (история).
- [x] 2.2 `app/web/static/app.css`: `.reasoning` (13px, `color: var(--text)`,
  `opacity: 0.8`, контраст ≥ 4.5:1), `.reasoning-text` (`white-space: pre-wrap`).

## 3. Тесты

- [x] 3.1 `tests/test_llm.py`: стрим через фейковый `stream_client` (текст, reasoning,
  параметры из настроек, ошибки).
- [x] 3.2 `tests/test_streaming.py`: фейковый LLM отдаёт `LLMPiece`; reasoning
  пробрасывается и накапливается, порядок событий, сохранение reasoning при остановке.
- [x] 3.3 `tests/test_chat_api.py`: событие `reasoning` в SSE, `reasoning_md` в БД и в
  ленте сообщений.
- [x] 3.4 `tests/test_web_chat.py`: ассерты блока размышлений и рендерера в JS/CSS.

## 4. Итоговая проверка

- [x] 4.1 `uv run python -m pytest`, `uv run python -m ruff check app tests scripts eval`,
  `node --check app/web/static/chat.js`,
  `openspec validate add-reasoning-and-live-markdown --strict`.
- [x] 4.2 Пересборка стенда (`docker compose up -d --build`), миграция `0004`, смоук
  `GET /health` и вопрос с размышлениями в веб-чате.
- [x] 4.3 Обновить `docs/current-state.md` и строку стека в `AGENTS.md`
  (стриминг — `openai` SDK).

## Workflow follow-up

- До объявления завершения — ревью-субагент `reviewer` по правилам AGENTS.md.
- После приёмки — архивирование изменения (`openspec archive add-reasoning-and-live-markdown`)
  со слиянием дельт в `web-chat` и `api-contracts`.