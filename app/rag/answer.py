"""Пайплайн ответа: retrieval, grounded/ungrounded проходы и статусы.

Контракт — `docs/research/05-rag-answering.md` FR-1…FR-5, FR-7…FR-11, FR-13:
ответ только по фрагментам, честный `ungrounded` с предупреждением, `no_answer`
для пустого/бессодержательного текста и multi-turn цикл с rewrite и двумя
попытками retrieval.
"""

import asyncio
from collections.abc import AsyncIterator, Callable, Sequence
from dataclasses import dataclass
from time import perf_counter
from typing import Literal, Protocol

import structlog

from app.core.config import Settings, get_settings
from app.rag.budget import PreparedContext, count_tokens, fit_context
from app.rag.citations import Source, extract_citations
from app.rag.history import ChatMessage, prepare_history
from app.rag.llm import LLMClient, LLMError, LLMPiece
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
StreamStatus = Literal["grounded", "ungrounded", "no_answer", "stopped"]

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


@dataclass(frozen=True)
class RagDelta:
    """Фрагмент потокового ответа."""

    text: str


@dataclass(frozen=True)
class RagReasoningDelta:
    """Фрагмент размышлений модели: отдельный блок, в ответ и контекст не входит."""

    text: str


@dataclass(frozen=True)
class RagCompleted:
    """Итог потокового ответа; `stopped` означает остановку пользователем."""

    status: StreamStatus
    content_md: str
    sources: list[Source]
    meta: AnswerMeta
    stopped: bool = False


RagStreamEvent = RagDelta | RagReasoningDelta | RagCompleted


@dataclass
class _StreamState:
    """Накопитель одного потокового прохода."""

    emitted: str = ""
    sentinel_only: bool = False
    stopped: bool = False
    prepared: PreparedContext | None = None


def finalize_result(
    *,
    text: str,
    chunks: Sequence[RetrievedChunk],
    context_chunks: int,
    grounded: bool,
    max_sources: int,
    meta: AnswerMeta,
) -> RagResult:
    """Общая классификация статуса, цитат и предупреждения для обоих режимов."""
    sources: list[Source] = []
    if grounded:
        citation = extract_citations(text, chunks[:context_chunks], max_sources=max_sources)
        text = citation.content_md
        sources = citation.sources
        grounded = bool(sources)

    body = _strip_warning(text)
    if _is_no_answer(body, grounded=grounded):
        return RagResult(
            status="no_answer",
            content_md=NO_ANSWER_MESSAGE,
            sources=[],
            meta=meta,
        )
    if grounded:
        return RagResult(status="grounded", content_md=text, sources=sources, meta=meta)
    return RagResult(
        status="ungrounded",
        content_md=ensure_warning(text),
        sources=sources,
        meta=meta,
    )


def _is_no_answer(body: str, *, grounded: bool) -> bool:
    """Пустой, слишком короткий, сентинел или шаблон отказа.

    Шаблоны отказа проверяются только когда ответ не цитирует валидные
    фрагменты: оговорка вида «нет отдельного ГОСТ по X; согласно [3] …» —
    частичный ответ по базе, а не отказ (review-action-plan, п. 9).
    """
    normalized = body.strip().lower()
    if len(normalized) < MIN_ANSWER_LENGTH:
        return True
    if SENTINEL.lower() in normalized:
        return True
    if grounded:
        return False
    return any(template in normalized for template in REFUSAL_TEMPLATES)


def merge_chunks(
    first: Sequence[RetrievedChunk],
    second: Sequence[RetrievedChunk],
    *,
    limit: int,
) -> list[RetrievedChunk]:
    """Слить выдачи по `chunk_id`: максимальный dense-score и ранг RRF (05 FR-4)."""
    best: dict[str, RetrievedChunk] = {}
    ranks: dict[str, float] = {}
    for chunk in (*first, *second):
        ranks[chunk.chunk_id] = max(ranks.get(chunk.chunk_id, 0.0), chunk.rank_score)
        current = best.get(chunk.chunk_id)
        if current is None or chunk.score > current.score:
            best[chunk.chunk_id] = chunk
    ordered = sorted(
        best.values(),
        key=lambda chunk: (ranks.get(chunk.chunk_id, chunk.rank_score), chunk.score),
        reverse=True,
    )
    return ordered[:limit]


