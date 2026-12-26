# Текущее состояние проекта

Хронология реализованного (вехи), фактические результаты приёмки и детали стенда.
Полный перечень изменений — `openspec/changes/archive/`; файл справочный:
инструкции для агентов и инварианты проекта — в `AGENTS.md`, требования — в
`openspec/specs/`.

Обновлено: 2026-12-26.

## Активные изменения

Активных изменений нет. Приняты и заархивированы: `add-chat-delete` (удаление
одного чата из списка чатов — меню «⋯» → «Удалить чат» → подтверждение;
`DELETE /api/chats/{id}`; 2026-12-26), `fix-review-2026-12-23` (исправления по код-ревью
`docs/review-2026-12-23.md` — 51 замечание, 2026-12-23),
`add-reasoning-and-live-markdown` (размышления
модели в веб-чате — свёрнутый блок «Размышление модели» + live-рендер
Markdown ответов; SSE-событие `reasoning`, `Message.reasoning_md`, миграция
`0004`, стриминг через `openai.AsyncOpenAI`, 2026-12-22),
`add-manifest-document-titles` (читаемые названия
документов в `data/kb/manifest.yaml`, переиндексация 2026-12-09),
`parallel-embedding-ingest` (параллельные батчи эмбеддингов,
`EMBEDDING_CONCURRENCY=2`) и `corpus-distribution` (плейсхолдеры `.gitkeep`
каталогов `data/kb/raw/` и `data/kb/md/` в git, раздача корпуса архивом
`raw.zip` на Яндекс.Диске, dot-файлы не считаются лишними при индексации,
2026-12-22) — их дельты слиты в `openspec/specs/`.

## 2026-12-26 — упрощение стартового экрана

Стартовый экран чата (`app/web/templates/chat.html`) вместо заголовка «Чем помочь
с проектом?», описания режимов и трёх заготовленных вопросов показывает приглашение
«Начните диалог» и короткое пояснение «Задайте вопрос — ассистент ответит по базе
знаний и покажет источники.». Удалены `EXAMPLES` и передача `examples` из
`app/web/router.py`, разметка `.examples`/`.example`, её стили в `app.css` и
JS-обработчик подстановки примера в поле ввода (`chat.js`); загрузка истории и
кнопка «Новый чат» не менялись. Спецификация `web-chat` обновлена под приглашение
без примеров.

**Проверка.** `tests/test_web_chat.py` и `tests/test_auth_pages.py` (с временным
PostgreSQL) — 26 passed; `node --check app/web/static/chat.js` — ок; `ruff check
app tests scripts eval` — чисто; контейнер `app` пересобран, `/health` — `ok`.

## 2026-12-26 — обновление согласия при регистрации

На странице регистрации чекбокс теперь сформулирован как «Я принимаю условия
использования сайта и даю согласие на обработку персональных данных»; ссылки
открывают модалку «Условия использования и обработка персональных данных» с двумя
разделами: условия использования сайта и согласие на обработку ПДн (состав и цели
обработки, служебные cookie, отсутствие аналитики и трекеров, удаление истории в
профиле, контакт поддержки для удаления аккаунта и отзыва согласия). Текст вынесен
в `app/web/templates/legal/consent.html`, стили — в `.legal-doc` (`app.css`).
`CONSENT_VERSION` поднята с `2026-11-25` до `2026-12-26` в `app/core/config.py`,
`.env.example` и `.env`; сохранённые ранее согласия не перезапрашиваются (версия
видна в профиле). Спецификации `user-accounts` и `web-chat` уточнены под новый
текст.

**Проверка.** Целевые тесты `tests/test_auth_pages.py`, `tests/test_auth_service.py`,
`tests/test_profile.py` (с временным PostgreSQL) — passed; `ruff check app tests
scripts eval` — чисто; после пересборки контейнера `app` страница `/auth?tab=register`
содержит новые формулировки, версию `2026-12-26` и контакт поддержки.

## 2026-12-26 — версия продукта 1.0.0

Версия проекта поднята с `0.1.0` до `1.0.0`: `pyproject.toml`, `uv.lock`, тестовое
окружение (`tests/conftest.py`) и локальный `APP_VERSION` в `.env` (отображается
на сайте в футере чата и в `/health`).

