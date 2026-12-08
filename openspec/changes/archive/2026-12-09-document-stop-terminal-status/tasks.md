# Tasks

## 1. Спека

- [x] 1.1 Дельта `specs/conversations/spec.md`: MODIFIED требование «Статус ответа и
  остановка» — терминальное событие заменяет снимок `stopped`; финальные статусы не
  перезаписываются (в т.ч. конкурентной записью); сценарий «Терминальное событие
  после остановки»
- [x] 1.2 `openspec validate document-stop-terminal-status --strict` — без ошибок
- [x] 1.3 Уточнить `docs/research/03-cross-cutting-contracts.md` FR-5

## 2. Проверка (код не меняется)

- [x] 2.1 `uv run python -m pytest tests/test_conversations.py` — зелёный
- [x] 2.2 `uv run python -m ruff check app tests` — чисто

## 3. Применение

- [x] 3.1 Архивация change (сливает дельту в `openspec/specs/conversations/spec.md`)
- [x] 3.2 Отметить в `docs/review-action-plan.md` (п.19), что сценарий зафиксирован
