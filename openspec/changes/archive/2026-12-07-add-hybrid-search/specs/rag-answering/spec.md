# Spec Delta

## MODIFIED Requirements

### Requirement: Поиск по базе знаний

По вопросу SHALL выполняться гибридный поиск: dense-эмбеддинг вопроса считается той же
моделью, что и корпус, с добавлением `EMBEDDING_QUERY_PREFIX`, если он задан; sparse-запрос
строится той же BM25-моделью, что и корпус. Dense-кандидаты ограничены
`RETRIEVAL_DENSE_CANDIDATES` и абсолютным порогом `RETRIEVAL_SCORE_THRESHOLD`; кандидат ниже
порога в контекст не попадает. Sparse-кандидаты ограничены `RETRIEVAL_SPARSE_CANDIDATES`.
Выдачи сливаются взаимным ранговым слиянием (RRF), возвращаются первые `RETRIEVAL_TOP_K`
фрагментов, относительный отсев не применяется.

#### Scenario: Релевантная выдача

- **WHEN** в коллекции есть чанки со dense-score не ниже порога
- **THEN** возвращается не больше `RETRIEVAL_TOP_K` фрагментов, каждый с текстом,
  `doc_key`, `document_title`, `material_type`, `heading_path` и `chunk_id`

#### Scenario: Слияние dense и sparse

- **WHEN** чанк входит и в dense-, и в sparse-выдачу, а другой чанк — только в dense-
- **THEN** первый получает больший ранг RRF и оказывается выше в итоговом списке

#### Scenario: Все чанки ниже порога

- **WHEN** каждый найденный dense-чанк имеет score ниже `RETRIEVAL_SCORE_THRESHOLD`,
  даже если sparse-поиск нашёл совпадения по словам
- **THEN** выдача пуста, ни один чанк не передаётся в контекст

#### Scenario: Коллекции нет или она пуста

- **WHEN** коллекция отсутствует или не содержит точек
- **THEN** поиск возвращает пустую выдачу без ошибки

#### Scenario: Sparse-модель недоступна на запросе

- **WHEN** sparse-эмбеддинг или sparse-поиск завершился ошибкой
- **THEN** поиск выполняется только по dense-векторам, а в лог пишется предупреждение

#### Scenario: Порог и top-k из конфигурации

- **WHEN** `RETRIEVAL_TOP_K`, `RETRIEVAL_SCORE_THRESHOLD`, `RETRIEVAL_DENSE_CANDIDATES` или
  `RETRIEVAL_SPARSE_CANDIDATES` изменены в окружении
- **THEN** поиск использует новые значения без правки кода
