# Tasks

## 1. Спека

- [x] 1.1 Дельта `specs/rag-answering/spec.md`: MODIFIED требование «Цикл из двух
  попыток retrieval» — слияние по `chunk_id` сохраняет max dense-`score`, max
  `rank_score` используется как ключ сортировки; порядок по `rank_score` убыв
  (tie-break dense-`score`), обрезка до `RETRIEVAL_TOP_K`; сценарий «Слияние
  выдач» уточнён
- [x] 1.2 `openspec validate align-merge-chunks-spec --strict` — без ошибок
- [x] 1.3 Уточнить `docs/research/05-rag-answering.md` FR-4 (порядок слияния)

## 2. Проверка кода (код не меняется)

- [x] 2.1 `uv run python -m pytest tests/test_answer.py` — 24 passed (merge уже
  фиксирует RRF-порядок и max-агрегацию)
- [x] 2.2 `uv run python -m ruff check app tests` — чисто

## 3. Применение

- [x] 3.1 Архивация change (сливает дельту в `openspec/specs/rag-answering/spec.md`)
- [x] 3.2 Закрыть пункт 7 `docs/review-action-plan.md`: переписать рекомендацию
  под spec-only-решение (RRF-порядок зафиксирован в спеке; пересчёт `rank_score`
  по позициям отклонён как двойной учёт RRF) и добавить `Сделано:` со ссылкой на
  change

## 4. Замеры (информационный сигнал, не блокирует spec-only)

- [x] 4.1 Прогон eval при `LLM_TEMPERATURE=0` (`2026-12-08_1842`): 42/45 ок,
  3 таймаута (g02/g10/u06) — артефакт дегенеративной генерации при temp=0, не
  качество; grounded/ungrounded для single-shot правкой спеки не затронуты
- [x] 4.2 Валидация модели `qwen4-35b-a3b-gsq-rco-iq3_xxs` по порогам M4
  (`2026-12-08_1857`, temp=0.2): grounded 20/20, ungrounded 20/20, цитаты 100 %,
  сбои 0, multi-turn 5/5 — автометрики пройдены; ручная разметка `scores.yaml`
  по решению оставлена, `eval/report.py` не пересобирался

## 5. Ревью

- [x] 5.1 Ревью-субагент `reviewer` — 2 прохода, вердикт «готово к архивации», 🟡 закрыты
