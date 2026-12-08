# Spec Delta

## MODIFIED Requirements

### Requirement: Лента сообщений по API

`GET /api/chats/{id}/messages` SHALL принимать `limit` от 1 до 40 (по умолчанию 20) и
необязательный `before_seq`. Ответ — `{"items": [Message], "has_more": bool,
"oldest_seq": int|null}`; сообщения упорядочены по возрастанию `seq`. `Message` содержит
`id`, `seq`, `role`, `content_md`, `status`, `sources`, `rating`, `created_at`; `rating`
равен `{"value", "comment", "updated_at"}` или `null`. У ответа ассистента MAY быть
поле `content_html` — безопасный HTML текста для отображения. Неизвестный или чужой чат
даёт `404`.

#### Scenario: Последняя страница

- **WHEN** запрос без `before_seq`
- **THEN** возвращаются последние `limit` сообщений, `has_more` отражает наличие старых

#### Scenario: Чужие источники

- **WHEN** сообщение содержит снимок источников
- **THEN** каждый источник отдаётся с полями `source_no`, `marker_no`, `chunk_id`,
  `doc_key`, `document_title`, `material_type`, `heading_path`, `snippet`

#### Scenario: Безопасный HTML ответа

- **WHEN** сообщение ассистента содержит текст
- **THEN** `content_html` содержит санитайзированный HTML без скриптов и опасных атрибутов

#### Scenario: Оценка в ленте

- **WHEN** у сообщения ассистента есть оценка
- **THEN** `rating` содержит значение, комментарий и время обновления; у сообщений
  пользователя `rating` всегда `null`

#### Scenario: Неизвестный чат

- **WHEN** `id` чата не существует или чат принадлежит другому пользователю
- **THEN** ответ `404`, `error.code: not_found`