# deployment Specification

## Purpose
Воспроизводимый деплой и эксплуатация стенда на домашнем сервере без домена и TLS:
compose-профиль, healthcheck, скрипт деплоя, откат и минимальная наблюдаемость.

## Requirements

### Requirement: Compose для стенда

Docker Compose SHALL поднимать `postgres`, `qdrant`, `migrate` и `app`; наружу
публикуется только `app` на порту 8000, `postgres` и `qdrant` доступны лишь внутри
compose-сети. Корпус SHALL монтироваться bind-mount `./data/kb:/data/kb`. Сервисы
`postgres`, `qdrant` и `app` SHALL иметь `restart: unless-stopped`; `app` SHALL иметь
healthcheck `GET /health/live`, `migrate` остаётся одноразовым.

#### Scenario: Запуск на сервере

- **WHEN** на сервере выполнен `docker compose up -d`
- **THEN** `app` переходит в состояние `healthy`, а `/health` отдаёт компоненты

#### Scenario: Корпус виден в контейнере

- **WHEN** `data/kb/raw` и `data/kb/md` заполнены на хосте
- **THEN** те же файлы доступны в контейнере по пути `/data/kb`

#### Scenario: Перезагрузка сервера

- **WHEN** сервер перезагружен без ручных действий
- **THEN** контейнеры поднимаются автоматически

#### Scenario: Порты БД и Qdrant закрыты

- **WHEN** выполняется `docker compose ps`
- **THEN** у `postgres` и `qdrant` нет опубликованных портов на хосте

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

### Requirement: Конфигурация и секреты стенда

Конфигурация SHALL задаваться файлом `.env` рядом с `docker-compose.yml`, который
не попадает в git и имеет права `600`. Для HTTP-стенда `COOKIE_SECURE` SHALL быть
`false`, `DEBUG` — `false`; `APP_VERSION` SHALL содержать тег или коммит
(`scripts/deploy.sh` подставляет короткий хеш; для ручного локального запуска без
деплоя допускается заглушка `dev`) и отображаться в `/health`. Адреса LLM и эмбеддингов SHALL задаваться переменными
окружения без правки кода.

#### Scenario: Секреты не в git

- **WHEN** выполняется `git status`
- **THEN** `.env` отсутствует среди отслеживаемых файлов

#### Scenario: HTTP-стенд без TLS

- **WHEN** сервис открыт по `http://<ip>:8000`
- **THEN** сессионная cookie устанавливается и возвращается браузером

#### Scenario: Версия в health

- **WHEN** запрошен `GET /health`
- **THEN** ответ содержит `APP_VERSION` из `.env`

### Requirement: Внешние зависимости LLM и эмбеддингов

LLM и эмбеддинги SHALL быть доступны по HTTP из локальной сети; модель эмбеддингов
SHALL быть одной и той же в dev и prod. При недоступности LLM `/health` SHALL
показывать `llm: down`, а новый вопрос — возвращать `llm_unavailable`; чат и история
остаются работоспособными.

#### Scenario: Модели доступны

- **WHEN** LAN-ПК с моделями запущен и адрес указан в `.env`
- **THEN** `/health` показывает `llm: ok` и `embedding: ok`

#### Scenario: LAN-ПК выключен

- **WHEN** LLM недоступна
- **THEN** `/health` показывает `llm: down`, сервис не падает, история доступна

#### Scenario: Смена модели эмбеддингов

- **WHEN** `EMBEDDING_MODEL` изменён
- **THEN** требуется `ingest.py --recreate-collection` и полная переиндексация

### Requirement: Наблюдаемость и восстановление

Логи SHALL писаться JSON в stdout и читаться через `docker compose logs`. После
деплоя SHALL быть доступны ручные проверки `docker compose ps`, `GET /health` и
`GET /health/live`. Потеря Qdrant SHALL восстанавливаться повторной индексацией;
потеря PostgreSQL считается принятым риском и остаётся в бэклоге.

#### Scenario: Проверка после деплоя

- **WHEN** деплой завершён
- **THEN** `docker compose ps` показывает запущенные сервисы, `/health` — компоненты

#### Scenario: Потеря индекса Qdrant

- **WHEN** коллекция Qdrant удалена или повреждена
- **THEN** `ingest.py` пересобирает индекс из `data/kb/raw` и манифеста

#### Scenario: Потеря PostgreSQL

- **WHEN** данные PostgreSQL утрачены
- **THEN** потеря истории и аккаунтов признаётся принятым риском; бэкапы — бэклог

### Requirement: Доступ к стенду и границы скоупа

Стенд SHALL быть доступен проверяющему по `http://<ip>:8000` без домена и HTTPS.
Профиль `prod` с Caddy SHALL NOT запускаться при приёмке; `deploy/Caddyfile`
присутствует как необязательная заготовка на случай появления домена.
README SHALL документировать не только адрес стенда, но и порядок получения
корпуса: ссылку на архив с исходниками и путь распаковки в `data/kb/raw/`.

#### Scenario: Доступ по IP

- **WHEN** проверяющий открывает `http://<ip>:8000` из локальной сети
- **THEN** открывается страница входа или чат без ошибок сертификата

#### Scenario: Caddy не мешает

- **WHEN** выполнен `docker compose up -d` без профиля `prod`
- **THEN** контейнер `caddy` не запускается

#### Scenario: Документированный адрес

- **WHEN** проверяющий читает README
- **THEN** там указан фактический адрес стенда и отсутствие HTTPS

#### Scenario: Инструкция по корпусу в README

- **WHEN** проверяющий читает разделы «Запуск» или «База знаний» в README
- **THEN** там указаны ссылка на архив с исходниками корпуса, путь распаковки
  в `data/kb/raw/` и команда индексации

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
сохранять `README.md`, на который ссылается `pyproject.toml` (Dockerfile копирует его
до `uv sync`; проект ставится зависимостями через `--no-install-project`).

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
