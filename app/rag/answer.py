"""Пайплайн ответа: retrieval, grounded/ungrounded проходы и статусы.

Контракт — `docs/research/05-rag-answering.md` FR-1…FR-5, FR-7…FR-11, FR-13:
ответ только по фрагментам, честный `ungrounded` с предупреждением, `no_answer`
для пустого/бессодержательного текста и multi-turn цикл с rewrite и двумя
попытками retrieval.
"""

import asyncio
from collections.abc import Sequence
from dataclasses import dataclass
from time import perf_counter
from typing import Literal, Protocol

import structlog

from app.core.config import Settings, get_settings
from app.rag.budget import PreparedContext, count_tokens, fit_context
from app.rag.citations import Source, extract_citations
from app.rag.history import ChatMessage, prepare_history
from app.rag.llm import LLMClient, LLMError
from app.rag.prompts import (
    GROUNDED_SYSTEM_PROMPT,
    SENTINEL,
    UNGROUNDED_SYSTEM_PROMPT,
    build_grounded_user_prompt,
    build_ungrounded_user_prompt,
)
from app.rag.retrieval import RetrievedChunk
from app.rag.rewrite import QueryRewriter
from app.rag.warnings import ensure_warning
from app.rag.warnings import strip_warning as _strip_warning

logger = structlog.get_logger(__name__)

Status = Literal["grounded", "ungrounded", "no_answer"]

NO_ANSWER_MESSAGE = "Не могу ответить: в базе знаний нет достаточных сведений."
MIN_ANSWER_LENGTH = 20
REFUSAL_TEMPLATES = (
    "не могу ответить",
    "нет информации",
    "в базе знаний нет",
    "недостаточно данных",
)
MAX_ATTEMPTS = 2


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
    tokens_in: int
    duration_ms: int
    model: str


@dataclass(frozen=True)
class RagResult:
    """Транспортно-независимый результат ответа (05 RAG-19)."""

    status: Status
    content_md: str
    sources: list[Source]
    meta: AnswerMeta


def _is_no_answer(body: str) -> bool:
    """Пустой, слишком короткий, сентинел или шаблон отказа."""
    normalized = body.strip().lower()
    if len(normalized) < MIN_ANSWER_LENGTH:
        return True
    if SENTINEL.lower() in normalized:
        return True
    return any(template in normalized for template in REFUSAL_TEMPLATES)


def merge_chunks(
    first: Sequence[RetrievedChunk],
    second: Sequence[RetrievedChunk],
    *,
    limit: int,
) -> list[RetrievedChunk]:
    """Слить выдачи по `chunk_id`, оставив максимальный score (05 FR-4)."""
    best: dict[str, RetrievedChunk] = {}
    for chunk in (*first, *second):
        current = best.get(chunk.chunk_id)
        if current is None or chunk.score > current.score:
            best[chunk.chunk_id] = chunk
    ordered = sorted(best.values(), key=lambda chunk: chunk.score, reverse=True)
    return ordered[:limit]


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
        self.rewriter = QueryRewriter(llm=llm, settings=self.settings)

    async def ask(
        self,
        question: str,
        history: Sequence[ChatMessage] | None = None,
    ) -> RagResult:
        """Ответ с учётом истории; ошибки зависимостей пробрасываются."""
        try:
            async with asyncio.timeout(self.settings.RAG_DEADLINE_SECONDS):
                return await self._ask(question, history)
        except TimeoutError as exc:
            raise LLMError("дедлайн вопроса истёк") from exc

    async def _ask(
        self,
        question: str,
        history: Sequence[ChatMessage] | None,
    ) -> RagResult:
        started = perf_counter()
        prepared_history = prepare_history(history, self.settings)
        rewrite_used = bool(prepared_history) and self.settings.REWRITE_ENABLED

        query = question
        if rewrite_used:
            query = await self.rewriter.rewrite(question, prepared_history)

        chunks = await self.retrieval.search(query)
        attempts = 1
        prepared: PreparedContext | None = None
        text = ""
        tokens_in = 0

        if chunks:
            text, prepared = await self._grounded_pass(question, prepared_history, chunks)
            tokens_in = prepared.tokens_in
            insufficient = SENTINEL in text
        else:
            insufficient = True

        if insufficient and rewrite_used:
            attempts = MAX_ATTEMPTS
            query = await self.rewriter.rewrite(question, prepared_history)
            merged = merge_chunks(
                chunks,
                await self.retrieval.search(query),
                limit=self.settings.RETRIEVAL_TOP_K,
            )
            if merged:
                chunks = merged
                text, prepared = await self._grounded_pass(
                    question, prepared_history, chunks
                )
                tokens_in = prepared.tokens_in
                insufficient = SENTINEL in text
            else:
                chunks = []
                prepared = None
                insufficient = True

        sources: list[Source] = []
        grounded = False
        if insufficient:
            text, tokens_in = await self._ungrounded(question, prepared_history)
        else:
            citation = extract_citations(
                text,
                chunks[: len(prepared.chunks)],
                max_sources=self.settings.MAX_SOURCES,
            )
            text = citation.content_md
            sources = citation.sources
            grounded = bool(sources)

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
            attempts=attempts,
            rewrite_used=rewrite_used,
            chunks_in_context=len(prepared.chunks) if prepared else 0,
            top_score=chunks[0].score if chunks else None,
            tokens_in=tokens_in,
            duration_ms=duration_ms,
            model=self.llm.model_name,
        )
        logger.info(
            "rag_answer",
            status=status,
            attempts=attempts,
            rewrite_used=rewrite_used,
            chunks_in_context=meta.chunks_in_context,
            sources_count=len(sources),
            top_score=meta.top_score,
            tokens_in=tokens_in,
            duration_ms=duration_ms,
            model=meta.model,
        )
        return RagResult(status=status, content_md=content, sources=sources, meta=meta)

    async def _grounded_pass(
        self,
        question: str,
        history: Sequence[ChatMessage],
        chunks: Sequence[RetrievedChunk],
    ) -> tuple[str, PreparedContext]:
        """Один grounded-проход по усечённому под бюджет контексту."""
        prepared = fit_context(
            system=GROUNDED_SYSTEM_PROMPT,
            question=question,
            history=history,
            chunks=chunks,
            settings=self.settings,
        )
        text = await self.llm.complete(
            system=GROUNDED_SYSTEM_PROMPT,
            user=build_grounded_user_prompt(
                question, prepared.chunks, prepared.history
            ),
        )
        return text, prepared

    async def _ungrounded(
        self,
        question: str,
        history: Sequence[ChatMessage] | None = None,
    ) -> tuple[str, int]:
        """Ответ из общих знаний с предупреждением и числом токенов входа."""
        user = build_ungrounded_user_prompt(question, history)
        text = await self.llm.complete(system=UNGROUNDED_SYSTEM_PROMPT, user=user)
        tokens_in = count_tokens(f"{UNGROUNDED_SYSTEM_PROMPT}\n\n{user}")
        return ensure_warning(text), tokens_in