## 2026-12-26 — удаление одного чата (`add-chat-delete`)

**Бэкенд.** `ConversationService.delete_chat(chat_id, user_id, *, on_chat=None)`:
блокировка строки чата `SELECT ... FOR UPDATE` с проверкой владения до `on_chat`,
затем жёсткое удаление (каскад сообщений и оценок обеспечивает БД). Новый
`DELETE /api/chats/{chat_id}` (`204` без тела; `404 not_found`, `401`, `403`
CSRF) перед удалением останавливает и снимает с учёта активный стрим
(`registry.stop` + `detach`). `finish_message` блокирует строку чата, затем
сообщения (`Chat → Message`, как `delete_chat`/`create_turn`) — гонка удаления с
финишем ответа даёт `ChatNotFound` → SSE `error` с кодом `chat_deleted`.

**Фронтенд.** `chat.html` — модалка подтверждения `#delete-chat-modal` вне
`#messages`; `chat.js` — строки `.chat-row` с кнопкой `.chat-item` и кнопкой
«⋯» (`.chat-menu-button`, доступное имя «Действия с чатом: <название>»),
фиксированное меню-портал в `body` с пунктом «Удалить чат» (стрелки/`Home`/`End`,
закрытие по клику вне/`Escape`/`Tab`/уходу фокуса/скроллу/ресайзу/перерисовке),
подтверждение с `DELETE` и CSRF, инертность фона и удержание фокуса в модалке,
обработка `204`/`404`/`401`/ошибок, локальная блокировка удаления текущего
генерирующего чата, возврат фокуса на «⋯» (при удалении неактивного чата или
перерисовке списка — на строку списка/кнопку нового чата); общий
`leaveDeletedChat` для ветки `chat_deleted` в `postMessage`, `404` от
`POST /api/chats/{id}/stop`, `204` с исчезнувшим после `loadChats` чатом и `404`
в `openChat` (без отложенного `openChat`) сбрасывает в стартовый экран,
возвращает вопрос в поле и показывает toast «Чат удалён». `app.css` — стили
строки, кнопки «⋯» (32×32), меню (`position: fixed`, `z-index: 40`), toast поверх
подложки модалки (`z-index` 70 > 60).

**Проверка.** `pytest` с `TEST_DATABASE_URL` (временный PostgreSQL) и
`--with tzdata`, Git Bash в `PATH`: 621 passed, 31 skipped (Qdrant); в полном
прогоне на Windows падает только прежде существующий
`test_lifespan_starts_background_cleanup_task` (`close_probe_client()` закрывает
httpx-клиенты, привязанные к уже закрытому event loop; одиночно проходит).
Целевые тесты `tests/test_conversations.py`, `tests/test_chat_delete.py`,
`tests/test_chat_api.py`, `tests/test_history_delete.py`, `tests/test_web_chat.py`
(включая гонку `create_turn` с удалением, `404` от `/stop`, `inert`/focus trap) —
64 passed. `ruff check app tests scripts eval` — чисто; `node --check
chat.js/profile.js` — ок; `openspec validate add-chat-delete --strict` перед
архивацией — valid; `openspec archive add-chat-delete --yes` — дельты слиты в
основные спецификации (`api-contracts`, `conversations`, `web-chat`), изменение
заархивировано как `2026-12-26-add-chat-delete`.
Ручной смоук на локальном стенде: меню «⋯» (стрелки/`Home`/`End`, `Tab`/уход
фокуса), подтверждение, отмена с возвратом фокуса (включая fallback после
исчезновения кнопки «⋯»), удаление активного и неактивного чата, ошибка `500` с
сохранением модалки, фокуса и списка чатов, `openChat` `404` со сбросом в стартовый
экран. Серверная часть удаления во время генерации покрыта
`tests/test_chat_api.py` и `tests/test_conversations.py`; клиентские ветки
(`chat_deleted`, `404`/`204` `/stop`, `openChat` `404`) — статическими проверками
`tests/test_web_chat.py` (без исполнения JS).

