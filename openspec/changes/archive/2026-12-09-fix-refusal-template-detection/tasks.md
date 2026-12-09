# Tasks

## 1. Код

- [x] 1.1 `app/rag/answer.py`: `_is_no_answer(body, *, grounded)` — шаблоны отказа
  проверяются только при `grounded=False`; длина/пустота/сентинел — безусловно
- [x] 1.2 `finalize_result`: передать вычисленный `grounded` в `_is_no_answer`
- [x] 1.3 `tests/test_answer.py`: grounded-ответ с оговоркой и цитатой не заменяется;
  отказ с невалидным маркером остаётся `no_answer`

## 2. Спеки

- [x] 2.1 Дельта `rag-answering` («Пустой ответ»); `openspec validate
  fix-refusal-template-detection --strict` — без ошибок

## 3. Проверка и применение

- [x] 3.1 `uv run python -m pytest` и `uv run python -m ruff check app tests scripts eval` — зелёные
- [x] 3.2 Архивация change; закрыть пункт 9 в `docs/review-action-plan.md`
- [x] 3.3 Ревью-субагент `reviewer` — проход: «готово к приёмке», 🔴 нет;
  🟡 FR-9 закрыт правкой `docs/research/05-rag-answering.md`
