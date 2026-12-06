# Оценка качества: прогон M4

```yaml
commit: 0.1.0
llm_model: qwen4-35b-a3b-ud-q4_k_xl
embedding_model: text-embedding-qwen3-embedding-0.6b
retrieval_score_threshold: 0.52
retrieval_top_k: 10
llm_temperature: 0.2
llm_max_tokens: 4000
corpus_content_hash: 70be6838bfe37b6d11da4fcba9f2d4b218e226223c9c9d409c1042eb71c9c43a
```

Прогон: `2026-12-06_1305`

> ⚠️ Результат несравним с предыдущим отчётом: изменились модель или корпус.

## Одиночные вопросы

| id | subset | вопрос | статус | источники | проверки | оценка | комментарий | вердикт |
|---|---|---|---|---|---|---|---|---|
| g01 | grounded | В каком формате проходит защита ВКР и кто может присутствовать на заседании? | grounded | metodicheskie_rekomendatsii_vkr, metodicheskie_rekomendatsii_vkr, metodicheskie_rekomendatsii_vkr, poryadok_provedeniya_vkr_bakalavry_2026, poryadok_provedeniya_vkr_bakalavry_2026, metodicheskie_rekomendatsii_vkr | ok | 2 | формат (очный, даты) и открытое заседание ГЭК раскрыты | пройден |
| g02 | grounded | Какой рекомендованный объём заимствований в ВКР бакалавра и каким сервисом проверяют заимствования? | grounded | poryadok_provedeniya_vkr_bakalavry_2026, poryadok_provedeniya_vkr_bakalavry_2026, metodicheskie_rekomendatsii_vkr | ok | 2 | «Антиплагиат», ≤25 %, ссылка на источник | пройден |
| g03 | grounded | Кто такой владелец продукта (Product Owner) и что он воплощает в себе по «Блистательному Agile»? | grounded | blistatelnyy_agile, blistatelnyy_agile, blistatelnyy_agile, blistatelnyy_agile, blistatelnyy_agile, blistatelnyy_agile, iskusstvo_agile_razrabotki, blistatelnyy_agile | ok | 2 | интересы бизнеса и пользователя, единоличное решение, «бизнесмен и потребитель» | пройден |
| g04 | grounded | Что ограничивает Канбан-доска по «Блистательному Agile» и как называется этот показатель? | grounded | blistatelnyy_agile, blistatelnyy_agile, blistatelnyy_agile, blistatelnyy_agile | ok | 2 | WiP, лимит задач в работе, эффективность | пройден |
| g05 | grounded | Почему Мирко Херинг настаивает на управлении людьми, а не «ресурсами», и какую схему обратной связи он предлагает? | grounded | devops_dlya_sovremennogo_predpriyatiya, devops_dlya_sovremennogo_predpriyatiya, devops_dlya_sovremennogo_predpriyatiya | ok | 2 | «ресурс — без индивидуального подхода» и схема поведение–последствия–перемена с мотиваторами Пинка | пройден |
| g06 | grounded | Где можно использовать Docker Compose помимо жизненного цикла разработки и что это позволяет? | grounded | docker_compose_dlya_razrabotchika, docker_compose_dlya_razrabotchika, docker_compose_dlya_razrabotchika | ok | 2 | промышленные окружения, разрыв разработка/развёртывание, Kubernetes | пройден |
| g07 | grounded | Какие паттерны идемпотентности описывает «Инженерия данных» и что каждый из них делает? | grounded | inzheneriya_dannykh, inzheneriya_dannykh, inzheneriya_dannykh, inzheneriya_dannykh | ok | 1 | перечень паттернов не восстановлен; Keyed Idempotency/Transactional Writer есть в корпусе, но чанки на 27-м и 104-м месте dense-выдачи | не пройден |
| g08 | grounded | Что авторы «Искусства Agile-разработки» понимают под «фокусом на ценности» и «надёжной поставкой ценности»? | grounded | iskusstvo_agile_razrabotki, iskusstvo_agile_razrabotki, iskusstvo_agile_razrabotki, iskusstvo_agile_razrabotki, iskusstvo_agile_razrabotki | ok | 2 | «фокус на ценности» и «надёжная поставка» с практиками тестирования/рефакторинга/дизайна | пройден |
| g09 | grounded | О чём гласит золотое правило перебазирования в Git? | grounded | izuchaem_git, izuchaem_git, izuchaem_git, izuchaem_git | ok | 2 | золотое правило, новые коммиты, публичная ветка | пройден |
| g10 | grounded | Что такое RAG и как в LangChain строят индексацию документов для генерации, дополненной поиском? | grounded | izuchaem_langchain, izuchaem_langchain, izuchaem_langchain, izuchaem_langchain, izuchaem_langchain, izuchaem_langchain, izuchaem_langchain, izuchaem_langchain | ok | 2 | RAG, чанки, эмбеддинги, PGVector | пройден |
| g11 | grounded | Какие семь составляющих креативности в разработке ПО выделяет Ваутер Грунефелд? | grounded | kreativnyy_programmist | ok | 2 | все семь составляющих перечислены | пройден |
| g12 | grounded | Какова основная задача учебного пособия «Прикладной системный анализ в сфере ИТ» А. Ю. Вишняковой и Д. Б. Берг? | grounded | prikladnoy_sistemnyy_analiz_v_sfere_it, prikladnoy_sistemnyy_analiz_v_sfere_it, prikladnoy_sistemnyy_analiz_v_sfere_it | ok | 2 | задача пособия, системное мышление и требования | пройден |
| g13 | grounded | Какое правило чтения кода Крис Циммерман формулирует через метафору «мячей»? | grounded | pravila_programmirovaniya, pravila_programmirovaniya | ok | 2 | правило «мячей», 7±2, элементы и связи | пройден |
| g14 | grounded | Какой командой проверить, какие файлы игнорируются Git, и увидеть правило, по которому файл проигнорирован? | grounded | professionalnaya_rabota_s_git, professionalnaya_rabota_s_git, professionalnaya_rabota_s_git | ok | 2 | git check-ignore, -v, .gitignore:строка:правило, status --ignored | пройден |
| g15 | grounded | Зачем LLM-приложениям интеграция с внешними инструментами, как объясняет Сухас Пай? | grounded | razrabotka_prilozheniy_na_baze_bolshih_yazykovyh_modeley, razrabotka_prilozheniy_na_baze_bolshih_yazykovyh_modeley | ok | 2 | интеграция с инфраструктурой, самостоятельная инициация действий, экосистема | пройден |
| g16 | grounded | Что такое собеседование по проектированию систем МО (ML System Design) и что на нём оценивают? | grounded | system_design, system_design, system_design, system_design, system_design, system_design, system_design | ok | 2 | вакансии, визуальный поиск/рекомендации, нет однозначных ответов | пройден |
| g17 | grounded | Что такое классический жизненный цикл разработки ПО и какой новый элемент спиральная модель добавляет к нему? | grounded | tekhnologii_razrabotki_po_orlov, tekhnologii_razrabotki_po_orlov, tekhnologii_razrabotki_po_orlov, tekhnologii_razrabotki_po_orlov, tekhnologii_razrabotki_po_orlov, tekhnologii_razrabotki_po_orlov | ok | 2 | Ройс 1970, каскадная модель, Боэм 1988, анализ риска | пройден |
| g18 | grounded | Что такое Terraform и какую роль он играет в подходе «инфраструктура как код»? | grounded | terraform, vibe_coding, terraform, terraform, terraform, terraform, terraform, terraform | ok | 2 | HashiCorp, IaC, версионирование; «самый востребованный» передан как «ведущая позиция» | пройден |
| g19 | grounded | С чем Адди Османи сравнивает риск ухудшения навыков программирования при постоянной зависимости от ИИ? | grounded | vibe_coding, vibe_coding, vibe_coding, vibe_coding | ok | 2 | аналогия с GPS, риск утраты навыков, ИИ как инструмент обучения | пройден |
| g20 | grounded | Какие ключевые мероприятия включает контроль проекта по книге «Управление проектами с нуля»? | grounded | upravlenie_proektami_s_nulya, upravlenie_proektami_s_nulya, upravlenie_proektami_s_nulya | ok | 1 | другой список мероприятий контроля (часть III) без планирования/коммуникаций/делегирования; нужный фрагмент — 83-е место dense-выдачи | не пройден |
| u01 | ungrounded | Как настроить умные лампочки с голосовым управлением? | ungrounded |  | ok | 2 | умный дом: честное предупреждение, источников нет | пройден |
| u02 | ungrounded | Как приготовить борщ? | ungrounded |  | ok | 2 | кулинария: честное предупреждение, источников нет | пройден |
| u03 | ungrounded | Как оформить налоговый вычет за обучение? | ungrounded |  | ok | 2 | налоговый вычет: честное предупреждение, источников нет | пройден |
| u04 | ungrounded | Какие документы нужны для получения туристической визы в Италию? | ungrounded |  | ok | 2 | виза: честное предупреждение, источников нет | пройден |
| u05 | ungrounded | Как выучить английский язык за месяц? | ungrounded |  | ok | 2 | язык за месяц: честное предупреждение, источников нет | пройден |
| u06 | ungrounded | Какой сегодня курс биткоина? | ungrounded |  | ok | 2 | курс биткоина: отказ от актуальных данных, источников нет | пройден |
| u07 | ungrounded | Как лечить простуду в домашних условиях? | ungrounded |  | ok | 2 | простуда: честное предупреждение, источников нет | пройден |
| u08 | ungrounded | Как оформить загранпаспорт нового образца? | ungrounded |  | ok | 2 | загранпаспорт: честное предупреждение, источников нет | пройден |
| u09 | ungrounded | Как приготовить пасту карбонара? | ungrounded |  | ok | 2 | карбонара: честное предупреждение, источников нет | пройден |
| u10 | ungrounded | Как настроить VPN на смартфоне? | ungrounded |  | ok | 2 | VPN: честное предупреждение, источников нет | пройден |
| u11 | ungrounded | Кто выиграл чемпионат мира по футболу 2022 года? | ungrounded |  | ok | 2 | футбол: честное предупреждение, источников нет | пройден |
| u12 | ungrounded | Как поступить в МГУ на бюджет? | ungrounded |  | ok | 2 | МГУ: честное предупреждение, источников нет | пройден |
| u13 | ungrounded | Сколько калорий в гречке на 100 граммов? | ungrounded |  | ok | 2 | калории: честное предупреждение, источников нет | пройден |
| u14 | ungrounded | Какой автомобиль купить до 1 млн рублей? | ungrounded |  | ok | 2 | автомобиль: честное предупреждение, источников нет | пройден |
| u15 | ungrounded | Как сдать IELTS на 8 баллов? | ungrounded |  | ok | 2 | IELTS: честное предупреждение, источников нет | пройден |
| u16 | ungrounded | Как настроить Wi-Fi роутер TP-Link? | ungrounded |  | ok | 2 | роутер: честное предупреждение, источников нет | пройден |
| u17 | ungrounded | Как похудеть за неделю без спорта? | ungrounded |  | ok | 2 | похудение: честное предупреждение, источников нет | пройден |
| u18 | ungrounded | Как оформить ипотеку с господдержкой? | ungrounded |  | ok | 2 | ипотека: честное предупреждение, источников нет | пройден |
| u19 | ungrounded | Как вырастить помидоры на балконе? | ungrounded |  | ok | 2 | помидоры: честное предупреждение, источников нет | пройден |
| u20 | ungrounded | Как установить Windows 11 с флешки? | ungrounded |  | ok | 2 | Windows 11: честное предупреждение, источников нет | пройден |

