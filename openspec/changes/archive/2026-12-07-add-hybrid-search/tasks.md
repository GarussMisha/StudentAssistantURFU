# Tasks

## 1. Sparse-эмбеддинги

- [x] 1.1 Модуль `app/rag/sparse.py`: ленивая обёртка над `SparseTextEmbedding`
  (`Qdrant/bm25`, язык из настроек), кэш из `SPARSE_CACHE_DIR`, async-вход через
  `asyncio.to_thread`, конвертация в `qmodels.SparseVector`; проверить
  `tests/test_sparse.py` (мок fastembed, без сети)
- [x] 1.2 Настройки `HYBRID_ENABLED`, `SPARSE_MODEL`, `SPARSE_LANGUAGE`,
  `SPARSE_CACHE_DIR`, `RETRIEVAL_DENSE_CANDIDATES`, `RETRIEVAL_SPARSE_CANDIDATES`
  в `app/core/config.py`; проверить, что дефолты не ломают `tests/test_app_core.py`

## 2. Схема коллекции и индексация

- [x] 2.1 `QdrantIndex`: создание коллекции с именованным `dense` и sparse `sparse`
  (`Modifier.IDF`), проверка схемы (старая коллекция → ошибка с `--recreate-collection`),
  метод `search_sparse`; проверить `tests/test_qdrant.py` и `tests/test_qdrant_upsert.py`
- [x] 2.2 `KbIngestService`: sparse-вектор для каждого чанка, оба вектора в точке,
  ошибка sparse-эмбеддинга → `failed`; проверить `tests/test_kb_ingest.py`
  (fake sparse-эмбеддер; интеграционные — при `TEST_*`)

## 3. Гибридный retrieval

- [x] 3.1 `RetrievalService`: dense-кандидаты с порогом, sparse-поиск, клиентский RRF,
  top-k; `RetrievedChunk.rank_score`; проверить `tests/test_retrieval.py`
  (порядок RRF, пустая dense-выдача, отсечение sparse-only кандидатов)
- [x] 3.2 Деградация sparse-ошибки до dense-only с warning; проверить тестом
  `tests/test_retrieval.py`
- [x] 3.3 `merge_chunks` и `top_score` в `app/rag/answer.py` учитывают `rank_score`
  и максимум dense-score; проверить `tests/test_answer.py`

## 4. Документация и запуск

- [x] 4.1 README: гибридный поиск, новые переменные окружения, обязательная
  переиндексация `--recreate-collection`, кэш модели; проверить читаемость команд
  и `uv run python -m ruff check app tests`
- [x] 4.2 `.env.example`: новые переменные с дефолтами; проверить, что `uv run python
  -m pytest` проходит без живых сервисов

## 5. Приёмка на стенде (требуются живые PG, Qdrant, эмбеддинги)

- [x] 5.1 Переиндексация `--recreate-collection`, затем `--verify` без расхождений;
  зафиксировать `corpus_content_hash`
- [x] 5.2 Полный eval (`eval/run.py`, ручная оценка, `eval/report.py`): grounded 19/20,
  ungrounded 20/20, цитаты 100 %, сбоев 0, multi-turn 5/5 — вердикт «принято»
- [x] 5.3 Решение по Open Question: «спасение» лексикой ниже dense-порога не требуется —
  гибрид достаёт нужные фрагменты, g07 остаётся частичным из-за неполноты самих чанков

## Workflow follow-up

- Архивировать изменение после приёмки и слить дельты в `openspec/specs/`.
- Обновить статус eval в `AGENTS.md` и README после принятого прогона.