## 2026-12-23 — исправления по код-ревью (`fix-review-2026-12-23`)

Закрыты 51 замечание ревью `docs/review-2026-12-23.md`:

- **RAG/стрим:** чанкинг с гарантированным прогрессом и лимитом 900;
  fallback rewrite на исходный вопрос; единый `meta`; безопасный сентинел;
  остановка до слота/первого токена и закрытие потока LLM; исправлена потеря
  пробуждения `LLMScheduler`.
- **Ingest/eval:** защита dry-run и неполного `--recreate-collection`; обновление
  метаданных при `SKIP`; уборка старых точек/чанков/`md`; `failed` при ошибке
  Qdrant; запрет несовместимых `--verify`-флагов; первый repeat-прогон в отчёте;
  `citation_semantic_miss` в multi-turn.
- **API/auth:** Argon2 в threadpool, проверка длины пароля, троттлинг смены
  пароля; проверка владения чатом до старта потока; `/api/ask` через очередь;
  русские ошибки API; единый клиент пробников; CSRF-cookie `secure`;
  `cleanup_expired` без коммита; заголовок чата и `APP_TIMEZONE` в профиле.
- **Веб-чат:** `401` в `profile.js`; защита `stopGeneration` от гонок с `done` и
  `meta`; безопасные live-ссылки; обработка сетевых ошибок рейтингов/истории;
  CRLF через границу SSE-чанков; тема в свёрнутом сайдбаре и скрытие
  `#menu-collapse` на мобильном; уточнён сценарий серверной формы входа.
- **Деплой/доки:** `Dockerfile` копирует `README.md` до `uv sync`; `deploy.sh`
  тянет `postgres`, `qdrant`, `caddy` и собирает с `--no-cache`;
  `APP_VERSION=dev` по умолчанию; README описывает `<meta name="csrf-token">`;
  добавлены тесты `deploy.sh` и негативные HTTP-смоук-сценарии; `AGENTS.md`
  синхронизирован с ruff-правилами.

**Проверка.** Полный `pytest` — 455 passed, 125 skipped (без
`TEST_DATABASE_URL`/`TEST_QDRANT_URL`); `ruff check app tests scripts eval` —
чисто; `node --check chat.js/profile.js/auth.js` — ок; `openspec validate
fix-review-2026-12-23 --strict` — valid; повторное ревью `reviewer` — блокеров
нет. Интеграционные тесты PostgreSQL/Qdrant локально не запускались. Миграции
БД не требуются. Изменения зафиксированы коммитами `261fbbd`…`0600957`;
change заархивирован, его дельты слиты в `openspec/specs/`.

## 2026-12-22 — размышления модели и live-Markdown (`add-reasoning-and-live-markdown`)

**Бэкенд.** `LangChainLLM.stream` переведён с `ChatOpenAI.astream` на
`openai.AsyncOpenAI` (`stream=True`): из чанка извлекаются `delta.content` и
`delta.reasoning_content` (модели с размышлениями отдают их раздельно),
параметры — из настроек (`temperature`, `top_p`, `max_tokens`, `timeout`);
`complete()` остался на LangChain. `LLMClient.stream` теперь отдаёт
`AsyncIterator[LLMPiece]` (`text` + `reasoning`). `RagService` пробрасывает
`RagReasoningDelta` до первого текстового дельта в grounded- и ungrounded-
путях и накапливает reasoning в `_StreamState`. В БД — колонка
`messages.reasoning_md` (миграция `0004_message_reasoning`); SSE-событие
`reasoning` в `POST /api/messages`; `reasoning_md` сохраняется при завершении
и остановке (`StreamHandle.partial_reasoning`, `finish_message`,
`GET /api/chats/{id}/messages`).

**Фронтенд.** `chat.js`: клиентский рендерер Markdown `renderMarkdownLite`
(сначала экранирование HTML, затем разметка; подмножество зеркалит
`app/web/markdown.py` — заголовки, курсив/полужирный, код, ссылки, списки,
цитирование), live-рендер `delta` с троттлингом 120 мс (`LIVE_RENDER_MS`), финальный рендер —
после `completed`. Блок «Размышление модели» (`<details>`, свёрнут по
умолчанию) — в живой стрим и в историю (`reasoning_md`); стиль: 13px,
`opacity: 0.8`, обычный текст (`white-space: pre-wrap`) — меньше и
прозрачнее ответа.

