# Tasks

## 1. Поиск по базе знаний

- [x] 1.1 Добавить `EmbeddingClient.embed_query(text)`: префикс `EMBEDDING_QUERY_PREFIX`, тот же `/embeddings`, повторы и таймаут, что у индексации. Проверка: тесты с `respx` — префикс добавляется к вопросу, пустой префикс не меняет текст, ошибка провайдера даёт `EmbeddingError`.
- [x] 1.2 Реализовать `app/rag/retrieval.py`: `RetrievedChunk` и `RetrievalService.search(question)` через `AsyncQdrantClient.query_points` с `limit=RETRIEVAL_TOP_K`, `score_threshold=RETRIEVAL_SCORE_THRESHOLD`, `with_payload=True`, сортировкой по score и пустой выдачей при отсутствии коллекции. Проверка: unit-тесты с фейковым клиентом — порог, top-k, порядок, пустая коллекция; интеграционный тест (пропуск без `TEST_QDRANT_URL`) — поиск по реальной коллекции.

## 2. Промпты и генерация

- [x] 2.1 Добавить `app/rag/prompts.py`: grounded- и ungrounded-промпты, формирование блоков `<<<ФРАГМЕНТ n | …>>> … <<<КОНЕЦ>>>`, сентинел `INSUFFICIENT_CONTEXT`, строка предупреждения. Проверка: тесты — разделители, анти-инъекционная инструкция, требование строки `ИСТОЧНИКИ:`, предупреждение первой строкой.
- [x] 2.2 Реализовать `app/rag/llm.py`: интерфейс `LLMClient.complete(system, user)` и `LangChainLLM` на `ChatOpenAI` с `LLM_TEMPERATURE`, `LLM_TOP_P`, `LLM_MAX_TOKENS` и таймаутом; ошибки провайдера → `LLMError`. Проверка: unit-тест параметров адаптера без сети и тест пайплайна с фейковым `LLMClient`; реальный вызов проверяется в 7.1.

## 3. Цитаты, статусы и результат

- [x] 3.1 Реализовать `app/rag/citations.py`: разбор строки `ИСТОЧНИКИ:` и маркеров `[n]`, валидация номеров 1…n, дедупликация, порядок первого упоминания, лимит `MAX_SOURCES`, `snippet` без HTML, ячейки таблиц через ` · `, обрезка ≤ 400 символов по слову. Проверка: unit-тесты на каждый сценарий спеки `rag-answering`.
- [x] 3.2 Реализовать `app/rag/answer.py`: `RagResult`, `Source`, метаданные и `RagService.ask(question)` — один retrieval и один grounded-проход, ungrounded при пустой выдаче/сентинеле/отсутствии цитат, `no_answer` для пустого и короткого текста, гарантированное предупреждение. Проверка: тесты с фейковыми retrieval и LLM — grounded, пустая выдача, сентинел, ответ без цитат, пустой/короткий/шаблонный ответ, лимит источников, `meta.attempts = 1`.

## 4. HTTP-точка и CLI

- [x] 4.1 Добавить `app/api/ask.py` и подключить роутер в `app/main.py`: `POST /api/ask`, Pydantic-схема `text` (1…2000), маппинг ошибок в `llm_unavailable`/`service_unavailable`, конверт ошибок и `X-Request-ID`, работа без сессии. Проверка: тесты — 200, 422, 503, ответ без ключей и внутренних адресов, доступ без cookie.
- [x] 4.2 Реализовать `scripts/ask.py`: вопрос аргументом, Markdown с источниками по умолчанию, `--json` и коды возврата 0/1/2. Проверка: тесты CLI с подменой сервиса — текстовый вывод, JSON, коды возврата.
- [x] 4.3 Обновить `README.md`: раздел «Ответ на вопрос» — команда `uv run python scripts/ask.py`, `POST /api/ask`, статусы, пометка о временном эндпоинте без сессии. Проверка: команды из раздела выполняются на локальном стенде.

## 5. Health-пробники

- [x] 5.1 Добавить `app/api/probes.py`: проверка `GET {BASE_URL}/models` с таймаутом 3 с и TTL-кэшем 60 с на провайдера (`asyncio.Lock` от одновременных промахов), статусы `ok|degraded|down|unknown`. Проверка: `respx`-тесты — 200 с моделью и без модели, 5xx, таймаут, 404/405, повторный вызов использует кэш без HTTP.
- [x] 5.2 Подключить пробники в `/health` вместо фиксированного `unknown`, сохранив `unknown` для 404/405 и устойчивость при сбоях. Проверка: тесты `/health` — `llm`/`embedding` получают `ok`/`degraded`/`down`, итоговый `status` понижается только для `degraded`/`down`; README обновлён описанием пробников.

## 6. Логи и приватность

- [x] 6.1 Добавить события `rag_retrieval` и `rag_answer` со `status`, `chunks_in_context`, `top_score`, `sources_count`, `duration_ms`, `model` и без текстов. Проверка: тест с `caplog` — уникальные фрагменты вопроса и ответа отсутствуют в записях.

## 7. Интеграция и приёмка

- [x] 7.1 Прогнать `scripts/ask.py` в контейнере на пилотном корпусе: вопрос по корпусу даёт `grounded` с источниками, вопрос вне БЗ — `ungrounded` с предупреждением, `ingest.py --verify` по-прежнему без расхождений. Проверка: вывод команд и JSON `/health` приложены к приёмке.
  - Приёмка 2026-12-01: «Что такое Scrum?» → `grounded`, 3 источника, `top_score 0.773`; «Как приготовить борщ?» → `ungrounded` с предупреждением и ответом из общих знаний; `POST /api/ask` → `200 grounded`, пустой `text` → `422 validation_error`; `ingest.py --verify` — расхождений нет. `/health` → `status: ok`, `llm: ok`, `embedding: ok`, `kb {ok, 3, 141}`. Локальная модель переключена на `qwen3.8-9b-distill` (reasoning, `LLM_MAX_TOKENS=4000`).
- [x] 7.2 Прогнать `uv run python -m pytest`, `uv run python -m ruff check app tests`, `openspec validate add-rag-answering --strict`. Проверка: все команды завершаются без ошибок.
  - Результат 2026-12-01: `pytest` — 200 passed, 24 skipped (интеграционные без `TEST_*`); полный прогон с `TEST_DATABASE_URL`/`TEST_QDRANT_URL` — 224 passed; `ruff check app tests` — без ошибок; `openspec validate add-rag-answering --strict` — valid.

## Workflow follow-up

- Архивировать изменение после приёмки; дельты сольются в `openspec/specs/rag-answering/` и `openspec/specs/api-contracts/`.
- Следующий срез: rewrite и вторая попытка retrieval при истории, бюджет контекста `tiktoken`, история диалога, SSE `POST /api/messages` и статус `stopped` (M2).
