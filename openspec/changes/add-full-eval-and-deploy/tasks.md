# Tasks

## 1. Корпус и данные eval

- [x] 1.1 Доиндексировать 6 отсутствующих документов манифеста: `uv run python scripts/ingest.py` (или `docker compose exec app python scripts/ingest.py`); проверить, что `GET /health` показывает `documents: 16` и `corpus: ok`, а `indexed = 16` в БД.
- [x] 1.2 Зафиксировать новый `corpus_content_hash` после индексации: запустить `uv run python -c` с `load_corpus()` из `eval/run.py`; сохранить значение для `eval/dataset.yaml`.
- [x] 1.3 Создать `eval/candidates.yaml`: не менее 60 кандидатов с уникальными `id`, разными типами формулировок, без дублей стартового экрана и ПДн; проверить `uv run python -m pytest tests/test_eval_dataset.py -q` после добавления валидатора кандидатов.
- [x] 1.4 Собрать `eval/dataset.yaml` из пула: 20 grounded (≥ 60% из 16 документов, ≥ 2 вопроса на каждый `material_type`) и 20 ungrounded, с `reference_answer`, `key_facts`, `expected_heading`; проверить загрузку через `load_dataset` на реальном корпусе — код 0, без ошибок покрытия.
- [x] 1.5 Создать `eval/multi_turn.yaml`: 5 диалогов по 3 реплики (уточнение, местоимение, смена темы), для каждого — ожидаемый документ последнего ответа и критерий зачёта; проверить валидатором из задачи 2.2.

## 2. Валидация данных

- [x] 2.1 Расширить `eval/dataset.py`: ровно 20 grounded + 20 ungrounded, покрытие ≥ 60% документов и ≥ 2 вопроса на `material_type`, сообщения об ошибках с фактическим покрытием; проверить `uv run python -m pytest tests/test_eval_dataset.py -q`.
- [x] 2.2 Добавить `eval/multi_turn.py`: загрузка и валидация 5 диалогов по 3 реплики, уникальные `id`, непустые реплики, ожидаемый `doc_key`; проверить новыми тестами `tests/test_eval_multi_turn.py`.
- [x] 2.3 Добавить валидацию `eval/candidates.yaml` (схема, ≥ 60, уникальные `id`); проверить тестами в `tests/test_eval_dataset.py` — пул из 59 и дубликат `id` дают код 2.
- [x] 2.4 Обновить фикстуры и тесты датасета под 20 + 20 (`tests/test_eval_dataset.py`, `tests/conftest.py` при необходимости); проверить `uv run python -m pytest tests/test_eval_dataset.py tests/test_eval_multi_turn.py -q`.

## 3. Прогон

- [x] 3.1 Разделить `eval/run.py`: убрать расчёт порогов и запись `report.md`, оставить прогон, `answers.json`, `multi_turn.json` и `worksheet.md`; проверить `uv run python -m pytest tests/test_eval_run.py -q` (тесты обновить: `report.md` не создаётся).
- [x] 3.2 Реализовать multi-turn прогон с историей `ChatMessage` и сохранением ответа каждой реплики в `multi_turn.json`; проверить тестом с fake-сервисом, который учитывает переданную историю.
- [x] 3.3 Реализовать `--repeat N`: отдельные каталоги прогона, различия фиксируются, первый прогон помечается как основной; проверить тестом на два каталога и одинаковый набор `id`.
- [x] 3.4 Обновить `eval/checks.py`: убрать smoke-пороги 8/10 и 2/3, добавить агрегаты и пороги M4 (19/20, 16/20, 100%, 0, 4/5) для использования в `report.py`; проверить `uv run python -m pytest tests/test_eval_checks.py -q`.
- [x] 3.5 Реализовать `--http <url>`: логин через `/auth/login` с CSRF по `EVAL_HTTP_EMAIL`/`EVAL_HTTP_PASSWORD`, 5 вопросов через `POST /api/messages` (SSE), код 2 без креденшелов или при недоступном стенде; проверить respx-тестами в `tests/test_eval_http.py`.
- [x] 3.6 Обновить README (раздел eval): датасет 20 + 20, multi-turn, `--repeat`, `--http`, запуск в контейнере, отсутствие порогов в `run.py`; проверить, что команды из README выполняются как написаны (dry-run на пустом прогоне допустим).

## 4. Отчёт и приёмка