**Проверка.** `pytest` — 461 passed, 0 failed; ruff — без замечаний;
`node --check chat.js` — ок; `openspec validate --strict` — ок. Стенд
пересобран, миграция применена. Принято пользователем 2026-12-22 (смоук на
стенде: размышления стримятся, `reasoning_md` сохраняется в ленте); change
заархивирован, дельты слиты в `openspec/specs/`.

## 2026-12-22 — свод базы знаний Проектного практикума в корпусе (ops, вне openspec)

Корпус дополнен 20-м документом — «База знаний Проектного практикума УрФУ»
(`baza_znaniy_proektnogo_praktikuma_urfu`, `methodical`; запись манифеста —
коммит `8594c3c`). Перед индексацией исходник очищен от мусора скрейпинга
(вне-сайдбарные страницы: личка, лендинг, политика конфиденциальности),
pipe-таблицы приведены к HTML-форме. Индексация — `ingest.py --doc` (379
чанков), `--verify` без расхождений.

Итог: **20 документов, 18880 чанков, `corpus_content_hash = 94260ee07941e90…`**;
целевые 20–40 документов (PR-09) набраны. Хеш в `eval/dataset.yaml` обновлён под
новое состояние индекса; полный eval на новом составе **не перегонялся** (принятый
прогон — `2026-12-07_1529`).

## 2026-12-12 — смена генерационного провайдера (ops, вне openspec)

Генерация в `.env` переключена с локального Strata (`host.docker.internal:47831`,
модель `qwen4-35b-a3b-gsq-rco-iq3_xxs`) на локальный сервер Basalt
(`http://host.docker.internal:8080/v1`, модель `qwen4`, `LLM_API_KEY=none`);
эмбеддинги — по-прежнему LM Studio. В конфиг Basalt (вне репозитория) добавлен
`allowed-host: host.docker.internal` — защита от DNS-rebinding отклоняла запросы
из Docker-контейнера (403). `/health` — ok по всем компонентам; eval на новой
модели не переоценивался (принятый прогон `2026-12-07_1529` — модель
`qwen4-35b-a3b-ud-q4_k_xl`, см. `eval/report.md`).

## 2026-12-09 — доработки веб-чата

**`refine-rating-comment`** (дельта `web-chat`, 1 требование) — снятие оценки
повторным нажатием той же кнопки (`PUT {value: null, comment: null}`, toast
«Оценка снята»); третья кнопка «Комментарий» (видна при установленной оценке)
открывает окно комментария с кнопками «Отправить» (пустой комментарий очищает
сохранённый) и «Отменить» (закрывает без сохранения правок); окно открывается с
сохранённым комментарием, «Отправить» блокируется на время запроса оценки;
строковая проверка `chat.js` вынесена в `tests/test_web_chat.py` (фронтенд:
`app/web/`, без изменений API и БД).

**`refine-citation-markers`** (дельта `web-chat`, 4 требования) — маркеры `[n]`
в grounded-ответах отображаются точками-маркерами (клик раскрывает и подсвечивает
карточку источника по `marker_no`), всплывашка при наведении/фокусе (номер,
название документа, тип материала), маркеры без источника остаются текстом, знак
препинания переносится перед точкой-маркером (`chat.js`, `app.css`; фронтенд:
`app/web/`, без изменений API и БД).

**`refine-composer-scrollbar`** (дельта `web-chat`, 1 требование) — кастомный
индикатор прокрутки многострочного поля ввода вместо нативной полосы (её отступ
от краёв не настроить): узкий (5px), скруглённый, цвет как у кнопки отправки
(`--brand-solid`), отступ 10px сверху и 50px снизу, высота и положение — по
содержимому и скроллу (`chat.js`).

**`refine-chat-ui`** (дельта `web-chat`, 4 требования) — кнопка отправки внутри
поля ввода (круглая, по центру высоты при одной строке, у нижнего края при
многострочном; превращается в серую кнопку остановки во время генерации), иконки
лайк/дизлайк под ответами, кнопка темы скрыта в свёрнутом меню.

