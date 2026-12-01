# Proposal

## Why

Первый срез M0 индексирует корпус и умеет хранить чанки, но сервис ещё не отвечает
на вопросы: `app/rag/` содержит только конвейер индексации, а retrieval и генерация
отсутствуют. Без ответа с цитатой продукт не решает задачу — студенту нужен ответ
строго по базе знаний с указанием источников.

Изменение закрывает второй срез M0: вопрос → релевантные фрагменты → ответ с
маркерами `[n]` и списком источников, либо честный ответ из общих знаний с
предупреждением, если в базе знаний подтверждения нет.

## What Changes

- **Retrieval**: эмбеддинг вопроса (та же модель, что у корпуса, с опциональным
  `EMBEDDING_QUERY_PREFIX`), поиск в Qdrant с `limit=RETRIEVAL_TOP_K`,
  `score_threshold=RETRIEVAL_SCORE_THRESHOLD` и `with_payload=true`; только
  абсолютный порог.
- **Генерация**: grounded-проход по фрагментам с разделителями
  `<<<ФРАГМЕНТ n>>> … <<<КОНЕЦ>>>`, анти-инъекцией и сентинелом
  `INSUFFICIENT_CONTEXT`; отдельный ungrounded-проход из общих знаний с
  предупреждением в первой строке.
- **Источники**: разбор маркеров `[n]` и строки `ИСТОЧНИКИ:`, валидация номеров,
  дедупликация, максимум 8 источников, `snippet` ≤ 400 символов без HTML.
- **Статусы**: `grounded`, `ungrounded`, `no_answer`; сентинел и пустые цитаты
  не попадают в ответ.
- **Публичный результат**: `RagResult{status, content_md, sources, meta}` без HTTP —
  основа для eval и будущего чата.
- **CLI**: `scripts/ask.py "вопрос"` с выводом Markdown или `--json` и кодами
  возврата.
- **HTTP-точка** `POST /api/ask` (временная, без сессии до M3) с JSON-ответом и
  конвертом ошибок.
- **Health**: пробники `GET {BASE_URL}/models` для `llm` и `embedding` с кэшем на
  60 с и статусами `ok|degraded|down|unknown`.

Не входит в изменение (отложено): переформулировка запроса и вторая попытка
retrieval, история диалога, бюджет контекста `tiktoken`, SSE и `POST /api/messages`,
`stopped`, таблицы чатов и сообщений, аутентификация, eval-датасет.

## Capabilities

### New Capabilities

- `rag-answering`: поиск по базе знаний, генерация ответа по фрагментам,
  цитирование, режимы `grounded`/`ungrounded`/`no_answer`, структура `RagResult`
  и CLI-проверка ответа.

### Modified Capabilities

- `api-contracts`: health-компоненты `llm` и `embedding` начинают реально
  опрашиваться через `/models`; добавляется временный контракт `POST /api/ask`.

## Impact

- Код: новые `app/rag/retrieval.py`, `app/rag/prompts.py`, `app/rag/citations.py`,
  `app/rag/answer.py`; новый `app/api/ask.py`; изменения в `app/api/health.py`,
  `app/main.py`; новый `scripts/ask.py`.
- Конфигурация: новых переменных не требуется — используются существующие
  `RETRIEVAL_TOP_K`, `RETRIEVAL_SCORE_THRESHOLD`, `EMBEDDING_QUERY_PREFIX`,
  `MAX_SOURCES`, `LLM_*`.
- Зависимости: новых нет; генерация — уже установленный `langchain-openai`,
  эмбеддинги — существующий `EmbeddingClient`, поиск — `qdrant-client`.
- API: `POST /api/ask` (временный, будет заменён на SSE `POST /api/messages` в M2);
  `/health` меняет значения `llm`/`embedding` с `unknown` на результат пробника.
- Тесты: unit-тесты retrieval/промптов/цитат/статусов с моками, API-тесты,
  тесты CLI и health-пробников с `respx`.
