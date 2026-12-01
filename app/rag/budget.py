"""Бюджет контекста: подсчёт токенов и усечение входа модели.

Контракт — `docs/research/05-rag-answering.md` FR-5, RAG-11: вход не больше
`CONTEXT_TOKEN_BUDGET`, подсчёт `tiktoken cl100k_base`, fallback 1 токен ≈ 3 символа,
текст чанка в промпте усечён, системный промпт и текущий вопрос не усекаются.
"""

from collections.abc import Sequence
from dataclasses import dataclass, replace
from functools import lru_cache

import tiktoken

from app.core.config import Settings, get_settings
from app.rag.history import ChatMessage
from app.rag.prompts import build_grounded_user_prompt
from app.rag.retrieval import RetrievedChunk

ENCODING_NAME = "cl100k_base"
MIN_CONTEXT_CHUNKS = 3
CHARS_PER_TOKEN = 3


@lru_cache(maxsize=1)
def _get_encoding() -> tiktoken.Encoding:
    """Кодировка `cl100k_base`; загружается один раз на процесс."""
    return tiktoken.get_encoding(ENCODING_NAME)


def count_tokens(text: str) -> int:
    """Число токенов по `cl100k_base`; при недоступности — эвристика `len / 3`."""
    if not text:
        return 0
    try:
        return len(_get_encoding().encode(text))
    except Exception:  # noqa: BLE001 — нет кодировки/сети/ресурсов
        return max(1, len(text) // CHARS_PER_TOKEN)


@dataclass(frozen=True)
class PreparedContext:
    """Усечённый вход модели и его фактический размер."""

    history: list[ChatMessage]
    chunks: list[RetrievedChunk]
    tokens_in: int


def _clip_chunks(chunks: Sequence[RetrievedChunk], limit: int) -> list[RetrievedChunk]:
    """Ограничить текст фрагментов в промпте, не меняя исходные чанки."""
    return [replace(chunk, text=chunk.text[:limit]) for chunk in chunks]


def _tokens(system: str, question: str, history: Sequence[ChatMessage],
            chunks: Sequence[RetrievedChunk]) -> int:
    """Токены точного grounded-промпта: системная часть плюс пользовательская."""
    user = build_grounded_user_prompt(question, chunks, history)
    return count_tokens(f"{system}\n\n{user}")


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

    while (
        _tokens(system, question, prepared_history, prepared_chunks) > budget
        and prepared_history
    ):
        prepared_history.pop(0)

    while (
        _tokens(system, question, prepared_history, prepared_chunks) > budget
        and len(prepared_chunks) > MIN_CONTEXT_CHUNKS
    ):
        prepared_chunks.pop()

    return PreparedContext(
        history=prepared_history,
        chunks=prepared_chunks,
        tokens_in=_tokens(system, question, prepared_history, prepared_chunks),
    )
