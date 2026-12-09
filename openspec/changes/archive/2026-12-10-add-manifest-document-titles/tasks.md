# Tasks

## 1. Схема манифеста

- [x] 1.1 `app/rag/manifest.py`: добавить необязательное поле
  `title: str | None = Field(default=None, min_length=1)` в `ManifestDocument`;
  `iter_documents` отдаёт `(doc_key, file, material_type, title)`. Проверка:
  манифест с `title` и без него парсится, пустой `title` → `ManifestError`.

## 2. Приоритет заголовка в ингесте

- [x] 2.1 `app/services/kb_ingest.py`: добавить `resolve_title(manifest_title,
  markdown, file)` (манифест → H1 → имя файла, обрезка `_title`); использовать в
  `_process_document` и `_dry_run`; протянуть `manifest_title` через `run` →
  `_process_document`/`_dry_run`; обновить распаковку кортежей.
- [x] 2.2 `app/rag/prepass.py` и `warnings_for_extra_files`: обновить распаковку
  `iter_documents` под 4-кортеж.

## 3. Манифест корпуса

- [x] 3.1 `data/kb/manifest.yaml`: добавить `title` для всех 19 документов
  (читаемые названия; для англоязычных книг — оригинальные английские).

## 4. Тесты

- [x] 4.1 `tests/test_manifest.py`: `title` валиден, необязателен, пустой —
  ошибка; `iter_documents` отдаёт `title`.
- [x] 4.2 `tests/test_kb_ingest.py`: unit-тест `resolve_title` (приоритет
  манифест → H1 → файл) и интеграционный тест (под `@requires_services`), что
  `kb_documents.title` берётся из манифеста. Локально интеграционный тест
  пропускается без `TEST_DATABASE_URL`/`TEST_QDRANT_URL`, выполняется в CI.

## 5. Проверки

- [x] 5.1 `uv run python -m pytest` (интеграционные скипы без сервисов) и
  `uv run python -m ruff check app tests scripts eval` проходят.
- [x] 5.2 `openspec validate "add-manifest-document-titles" --strict` проходит.

## 6. Отложено (не в этом изменении)

- [x] 6.1 Переиндексация корпуса: выполнена 2026-12-09
  (`docker compose exec -T -u root -e EMBEDDING_CONCURRENCY=2 app python
  scripts/ingest.py --force`). Все 19 документов `indexed`, 18 501 чанк,
  `corpus_content_hash` не изменился (70be6838bfe3…), `document_title` в БД и
  payload Qdrant обновлён.

## Workflow follow-up

- Финальное ревью субагентом `reviewer` (по AGENTS.md).
- После приёмки — архивировать изменение (`openspec archive`), дельта
  `knowledge-base` сливается в `openspec/specs/`.
