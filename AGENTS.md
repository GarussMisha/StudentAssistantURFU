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

Кратко — здесь, подробная хронология изменений, цифры прогонов eval и детали
стенда — в [`docs/current-state.md`](docs/current-state.md).

- Версия продукта — `1.0.0` (`pyproject.toml`, `uv.lock`, `APP_VERSION` в `.env`;
  отображается в `/health` и футере чата).
- Приняты и заархивированы 2026-12-26: `add-chat-delete` (удаление одного чата:
  меню «⋯» → «Удалить чат», `DELETE /api/chats/{chat_id}`; дельты в
  `api-contracts`, `conversations`, `web-chat`), а также доработки веб-чата без
  отдельных change: стартовый экран упрощён до приглашения «Начните диалог»
  (подсказки-примеры удалены), обновлён текст согласия при регистрации
  (`CONSENT_VERSION=2026-12-26`, модалка «Условия использования и обработка
  персональных данных» в `app/web/templates/legal/consent.html`).
- Ранее приняты и заархивированы: `fix-review-2026-12-23` (исправления по
  код-ревью: 51 замечание в RAG/стриминге, ingest, eval, API/сессиях, веб-чате,
  деплое и документации; повторное ревью без блокеров — 2026-12-23),
  `add-reasoning-and-live-markdown` (размышления модели в веб-чате: свёрнутый
  блок «Размышление модели» + live-рендер Markdown ответов; SSE-событие
  `reasoning`, `Message.reasoning_md`, миграция `0004`, стриминг через
  `openai.AsyncOpenAI` — 2026-12-22), `add-manifest-document-titles` (читаемые
  названия документов в `data/kb/manifest.yaml`, переиндексация выполнена
  2026-12-09), `parallel-embedding-ingest` (параллельные батчи эмбеддингов,
  `EMBEDDING_CONCURRENCY=2` — ~2.5× быстрее) и `corpus-distribution`
  (плейсхолдеры `.gitkeep` каталогов `data/kb/raw/` и `data/kb/md/` в git,
  раздача корпуса архивом `raw.zip` на Яндекс.Диске, dot-файлы не считаются
  лишними при индексации — 2026-12-22), их дельты слиты в `openspec/specs/`.
- Остальные изменения (M0–M4, `add-eval-smoke`, гибридный поиск BL-20
  `add-hybrid-search`, hardening по код-ревью
  (`harden-auth-abuse-protection`, `harden-prod-topology-and-headers`),
  `fix-refusal-template-detection`, `fix-citation-marker-mapping`,
  `document-stop-terminal-status`, `align-merge-chunks-spec` и серия доработок
  веб-чата: `improve-chat-ui`, `refine-chat-ui`, `refine-citation-markers`,
  `refine-composer-scrollbar`, `refine-rating-comment`) реализованы, приняты и
  заархивированы, их дельты слиты в `openspec/specs/`.
- Полный eval принят (прогон `2026-12-07_1529`, `eval/report.md`): grounded
  19/20, ungrounded 20/20, цитаты 100 %, сбоев 0, multi-turn 5/5; прогон
  выполнялся на модели `qwen4-35b-a3b-ud-q4_k_xl` и корпусе из 19 документов
  (`corpus_content_hash = 70be6838bfe3…`); на текущем корпусе (20 документов) и
  текущем Basalt `qwen4` переоценка не проводилась.
- Корпус: 20 документов, 18880 чанков, `corpus_content_hash = 94260ee07941e90…`,
  `--verify` без расхождений; целевые 20–40 документов (PR-09) набраны (2026-12-22).
- Стенд развёрнут локально (`http://localhost:8000`, версия `1.0.0` в `/health`);
  генерация в текущем `.env` — локальный Basalt (`qwen4`), эмбеддинги — LM Studio,
  `EMBEDDING_CONCURRENCY=2`.
- Активных изменений в `openspec/changes/` нет. Новое начинать через
  `openspec new change`.

## Технологический стек

| Слой | Технология |
|---|---|
| Backend | Python 3.14 (строго `>=3.14,<3.15`), FastAPI, uvicorn |
| БД | PostgreSQL — источник истины (SQLAlchemy async + Alembic) |
| Векторы | Qdrant (производный индекс; текст чанка дублируется в payload) |
| LLM / эмбеддинги | OpenAI-совместимый протокол: генерация — LangChain (`complete`) и `openai` SDK (стриминг с `reasoning_content`), эмбеддинги — прямой `httpx` к `/embeddings`; в текущем `.env` генерация — локальный сервер Basalt (`qwen4`), эмбеддинги — LM Studio (настройка через `.env`, без правки кода) |
| Сбор документации | markitdown + pymupdf4llm (PDF/DOCX → канонический Markdown) |
| Веб | Jinja2 + лёгкий JS (fetch + SSE), серверный рендеринг, **без SPA и сборки фронтенда** |
| Безопасность | Argon2id, HttpOnly-cookie, CSRF, rate-limit |
| Инфраструктура | Docker Compose (postgres, qdrant, migrate, app; Caddy как reverse proxy в prod-профиле — сейчас HTTP :80, HTTPS/443 добавляется вместе с доменом) |

