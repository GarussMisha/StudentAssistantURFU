# Proposal

## Why

M0 закрыт: корпус индексируется, ответы приходят с цитатами, но качество нигде не
измеряется. Порог релевантности 0.65 не откалиброван (OQ-05-01), а изменения модели,
промптов или порога нельзя сравнить между собой. Принцип «измеримое качество» требует
прогона на фиксированном наборе вопросов.

M1 добавляет к трём пилотным документам корпус из 10 документов и smoke-проверку на
10 вопросах по корпусу и 3 вопросах вне его. Это ранний сигнал качества, а не финальная
приёмка: полный датасет 20 + 20, ручная шкала 0/1/2 и multi-turn остаются на M4.

## What Changes

- **Корпус M1**: проиндексировать 10 документов с покрытием всех `material_type`
  (methodical, gost, book, standard, article); манифест не меняется, 7 новых
  документов добавляются по `--doc`, 3 пилотных уже проиндексированы.
- **`eval/dataset.yaml`**: 13 синтетических вопросов — 10 grounded (по 2 на каждый
  `material_type`) и 3 ungrounded; для grounded указаны `expected_documents`,
  `expected_heading`, `reference_answer` и `key_facts`; датасет привязан к
  `corpus_content_hash` и `doc_key`.
- **`eval/run.py`**: in-process прогон через `RagResult` без HTTP; формальные проверки
  `status_match`, `sources_resolvable`, `expected_doc_hit`, `no_links_in_ungrounded`,
  `no_failure`; артефакты `eval/runs/<ts>/answers.json` и `worksheet.md`; генерация
  `eval/report.md`; коды возврата 0/1/2.
- **Smoke-пороги**: grounded ≥ 8/10, ungrounded ≥ 2/3, валидность цитирования 100%,
  сбоев 0. Пороги действуют только для smoke и не заменяют приёмку M4 (19/20, 16/20).
- **Инфраструктура**: `eval/runs/` в `.gitignore`; `eval/report.md` в git; README —
  раздел о smoke-прогоне и порогах.

Не входит в изменение (отложено на M4): пул `candidates.yaml` на 60+ вопросов,
датасет 20 + 20, ручная оценка 0/1/2 и `scores.yaml`, `report.py` с ручной приёмкой,
multi-turn 5 диалогов, `--http` smoke против SSE, сравнение прогонов.

## Capabilities

### New Capabilities

- `quality-evaluation`: датасет smoke-вопросов, привязанный к корпусу, автоматический
  in-process прогон ответов и формальные проверки с отчётом и порогами M1.

### Modified Capabilities

Нет: состав корпуса задаётся манифестом и не меняет требования `knowledge-base`;
поведение ответов и health не меняется.

## Impact

- Данные: 7 новых документов в индексе `kb_chunks`, 10 документов в состоянии
  `indexed`; полный прогон ingest по-прежнему обработает все 16 документов манифеста.
- Код: новый `eval/run.py`; переиспользуются `app/services/rag_answer.py`,
  `app/rag/ids.py` и `RagResult`.
- Артефакты: `eval/dataset.yaml`, `eval/report.md`, `eval/runs/` (вне git);
  `.gitignore`, `README.md`.
- Зависимости: новых нет; YAML — уже установленный `pyyaml`.
