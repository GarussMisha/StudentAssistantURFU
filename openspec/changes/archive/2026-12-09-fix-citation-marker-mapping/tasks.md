# Tasks

## 1. Данные

- [x] 1.1 `app/rag/citations.py`: поле `Source.marker_no`, задаётся в `_build_sources`
  равным номеру фрагмента контекста
- [x] 1.2 `tests/test_citations.py`: проверки `marker_no` (в т.ч. разреженные цитаты);
  обновить конструкторы `Source` в тестах (`test_ask_api`, `test_chat_api`,
  `test_ask_cli`, `test_eval_run`)

## 2. Веб-клиент

- [x] 2.1 `app/web/static/chat.js`: id карточки и отображаемый номер — по `marker_no`
  (fallback `source_no` для старых снимков); клик по `[n]` ищет по `marker_no`

## 3. Спеки

- [x] 3.1 Дельты `rag-answering`, `api-contracts`, `conversations`, `web-chat`;
  `openspec validate fix-citation-marker-mapping --strict` — без ошибок

## 4. Проверка и применение

- [x] 4.1 `uv run python -m pytest` (401 passed, 122 skipped) и `ruff check app tests`
  — зелёные
- [x] 4.2 Архивация change; закрыть пункт 8 в `docs/review-action-plan.md`
- [x] 4.3 Ревью-субагент `reviewer` — 1 проход, «готово к архивации», 🟡 закрыты