"""`POST /api/messages`: создание пары сообщений и потоковый ответ SSE.

Контракт — `openspec/specs/api-contracts`: `meta → (reasoning|delta)* → sources →
done|error`, heartbeat 15 с, одна активная генерация на чат и лимит очереди LLM.
Ошибки до старта потока отдаются обычным JSON-конвертом.
"""

import asyncio
import json
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from contextlib import suppress
from dataclasses import asdict
from typing import Annotated, Literal

import structlog
from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from starlette.types import Receive, Scope, Send

from app.api.deps import get_current_user, require_csrf
from app.api.errors import error_response
from app.db.models import User
from app.db.session import get_session, get_session_factory
from app.rag.answer import AnswerMeta, RagCompleted, RagDelta, RagReasoningDelta
from app.rag.embeddings import EmbeddingError
from app.rag.llm import LLMError
from app.rag.retrieval import RetrievalError
from app.services.conversations import (
    ChatLimitReached,
    ChatNotFound,
    ConversationService,
)
from app.services.rag_answer import get_rag_service
from app.services.ratings import (
    RatingCommentTooLong,
    RatingNotFound,
    RatingService,
    rating_payload,
)
from app.services.streams import (
    LLMScheduler,
    SchedulerBusy,
    SchedulerStopped,
    SchedulerTimeout,
    StreamHandle,
    StreamInProgress,
    StreamRegistry,
    get_registry,
    get_scheduler,
)
from app.web.markdown import render_markdown

logger = structlog.get_logger(__name__)
router = APIRouter(prefix="/api", tags=["messages"])

MessageText = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)
]


class MessageCreate(BaseModel):
    """Запрос нового вопроса; `chat_id = null` создаёт новый чат."""

    chat_id: int | None = Field(default=None, ge=1)
    text: MessageText


class RatingUpdate(BaseModel):
    """Оценка ответа; `value: null` удаляет оценку вместе с комментарием."""

    value: Literal["like", "dislike"] | None = None
    comment: str | None = Field(default=None, max_length=1000)


def sse_event(event: str, payload: dict) -> str:
    """Сериализовать одно SSE-событие с JSON-данными."""
    data = json.dumps(payload, ensure_ascii=False)
    return f"event: {event}\ndata: {data}\n\n"


def _error_event(code: str, message: str, *, retryable: bool) -> str:
    return sse_event("error", {"code": code, "message": message, "retryable": retryable})


class _CleanupStreamingResponse(StreamingResponse):
    """SSE-ответ, гарантированно освобождающий слот LLM и handle чата.

    Starlette запускает тело генератора только с первым `__anext__`; если
    ответ отменён раньше (обрыв соединения до старта потока), `finally`
    внутри генератора не выполняется. Оборачиваем `__call__`, чтобы очистка
    прошла при любом выходе из ответа; очистка идемпотентна.
    """

    def __init__(
        self,
        content: AsyncIterator[str],
        *,
        cleanup: Callable[[], Awaitable[None]],
        media_type: str | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> None:
        super().__init__(content, media_type=media_type, headers=headers)
        self._cleanup = cleanup

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            await self._cleanup()


@router.put("/messages/{message_id}/rating")
async def update_rating(
    request: Request,
    message_id: int,
    payload: RatingUpdate,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(get_current_user)],
    _csrf: Annotated[None, Depends(require_csrf)],
) -> JSONResponse:
    """Идемпотентно поставить, изменить или удалить оценку ответа."""
    try:
        rating = await RatingService(session).upsert(
            user_id=user.id,
            message_id=message_id,
            value=payload.value,
            comment=payload.comment,
        )
    except RatingNotFound:
        return error_response(
            request,
            status_code=404,
            code="not_found",
            message="Сообщение не найдено",
        )
    except RatingCommentTooLong:
        return error_response(
            request,
            status_code=422,
            code="validation_error",
            message="Комментарий длиннее 1000 символов",
            details={"fields": {"comment": "Не более 1000 символов"}},
        )
    return JSONResponse(
        content=rating_payload(rating) or {"value": None, "comment": None, "updated_at": None}
    )


