# Tasks

## 1. Глобальный лимит неудач по email

- [x] 1.1 Расширить `LoginThrottle`: отдельные счётчики и блокировки по email (20 неудач / 15 минут, блок 15 минут), `retry_after` учитывает и пару, и email, `register_failure` не продлевает активный блок, `reset`/`sweep`/`clear` чистят оба словаря; покрыть unit-тестами распределённые попытки, изоляцию другого email и сброс при успехе; проверить `uv run python -m pytest tests/test_throttle.py -q`.
- [x] 1.2 Проверить интеграцию с `AuthService.login`: заблокированный по email аккаунт получает `TooManyAttempts` до проверки пароля; проверить `uv run python -m pytest tests/test_auth_service.py -q`.

## 2. Заголовки безопасности

- [x] 2.1 Реализовать `app/core/security_headers.py` — чистый ASGI-middleware с `nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: same-origin`, строгим CSP и условным HSTS; покрыть тестами HTML/JSON/SSE и отсутствие HSTS на HTTP; проверить `uv run python -m pytest tests/test_security_headers.py -q`.
- [x] 2.2 Подключить middleware в `create_app` и проверить заголовки на реальных маршрутах (`/health/live`, `/auth`, `/api/*`); проверить `uv run python -m pytest tests/test_security_headers.py tests/test_auth_pages.py -q`.

## 3. Prod-топология и образ

- [x] 3.1 Добавить `docker-compose.prod.yml` (`!override`: у `app` нет портов, Caddy только 80, uvicorn с `--proxy-headers --forwarded-allow-ips=*`), поправить `deploy/Caddyfile`; проверить `docker compose -f docker-compose.yml -f docker-compose.prod.yml config` — у `app` нет `published`, у `caddy` только 80.
- [x] 3.2 Закрепить образы (`qdrant/qdrant:v1.19.1`, `ghcr.io/astral-sh/uv:0.13.13`), добавить непривилегированного `appuser` и `USER` в Dockerfile, `!README.md` в `.dockerignore`, `docker compose pull postgres qdrant` в `scripts/deploy.sh`; проверить `docker compose config --images`, `docker compose build app`, `docker compose up -d --build` и `docker compose exec app id -u` (не `0`).

## 4. Документация и приёмка

- [x] 4.1 Обновить `docs/research/07` (FR-6: глобальный лимит email) и README (prod-профиль, Compose ≥ 2.24, UID/eval, заголовки); отметить пункты 5, 6, 28, 29, 30 в `docs/review-action-plan.md`; проверить `openspec validate harden-prod-topology-and-headers --strict`.
- [x] 4.2 Прогнать `uv run python -m pytest -q` и `uv run python -m ruff check app tests`; проверить `curl -I http://localhost:8000/health/live` на заголовки и потоковый SSE вручную.

## Workflow follow-up

- Провести финальное ревью субагентом `reviewer` и закрыть 🔴-находки.
- Синхронизировать дельты `user-accounts`, `api-contracts`, `deployment` и заархивировать изменение.
- Закоммитить изменение отдельным коммитом.
