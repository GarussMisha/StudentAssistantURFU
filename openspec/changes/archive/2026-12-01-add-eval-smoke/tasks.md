# Tasks

## 1. Корпус M1

- [x] 1.1 Проиндексировать 7 новых документов выбранного набора через `ingest.py --doc` (3 пилотных уже `indexed`) и убедиться, что в состоянии ровно 10 `indexed`: `ingest.py --verify` без расхождений, `/health` → `documents: 10`, `kb.status: ok`; зафиксировать `corpus_content_hash`. Проверка: вывод `--verify`, JSON `/health` и хеш сохранены для датасета.
- [x] 1.2 Убедиться, что полный прогон по манифесту не требуется и не запускался: строки остальных документов отсутствуют или остаются вне `indexed`, а `/health` не показывает `degraded`. Проверка: `SELECT doc_key, status FROM kb_documents` и `--verify`.

## 2. Датасет

- [x] 2.1 Реализовать загрузку и валидацию `eval/dataset.yaml`: версия, уникальные `id`, `subset` (`grounded`/`ungrounded`), непустой вопрос, `expected_documents` для grounded и пустой для ungrounded, все `doc_key` среди `indexed`, минимум 2 grounded-вопроса на каждый `material_type`, совпадение `corpus_content_hash`. Проверка: unit-тесты на валидный датасет и каждую ошибку (код 2) на временных YAML.
- [x] 2.2 Составить `eval/dataset.yaml` из 13 синтетических вопросов после индексации: 10 grounded (по 2 на `methodical`, `gost`, `book`, `standard`, `article`) и 3 ungrounded, с `reference_answer`, `key_facts`, `expected_documents`, `expected_heading` и `notes`. Проверка: валидатор проходит, вопросы опираются на реальные разделы `md/`.

## 3. Runner и отчёт

- [x] 3.1 Реализовать `eval/run.py`: `--dataset`, `--only`, последовательный in-process прогон через `RagService.ask`, сохранение `eval/runs/<ts>/answers.json` и `worksheet.md`, перехват сбоя одного вопроса без остановки прогона. Проверка: тесты с фейковым сервисом — все вопросы, `--only`, неизвестный `id` (код 2), сбой одного вопроса.
- [x] 3.2 Реализовать формальные проверки `status_match`, `sources_resolvable`, `expected_doc_hit`, `no_links_in_ungrounded`, `no_failure` и агрегаты `grounded_pass`, `ungrounded_pass`, `citation_validity`, `failures`; коды возврата 0/1/2 по порогам smoke. Проверка: unit-тесты на каждую проверку и пороги 8/10, 2/3, 100%, 0 сбоев.
- [x] 3.3 Реализовать генерацию `eval/report.md`: дата, commit, `corpus_content_hash`, модели, порог, top-k, таблица вопросов, агрегаты, вердикт, пометка о несравнимости при смене модели или корпуса. Проверка: тест на содержимое отчёта и сравнение с предыдущим.
- [x] 3.4 Добавить `eval/runs/` в `.gitignore` и обновить README: команда smoke-прогона, состав датасета, пороги, отличия от полного eval M4. Проверка: `git status` не показывает `eval/runs/`, команды из README выполняются.

## 4. Приёмка

- [x] 4.1 Прогнать `uv run python eval/run.py` на стенде: 13 вопросов, код возврата 0, `eval/report.md` обновлён, `grounded_pass ≥ 8/10`, `ungrounded_pass ≥ 2/3`, `citation_validity 100%`, `failures 0`. Проверка: вывод прогона, `eval/report.md` и `answers.json` приложены к приёмке.
  - Приёмка 2026-12-01: 10 документов / 788 чанков, `corpus_content_hash 1ef1d25c…`, модель `qwen3.8-9b-distill`; прогон 13 вопросов — `grounded_pass 9/10`, `ungrounded_pass 3/3`, `citation_validity 100%`, `failures 0`, код 0. Отчёт: `eval/report.md`, прогон: `eval/runs/2026-12-01_1801/`. Провал `g07` («Что такое Канбан?») — `no_answer` из-за нестабильности reasoning-модели; порог допускает 2 провала.
- [x] 4.2 Прогнать `uv run python -m pytest`, `uv run python -m ruff check app tests eval`, `openspec validate add-eval-smoke --strict`. Проверка: все команды завершаются без ошибок.
  - Результат 2026-12-01: `pytest` — 226 passed, 24 skipped; `ruff check app tests eval` — чисто; `openspec validate add-eval-smoke --strict` — valid. Интеграционный `ingest.py --verify` после прогона — расхождений нет.

## Workflow follow-up

- Архивировать изменение после приёмки; дельта создаст `openspec/specs/quality-evaluation/`.
- M4: пул 60+, датасет 20 + 20, ручная шкала 0/1/2, `report.py`, multi-turn 5 диалогов, `--http` smoke и сравнение прогонов.
- После расширения корпуса полным ingest пересчитать `corpus_content_hash` и ревизовать датасет.
