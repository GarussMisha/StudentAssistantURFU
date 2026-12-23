"""Переформулировка уточняющего вопроса по истории диалога.

Контракт — `docs/research/05-rag-answering.md` FR-3, RAG-04: rewrite только при
наличии истории, `temperature=0`, таймаут и fallback на исходный текст без
сообщения пользователю.
"""

import asyncio
import re

import structlog

from app.core.config import Settings, get_settings
from app.rag.history import ChatMessage
from app.rag.llm import LLMClient
from app.rag.prompts import REWRITE_SYSTEM_PROMPT, build_rewrite_user_prompt

logger = structlog.get_logger(__name__)

REWRITE_LENGTH_FACTOR = 3
QUOTES = "\"'«»“”„"
PREFIX_RE = re.compile(r"^\s*(?:переформулированный\s+)?(?:запрос|вопрос)\s*:\s*", re.IGNORECASE)
SPACES_RE = re.compile(r"\s+")


def clean_rewrite(raw: str, question: str, settings: Settings) -> str:
    """Очистить ответ rewrite; при непригодном результате — исходный вопрос."""
    cleaned = raw.strip().strip(QUOTES).strip()
    cleaned = PREFIX_RE.sub("", cleaned)
    cleaned = cleaned.strip(QUOTES).strip()
    cleaned = SPACES_RE.sub(" ", cleaned)
    if not cleaned:
        return question
    if len(cleaned) > REWRITE_LENGTH_FACTOR * max(len(question), 1):
        return question
    if len(cleaned) > settings.REWRITE_MAX_CHARS:
        return question
    return cleaned


class QueryRewriter:
    """Переформулировка вопроса с жёстким fallback на исходный текст."""

    def __init__(self, *, llm: LLMClient, settings: Settings | None = None) -> None:
        self.llm = llm
        self.settings = settings or get_settings()

    async def rewrite(self, question: str, history: list[ChatMessage]) -> str:
        """Вернуть самостоятельный вопрос; при сбое — исходный."""
        if not history or not self.settings.REWRITE_ENABLED:
            return question
        try:
            async with asyncio.timeout(self.settings.REWRITE_TIMEOUT_SECONDS):
                raw = await self.llm.complete(
                    system=REWRITE_SYSTEM_PROMPT,
                    user=build_rewrite_user_prompt(question, history),
                    temperature=0,
                )
        except Exception:  # noqa: BLE001 — rewrite не должен ломать ответ
            logger.info("rag_rewrite", ok=False)
            return question

        rewritten = clean_rewrite(raw, question, self.settings)
        logger.info("rag_rewrite", ok=rewritten != question)
        return rewritten
