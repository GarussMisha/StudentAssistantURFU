# Proposal

## Why

Пункт 8 `docs/review-action-plan.md`: маркеры цитат `[n]` в тексте ответа — это номера
фрагментов контекста, а источники в списке перенумерованы сквозняком 1…N
(`source_no = len(sources) + 1`, `app/rag/citations.py`). Клиент
(`app/web/static/chat.js`) отображает карточку и разрешает клик по `source_no`,
поэтому при разреженных цитатах (например `[1]`, `[6]`, `[8]`) клик по `[n]` либо
не находит источник, либо раскрывает не тот.

## What Changes

- `Source` (`app/rag/citations.py`) получает поле `marker_no` — исходный номер
  фрагмента контекста, совпадающий с `[n]` в тексте. `source_no` остаётся сквозным
  1…N (контракт снимка сообщений).
- Веб-клиент отображает на карточке номер маркера и разрешает клик `[n]` по
  `marker_no`, а не по `source_no`; для старых снимков без поля — откат на `source_no`.
- Спеки `rag-answering`, `api-contracts`, `conversations`, `web-chat` уточняют поле
  `marker_no` и сопоставление маркера с источником.

## Capabilities

### New Capabilities

Нет.

### Modified Capabilities

- `rag-answering`: `Source` несёт `marker_no` (номер фрагмента) помимо сквозного `source_no`.
- `api-contracts`: снимок источника в ленте сообщений содержит `marker_no`.
- `conversations`: снимок источников сообщения содержит `marker_no`.
- `web-chat`: клик по `[n]` раскрывает источник по `marker_no`.

## Impact

- Код: `app/rag/citations.py`, `app/web/static/chat.js`; тесты `tests/test_citations.py`
  и конструкторы `Source` в тестах.
- API: аддитивное поле `marker_no` в источниках ответа и в снимке сообщения
  (обратная совместимость); схема БД не меняется (JSON-колонка `sources`).
- Без миграций и переиндексации.