**`improve-chat-ui`** (дельта `web-chat`) — тёмная тема с переключателем в шапке
бокового меню, скрытие «Новый чат» в свёрнутом меню и автопрокрутка ленты к новому
сообщению при отправке (фронтенд: `app/web/`, без изменений API и БД).

## 2026-12-09 — исправления по код-ревью

**`fix-refusal-template-detection`** — `_is_no_answer` (`app/rag/answer.py`)
игнорирует шаблонные отказы («не могу ответить», «недостаточно информации» и
т.п.) в grounded-ответах: модель цитирует документ, и отказ не подменяет ответ;
спека `rag-answering` уточнена.

**`fix-citation-marker-mapping`** — у `Source` (`app/rag/citations.py`) появился
`marker_no` (номер цитаты в тексте), независимый от `source_no` (порядок карточки,
1…N); `chat.js` сопоставляет маркеры по `marker_no`; спеки `rag-answering`,
`api-contracts`, `conversations`, `web-chat` дополнены.

**`document-stop-terminal-status`** — спека `conversations` документирует статус
`stopped`: остановленный ответ терминален, resumable-статусы остаются только у
незавершённых; FR-5 в `docs/research/03-cross-cutting-contracts.md` уточнён.

## 2026-12-08 — выравнивание спеки слияния (`align-merge-chunks-spec`)

Spec-only: спека `rag-answering` фиксирует фактический порядок слияния в
`merge_chunks` — по `rank_score` убыв. (при равенстве — по dense-`score`),
агрегацию `max` по попыткам и обрезку до `RETRIEVAL_TOP_K`; код и тесты
`tests/test_answer.py` не менялись.

## 2026-12-07 — гибридный поиск и приёмка (BL-20, `add-hybrid-search`)

Коллекция Qdrant пересоздана с именованными dense и sparse (BM25 `Qdrant/bm25`,
русский стеммер, `modifier=idf`), корпус переиндексирован (19 документов,
18501 чанк, тот же `corpus_content_hash = 70be6838bfe3…`), `--verify` без
расхождений.

Retrieval: dense-кандидаты с `RETRIEVAL_SCORE_THRESHOLD=0.52` + sparse BM25,
слияние RRF, итог `RETRIEVAL_TOP_K=10`; кандидат ниже dense-порога в контекст не
попадает (ниже порога — `ungrounded` с предупреждением).

Полный eval (прогон `2026-12-07_1529`, отчёт `eval/report.md`): grounded 19/20,
ungrounded 20/20, цитаты 100 %, сбоев 0, multi-turn 5/5 — **вердикт «принято»**.
g20 исправлен, g07 остаётся частичным (точные паттерны фрагментарны в самом
корпусе, не из-за поиска). Дельты `knowledge-base` и `rag-answering` слиты в
`openspec/specs/`.

## 2026-12-07 — hardening по код-ревью

**`harden-auth-abuse-protection`** — ранний `429` до поиска пользователя и
проверки пароля, блок входа не продлевается; троттлинг регистрации (10 попыток
за 15 мин на IP); согласие с ПДн принимается только как `on`; фиктивная
Argon2-проверка на ветке занятого email; обновлены `docs/research/07` и
`docs/review-action-plan.md`.

**`harden-prod-topology-and-headers`** — `docker-compose.prod.yml` снимает
публикацию `app:8000` и оставляет Caddy:80, uvicorn с
`--proxy-headers --forwarded-allow-ips=*`; глобальный лимит 20 попыток за 15 мин
по email; middleware заголовков безопасности (`X-Content-Type-Options`,
`X-Frame-Options`, `Referrer-Policy`, CSP с `frame-ancestors 'none'`, HSTS при
HTTPS); пины образов Qdrant/uv, `.dockerignore`, процесс от непривилегированного
`appuser`.

## 2026-12-06 — корпус полностью заменён