def _top_score(chunks: Sequence[RetrievedChunk]) -> float | None:
    """Лучшая dense-близость в контексте (порог сохраняет смысл при RRF-порядке)."""
    return max((chunk.score for chunk in chunks), default=None)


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
                text, prepared = await self._grounded_pass(question, prepared_history, chunks)
                tokens_in = prepared.tokens_in
                insufficient = SENTINEL in text
            else:
                chunks = []
                prepared = None
                insufficient = True

        grounded = False
        if insufficient:
            text, tokens_in = await self._ungrounded(question, prepared_history)
        else:
            grounded = True

        duration_ms = int((perf_counter() - started) * 1000)
        meta = AnswerMeta(
            attempts=attempts,
            rewrite_used=rewrite_used,
            chunks_in_context=len(prepared.chunks) if prepared else 0,
            top_score=_top_score(prepared.chunks if prepared else chunks),
            tokens_in=tokens_in,
            duration_ms=duration_ms,
            model=self.llm.model_name,
        )
        result = finalize_result(
            text=text,
            chunks=chunks,
            context_chunks=len(prepared.chunks) if prepared else 0,
            grounded=grounded,
            max_sources=self.settings.MAX_SOURCES,
            meta=meta,
        )
        logger.info(
            "rag_answer",
            status=result.status,
            attempts=attempts,
            rewrite_used=rewrite_used,
            chunks_in_context=meta.chunks_in_context,
            sources_count=len(result.sources),
            top_score=meta.top_score,
            tokens_in=tokens_in,
            duration_ms=duration_ms,
            model=meta.model,
        )
        return result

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
            user=build_grounded_user_prompt(question, prepared.chunks, prepared.history),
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

    @staticmethod
    def _cancelled(cancel: Callable[[], bool] | None) -> bool:
        return bool(cancel and cancel())

    def _build_meta(
        self,
        *,
        started: float,
        attempts: int,
        rewrite_used: bool,
        prepared: PreparedContext | None,
        chunks: Sequence[RetrievedChunk],
        tokens_in: int,
    ) -> AnswerMeta:
        return AnswerMeta(
            attempts=attempts,
            rewrite_used=rewrite_used,
            chunks_in_context=len(prepared.chunks) if prepared else 0,
            top_score=_top_score(prepared.chunks if prepared else chunks),
            tokens_in=tokens_in,
            duration_ms=int((perf_counter() - started) * 1000),
            model=self.llm.model_name,
        )

    def _stopped(
        self,
        *,
        text: str,
        started: float,
        attempts: int,
        rewrite_used: bool,
        prepared: PreparedContext | None,
        chunks: Sequence[RetrievedChunk],
        tokens_in: int,
    ) -> RagCompleted:
        meta = self._build_meta(
            started=started,
            attempts=attempts,
            rewrite_used=rewrite_used,
            prepared=prepared,
            chunks=chunks,
            tokens_in=tokens_in,
        )
        return RagCompleted(
            status="stopped",
            content_md=text,
            sources=[],
            meta=meta,
            stopped=True,
        )

    async def ask_stream(
        self,
        question: str,
        history: Sequence[ChatMessage] | None = None,
        cancel: Callable[[], bool] | None = None,
    ) -> AsyncIterator[RagStreamEvent]:
        """Потоковый ответ с общим дедлайном; ошибки зависимостей пробрасываются."""
        try:
            async with asyncio.timeout(self.settings.RAG_DEADLINE_SECONDS):
                async for event in self._ask_stream(question, history, cancel):
                    yield event
        except TimeoutError as exc:
            raise LLMError("дедлайн вопроса истёк") from exc

    async def _ask_stream(
        self,
        question: str,
        history: Sequence[ChatMessage] | None,
        cancel: Callable[[], bool] | None,
    ) -> AsyncIterator[RagStreamEvent]:
        started = perf_counter()
        prepared_history = prepare_history(history, self.settings)
        rewrite_used = bool(prepared_history) and self.settings.REWRITE_ENABLED

        if self._cancelled(cancel):
            yield self._stopped(
                text="",
                started=started,
                attempts=1,
                rewrite_used=rewrite_used,
                prepared=None,
                chunks=[],
                tokens_in=0,
            )
            return

        query = question
        if rewrite_used:
            query = await self.rewriter.rewrite(question, prepared_history)

        if self._cancelled(cancel):
            yield self._stopped(
                text="",
                started=started,
                attempts=1,
                rewrite_used=rewrite_used,
                prepared=None,
                chunks=[],
                tokens_in=0,
            )
            return

        chunks = await self.retrieval.search(query)
        attempts = 1
        prepared: PreparedContext | None = None
        state = _StreamState()
        insufficient = not chunks

        if chunks:
            async for event in self._grounded_stream(
                question, prepared_history, chunks, state, cancel
            ):
                yield event
            prepared = state.prepared
            insufficient = state.sentinel_only
            if state.stopped:
                yield self._stopped(
                    text=state.emitted,
                    started=started,
                    attempts=attempts,
                    rewrite_used=rewrite_used,
                    prepared=prepared,
                    chunks=chunks,
                    tokens_in=prepared.tokens_in if prepared else 0,
                )
                return

        sent_any = bool(state.emitted)

        if insufficient and rewrite_used and not sent_any:
            attempts = 2
            if self._cancelled(cancel):
                yield self._stopped(
                    text="",
                    started=started,
                    attempts=attempts,
                    rewrite_used=rewrite_used,
                    prepared=prepared,
                    chunks=chunks,
                    tokens_in=prepared.tokens_in if prepared else 0,
                )
                return
            query = await self.rewriter.rewrite(question, prepared_history)
            if self._cancelled(cancel):
                yield self._stopped(
                    text="",
                    started=started,
                    attempts=attempts,
                    rewrite_used=rewrite_used,
                    prepared=prepared,
                    chunks=chunks,
                    tokens_in=prepared.tokens_in if prepared else 0,
                )
                return
            merged = merge_chunks(
                chunks,
                await self.retrieval.search(query),
                limit=self.settings.RETRIEVAL_TOP_K,
            )
            if merged:
                chunks = merged
                state = _StreamState()
                async for event in self._grounded_stream(
                    question, prepared_history, chunks, state, cancel
                ):
                    yield event
                prepared = state.prepared
                insufficient = state.sentinel_only
                if state.stopped:
                    yield self._stopped(
                        text=state.emitted,
                        started=started,
                        attempts=attempts,
                        rewrite_used=rewrite_used,
                        prepared=prepared,
                        chunks=chunks,
                        tokens_in=prepared.tokens_in if prepared else 0,
                    )
                    return
                sent_any = bool(state.emitted)
            else:
                chunks = []
                prepared = None
                insufficient = True

        if insufficient:
            ungrounded_state = _StreamState()
            async for event in self._ungrounded_stream(
                question, prepared_history, ungrounded_state, cancel
            ):
                yield event
            prompt = build_ungrounded_user_prompt(question, prepared_history)
            tokens_in = count_tokens(f"{UNGROUNDED_SYSTEM_PROMPT}\n\n{prompt}")
            if ungrounded_state.stopped:
                yield self._stopped(
                    text=ungrounded_state.emitted,
                    started=started,
                    attempts=attempts,
                    rewrite_used=rewrite_used,
                    prepared=None,
                    chunks=chunks,
                    tokens_in=tokens_in,
                )
                return
            meta = self._build_meta(
                started=started,
                attempts=attempts,
                rewrite_used=rewrite_used,
                prepared=None,
                chunks=chunks,
                tokens_in=tokens_in,
            )
            result = finalize_result(
                text=ungrounded_state.emitted,
                chunks=[],
                context_chunks=0,
                grounded=False,
                max_sources=self.settings.MAX_SOURCES,
                meta=meta,
            )
        else:
            meta = self._build_meta(
                started=started,
                attempts=attempts,
                rewrite_used=rewrite_used,
                prepared=prepared,
                chunks=chunks,
                tokens_in=prepared.tokens_in if prepared else 0,
            )
            result = finalize_result(
                text=state.emitted,
                chunks=chunks,
                context_chunks=len(prepared.chunks) if prepared else 0,
                grounded=True,
                max_sources=self.settings.MAX_SOURCES,
                meta=meta,
            )

        logger.info(
            "rag_answer",
            status=result.status,
            attempts=result.meta.attempts,
            rewrite_used=result.meta.rewrite_used,
            chunks_in_context=result.meta.chunks_in_context,
            sources_count=len(result.sources),
            top_score=result.meta.top_score,
            tokens_in=result.meta.tokens_in,
            duration_ms=result.meta.duration_ms,
            model=result.meta.model,
            streamed=True,
        )
        yield RagCompleted(
            status=result.status,
            content_md=result.content_md,
            sources=result.sources,
            meta=result.meta,
        )

    async def _stream_llm(
        self,
        *,
        system: str,
        user: str,
    ) -> AsyncIterator[LLMPiece]:
        """Поток LLM с таймаутом первого токена."""
        stream = self.llm.stream(system=system, user=user)
        iterator = stream.__aiter__()
        try:
            async with asyncio.timeout(self.settings.LLM_FIRST_TOKEN_TIMEOUT_SECONDS):
                first = await anext(iterator)
        except StopAsyncIteration:
            return
        except TimeoutError as exc:
            raise LLMError("LLM не прислала первый токен вовремя") from exc
        yield first
        async for piece in iterator:
            yield piece

    async def _grounded_stream(
        self,
        question: str,
        history: Sequence[ChatMessage],
        chunks: Sequence[RetrievedChunk],
        state: _StreamState,
        cancel: Callable[[], bool] | None,
    ) -> AsyncIterator[RagStreamEvent]:
        """Grounded-проход с буфером сентинела и отменой между фрагментами."""
        prepared = fit_context(
            system=GROUNDED_SYSTEM_PROMPT,
            question=question,
            history=history,
            chunks=chunks,
            settings=self.settings,
        )
        state.prepared = prepared
        buffer = ""
        sentinel_mode = True
        user = build_grounded_user_prompt(question, prepared.chunks, prepared.history)

        async for piece in self._stream_llm(system=GROUNDED_SYSTEM_PROMPT, user=user):
            if self._cancelled(cancel):
                state.stopped = True
                break
            if piece.reasoning:
                yield RagReasoningDelta(piece.reasoning)
            if sentinel_mode:
                buffer += piece.text
                if SENTINEL.startswith(buffer):
                    continue
                sentinel_mode = False
                if buffer.startswith(SENTINEL):
                    buffer = buffer[len(SENTINEL) :]
                    if not buffer.strip():
                        state.sentinel_only = True
                        buffer = ""
                        continue
                    buffer = buffer.lstrip("\n")
                    if not buffer:
                        continue
                state.emitted += buffer
                yield RagDelta(buffer)
                buffer = ""
            else:
                state.emitted += piece.text
                yield RagDelta(piece.text)

        if not state.stopped and sentinel_mode and buffer.strip():
            state.sentinel_only = True
        if SENTINEL in state.emitted:
            state.emitted = state.emitted.replace(SENTINEL, "").strip()

    async def _ungrounded_stream(
        self,
        question: str,
        history: Sequence[ChatMessage] | None,
        state: _StreamState,
        cancel: Callable[[], bool] | None,
    ) -> AsyncIterator[RagStreamEvent]:
        """Ungrounded-проход: предупреждение гарантированно идёт первым."""
        user = build_ungrounded_user_prompt(question, history)
        buffer = ""
        first_line_done = False

        async for piece in self._stream_llm(system=UNGROUNDED_SYSTEM_PROMPT, user=user):
            if self._cancelled(cancel):
                state.stopped = True
                break
            if piece.reasoning:
                yield RagReasoningDelta(piece.reasoning)
            if not first_line_done:
                buffer += piece.text
                if "\n" not in buffer:
                    continue
                first, rest = buffer.split("\n", 1)
                head = ensure_warning(first)
                emit = f"{head}\n{rest}" if rest else head
                state.emitted += emit
                yield RagDelta(emit)
                buffer = ""
                first_line_done = True
                continue
            state.emitted += piece.text
            yield RagDelta(piece.text)

        if not state.stopped and not first_line_done:
            text = ensure_warning(buffer)
            state.emitted = text
            if text:
                yield RagDelta(text)
