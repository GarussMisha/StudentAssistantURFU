# Tasks

## 1. Конфигурация

- [x] 1.1 `app/core/config.py`: добавить `EMBEDDING_BATCH_SIZE: int = 32` и
  `EMBEDDING_CONCURRENCY: int = 1` в секцию «Эмбеддинги» с комментарием о
  назначении и безопасных дефолтах.

## 2. Параллельные батчи в клиенте эмбеддингов

- [x] 2.1 `app/rag/embeddings.py`: в `EmbeddingClient.__init__` читать
  `batch_size = max(1, settings.EMBEDDING_BATCH_SIZE)` и
  `concurrency = max(1, settings.EMBEDDING_CONCURRENCY)`; убрать константу
  `BATCH_SIZE`.
- [x] 2.2 `embed_documents`: резать тексты на батчи по `self.batch_size`; запускать
  задачи через `asyncio.Semaphore(self.concurrency)` + `asyncio.TaskGroup`; при
  первой ошибке ставить флаг `stop` (батчи, ещё не начавшие запрос, выходят) и
  отменять оставшиеся; `ExceptionGroup` разворачивается обратно в `EmbeddingError`;
  собирать векторы в порядке батчей. Пустой вход — `[]`. Обновить docstring.

## 3. Пример окружения

- [x] 3.1 `.env.example`: добавить `EMBEDDING_BATCH_SIZE=32` и
  `EMBEDDING_CONCURRENCY=1` с комментарием (для удалённого API можно поднять
  параллелизм; локальная модель часто последовательна).

## 4. Тесты

- [x] 4.1 `tests/test_embeddings.py`: существующие тесты (батч 32, ретраи,
  ошибки) проходят без изменений.
- [x] 4.2 Добавить тест конфигурируемого размера батча (`EMBEDDING_BATCH_SIZE`):
  проверка размеров `input` в запросах.
- [x] 4.3 Добавить тест порядка при параллелизме (`EMBEDDING_CONCURRENCY > 1`):
  векторы соответствуют порядку текстов; мок отвечает с обратной задержкой, чтобы
  порядок завершения был обратен порядку батчей.
- [x] 4.4 Добавить тесты лимита параллелизма (`peak == concurrency` и
  `concurrency=1` → `peak == 1`) и ошибки: сбой → `EmbeddingError`, а при
  `concurrency=1` оставшиеся батчи не отправляются (`call_count == 1`).
- [x] 4.5 Тест пустого входа: `embed_documents([])` → `[]` без запросов.

## 5. Проверки

- [x] 5.1 `uv run python -m pytest` (интеграционные скипы без сервисов) и
  `uv run python -m ruff check app tests scripts eval` проходят.
- [x] 5.2 `openspec validate "parallel-embedding-ingest" --strict` проходит.

## 6. Отложено (не в этом изменении)

- [x] 6.1 Замер эффекта: на одинаковом наборе текстов `EMBEDDING_CONCURRENCY=1`
  → 4.51 c, `=2` → 1.82 c (~2.5×), `=4` → 1.83 c (потолок сервера). Полная
  переиндексация (18 501 чанк) с `=2` — ~29 мин. Значение
  `EMBEDDING_CONCURRENCY=2` сохранено в `.env`.
- [ ] 6.2 Возможное следующее изменение: пайплайн «конвертация N+1 ‖ эмбеддинг N»
  (перекрытие CPU-конвертации с сетевым эмбеддингом) — вне рамок этого change.

## Workflow follow-up

- Финальное ревью субагентом `reviewer` (по AGENTS.md).
- После приёмки — архивировать изменение (`openspec archive`), дельта
  `knowledge-base` сливается в `openspec/specs/`.