## Структура проекта

```
app/api/        # API и страницы: auth, profile, chats, messages, ask, health, probes, errors, deps (сессия/CSRF)
app/core/       # конфигурация, structlog, request_id middleware, security_headers
app/db/         # модели БД и async-сессии SQLAlchemy
app/rag/        # RAG-пайплайн: конвертация, нормализация, чанкинг, эмбеддинги, Qdrant
app/schemas/    # Pydantic-модели
app/services/   # доменные сервисы (auth, passwords, sessions, csrf, throttle, ratings, conversations, kb_ingest, rag_answer, streams, session_cleanup)
app/web/        # веб-интерфейс: чат, /auth, /profile, /legal (Jinja2 + лёгкий JS + SSE, static/)
data/kb/        # база знаний: manifest.yaml и плейсхолдеры raw/, md/ в git; содержимое вне git
migrations/     # Alembic: env.py и ревизии (единое дерево, не app/db/migrations)
eval/           # датасет 20+20 и 5 multi-turn, runner, checks, report.md
openspec/       # спецификации и изменения — источник истины о требованиях
scripts/        # CLI-скрипты (ingest.py, ask.py, reset_password.py) и deploy.sh
tests/          # pytest
docs/           # задача проекта, текущее состояние, план исправлений ревью, исследования
```

## Процесс разработки: OpenSpec (spec-driven)

Разработка ведётся через [OpenSpec](https://github.com/Fission-AI/OpenSpec), схема `spec-driven`. **Спецификации в `openspec/specs/` — источник истины о том, что сервис должен уметь; код реализует их.**

- Любая новая функциональность начинается с изменения в `openspec/changes/<имя>/`: `proposal.md → design.md → specs (дельты) → tasks.md`, затем реализация по чекбоксам.
- Валидация артефактов: `openspec validate "<изменение>" --strict`.
- После приёмки изменение архивируется, его дельты сливаются в основные спецификации. Не начинать кодинг фичи без активного change.

## Завершение работы: финальное ревью субагентом

Перед тем как объявить работу завершённой (финальный ответ пользователю, закрытие
задачи, архивация change), основной агент **обязан** провести финальное ревью
отдельным субагентом только на чтение: запусти субагента `reviewer`, если он
доступен в окружении (его локальное определение — `.opencode/agents/reviewer.md`;
`.opencode` в `.gitignore`, поэтому в чистом клоне файла может не быть), иначе —
субагента `general` с промптом ревьюера:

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

- **Ruff**: line-length 100, target py314, правила `E, F, I, UP, B, BLE, SIM, ASYNC, RUF100`. src: `app`, `tests`, `scripts`, `eval`.
- Асинхронность сквозная: SQLAlchemy async, httpx, FastAPI — использовать `async` везде, где есть I/O.
- Конфигурация только через `pydantic-settings` (`app/core/config.py`) и переменные окружения; не хардкодить URL/ключи/модели.
- Тесты: pytest + pytest-asyncio (auto), respx для моков HTTP, pytest-cov; файлы в `tests/`.
- Комментарии и документация — на русском языке (как README).

## Важные предостережения

- `.env` содержит реальные ключи — **не показывать их содержимое в ответах и не коммитить** (в `.gitignore`).
- `data/kb/`: в git лежат только `manifest.yaml` и плейсхолдеры `.gitkeep` каталогов `raw/` и `md/`. Содержимое корпуса (исходники `raw/` и канонический Markdown `md/`) в историю не сохранять: оно вне git и раздаётся архивом `raw.zip` на Яндекс.Диске (ссылка — в README, шаг 2 «Запуск через Docker Compose»). `manifest.yaml` задаёт состав корпуса; побайтовые дубликаты в `raw/` в манифест не включать (они только логируются).
- **Имена файлов в `raw/` — только ASCII-safe**: `doc_key` (имя без расширения) проверяется по `^[A-Za-z0-9_-]+$`, кириллица, пробелы и точки запрещены (`app/rag/manifest.py`).
- **Alembic — только корневой `migrations/`.** Не создавать второе дерево (`app/db/migrations`, `alembic init` в подкаталоге): `alembic.ini` указывает на `migrations`, а дублирующие ревизии расходятся со схемой.
- **Bind-mount и съёмные диски.** Docker Desktop не пробрасывает в контейнер каталоги со съёмных дисков (`DriveType: Removable`): `./data/kb` будет пустым. Держать проект на фиксированном диске (`C:`) или запускать ingest с хоста.
- Не менять версии Python: проект жёстко на 3.14 (`.python-version`, `.venv`).
- **`COOKIE_SECURE` и HTTP-стенд.** Без TLS браузер не вернёт cookie сессии при `COOKIE_SECURE=true`; на локальном стенде явно ставить `false`. Prod-профиль сейчас публикует Caddy только по HTTP :80, поэтому до настройки TLS/443 там тоже `false`; `true` — только после включения HTTPS с доменом. При изменении `0002`/`0003` помнить: служебная история удаляется каскадом и не переносится.
- Qdrant — только производный индекс; источником истины является PostgreSQL + `data/kb/md/`. При расхождении — перестраивать индекс, а не «чинить» БД по векторам.
