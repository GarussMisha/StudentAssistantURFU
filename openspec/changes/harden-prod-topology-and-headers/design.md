# Design

## Context

Сейчас `docker-compose.yml` публикует `app:8000` и содержит профиль `prod` с
Caddy на 80/443, но Caddyfile слушает только `:80`, а `uvicorn` не включает
`--proxy-headers`. `LoginThrottle` ключует неудачи по `email+IP`; за прокси все
клиенты делят один IP. `app/main.py` добавляет только `RequestIDMiddleware`;
шаблоны используют внешние `app.css`, `auth.js`, `chat.js`, `profile.js` — inline
скриптов и стилей нет. Dockerfile копирует `uv:latest`, compose — `qdrant:latest`;
`.dockerignore` исключает `*.md`; контейнер работает от root. Мотивация —
`proposal.md`, требования — дельты `user-accounts`, `api-contracts`, `deployment`.

## Goals / Non-Goals

**Goals:**

- В prod-профиле приложение доступно только через Caddy, реальный IP клиента
  попадает в троттлинг.
- Ограничить распределённый перебор по одному email.
- Добавить базовые заголовки безопасности без поломки SSE.
- Сделать образ воспроизводимым и непривилегированным.

**Non-Goals:**

- Домен, TLS-сертификаты и включение HSTS на HTTP-стенде.
- Заголовки в Caddyfile: middleware покрывает и прямой стенд, и прокси.
- Rate-limit API и защита от целевой блокировки чужого email (принятый риск).
- Разделение compose на полностью независимые файлы: базовый стенд сохраняется.

## Decisions

### 1. Prod через override-файл и `!override` для портов

`docker-compose.prod.yml` использует теги `!override` (Compose ≥ 2.24):

```yaml
services:
  app:
    ports: !override []
    command: [..., "--proxy-headers", "--forwarded-allow-ips", "*"]
  caddy:
    ports: !override ["80:80"]
```

`ports` в Compose сливается, поэтому пустой список без `!override` не снимает
публикацию. Почему не убрать порт из базового файла: стенд приёмки обязан
открываться по `http://<ip>:8000` без Caddy (спека `deployment`), а профили не
умеют условно менять порты. Запуск:
`docker compose -f docker-compose.yml -f docker-compose.prod.yml --profile prod up -d`.
443 не публикуется до появления домена; при добавлении TLS достаточно расширить
override и Caddyfile.

### 2. `--forwarded-allow-ips=*` только в prod

В prod `app` не имеет хостовых портов: достучаться можно лишь из compose-сети,
поэтому доверять `X-Forwarded-For` всем контейнерам безопасно. В базовом стенде
флаг не включается — иначе клиент мог бы подделать IP и обойти `email+IP`
троттлинг. `request.client.host` в FastAPI/uvicorn уже учитывает доверенные
прокси-заголовки.

### 3. Глобальный счётчик email внутри `LoginThrottle`

Добавляются отдельные `_email_events`/`_email_blocked` с порогом 20/15 минут и
блоком 15 минут. `retry_after` возвращает максимум из блокировок пары и email;
`register_failure` не пишет неудачу, если активна любая из блокировок;
`reset` при успехе очищает обе; `_sweep`/`_enforce_cap`/`clear` обслуживают оба
словаря. Почему отдельное требование, а не расширение правила пары: пороги и
ключи разные, а спека остаётся читаемой. Тесты используют уменьшенные пороги
(`max_failures=2`, `max_email_failures=3`) для скорости.

Риск: атакующий может целенаправленно заблокировать известный email на 15 минут
(DoS). Это принятый trade-off: без глобального лимита распределённый перебор
невозможно остановить, а блокировка короткая и снимается успешным входом.

### 4. Заголовки — чистый ASGI-middleware

`app/core/security_headers.py` оборачивает `send`, добавляя заголовки к
`http.response.start`, и не буферизует тело — SSE остаётся потоковым.
`BaseHTTPMiddleware` не используется: он может ломать стриминг. Заголовки
ставятся через `setdefault`, чтобы не конфликтовать с Caddy. CSP строгий, потому
что inline-скриптов/стилей нет; `connect-src` не переопределяется и попадает под
`default-src 'self'` (EventSource/fetch на тот же origin). HSTS добавляется только
при `request.url.scheme == "https"` — на HTTP-стенде его нет, а за TLS-прокси
схема приходит из доверенных заголовков.

### 5. Непривилегированный пользователь и пины

В Dockerfile: `useradd --create-home --uid 1000 appuser`, `chown -R
appuser:appuser /app`, `USER appuser`. UID 1000 совпадает с типичным
пользователем Linux-сервера, поэтому bind-mount `./data/kb` читается, а
`./eval` остаётся записываемым при ручном запуске eval; на Docker Desktop
права эмулируются. Healthcheck выполняется тем же пользователем и не требует
root. Пины: `qdrant/qdrant:v1.19.1` (текущая версия образа),
`ghcr.io/astral-sh/uv:0.13.13`. `scripts/deploy.sh` вызывает
`docker compose pull postgres qdrant` до сборки; `caddy` подтягивается при
использовании prod-профиля вручную. `.dockerignore`: `!README.md` после `*.md`.

## Risks / Trade-offs

- **`!override` требует Compose ≥ 2.24** → зафиксировать в README; на сервере
  обновить Compose. Альтернатива без `!override` — отдельный prod-файл без базового,
  но это дублирование.
- **`forwarded-allow-ips=*`** → безопасно только пока `app` не публикуется в prod;
  базовый стенд флаг не использует.
- **Целевая блокировка email** → короткий 15-минутный блок, сброс при успехе;
  полноценная защита — CAPTCHA/уведомления, вне области.
- **CSP и будущие inline-скрипты** → новые скрипты подключать файлами; при
  необходимости ослабить CSP точечно.
- **Non-root и bind-mount** → на Linux-хосте UID контейнера (1000) должен совпадать
  с владельцем `./eval`; иначе eval-отчёт не запишется. Задокументировать.
- **Пины образов стареют** → обновление осознанное, через ревизию версии и
  пересборку; deploy.sh больше не «застывает» без pull.

## Migration Plan

- Нет миграций БД и изменений данных.
- Проверка: `docker compose config` (базовый), `docker compose -f ... -f
  docker-compose.prod.yml config` (prod), `docker compose build app`,
  `docker compose up -d --build` на локальном стенде, `docker compose exec app id -u`,
  заголовки через `curl -I`.
- Откат: revert коммитов; образы и compose возвращаются к прежним тегам.
- Документация: README (prod-профиль, Compose ≥ 2.24, UID/eval), `docs/research/07`
  FR-6, план ревью.

## Open Questions

Нет: домен/TLS осознанно вынесены за рамки, пороги и топология согласованы.
