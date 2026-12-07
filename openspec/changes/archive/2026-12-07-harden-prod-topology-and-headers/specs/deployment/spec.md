# Spec Delta

## ADDED Requirements

### Requirement: Prod-профиль за Caddy

При профиле `prod` приложение SHALL быть доступно только через Caddy: `app` не
публикует 8000, наружу открыт только 80 (443 — после домена и TLS). Override
`docker-compose.prod.yml` включает `--proxy-headers --forwarded-allow-ips=*`,
поэтому троттлинг видит реальный IP. Без профиля стенд по IP публикует
`app:8000` и прокси-заголовкам не доверяет.

#### Scenario: Prod поднимает только Caddy

- **WHEN** выполнен `docker compose -f docker-compose.yml -f docker-compose.prod.yml --profile prod up -d`
- **THEN** у `app` нет опубликованных портов на хосте, а у `caddy` открыт только 80

#### Scenario: Реальный IP клиента

- **WHEN** клиент обращается к Caddy, а тот проксирует запрос в `app`
- **THEN** `app` видит IP клиента из `X-Forwarded-For` и использует его в троттлинге

#### Scenario: Стенд по IP не меняется

- **WHEN** выполнен `docker compose up -d` без профиля `prod`
- **THEN** приложение доступно на `http://<ip>:8000`, Caddy не запускается

### Requirement: Воспроизводимый и непривилегированный образ

Сервисные образы SHALL быть закреплены на конкретные версии (`postgres:16`,
`qdrant/qdrant:v1.19.1`, `ghcr.io/astral-sh/uv:0.13.13`, `caddy:2`). Контейнер
`app` SHALL работать от непривилегированного пользователя, а `.dockerignore` SHALL
сохранять `README.md`, на который ссылается `pyproject.toml`.

#### Scenario: Версии образов закреплены

- **WHEN** выполняется `docker compose config --images`
- **THEN** среди образов нет тега `latest`, а версии `qdrant` и `uv` зафиксированы

#### Scenario: Контейнер не от root

- **WHEN** выполняется `docker compose exec app id -u`
- **THEN** возвращается не `0`

#### Scenario: Упаковка не теряет README

- **WHEN** образ собирается и пакет проекта ставится из исходников
- **THEN** `README.md` доступен сборщику, и установка не падает из-за отсутствия файла

## MODIFIED Requirements

### Requirement: Скрипт деплоя

`scripts/deploy.sh` SHALL быть идемпотентным и выполнять:
`git pull --ff-only` → подтягивание закреплённых образов (`docker compose pull`) →
сборку образа с тегом коммита → `migrate` → `docker compose up -d` → ожидание
`GET /health/live` до 60 секунд. При неудачной миграции скрипт SHALL остановиться
до `up -d`, сохранив работающую версию; при непрошедшем healthcheck — вернуть код 1.
Деплой SHALL NOT запускать `ingest.py` и eval.

#### Scenario: Успешный деплой

- **WHEN** `scripts/deploy.sh` запущен на сервере с доступными образами и миграциями
- **THEN** скрипт завершается кодом 0 и сервис отвечает на `/health/live`

#### Scenario: Повторный запуск

- **WHEN** `scripts/deploy.sh` запущен повторно без новых изменений
- **THEN** скрипт завершается кодом 0, состояние сервиса не ухудшается

#### Scenario: Образы подтянуты

- **WHEN** на сервере появилась новая закреплённая версия образа
- **THEN** `scripts/deploy.sh` скачивает её до сборки приложения

#### Scenario: Миграция упала

- **WHEN** `alembic upgrade head` завершился ошибкой
- **THEN** скрипт останавливается до `up -d`, старая версия продолжает работать

#### Scenario: Healthcheck не прошёл

- **WHEN** `app` не отвечает на `/health/live` за 60 секунд
- **THEN** скрипт возвращает код 1 и печатает сообщение об ошибке

#### Scenario: Откат по тегу

- **WHEN** нужно вернуть предыдущую версию
- **THEN** `git checkout <тег>` и повторный `scripts/deploy.sh` поднимают её без
  пересборки старого кода из кэша
