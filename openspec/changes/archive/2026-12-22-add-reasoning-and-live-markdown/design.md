# Design

## Context

Сейчас: `LangChainLLM.stream` (app/rag/llm.py:81–96) использует `ChatOpenAI.astream`;
`langchain-openai` 1.7.2 нестандартные поля дельт (`reasoning_content`) не извлекает
(подтверждено пробой 2026-12-22: все дельты пустые при reasoning-модели). Сервер
`qwen4` отдаёт размышления в `delta.reasoning_content`. `openai` SDK 3.37.0 эти поля
сохраняет (проба: `delta.reasoning_content='The'`, `additional_kwargs={'reasoning_content': ...}`).
Фронтенд (app/web/static/chat.js): во время стрима дельты добавляются в
`content.textContent` (одна строка, разметка видна), после `done` — замена на
серверный `content_html`. Серверный рендер Markdown: `app/web/markdown.py` —
`MarkdownIt("commonmark", {html: False, breaks: True})` + `table` + `strikethrough`.
Спецификация `web-chat` «Тема интерфейса»: контраст текста в обеих темах ≥ 4.5:1.

## Goals / Non-Goals

**Goals:**

- Живое отображение размышлений (reasoning): свёрнутый блок «Размышление модели»
  (шрифт меньше ответа, слегка прозрачный), сохранение в БД и показ в истории.
- Live-рендеринг Markdown во время генерации (подмножество, зеркалящее серверное);
  после `done` серверный `content_html` заменяет live-рендер.
- Минимальная дельта контракта: SSE-событие `reasoning`, поле `reasoning_md` у Message.

**Non-Goals:**

- Размышления не передаются в контекст LLM (`load_history` не меняется).
- `/api/ask` (нестриминговый `complete()`) и eval не затрагиваются.
- Новые зависимости не добавляются (`openai` SDK уже транзитивная — объявляется прямой).

## Decisions

1. **Транспорт размышлений — `openai` SDK (`AsyncOpenAI`).** Стриминг `LangChainLLM`
   переводится на `openai.AsyncOpenAI(...).chat.completions.create(..., stream=True)`;
   `AsyncStream` сохраняет raw-дельты. Причина: `langchain-openai` отбрасывает
   `reasoning_content` (проба), провайдер-пакета для сервера qwen4 нет. `complete()`
   остаётся на `ChatOpenAI`. Клиент инъектируется в конструктор (`stream_client`) —
   тесты подсовывают фейк.
2. **Типы.** `LLMPiece(text: str, reasoning: str = "")`; `LLMClient.stream` →
   `AsyncIterator[LLMPiece]`. В RAG-пайплайне: `RagReasoningDelta(text)`;
   `RagStreamEvent = RagDelta | RagReasoningDelta | RagCompleted`. `RagCompleted`
   без поля reasoning — `done` и eval не меняются.
3. **Накопление и останов.** `StreamHandle.partial_reasoning` — по аналогии с
   `partial_text`; при остановке генерации размышления сохраняются наравне с текстом.
4. **Хранение.** `messages.reasoning_md` (`Text`, nullable) + миграция
   `0004_message_reasoning` (down_revision `0003_accounts_and_ratings`).
   `message_payload` включает `reasoning_md` (для истории).
5. **Live-Markdown — клиентский рендерер.** Экранирование ВСЕГО текста до разметки
   (вывод модели — недоверенный; XSS невозможен по построению), затем подмножество:
   заголовки, `hr`, списки, таблицы, блоки кода, инлайн-код, ссылки (только
   `http/https/mailto`), `**жирный**`/`*курсив*`/`~~зачёркнутый~~`, переносы строк
   → `<br>` (зеркалит `app/web/markdown.py`). Троттлинг ~120 мс; после `done`
   серверный `content_html` заменяет live-рендер (единый источник истины).
6. **UI размышлений.** `<details class="reasoning">` + `<summary>Размышление модели</summary>`,
   свёрнут по умолчанию (без `open`); `.reasoning { font-size: 13px; color: var(--text);
   opacity: 0.8 }` — контраст ~8.5:1 (light) / ~9.4:1 (dark), проходит ≥ 4.5:1;
   текст — `white-space: pre-wrap` (переносы сохраняются, HTML не интерпретируется).
   Блок остаётся в ленте и после остановки генерации.

## Risks / Trade-offs

- **`openai` SDK в обход LangChain для стрима** — mitigate: инъекция клиента,
  тесты с фейком, `complete()` без изменений.
- **Расхождение клиентского рендерера с серверным** — mitigate: идентичное
  подмножество; после `done` серверный HTML заменяет live-рендер; весь текст
  экранируется.
- **Reasoning не у всех моделей** — блок не показывается, если размышлений не было.
- **Прозрачность против контраста** — `opacity: 0.8` от `--text` (не от `--muted`):
  контраст падает с ~14:1 до ~8.5:1 (light), остаётся ≥ 4.5:1.

## Migration

- Миграция `0004` (add column, nullable, downgrade — drop column).
- Развёртывание: `docker compose up -d --build` (сервис `migrate` применяет
  `alembic upgrade head`). Откат — `alembic downgrade` + предыдущий образ.