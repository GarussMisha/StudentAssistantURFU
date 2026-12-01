# Spec Delta

## MODIFIED Requirements

### Requirement: Временный ответ на вопрос

`POST /api/ask` SHALL принимать `{"text": "…"}` (после `strip()` непустой, ≤ 2000
символов) и необязательный `history` — до 6 реплик `{role, content}`, где `role` —
`user` или `assistant`, а `content` — от 1 до 800 символов. Ответ — JSON
`{"status", "content_md", "sources", "meta"}`. До появления аутентификации и чата (M2)
эндпоинт доступен без сессии и будет заменён на SSE `POST /api/messages`; при
недоступности LLM — 503 `llm_unavailable`, эмбеддингов или индекса — 503
`service_unavailable`.

#### Scenario: Успешный ответ

- **WHEN** вопрос корректен, а LLM, эмбеддинги и индекс доступны
- **THEN** ответ `200 application/json`, поля в `snake_case`, `sources` содержит не
  больше `MAX_SOURCES` элементов

#### Scenario: Ответ с историей

- **WHEN** запрос содержит корректный `history` и вопрос
- **THEN** ответ `200`, а пайплайн получает историю в переданном порядке

#### Scenario: Невалидная история

- **WHEN** `history` содержит больше 6 реплик, неизвестную роль или пустой `content`
- **THEN** ответ `422`, конверт `error.code: validation_error`

#### Scenario: Некорректный вопрос

- **WHEN** `text` пуст после `strip()` или длиннее 2000 символов
- **THEN** ответ `422`, конверт `error.code: validation_error`, заголовок
  `X-Request-ID`

#### Scenario: Доступ без сессии

- **WHEN** запрос выполняется без cookie сессии
- **THEN** он обрабатывается, ответ не `401` и редиректа на вход нет

#### Scenario: LLM недоступна

- **WHEN** провайдер LLM не отвечает или вернул ошибку
- **THEN** ответ `503`, `error.code: llm_unavailable`

#### Scenario: Индекс или эмбеддинги недоступны

- **WHEN** поиск по индексу или эмбеддинг вопроса завершились ошибкой
- **THEN** ответ `503`, `error.code: service_unavailable`

#### Scenario: Секреты не раскрываются

- **WHEN** клиент получает ответ `POST /api/ask`
- **THEN** в теле нет ключей, внутренних адресов и имени провайдера