Старые 16 документов удалены из `raw/`, добавлены 19 новых (DevOps, Terraform,
Docker Compose, Git ×2, Agile/Scrum/Kanban, инженерия данных, LLM/LangChain ×2,
системный анализ, правила программирования, креативность, управление проектами,
вайб-кодинг, System Design, методички и порядок ВКР). Базы пересозданы (TRUNCATE
`kb_documents`/`kb_chunks`, коллекция Qdrant пересоздана), корпус переиндексирован:
19 документов, 18501 чанк, `corpus_content_hash = 70be6838bfe3…`; `--verify` — без
расхождений.

- датасет `eval/dataset.yaml` — 20 grounded + 20 ungrounded, **пересобран под
  новый корпус** (hash в датасете совпадает с живым индексом), провалидирован
  `load_dataset`; `eval/multi_turn.yaml` (5 диалогов × 3 реплики) — тоже
  пересобран; `eval/candidates.yaml` — **пересобран** под новый корпус,
  71 кандидат (`load_candidates` ок);
- **полный eval на новом корпусе**: прогон `2026-12-06_1305` дал grounded 18/20 —
  «не принято» (dense-поиск не доставал чанки g07/g20), что и стало поводом для
  гибридного поиска.

## M4 — полный eval и деплой (`add-full-eval-and-deploy`, архив 2026-12-06)

- `eval/run.py` только прогоняет и пишет `answers.json`/`multi_turn.json`/
  `worksheet.md`; `eval/report.py` считает пороги (19/20, 16/20, 100 %, 0, 4/5)
  и коды 0/1/2;
- деплой: `scripts/deploy.sh`, `deploy/Caddyfile`, `restart: unless-stopped`,
  `APP_VERSION`; стенд доступен по `http://<ip>:8000` без HTTPS;
- дельты `quality-evaluation` и `deployment` слиты в основные спеки;
- стенд развёрнут локально (`http://localhost:8000`, версия в `/health`);
- генерация ответов на тот момент в `.env` — локальный сервер Strata (модель
  `qwen4-35b-a3b-gsq-rco-iq3_xxs`, OpenAI-совместимый API), эмбеддинги — LM Studio.

## M3 — аккаунты и авторизация (`add-accounts-auth`)

- регистрация/вход `/auth`, профиль `/profile`, Argon2id, серверные сессии
  (`sessions`, SHA-256 токена), CSRF, троттлинг входа 5/15 (расширен hardening'ом
  2026-12-07), согласие с ПДн;
- все `/api/*` и страницы `/` и `/profile` требуют сессию; чужие чаты/сообщения —
  `404 not_found`; владелец передаётся в `ConversationService` как `user_id`;
- оценки ответов (`message_ratings`, `PUT /api/messages/{id}/rating`), ленивая
  история 2 + 20, удаление всей истории, `scripts/reset_password.py`;
- миграция `0003_accounts_and_ratings` удаляет служебного пользователя и создаёт
  `sessions` и `message_ratings`; `SERVICE_USER_EMAIL` удалён из конфигурации.

## M0–M2 — база знаний и RAG-ответы

- M0 (`add-kb-ingest`): `scripts/ingest.py` — манифест → Markdown → чанки →
  эмбеддинги → Qdrant + PostgreSQL; `--dry-run`, `--verify`, `--doc`, `--force`;
- M1–M2: RAG-ответы с цитатами и multi-turn, веб-чат SSE (`POST /api/messages`),
  история, карточки источников, `/health` и конверт ошибок `/api/*`.

## Корпус и манифест

`data/kb/manifest.yaml` описывает весь уникальный состав `raw/` (20 документов,
все проиндексированы); приёмка M0 выполнялась на 3 пилотных файлах. Побайтовые
дубликаты в `raw/` в манифест не включены и только логируются. С 2026-12-09 у
записи манифеста есть необязательное поле `title` (читаемое название для
источников и UI); переиндексация 2026-12-09 обновила `document_title` в БД и
индексе, `corpus_content_hash` не изменился (`70be6838bfe3…`). С 2026-12-22
текущий хеш корпуса — `94260ee07941e90…` (добавлен свод БЗ Проектного
практикума). Целевые 20–40 документов — требование PR-09
(`docs/research/02-product-and-users.md`) выполнено (20 документов).