@router.post("/messages")
async def create_message(
    request: Request,
    payload: MessageCreate,
    factory: Annotated[async_sessionmaker[AsyncSession], Depends(get_session_factory)],
    registry: Annotated[StreamRegistry, Depends(get_registry)],
    scheduler: Annotated[LLMScheduler, Depends(get_scheduler)],
    user: Annotated[User, Depends(get_current_user)],
    _csrf: Annotated[None, Depends(require_csrf)],
) -> Response:
    """Создать вопрос и плейсхолдер ответа, затем вернуть SSE-поток."""
    from app.core.config import get_settings

    settings = get_settings()
    try:
        ticket = scheduler.admit()
    except SchedulerBusy:
        return error_response(
            request,
            status_code=503,
            code="llm_busy",
            message="Все слоты генерации заняты, попробуйте позже",
        )

    handle: StreamHandle | None = None
    try:
        if payload.chat_id is not None:
            # Сначала проверяем владение: чужой/несуществующий чат — 404,
            # даже если в реестре для его id уже висит чужой стрим.
            async with factory() as session:
                await ConversationService(session, settings).get_chat(payload.chat_id, user.id)
            handle = registry.start(payload.chat_id)
        async with factory() as session:
            service = ConversationService(session, settings)
            turn = await service.create_turn(payload.text, payload.chat_id, user_id=user.id)
        if handle is None:
            handle = registry.start(turn.chat.id)
        handle.message_id = turn.assistant_message.id
    except StreamInProgress:
        await ticket.release()
        return error_response(
            request,
            status_code=409,
            code="generation_in_progress",
            message="В этом чате уже идёт генерация",
        )
    except ChatNotFound:
        await ticket.release()
        if handle is not None:
            registry.finish(handle.chat_id, handle)
        return error_response(
            request,
            status_code=404,
            code="not_found",
            message="Чат не найден",
        )
    except ChatLimitReached:
        await ticket.release()
        if handle is not None:
            registry.finish(handle.chat_id, handle)
        return error_response(
            request,
            status_code=409,
            code="chat_limit_reached",
            message="В чате достигнут лимит сообщений, создайте новый чат",
        )
    except Exception:
        await ticket.release()
        if handle is not None:
            registry.finish(handle.chat_id, handle)
        raise

    chat_id = turn.chat.id
    chat_title = turn.chat.title
    user_seq = turn.user_message.seq
    user_message_id = turn.user_message.id
    assistant_message_id = turn.assistant_message.id
    question = payload.text

    async def cleanup() -> None:
        await ticket.release()
        registry.finish(chat_id, handle)

    async def generate(queue: asyncio.Queue[str | None]) -> None:
        final: RagCompleted | None = None
        try:
            try:
                await ticket.acquire(handle.stop_event)
            except SchedulerStopped:
                final = RagCompleted(
                    status="stopped",
                    content_md=handle.partial_text,
                    sources=[],
                    meta=AnswerMeta(
                        attempts=0,
                        rewrite_used=False,
                        chunks_in_context=0,
                        top_score=None,
                        tokens_in=0,
                        duration_ms=0,
                        model=settings.LLM_MODEL,
                    ),
                    stopped=True,
                )
            except SchedulerTimeout:
                await queue.put(
                    _error_event(
                        "llm_busy",
                        "Ожидание генерации истекло, попробуйте ещё раз",
                        retryable=True,
                    )
                )
                return

            if final is None:
                try:
                    rag = get_rag_service(settings)
                    async with factory() as session:
                        service = ConversationService(session, settings)
                        history = await service.load_history(chat_id, before_seq=user_seq)
                    async for event in rag.ask_stream(
                        question,
                        history,
                        cancel=lambda: handle.stopped,
                    ):
                        if isinstance(event, RagDelta):
                            handle.partial_text += event.text
                            await queue.put(sse_event("delta", {"text": event.text}))
                        elif isinstance(event, RagReasoningDelta):
                            handle.partial_reasoning += event.text
                            await queue.put(sse_event("reasoning", {"text": event.text}))
                        elif isinstance(event, RagCompleted):
                            final = event
                except LLMError:
                    logger.warning(
                        "chat_generation_failed",
                        chat_id=chat_id,
                        message_id=assistant_message_id,
                        code="llm_unavailable",
                    )
                    await queue.put(
                        _error_event(
                            "llm_unavailable",
                            "Сервис генерации временно недоступен",
                            retryable=True,
                        )
                    )
                    return
                except EmbeddingError, RetrievalError:
                    logger.warning(
                        "chat_generation_failed",
                        chat_id=chat_id,
                        message_id=assistant_message_id,
                        code="service_unavailable",
                    )
                    await queue.put(
                        _error_event(
                            "service_unavailable",
                            "Поиск по базе знаний временно недоступен",
                            retryable=True,
                        )
                    )
                    return
                except asyncio.CancelledError:
                    raise
                except Exception:  # поток не должен падать без события
                    logger.exception(
                        "chat_generation_failed",
                        chat_id=chat_id,
                        message_id=assistant_message_id,
                        code="internal_error",
                    )
                    await queue.put(
                        _error_event(
                            "internal_error",
                            "Внутренняя ошибка сервера",
                            retryable=False,
                        )
                    )
                    return

            if final is None:
                await queue.put(
                    _error_event(
                        "internal_error",
                        "Ответ не был сформирован",
                        retryable=True,
                    )
                )
                return

            handle.partial_text = final.content_md
            try:
                async with factory() as session:
                    service = ConversationService(session, settings)
                    await service.finish_message(
                        assistant_message_id,
                        user_id=user.id,
                        content_md=final.content_md or None,
                        status=final.status,
                        sources=[asdict(source) for source in final.sources],
                        meta=asdict(final.meta),
                        reasoning_md=handle.partial_reasoning or None,
                    )
            except ChatNotFound:
                # Чат удалён во время генерации: клиент всё равно должен
                # получить терминальное событие, иначе останется в ожидании.
                await queue.put(
                    _error_event(
                        "chat_deleted",
                        "Чат был удалён во время генерации",
                        retryable=False,
                    )
                )
                return
            except Exception:  # не теряем терминальное событие
                logger.exception(
                    "chat_persist_failed",
                    chat_id=chat_id,
                    message_id=assistant_message_id,
                )
                await queue.put(
                    _error_event(
                        "internal_error",
                        "Не удалось сохранить ответ",
                        retryable=True,
                    )
                )
                return

            if final.sources:
                await queue.put(
                    sse_event(
                        "sources",
                        {"items": [asdict(source) for source in final.sources]},
                    )
                )
            await queue.put(
                sse_event(
                    "done",
                    {
                        "status": final.status,
                        "message_id": assistant_message_id,
                        "sources_count": len(final.sources),
                        "content_html": render_markdown(final.content_md),
                    },
                )
            )
        finally:
            queue.put_nowait(None)

    async def event_stream() -> AsyncIterator[str]:
        yield sse_event(
            "meta",
            {
                "chat_id": chat_id,
                "chat_title": chat_title,
                "user_message_id": user_message_id,
                "message_id": assistant_message_id,
                "seq": user_seq,
            },
        )
        queue: asyncio.Queue[str | None] = asyncio.Queue()
        task = asyncio.create_task(generate(queue))
        try:
            while True:
                try:
                    item = await asyncio.wait_for(queue.get(), timeout=15)
                except TimeoutError:
                    yield ": ping\n\n"
                    continue
                if item is None:
                    break
                yield item
        finally:
            if not task.done():
                task.cancel()
            with suppress(asyncio.CancelledError):
                await task
            await cleanup()

    logger.info(
        "chat_generation_started",
        chat_id=chat_id,
        message_id=assistant_message_id,
        seq=user_seq,
    )
    return _CleanupStreamingResponse(
        event_stream(),
        cleanup=cleanup,
        media_type="text/event-stream; charset=utf-8",
        headers={
            "Cache-Control": "no-store",
            "X-Accel-Buffering": "no",
        },
    )
