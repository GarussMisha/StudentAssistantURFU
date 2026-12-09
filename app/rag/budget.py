"""Бюджет контекста: подсчёт токенов и усечение входа модели.

Контракт — `docs/research/05-rag-answering.md` FR-5, RAG-11: вход не больше
`CONTEXT_TOKEN_BUDGET`, подсчёт `tiktoken cl100k_base`, fallback 1 токен ≈ 3 символа,
текст чанка в промпте усечён, системный промпт и текущий вопрос не усекаются.
"""

from collections.abc import Sequence
from dataclasses import dataclass, replace
from functools import lru_cache

import structlog
import tiktoken

from app.core.config import Settings, get_settings
from app.rag.history import ChatMessage
from app.rag.prompts import build_grounded_user_prompt
from app.rag.retrieval import RetrievedChunk

ENCODING_NAME = "cl100k_base"
MIN_CONTEXT_CHUNKS = 3
CHARS_PER_TOKEN = 3

logger = structlog.get_logger(__name__)


@lru_cache(maxsize=1)
def _get_encoding() -> tiktoken.Encoding | None:
    """Кодировка `cl100k_base`; загружается один раз на процесс.

    Неудача тоже запоминается (`None`): недоступная кодировка не должна
    заставлять скачивать её заново на каждый подсчёт токенов.
    """
    try:
        return tiktoken.get_encoding(ENCODING_NAME)
    except Exception:  # noqa: BLE001 — нет кодировки/сети/ресурсов
        logger.warning("tiktoken_unavailable", encoding=ENCODING_NAME)
        return None


def _heuristic_tokens(text: str) -> int:
    return max(1, len(text) // CHARS_PER_TOKEN)


def count_tokens(text: str) -> int:
    """Число токенов по `cl100k_base`; при недоступности — эвристика `len / 3`."""
    if not text:
        return 0
    try:
        encoding = _get_encoding()
        if encoding is None:
            return _heuristic_tokens(text)
        return len(encoding.encode(text))
    except Exception:  # noqa: BLE001 — кодировка, сеть или ресурсы недоступны
        return _heuristic_tokens(text)


@dataclass(frozen=True)
class PreparedContext:
    """Усечённый вход модели и его фактический размер."""

    history: list[ChatMessage]
    chunks: list[RetrievedChunk]
    tokens_in: int


def _clip_chunks(chunks: Sequence[RetrievedChunk], limit: int) -> list[RetrievedChunk]:
    """Ограничить текст фрагментов в промпте, не меняя исходные чанки."""
    return [replace(chunk, text=chunk.text[:limit]) for chunk in chunks]


def _tokens(
    system: str, question: str, history: Sequence[ChatMessage], chunks: Sequence[RetrievedChunk]
) -> int:
    """Токены точного grounded-промпта: системная часть плюс пользовательская."""
    user = build_grounded_user_prompt(question, chunks, history)
    return count_tokens(f"{system}\n\n{user}")


def _max_fitting_history(
    *,
    system: str,
    question: str,
    history: Sequence[ChatMessage],
    chunks: Sequence[RetrievedChunk],
    budget: int,
) -> int:
    """Сколько последних реплик истории можно оставить в бюджете (0…len).

    Токены монотонно растут с числом реплик, поэтому вместо перебора по одной
    используем бинарный поиск: O(log n) подсчётов вместо O(n).
    """
    if not history or _tokens(system, question, history, chunks) <= budget:
        return len(history)
    low, high = 0, len(history)
    while low < high:
        middle = (low + high + 1) // 2
        suffix = history[len(history) - middle :]
        if _tokens(system, question, suffix, chunks) <= budget:
            low = middle
        else:
            high = middle - 1
    return low


def _max_fitting_chunks(
    *,
    system: str,
    question: str,
    history: Sequence[ChatMessage],
    chunks: Sequence[RetrievedChunk],
    budget: int,
) -> int:
    """Сколько первых фрагментов (не меньше `MIN_CONTEXT_CHUNKS`) влезает в бюджет."""
    if len(chunks) <= MIN_CONTEXT_CHUNKS or _tokens(system, question, history, chunks) <= budget:
        return len(chunks)
    low, high = MIN_CONTEXT_CHUNKS, len(chunks)
    while low < high:
        middle = (low + high + 1) // 2
        if _tokens(system, question, history, chunks[:middle]) <= budget:
            low = middle
        else:
            high = middle - 1
    return low


def fit_context(
    *,
    system: str,
    question: str,
    history: Sequence[ChatMessage] | None,
    chunks: Sequence[RetrievedChunk],
    settings: Settings | None = None,
) -> PreparedContext:
    """Усечь историю и чанки до бюджета, сохранив минимум `MIN_CONTEXT_CHUNKS`."""
    settings = settings or get_settings()
    budget = settings.CONTEXT_TOKEN_BUDGET
    prepared_history = list(history or [])
    prepared_chunks = _clip_chunks(chunks, settings.CONTEXT_CHUNK_MAX_CHARS)

    keep = _max_fitting_history(
        system=system,
        question=question,
        history=prepared_history,
        chunks=prepared_chunks,
        budget=budget,
    )
    prepared_history = prepared_history[len(prepared_history) - keep :] if keep else []

    keep_chunks = _max_fitting_chunks(
        system=system,
        question=question,
        history=prepared_history,
        chunks=prepared_chunks,
        budget=budget,
    )
    prepared_chunks = prepared_chunks[:keep_chunks]

    return PreparedContext(
        history=prepared_history,
        chunks=prepared_chunks,
        tokens_in=_tokens(system, question, prepared_history, prepared_chunks),
    )
