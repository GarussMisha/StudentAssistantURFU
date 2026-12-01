# Proposal

## Why

Сейчас ответ на каждый вопрос строится одним retrieval-проходом без истории: уточняющие
вопросы («а какие роли он выделяет?») теряют контекст и дают `ungrounded`, а выдача ниже
порога не переигрывается. Это оставляет незакрытым RAG-ядро и блокирует M2 (чат) и M4
(multi-turn приёмка).

## What Changes

- `RagService.ask()` принимает историю диалога (`ChatMessage[]`) и учитывает её в промпте:
  последние `HISTORY_MESSAGES` сообщений, каждое не длиннее `HISTORY_MESSAGE_MAX_CHARS`,
  без строки предупреждения; `no_reply`/`stopped` пропускаются.
- При наличии истории запрос переформулируется через LLM (`temperature=0`, таймаут
  `REWRITE_TIMEOUT_SECONDS`, очистка кавычек и префиксов, fallback на исходный текст при
  ошибке).
- Агентный цикл: до двух попыток retrieval — при пустой выдаче или сентинеле
  `INSUFFICIENT_CONTEXT`, только при наличии истории; выдачи сливаются по `chunk_id`
  с сохранением максимального score.
- Бюджет контекста: подсчёт `tiktoken` (`cl100k_base`, fallback 1 токен ≈ 3 символа),
  вход ≤ `CONTEXT_TOKEN_BUDGET`; усечение старых сообщений, затем чанков с низким score
  (минимум 3 чанка), текст чанка в промпте ≤ 1500 символов при полном тексте в цитате.
- Общий дедлайн вопроса `RAG_DEADLINE_SECONDS`; при истечении — `LLMError`
  (транспорт отдаёт 503 `llm_unavailable`).
- `AnswerMeta` получает `tokens_in`; `attempts` принимает значения 1–2, `rewrite_used`
  становится осмысленным.
- Временный `POST /api/ask` принимает необязательный `history` (до 6 реплик), чтобы
  multi-turn можно было проверить без чата; single-turn контракт не меняется.
- **BREAKING** для внутреннего API: `RagService.ask()` и промпт-билдеры получают
  параметр истории; вызовы без истории сохраняют текущее поведение.

Вне скоупа: сохранение чатов/сообщений в БД, SSE-стриминг, отмена `stopped` (M2);
датасет multi-turn и полная приёмка (M4); реранкер и гибридный поиск.

## Capabilities

### New Capabilities

Нет: поведение расширяет существующую `rag-answering` и контракт транспорта.

### Modified Capabilities

- `rag-answering`: добавлены история диалога, переформулировка запроса, цикл из двух
  попыток retrieval, бюджет контекста и дедлайн; расширены `RagResult.meta`
  (`attempts`, `rewrite_used`, `tokens_in`) и grounded/ungrounded-проходы.
- `api-contracts`: `POST /api/ask` принимает необязательный `history`; ответ и коды
  ошибок не меняются.

## Impact

- Код: `app/rag/answer.py`, `app/rag/prompts.py`, `app/rag/llm.py`, `app/rag/budget.py`
  (новый), `app/rag/history.py` (новый), `app/rag/rewrite.py` (новый),
  `app/core/config.py`, `app/api/ask.py`, `scripts/ask.py`, `tests/`.
- Зависимости: `tiktoken` становится прямой зависимостью (`pyproject.toml`).
- Конфигурация: новые `CONTEXT_CHUNK_MAX_CHARS`, `REWRITE_TIMEOUT_SECONDS`,
  `REWRITE_MAX_CHARS`; существующие `HISTORY_*`, `REWRITE_ENABLED`,
  `CONTEXT_TOKEN_BUDGET`, `RAG_DEADLINE_SECONDS` начинают использоваться.
- `.env.example` и README дополняются описанием multi-turn.
- Совместимость: `eval/run.py` и `scripts/ask.py` продолжают работать без истории;
  набор M1 не меняется.
