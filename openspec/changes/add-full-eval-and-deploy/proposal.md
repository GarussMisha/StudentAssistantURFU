# Proposal: полный eval и деплой стенда (M4)

## Why

M0–M3 закрыты: RAG-ответы с цитатами, multi-turn, веб-чат и аккаунты работают, но
качество измеряется только smoke-набором (10 + 3 вопроса) без ручных оценок, а
сервис ни разу не развёртывался на целевом стенде. Критерий проекта «качество
ответов оценено на 20+ вопросах» и «сервис развёрнут и доступен проверяющему»
пока не выполнены, поэтому M4 — последний вертикальный срез перед защитой.

Исследования `docs/research/08-quality-evaluation.md` и
`docs/research/09-deployment-and-ops.md` уже согласованы: они задают датасет
20 grounded + 20 ungrounded + 5 multi-turn, пороги 19/20, 16/20, 100% валидности
цитирования, 0 сбоев и доступ по `http://<ip>:8000` без домена и TLS.

## What Changes

- **Полный датасет.** `eval/candidates.yaml` (пул 60+), `eval/dataset.yaml` —
  20 grounded + 20 ungrounded с покрытием ≥60% документов и ≥2 вопросами на
  каждый `material_type`, `eval/multi_turn.yaml` — 5 диалогов по 3 реплики.
- **Разделение прогона и отчёта.** `eval/run.py` только собирает
  `eval/runs/<ts>/answers.json` + `worksheet.md`; новый `eval/report.py`
  склеивает их с `scores.yaml`, проверяет полноту ручных оценок и формирует
  `eval/report.md` + `report.json` с кодами 0/1/2.
- **Ручная оценка.** Шкала 0/1/2, `scores.yaml`, отдельная оценка multi-turn
  (порог 4/5); автоматика по-прежнему не выставляет содержательные оценки.
- **Новые режимы прогона.** `--repeat N` для стабильности и `--http <url>` —
  smoke из 5 вопросов против развёрнутого сервиса (в пороги не входит).
- **Пороги M4.** grounded ≥ 19/20, ungrounded ≥ 16/20, citation_validity 100%,
  failures 0, multi_turn ≥ 4/5; smoke-пороги 8/10 и 2/3 заменяются.
- **Деплой на домашний сервер.** `scripts/deploy.sh` (идемпотентный:
  pull → build → migrate → up → healthcheck), `restart: unless-stopped` для
  сервисов, `deploy/Caddyfile` как необязательная заготовка профиля `prod`,
  тег образа коммитом для отката, `.env` c `COOKIE_SECURE=false`.
- **Документация.** README/AGENTS.md: фактические команды eval, адрес стенда,
  отсутствие HTTPS, статус M4; закрытие устаревших ссылок на активные изменения.
- **Осознанное отклонение.** Корпус остаётся 16 уникальных документов вместо
  20–40: приёмка M4 на 16 документах допустима (покрытие ≥60% и ≥2 вопроса на
  тип), расширение корпуса — отдельный change/бэклог.

## Capabilities

### New Capabilities

- `deployment`: воспроизводимый деплой на домашний сервер по HTTP через IP —
  compose-профиль, healthcheck, `scripts/deploy.sh`, откат по тегу, требования
  к `.env` и наблюдаемость без внешней инфраструктуры.

### Modified Capabilities

- `quality-evaluation`: smoke-датасет 10 + 3 заменяется полным датасетом
  20 + 20 + 5 multi-turn; добавляются пул кандидатов, ручные оценки 0/1/2,
  отдельный `report.py` с кодами 0/1/2, `--repeat`/`--http` и пороги M4.

## Impact

- **Код:** `eval/` (`run.py`, новые `report.py`, `candidates.yaml`,
  `multi_turn.yaml`), `eval/checks.py` (пороги и multi-turn), `tests/test_eval_*`.
- **Инфраструктура:** `docker-compose.yml` (restart, healthcheck уже есть,
  bind-mount уже есть), новые `deploy/Caddyfile`, `scripts/deploy.sh`,
  `Dockerfile` (наличие `eval/` в образе для прогона на стенде — по design).
- **Данные:** `data/kb/manifest.yaml` не меняется (16 документов); датасет
  перепривязывается к новому `corpus_content_hash` после переиндексации.
- **Документация:** `README.md`, `AGENTS.md`, `docs/research/10-backlog.md`
  (закрытые пункты), `eval/report.md`.
- **API:** не меняется; `/health` и `/health/live` уже реализованы и покрыты
  спецификацией `api-contracts`.
- **Эксплуатация:** деплой и eval остаются ручными шагами; CI, бэкапы, домен,
  HTTPS и мониторинг — вне скоупа (бэклог).
