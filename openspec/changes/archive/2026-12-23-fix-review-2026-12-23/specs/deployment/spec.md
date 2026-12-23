# Spec Delta

## MODIFIED Requirements

### Requirement: Конфигурация и секреты стенда

Конфигурация SHALL задаваться файлом `.env` рядом с `docker-compose.yml`, который
не попадает в git и имеет права `600`. Для HTTP-стенда `COOKIE_SECURE` SHALL быть
`false`, `DEBUG` — `false`; `APP_VERSION` SHALL содержать тег или коммит
(`scripts/deploy.sh` подставляет короткий хеш; для ручного локального запуска без
деплоя допускается заглушка `dev`) и отображаться в `/health`. Адреса LLM и
эмбеддингов SHALL задаваться переменными окружения без правки кода.

#### Scenario: Секреты не в git

- **WHEN** выполняется `git status`
- **THEN** `.env` отсутствует среди отслеживаемых файлов

#### Scenario: HTTP-стенд без TLS

- **WHEN** сервис открыт по `http://<ip>:8000`
- **THEN** сессионная cookie устанавливается и возвращается браузером

#### Scenario: Версия в health

- **WHEN** запрошен `GET /health`
- **THEN** ответ содержит `APP_VERSION` из `.env`

### Requirement: Воспроизводимый и непривилегированный образ

Сервисные образы SHALL быть закреплены на конкретные версии (`postgres:16`,
`qdrant/qdrant:v1.19.1`, `ghcr.io/astral-sh/uv:0.13.13`, `caddy:2`). Контейнер
`app` SHALL работать от непривилегированного пользователя, а `.dockerignore` SHALL
сохранять `README.md`, на который ссылается `pyproject.toml` (Dockerfile копирует
его до `uv sync`; проект ставится зависимостями через `--no-install-project`).

#### Scenario: Версии образов закреплены

- **WHEN** выполняется `docker compose config --images`
- **THEN** среди образов нет тега `latest`, а версии `qdrant` и `uv` зафиксированы

#### Scenario: Контейнер не от root

- **WHEN** выполняется `docker compose exec app id -u`
- **THEN** возвращается не `0`

#### Scenario: Упаковка не теряет README

- **WHEN** образ собирается (зависимости ставятся через `uv sync --no-install-project`)
- **THEN** `README.md` доступен сборщику до `uv sync`, и установка не падает из-за
  отсутствия файла
