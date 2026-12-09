# Design

## Context

См. `proposal.md` — Why. Текущее состояние:

- `ManifestDocument` (`app/rag/manifest.py`) содержит `file` и `material_type`;
  `extra="forbid"` отклоняет любые другие ключи.
- `iter_documents` отдаёт `(doc_key, file, material_type)`; его используют
  `run_prepass` (`app/rag/prepass.py`), `warnings_for_extra_files` и
  `KbIngestService.run` (`app/services/kb_ingest.py`).
- Заголовок документа вычисляется как `extract_first_h1(markdown) or
  default_title(file)` в `_process_document` и `_dry_run`; при создании строки
  до конвертации (`_ensure_row`) ставится `default_title(file)`, затем после
  конвертации заголовок обновляется.
- `document_title` уходит в payload Qdrant (`build_payload`), в
  `kb_documents.title` и в `Source.document_title`; `chat.js` группирует
  источники по `source.document_title` и подписывает группу
  `${title} · ${count}` (`renderSources`).
- Заголовок — корень `heading_path` (`heading_path_for`), поэтому его смена
  меняет текст эмбеддинга (`embedding_input`).

## Goals / Non-Goals

**Goals:**

- Человекочитаемое название источника задаётся в манифесте (`title`).
- Приоритет заголовка: манифест → первый H1 → имя файла.
- Подпись группы источников в UI становится читаемой без правок фронтенда.

**Non-Goals:**

- Переиндексация корпуса в этом изменении (отложена).
- Очистка артефактов конвертации в `heading_path` (мета внутри источника) —
  отдельная задача.
- Перевод `material_type` на русские подписи в UI.
- Изменения API, SSE, схемы БД, `chat.js`/`app.css`.

## Decisions

1. **`title` — необязательное непустое поле манифеста.** В `ManifestDocument`:
   `title: str | None = Field(default=None, min_length=1)`. Отсутствие поля
   валидно (обратная совместимость существующих манифестов), пустая строка —
   `ManifestError`. Неизвестные ключи по-прежнему отклоняются `extra="forbid"`.

2. **Приоритет: манифест → H1 → имя файла.** Новая функция
   `resolve_title(manifest_title, markdown, file)` (модуль `kb_ingest.py`)
   инкапсулирует правило: `_title(manifest_title or extract_first_h1(markdown)
   or default_title(file))`. Используется в `_process_document` и `_dry_run`.
   Для строки, создаваемой до конвертации (`_ensure_row`), остаётся
   `default_title(file)` — заголовок всё равно перезаписывается после
   конвертации, а failed-документ в источниках не отображается.

3. **`iter_documents` отдаёт 4-кортеж** `(doc_key, file, material_type, title)`.
   Это минимальная правка всех трёх мест распаковки; заголовок протягивается в
   `_process_document` и `_dry_run` явным параметром `manifest_title`.

4. **`document_title` — единственный носитель имени для UI.** Менять
   `chat.js`/`app.css` не нужно: группа уже строится по `document_title`.
   Отдельного поля «display title» не вводим — это исключает рассинхрон двух
   имён.

5. **Переиндексация отложена.** `title` — корень `heading_path`, от которого
   считается эмбеддинг (`embedding_input`). После правки кода и манифеста нужен
   прогон `ingest.py --force` (обычный прогон пропустит неизменённые документы по
   хешу), чтобы payload/БД получили новые имена. До прогона в UI остаются старые
   заголовки — это осознанное решение пользователя, вынесено в `tasks.md` п. 6.

## Risks / Trade-offs

- [Без переиндексации UI показывает старые заголовки] → ожидаемо; изменение
  вступает в силу после отложенного прогона `ingest.py --force`.
- [Смена `title` меняет `heading_path` и эмбеддинги] → это и есть причина
  переиндексации; при повторной индексации старые точки удаляются по `doc_key`.
- [Артефакты конвертации могут остаться в `heading_path` сегментами] → на
  подпись группы не влияет; вынесено в non-goals.
- [Человекочитаемый `title` длиннее 300 символов] → `_title` обрезает до 300,
  как и раньше.

## Migration Plan

Требуется переиндексация корпуса после изменения кода и манифеста. Обычный
`ingest.py` пропустит неизменённые документы (`decide_action` → `SKIP`, так как
`source_sha256`/`content_sha256` не меняются), поэтому **обязателен `--force`**
(либо `--recreate-collection`): `uv run python scripts/ingest.py --force`. Это
пересчитает `heading_path`, `chunk_id` (зависит от `heading_path`) и эмбеддинги;
старые точки удаляются по `doc_key`. Без прогона `document_title` в payload/БД
остаётся прежним. Откат — вернуть прежние значения манифеста и переиндексировать.

## Open Questions

Нет: названия документов и правило «для англоязычных книг — оригинальное имя»
подтверждены пользователем; переиндексация отложена по договорённости.
