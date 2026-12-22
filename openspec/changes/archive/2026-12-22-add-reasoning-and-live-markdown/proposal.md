# Proposal

## Why

Во время генерации ответ ассистента в веб-чате показывается как необработанный
Markdown: переносы строк схлопываются в одну строку, `**жирный**` и `## заголовки`
видны литералами — форматированное HTML-представление после серверного санитайзинга
появляется только после терминального события `done`. Кроме того, модель отдаёт
размышления (reasoning-токены `delta.reasoning_content`), которые сейчас не
отображаются вовсе: `langchain-openai` 1.7.2 нестандартные поля ответа не
извлекает и не сохраняет, поэтому «этап думать» для пользователя невидим.

## What Changes

- Отображение размышлений модели: SSE-событие `reasoning` (`{"text": "…"}`),
  накопление и сохранение в `messages.reasoning_md` (миграция `0004`), сворачиваемый
  блок «Размышление модели» в веб-чате (по умолчанию свёрнут, шрифт меньше
  ответа, слегка прозрачный), показ размышлений в истории после перезагрузки.
- Рендеринг Markdown во время генерации: клиент отрисовывает подмножество
  Markdown (зеркалит серверный `app/web/markdown.py`) с троттлингом на событиях
  `delta`; весь текст экранируется (вывод модели — недоверенный); после `done`
  live-рендер заменяет серверный санитайзизированный HTML.
- Стриминг `LangChainLLM` переводится с `ChatOpenAI.astream` на `openai` SDK
  (`AsyncOpenAI`), который сохраняет `reasoning_content`; `complete()` остаётся
  на LangChain. `/api/ask` и eval не затрагиваются.

## Capabilities

### New Capabilities

Нет.

### Modified Capabilities

- `web-chat`: отображение размышлений модели; рендеринг Markdown во время
  генерации (модификация «Безопасный Markdown»).
- `api-contracts`: SSE-событие `reasoning` (модификация «Формат SSE-потока»);
  поле `reasoning_md` в Message (модификация «Лента сообщений по API»).

## Impact

- Код: `app/rag/llm.py`, `app/rag/answer.py`, `app/api/messages.py`,
  `app/api/chats.py`, `app/services/streams.py`, `app/services/conversations.py`,
  `app/db/models.py`, `migrations/versions/0004_message_reasoning.py`,
  `app/web/static/chat.js`, `app/web/static/app.css`, `pyproject.toml`
  (прямая зависимость `openai`).
- Тесты: `tests/test_llm.py`, `tests/test_streaming.py`, `tests/test_chat_api.py`,
  `tests/test_web_chat.py`.
- История диалога в промпт LLM (`load_history`) размышлений не включает —
  контекст модели не меняется.