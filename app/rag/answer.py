"""Пайплайн ответа: retrieval, grounded/ungrounded проходы и статусы.

Контракт — `docs/research/05-rag-answering.md` FR-1, FR-7…FR-9, FR-13:
один retrieval-проход, ответ только по фрагментам, честный `ungrounded` с
предупреждением и `no_answer` для пустого/бессодержательного текста.
"""

from dataclasses import dataclass
from time import perf_counter
from typing import Literal, Protocol

import structlog

from app.core.config import Settings, get_settings
from app.rag.citations import Source, extract_citations
from app.rag.llm import LLMClient
from app.rag.prompts import (
    GROUNDED_SYSTEM_PROMPT,
    SENTINEL,
    UNGROUNDED_SYSTEM_PROMPT,
    UNGROUNDED_WARNING,
    build_grounded_user_prompt,
    build_ungrounded_user_prompt,
)
from app.rag.retrieval import RetrievedChunk

logger = structlog.get_logger(__name__)

Status = Literal["grounded", "ungrounded", "no_answer"]

NO_ANSWER_MESSAGE = "Не могу ответить: в базе знаний нет достаточных сведений."
WARNING_MARKER = "не основан на базе знаний проекта"
MIN_ANSWER_LENGTH = 20
REFUSAL_TEMPLATES = (
    "не могу ответить",
    "нет информации",
    "в базе знаний нет",
    "недостаточно данных",
)


class RetrievalProvider(Protocol):
    """Минимальный контракт поиска для пайплайна ответа."""

    async def search(self, question: str) -> list[RetrievedChunk]: ...


@dataclass(frozen=True)
class AnswerMeta:
    """Метаданные ответа для отладки, eval и будущего `meta` сообщения."""

    attempts: int
    rewrite_used: bool
    chunks_in_context: int
    top_score: float | None
    duration_ms: int
    model: str


@dataclass(frozen=True)
class RagResult:
    """Транспортно-независимый результат ответа (05 RAG-19)."""

    status: Status
    content_md: str
    sources: list[Source]
    meta: AnswerMeta


def _strip_warning(text: str) -> str:
    """Убрать строку предупреждения из начала текста."""
    lines = text.lstrip().splitlines()
    if lines and WARNING_MARKER in lines[0]:
        return "\n".join(lines[1:]).strip()
    return text.strip()


def ensure_warning(text: str) -> str:
    """Гарантировать предупреждение первой строкой ungrounded-ответа."""
    stripped = text.lstrip()
    lines = stripped.splitlines()
    if lines and WARNING_MARKER in lines[0]:
        return "\n".join([UNGROUNDED_WARNING, *lines[1:]]).strip()
    if not stripped:
        return UNGROUNDED_WARNING
    return f"{UNGROUNDED_WARNING}\n\n{stripped}"


def _is_no_answer(body: str) -> bool:
    """Пустой, слишком короткий, сентинел или шаблон отказа."""
    normalized = body.strip().lower()
    if len(normalized) < MIN_ANSWER_LENGTH:
        return True
    if SENTINEL.lower() in normalized:
        return True
    return any(template in normalized for template in REFUSAL_TEMPLATES)


class RagService:
    """Ответ на вопрос по базе знаний без привязки к транспорту."""

    def __init__(
        self,
        *,
        retrieval: RetrievalProvider,
        llm: LLMClient,
        settings: Settings | None = None,
    ) -> None:
        self.retrieval = retrieval
        self.llm = llm
        self.settings = settings or get_settings()

    async def ask(self, question: str) -> RagResult:
        """Один retrieval и один ответ; ошибки зависимостей пробрасываются."""
        started = perf_counter()
        chunks = await self.retrieval.search(question)
        sources: list[Source] = []
        grounded = False

        if chunks:
            text = await self.llm.complete(
                system=GROUNDED_SYSTEM_PROMPT,
                user=build_grounded_user_prompt(question, chunks),
            )
            if SENTINEL in text:
                text = await self._ungrounded(question)
            else:
                citation = extract_citations(
                    text, chunks, max_sources=self.settings.MAX_SOURCES
                )
                text = citation.content_md
                sources = citation.sources
                grounded = bool(sources)
        else:
            text = await self._ungrounded(question)

        body = _strip_warning(text)
        if _is_no_answer(body):
            status: Status = "no_answer"
            content = NO_ANSWER_MESSAGE
            sources = []
        elif grounded:
            status = "grounded"
            content = text
        else:
            status = "ungrounded"
            content = ensure_warning(text)

        duration_ms = int((perf_counter() - started) * 1000)
        meta = AnswerMeta(
            attempts=1,
            rewrite_used=False,
            chunks_in_context=len(chunks),
            top_score=chunks[0].score if chunks else None,
            duration_ms=duration_ms,
            model=self.llm.model_name,
        )
        logger.info(
            "rag_answer",
            status=status,
            chunks_in_context=meta.chunks_in_context,
            sources_count=len(sources),
            top_score=meta.top_score,
            duration_ms=duration_ms,
            model=meta.model,
        )
        return RagResult(status=status, content_md=content, sources=sources, meta=meta)

    async def _ungrounded(self, question: str) -> str:
        """Ответ из общих знаний с гарантированным предупреждением."""
        text = await self.llm.complete(
            system=UNGROUNDED_SYSTEM_PROMPT,
            user=build_ungrounded_user_prompt(question),
        )
        return ensure_warning(text)
