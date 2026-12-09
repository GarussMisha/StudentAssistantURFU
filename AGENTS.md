# AGENTS.md

Инструкции для AI-агентов, работающих с этим репозиторием.

## Что это за проект

**ИИ-ассистент по проектной деятельности** для студентов УРФУ на RAG-архитектуре.
Отвечает по проиндексированной базе знаний (статьи, книги, ГОСТы, методички): ответ
по базе подкрепляется цитатой из источника; если подтверждения нет — ответ из общих
знаний модели с явным предупреждением и без выдуманных ссылок.

Ключевые принципы продукта (соблюдать всегда):

- **Always-retrieve** — перед каждым ответом выполняется поиск по базе; ответ без релевантных фрагментов помечается `ungrounded` и не выдаётся за ответ по базе.
- **Цитаты и источники** — ответ по базе ссылается на реально использованные фрагменты (документ, тип материала, раздел, текст); `ungrounded`-ответ источников не содержит.
- **Честное предупреждение** — ниже порога релевантности → `ungrounded` с явным предупреждением, а не правдоподобная выдумка и не фиктивная цитата.
- **Измеримое качество** — приёмка по датасету `eval/`: 20 grounded + 20 ungrounded и 5 multi-turn диалогов; пороги M4 (`eval/checks.py`): grounded ≥19/20, ungrounded ≥16/20, цитаты 100%, сбоев 0, multi-turn ≥4/5.

## Текущее состояние

**M4 (полный eval и деплой) и гибридный поиск (BL-20, `add-hybrid-search`)
реализованы, приняты и заархивированы.** Активных изменений нет; дельты
`quality-evaluation`, `deployment`, `knowledge-base` и `rag-answering` слиты
в `openspec/specs/`. Стенд развёрнут локально (`http://localhost:8000`,
версия в `/health`).

**2026-12-09: изменение `improve-chat-ui` заархивировано** — тёмная тема
с переключателем в шапке бокового меню, скрытие «Новый чат» в свёрнутом меню и
автопрокрутка ленты к новому сообщению при отправке (фронтенд: `app/web/`, без
изменений API и БД); дельта `web-chat` слита в `openspec/specs/`.

**2026-12-06: корпус полностью заменён.** Старые 16 документов удалены из `raw/`,
добавлены 19 новых (DevOps, Terraform, Docker Compose, Git ×2, Agile/Scrum/Kanban,
инженерия данных, LLM/LangChain ×2, системный анализ, правила программирования,
креативность, управление проектами, вайб-кодинг, System Design, методички и
порядок ВКР). Базы пересозданы (TRUNCATE `kb_documents`/`kb_chunks`, коллекция
Qdrant пересоздана), корпус переиндексирован: 19 документов, 18501 чанк,
`corpus_content_hash = 70be6838bfe3…`; `--verify` — без расхождений.

- датасет `eval/dataset.yaml` — 20 grounded + 20 ungrounded, **пересобран под
  новый корпус** (hash в датасете совпадает с живым индексом), провалидирован
  `load_dataset`; `eval/multi_turn.yaml` (5 диалогов × 3 реплики) — тоже
  пересобран; `eval/candidates.yaml` — **пересобран** под новый корпус,
  71 кандидат (`load_candidates` ок);
- **полный eval на новом корпусе**: 2026-12-06 (прогон `2026-12-06_1305`)
  дал grounded 18/20 — «не принято» (dense-поиск не доставал чанки g07/g20),
  что и стало поводом для гибридного поиска;
- **2026-12-07: гибридный поиск и приёмка.** Коллекция пересоздана с
  именованными dense и sparse (BM25 `Qdrant/bm25`, русский стеммер,
  `modifier=idf`), корпус переиндексирован (19 документов, 18501 чанк, тот же
  `corpus_content_hash = 70be6838bfe3…`), `--verify` без расхождений. Retrieval:
  dense-кандидаты с `RETRIEVAL_SCORE_THRESHOLD=0.52` + sparse BM25, слияние RRF,
  итог `RETRIEVAL_TOP_K=10`; кандидат ниже dense-порога в контекст не попадает
  (ниже порога — `ungrounded` с предупреждением). Полный eval (прогон `2026-12-07_1529`, отчёт
  `eval/report.md`): grounded 19/20, ungrounded 20/20, цитаты 100 %, сбоев 0,
  multi-turn 5/5 — **вердикт «принято»**; g20 исправлен, g07 остаётся частичным
  (точные паттерны фрагментарны в самом корпусе, не из-за поиска);
- `eval/run.py` только прогоняет и пишет `answers.json`/`multi_turn.json`/
  `worksheet.md`; `eval/report.py` считает пороги (19/20, 16/20, 100%, 0, 4/5)
  и коды 0/1/2;
- деплой: `scripts/deploy.sh`, `deploy/Caddyfile`, `restart: unless-stopped`,
  `APP_VERSION`; стенд доступен по `http://<ip>:8000` без HTTPS;
