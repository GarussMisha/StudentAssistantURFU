# Proposal

## Why

Код-ревью 2026-12-07 (`docs/review-action-plan.md`, пункты 5, 6, 28–30) нашло, что
prod-профиль с Caddy не изолирует приложение (порт 8000 опубликован мимо прокси,
uvicorn не доверяет `X-Forwarded-For`, но открыт 443 без TLS), а на всех ответах
нет базовых заголовков безопасности. Дополнительно образы `qdrant:latest` и
`uv:latest` делают сборку невоспроизводимой, `.dockerignore` ломает будущую упаковку
README, контейнер работает от root. Вместе это даёт обход троттлинга по IP,
clickjacking форм входа и невоспроизводимый деплой.

## What Changes

- **Prod-профиль за Caddy.** Новый `docker-compose.prod.yml`: у `app` снимается
  публикация 8000, наружу смотрит только Caddy на 80; uvicorn запускается с
  `--proxy-headers --forwarded-allow-ips=*`. Порт 443 не публикуется до появления
  домена и TLS. Базовый HTTP-стенд по IP (профиль без Caddy) не меняется.
- **Глобальный лимит по email.** В дополнение к 5 неудачам / 15 минут на `email+IP`
  вход блокируется после 20 неудач на один email за 15 минут с любых IP (блок
  15 минут, `Retry-After`, сброс при успехе).
- **Заголовки безопасности.** Middleware добавляет на все HTTP-ответы
  `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy` и строгий CSP
  (`default-src 'self'`, `frame-ancestors 'none'`); HSTS — только для HTTPS.
  SSE не буферизуется.
- **Воспроизводимый образ.** Пины `qdrant/qdrant:v1.19.1` и
  `ghcr.io/astral-sh/uv:0.13.13`; `scripts/deploy.sh` подтягивает закреплённые
  образы; `.dockerignore` сохраняет `README.md`; приложение работает от
  непривилегированного `appuser`.
- **Документация.** README и `deploy/Caddyfile` описывают запуск prod-профиля и
  ограничение «TLS появится вместе с доменом».

## Capabilities

### New Capabilities

Нет.

### Modified Capabilities

- `user-accounts`: новый лимит неудач на один email независимо от IP.
- `api-contracts`: обязательные заголовки безопасности на всех HTTP-ответах.
- `deployment`: prod-профиль за Caddy без публикации приложения, закреплённые
  образы и непривилегированный контейнер, `docker compose pull` в деплое.

## Impact

- Инфраструктура: `docker-compose.yml`, новый `docker-compose.prod.yml`,
  `Dockerfile`, `.dockerignore`, `deploy/Caddyfile`, `scripts/deploy.sh`.
- Код: `app/services/throttle.py` (глобальный счётчик email), новый
  `app/core/security_headers.py`, `app/main.py`.
- Тесты: `tests/test_throttle.py`, `tests/test_auth_service.py`,
  `tests/test_auth_pages.py`, новый `tests/test_security_headers.py`.
- Документация: `README.md`, `docs/research/07` (FR-6), `docs/review-action-plan.md`.
- Вне области: домен и TLS-блок Caddy, HSTS на HTTP-стенде, заголовки в самом
  Caddyfile (middleware покрывает оба пути).
