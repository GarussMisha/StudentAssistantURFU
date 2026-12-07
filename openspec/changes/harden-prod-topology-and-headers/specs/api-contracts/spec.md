# Spec Delta

## ADDED Requirements

### Requirement: Заголовки безопасности HTTP

Все HTTP-ответы сервиса SHALL содержать `X-Content-Type-Options: nosniff`,
`X-Frame-Options: DENY`, `Referrer-Policy: same-origin` и заголовок
`Content-Security-Policy` с `default-src 'self'`, `frame-ancestors 'none'`,
`object-src 'none'`, `base-uri 'self'`, `form-action 'self'`. При HTTPS
дополнительно SHALL добавляться `Strict-Transport-Security`. Заголовки не должны
буферизовать SSE-поток.

#### Scenario: HTML-страница

- **WHEN** браузер запрашивает `/auth` или `/`
- **THEN** ответ содержит `nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy` и CSP

#### Scenario: JSON API

- **WHEN** клиент обращается к `/api/*`
- **THEN** те же заголовки присутствуют на JSON-ответе, включая ответы ошибок

#### Scenario: SSE-поток

- **WHEN** клиент открывает `POST /api/messages`
- **THEN** заголовки безопасности есть в старте ответа, а события идут потоком без
  буферизации

#### Scenario: HTTPS

- **WHEN** запрос пришёл по HTTPS (в том числе через доверенный прокси)
- **THEN** дополнительно отдаётся `Strict-Transport-Security`