- [x] 4.1 Реализовать `eval/report.py --run <ts>`: чтение `answers.json`/`multi_turn.json`/`scores.yaml`, проверка полноты оценок, запись `eval/report.md` и `eval/runs/<ts>/report.json`; проверить `uv run python -m pytest tests/test_eval_report.py -q`.
- [x] 4.2 Реализовать пороги и коды 0/1/2 в `report.py`, включая `multi_turn_pass ≥ 4/5`; проверить тестами: 18/20 → код 1, 3/5 → код 1, неполные оценки → код 2, нет `scores.yaml` → код 2.
- [x] 4.3 Перенести проверку сравнимости (`corpus_content_hash`, модель LLM) из `run.py` в `report.py`; проверить тестом на предыдущий `report.md` с другой моделью — пометка «несравним».
- [x] 4.4 Обновить `worksheet.md`: таблица вопросов + блок multi-turn, колонки «Оценка» и «Комментарий»; проверить тестом структуры заголовков.
- [x] 4.5 Проверить `eval/runs/` в `.gitignore` и отслеживаемость `eval/report.md`; выполнить `git status --short` после тестового прогона — `runs/` не появляется.
- [x] 4.6 Выполнить полный in-process прогон 20 + 20 + 5 на проиндексированном корпусе 16 документов; сохранить `answers.json`, `multi_turn.json`, `worksheet.md` и путь к каталогу прогона.
- [x] 4.7 Заполнить `scores.yaml` вручную по worksheet (все вопросы и диалоги), построить отчёт и добиться кодов 0 при порогах 19/20, 16/20, 100%, 0 сбоев, 4/5; обновить `eval/report.md` и зафиксировать commit/хеш корпуса.
- [x] 4.8 Если пороги не достигнуты — зафиксировать причины в `eval/report.md` и завести отдельные задачи на исправление качества/датасета; приёмку M4 не закрывать до выполнения порогов.

## 5. Деплой

- [x] 5.1 Обновить `docker-compose.yml`: `restart: unless-stopped` для `postgres`, `qdrant`, `app`; bind-mount `./eval:/app/eval`; проверить `docker compose config` без ошибок и `docker compose up -d` — `app` healthy.
- [x] 5.2 Обновить `Dockerfile`: `ARG APP_VERSION` → `ENV APP_VERSION`, `COPY eval ./eval`; проверить `docker compose build app` и `docker compose exec app python -c "import eval.run"`.
- [x] 5.3 Создать `deploy/Caddyfile` (минимальный `reverse_proxy app:8000`) и проверить `docker compose --profile prod config`; при приёмке профиль не запускать.
- [x] 5.4 Создать `scripts/deploy.sh`: `git pull --ff-only` → build с тегом коммита → `migrate` → `up -d` → ожидание `/health/live` 60 с, коды 0/1; проверить локально повторный запуск (идемпотентность) и сценарий «миграция упала» (остановка до `up -d`).
- [x] 5.5 Обновить `.env.example` и README: `APP_VERSION`, `COOKIE_SECURE=false` для HTTP, `DEBUG=false`, адреса LAN-моделей, `EVAL_HTTP_EMAIL`/`EVAL_HTTP_PASSWORD` как заглушки, команды деплоя и отката; проверить, что `.env` остаётся в `.gitignore`.
- [x] 5.6 Задеплоить на домашний сервер: `.env` с правами 600, `scripts/deploy.sh`, проверить `http://<ip>:8000`, `/health` (`db`, `qdrant`, `llm`, `embedding`, `kb`), вход и чат.
- [x] 5.7 Проверить эксплуатационные сценарии: перезагрузка сервера поднимает контейнеры; при выключенной LLM `/health` показывает `llm: down`, история доступна; `docker compose ps` не публикует `postgres`/`qdrant`.
- [x] 5.8 Выполнить `eval/run.py --http http://<ip>:8000` с eval-учёткой; убедиться, что SSE-ответы приходят и сбоев транспорта нет, а `eval/report.md` не изменяется.

## 6. Интеграционные проверки

- [x] 6.1 Прогнать `uv run python -m pytest -q`; все тесты, включая новые `test_eval_multi_turn`, `test_eval_report`, `test_eval_http`, зелёные.
- [x] 6.2 Прогнать `uv run python -m ruff check app tests eval` — без замечаний.
- [x] 6.3 Выполнить `npx openspec validate "add-full-eval-and-deploy" --strict` — изменение валидно.
- [ ] 6.4 Проверить откат: `git checkout <предыдущий тег>` + `scripts/deploy.sh` возвращает предыдущую версию, затем вернуться на основную ветку.
- [x] 6.5 Сверить README/AGENTS.md с фактическим состоянием: 16 документов и отклонение от 20–40, статус M4, адрес стенда без HTTPS, актуальное активное изменение.

## Workflow follow-up

- Слить дельты `quality-evaluation` и `deployment` в основные спецификации после приёмки.
- Заархивировать `add-full-eval-and-deploy`.
- Обновить `docs/research/10-backlog.md`: закрыть пункты, вошедшие в M4, и зафиксировать расширение корпуса до 20–40 отдельным бэклог-пунктом.