- генерация ответов в текущем `.env` — локальный сервер Strata (модель
  `qwen4-35b-a3b-gsq-rco-iq3_xxs`, OpenAI-совместимый API), эмбеддинги — LM Studio.

M3 (`add-accounts-auth`) реализован и заархивирован:

- регистрация/вход `/auth`, профиль `/profile`, Argon2id, серверные сессии
  (`sessions`, SHA-256 токена), CSRF, троттлинг входа 5/15, согласие с ПДн;
- все `/api/*` и страницы `/` и `/profile` требуют сессию; чужие чаты/сообщения —
  `404 not_found`; владелец передаётся в `ConversationService` как `user_id`;
- оценки ответов (`message_ratings`, `PUT /api/messages/{id}/rating`), ленивая
  история 2 + 20, удаление всей истории, `scripts/reset_password.py`;
- миграция `0003_accounts_and_ratings` удаляет служебного пользователя и создаёт
  `sessions` и `message_ratings`; `SERVICE_USER_EMAIL` удалён из конфигурации.

Раньше реализовано и принято:

- M0 (`add-kb-ingest`): `scripts/ingest.py` — манифест → Markdown → чанки →
  эмбеддинги → Qdrant + PostgreSQL; `--dry-run`, `--verify`, `--doc`, `--force`;
- M1–M2: RAG-ответы с цитатами и multi-turn, веб-чат SSE (`POST /api/messages`),
  история, карточки источников, `/health` и конверт ошибок `/api/*`.

M4 (`add-full-eval-and-deploy`) заархивирован 2026-12-06; его дельты
`quality-evaluation` и `deployment` слиты в основные спеки. Новое начинать через
`openspec new change`.

Корпус `data/kb/manifest.yaml` описывает весь уникальный состав `raw/` (19 документов,
все проиндексированы); приёмка M0 выполнялась на 3 пилотных файлах. Побайтовые
дубликаты в `raw/` в манифест не включены и только логируются. **Имена файлов в
`raw/` — только ASCII-safe**: `doc_key` (имя без расширения) проверяется по
`^[A-Za-z0-9_-]+$`, кириллица, пробелы и точки запрещены (`app/rag/manifest.py`).
Целевые 20–40 документов — отдельный бэклог-пункт.

## Технологический стек

| Слой | Технология |
|---|---|
| Backend | Python 3.14 (строго `>=3.14,<3.15`), FastAPI, uvicorn |
| БД | PostgreSQL — источник истины (SQLAlchemy async + Alembic) |
| Векторы | Qdrant (производный индекс; текст чанка дублируется в payload) |
| LLM / эмбеддинги | OpenAI-совместимый протокол: генерация — LangChain, эмбеддинги — прямой `httpx` к `/embeddings`; в текущем `.env` генерация — локальный сервер Strata (`qwen4-35b-a3b-gsq-rco-iq3_xxs`), эмбеддинги — LM Studio (настройка через `.env`, без правки кода) |
| Сбор документации | markitdown + pymupdf4llm (PDF/DOCX → канонический Markdown) |
| Веб | Jinja2 + лёгкий JS (fetch + SSE), серверный рендеринг, **без SPA и сборки фронтенда** |
| Безопасность | Argon2id, HttpOnly-cookie, CSRF, rate-limit |
| Инфраструктура | Docker Compose (postgres, qdrant, migrate, app; Caddy для HTTPS в prod-профиле) |

## Структура проекта

```
app/api/        # API и страницы: auth, profile, chats, messages, ask, deps (сессия/CSRF)
app/core/       # конфигурация, structlog, request_id middleware
app/db/         # модели БД и async-сессии SQLAlchemy
app/rag/        # RAG-пайплайн: конвертация, нормализация, чанкинг, эмбеддинги, Qdrant
app/schemas/    # Pydantic-модели
app/services/   # доменные сервисы (auth, sessions, csrf, throttle, ratings, conversations)
app/web/        # веб-интерфейс (Jinja2 + лёгкий JS + SSE, шаблоны /auth и /profile)
data/kb/        # база знаний: raw/ и md/ вне git, manifest.yaml в git
migrations/     # Alembic: env.py и ревизии (единое дерево, не app/db/migrations)
eval/           # датасет 20+20 и 5 multi-turn, runner, report.md
openspec/       # спецификации и изменения — источник истины о требованиях
scripts/        # CLI-скрипты (ingest.py, ask.py, reset_password.py)
tests/          # pytest
docs/           # задача проекта и исследования
```

## Процесс разработки: OpenSpec (spec-driven)

