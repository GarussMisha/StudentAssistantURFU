# Оценка качества: smoke-прогон (M1)

```yaml
commit: unknown
llm_model: qwen3.8-9b-distill
embedding_model: text-embedding-qwen3-embedding-0.6b
retrieval_score_threshold: 0.65
retrieval_top_k: 10
llm_temperature: 0.2
llm_max_tokens: 4000
corpus_content_hash: 1ef1d25c6cb8a99d0abf294bde32a8b75ffb1c70d191314e46683aa7efd00cea
```

## Вопросы

| id | subset | вопрос | статус | источники | проверки | вердикт |
|---|---|---|---|---|---|---|
| g01 | grounded | Что такое Scrum? | grounded | 01_scrum_agile_guide, 01_scrum_agile_guide, 01_scrum_agile_guide | ok | пройден |
| g02 | grounded | Зачем нужен code review и что проверяют при ревью? | grounded | 03_kanban_devops_inzhenernye_praktiki, 03_kanban_devops_inzhenernye_praktiki, 03_kanban_devops_inzhenernye_praktiki | ok | пройден |
| g03 | grounded | Какие процессы управления проектом включает ГОСТ Р 54869-2011? | grounded | 03_gost_54869_2011 | ok | пройден |
| g04 | grounded | Какие функциональные области управления проектом выделяет ГОСТ Р 54869-2011? | grounded | 03_gost_54869_2011 | ok | пройден |
| g05 | grounded | Что такое жизненный цикл проекта? | grounded | GOST_R_ISO_21500-2014_Upravlenie_proektami, 10_boronina_senuk | ok | пройден |
| g06 | grounded | Какие этапы жизненного цикла проекта выделяют Мазур и Шапиро? | grounded | 10_boronina_senuk | ok | пройден |
| g07 | grounded | Что такое Канбан? | grounded | Kanban_Guide_Russian, 03_kanban_devops_inzhenernye_praktiki, 03_kanban_devops_inzhenernye_praktiki | ok | пройден |
| g08 | grounded | Какие четыре обязательные метрики потока выделяет Руководство по Канбану? | grounded | Kanban_Guide_Russian, 03_kanban_devops_inzhenernye_praktiki | ok | пройден |
| g09 | grounded | Чем Kanban отличается от Scrum? | grounded | Agile_i_Scrum_perspektivy_buduschego_KL, Agile_i_Scrum_perspektivy_buduschego_KL, 03_kanban_devops_inzhenernye_praktiki, 03_kanban_devops_inzhenernye_praktiki, 01_scrum_agile_guide, 03_kanban_devops_inzhenernye_praktiki | ok | пройден |
| g10 | grounded | Как внедрение DevOps меняет организационную культуру, структуру взаимодействия и ответственность команды? | grounded | Praktika_vnedreniya_DevOps_CI_CD_KL | ok | пройден |
| u01 | ungrounded | Как настроить Kubernetes Ingress? | ungrounded |  | ok | пройден |
| u02 | ungrounded | Как приготовить борщ? | ungrounded |  | ok | пройден |
| u03 | ungrounded | Как оформить налоговый вычет за обучение? | ungrounded |  | ok | пройден |

## Агрегаты

- grounded_pass: 10/10
- ungrounded_pass: 3/3
- citation_validity: 100%
- failures: 0

**Вердикт: принято.**