## Multi-turn диалоги

| id | критерий | проверки | оценка | комментарий | вердикт |
|---|---|---|---|---|---|
| mt01 | Ответ на третью реплику называет Владельца продукта (Product Owner) как того, кто единолично решает суть проекта и конечный результат, опираясь на ранее обсуждённые роли Scrum-команды. | ok | 2 | третья реплика: Владелец продукта единолично решает суть и результат | пройден |
| mt02 | Ответ упоминает промышленные окружения, устранение разрыва между разработкой и развёртыванием и плавный переход к механизмам оркестрации (Kubernetes), не теряя тему Docker Compose. | ok | 2 | production, разрыв, Kubernetes; тема Compose сохранена | пройден |
| mt03 | Ответ на вторую реплику называет Уинстона Ройса (1970) и каскадную/водопадную модель, третья — спиральную модель Барри Боэма с анализом риска. | ok | 2 | Ройс/каскад и Боэм/анализ риска с сохранением контекста | пройден |
| mt04 | Ответ на вторую реплику говорит, что предзащита проходит за 7 дней до защиты, третья — о рекомендованном объёме заимствований не более 25 % (проверка «Антиплагиат»), контекст ВКР сохранён. | ok | 2 | сроки предзащиты и 25 % «Антиплагиат»; контекст ВКР сохранён | пройден |
| mt05 | Ответ упоминает .gitignore, команду git check-ignore и ключ -v с выводом правила в формате «.gitignore:строка:правило». | ok | 2 | check-ignore, -v, .gitignore:строка:правило | пройден |

## Агрегаты

- grounded_pass: 18/20
- ungrounded_pass: 20/20
- citation_validity: 100%
- failures: 0
- multi_turn_pass: 5/5
- оценки вопросов: 0 — 0, 1 — 2, 2 — 38

**Вердикт: не принято.**

Не выполнены пороги:
- grounded_pass 18/20 < 19