Разработка ведётся через [OpenSpec](https://github.com/Fission-AI/OpenSpec), схема `spec-driven`. **Спецификации в `openspec/specs/` — источник истины о том, что сервис должен уметь; код реализует их.**

- Любая новая функциональность начинается с изменения в `openspec/changes/<имя>/`: `proposal.md → design.md → specs (дельты) → tasks.md`, затем реализация по чекбоксам.
- Валидация артефактов: `openspec validate "<изменение>" --strict`.
- После приёмки изменение архивируется, его дельты сливаются в основные спецификации. Не начинать кодинг фичи без активного change.

## Завершение работы: финальное ревью субагентом

Перед тем как объявить работу завершённой (финальный ответ пользователю, закрытие
задачи, архивация change), основной агент **обязан** запустить ревью-субагента
`reviewer` (определён в `.opencode/agents/reviewer.md`, только чтение):

1. Передай в промпте: что сделано, какие файлы/области затронуты, имя активного
   change (если есть), на что смотреть в первую очередь.
2. Дождись отчёта: субагент работает в фоне своей подсессией — до его ответа
   работа не считается завершённой.
3. 🔴-находки блокируют «готово»: либо исправь их, либо явно вынеси в итог как
   известный долг (со ссылкой на пункт в `docs/review-action-plan.md`, если он
   там уже есть), и только затем объявляй завершение.
4. В финальном ответе перечисли: что сделано / что проверено `reviewer`-ом /
   что осталось открытым.

Без этого шага задача не считается выполненной.

## Команды

Все Python-команды — через **uv**:

```bash
uv sync                                # установка зависимостей (есть .venv и uv.lock)
cp .env.example .env                   # окружение; реальные ключи — в .env, не коммитить
docker compose up -d --build           # postgres + qdrant (+ миграции + приложение)
uv run python -m alembic upgrade head  # миграции БД

uv run uvicorn app.main:app --reload   # приложение: http://localhost:8000, GET /health
# Индексация: с хоста нужен KB_DATA_DIR=./data/kb и адреса БД/Qdrant/эмбеддингов,
# доступные с хоста; в контейнере — путь /data/kb из bind-mount.
KB_DATA_DIR=./data/kb uv run python scripts/ingest.py
docker compose exec app python scripts/ingest.py

# Ручной сброс пароля: печатает новый пароль один раз, коды 0/1/2
uv run python scripts/reset_password.py --email user@urfu.ru

uv run python -m pytest                # тесты (asyncio_mode = "auto")
uv run python -m ruff check app tests scripts eval  # линтер
```

> Если `.venv` перенесён или окружение Windows не запускает консольные скрипты
> (`uv run pytest`/`uv run alembic` → `uv trampoline failed`), используйте формы
> `uv run python -m pytest`, `uv run python -m alembic`, `uv run python -m ruff`.

Интеграционные тесты БД/Qdrant включаются `TEST_DATABASE_URL` и `TEST_QDRANT_URL`
(без них соответствующие тесты пропускаются с причиной, `-rs` включён по умолчанию).
В CI задавайте `TEST_REQUIRE_SERVICES=1` — тогда отсутствие сервисов роняет прогон
вместо «зелёных» скипов.

## Стиль кода и соглашения

- **Ruff**: line-length 100, target py314, правила `E, F, I, UP, B, SIM, ASYNC`. src: `app`, `tests`.
- Асинхронность сквозная: SQLAlchemy async, httpx, FastAPI — использовать `async` везде, где есть I/O.
- Конфигурация только через `pydantic-settings` (`app/core/config.py`) и переменные окружения; не хардкодить URL/ключи/модели.
- Тесты: pytest + pytest-asyncio (auto), respx для моков HTTP, pytest-cov; файлы в `tests/`.
- Комментарии и документация — на русском языке (как README).

## Важные предостережения

- `.env` содержит реальные ключи — **не показывать их содержимое в ответах и не коммитить** (в `.gitignore`).
- `data/kb/` вне git: `raw/` и канонический Markdown (`md/`) не сохранять в историю. Исключение — `data/kb/manifest.yaml` (в git): он задаёт состав корпуса; побайтовые дубликаты в `raw/` в манифест не включать (они только логируются).
- **Alembic — только корневой `migrations/`.** Не создавать второе дерево (`app/db/migrations`, `alembic init` в подкаталоге): `alembic.ini` указывает на `migrations`, а дублирующие ревизии расходятся со схемой.
- **Bind-mount и съёмные диски.** Docker Desktop не пробрасывает в контейнер каталоги со съёмных дисков (`DriveType: Removable`): `./data/kb` будет пустым. Держать проект на фиксированном диске (`C:`) или запускать ingest с хоста.
- Не менять версии Python: проект жёстко на 3.14 (`.python-version`, `.venv`).
- **`COOKIE_SECURE` и HTTP-стенд.** Без TLS браузер не вернёт cookie сессии при `COOKIE_SECURE=true`; на локальном стенде явно ставить `false`, в prod с Caddy — `true`. При изменении `0002`/`0003` помнить: служебная история удаляется каскадом и не переносится.
- Qdrant — только производный индекс; источником истины является PostgreSQL + `data/kb/md/`. При расхождении — перестраивать индекс, а не «чинить» БД по векторам.
