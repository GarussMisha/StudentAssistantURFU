"""Чатовые API: список, лента и остановка генерации.

Контракт — `openspec/specs/api-contracts`: keyset-пагинация, `before_seq`,
идемпотентный stop и коды 404/422. Все запросы выполняются от имени владельца
сессии; чужой чат даёт `404 not_found`.
"""

from contextlib import suppress
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, require_csrf
from app.api.errors import error_response
from app.db.models import Chat, Message, MessageRating, User
from app.db.session import get_session
from app.services.conversations import ChatNotFound, ConversationService
from app.services.ratings import RatingService, rating_payload
from app.services.streams import StreamRegistry, get_registry
from app.web.markdown import render_markdown

router = APIRouter(prefix="/api", tags=["chats"])


def get_service(
    session: Annotated[AsyncSession, Depends(get_session)],
) -> ConversationService:
    """Сервис чатов на время запроса."""
    return ConversationService(session)


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def chat_payload(chat: Chat) -> dict:
    """Представление чата в списке."""
    return {
        "id": chat.id,
        "title": chat.title,
        "created_at": _iso(chat.created_at),
        "updated_at": _iso(chat.updated_at),
        "messages_count": chat.messages_count,
    }


def message_payload(message: Message, rating: MessageRating | None = None) -> dict:
    """Представление сообщения; HTML ответа санитайзится на сервере."""
    payload: dict = {
        "id": message.id,
        "seq": message.seq,
        "role": message.role,
        "content_md": message.content_md,
        "reasoning_md": message.reasoning_md,
        "status": message.status,
        "sources": message.sources or [],
        "rating": rating_payload(rating) if message.role == "assistant" else None,
        "created_at": _iso(message.created_at),
    }
    if message.role == "assistant" and message.content_md:
        payload["content_html"] = render_markdown(message.content_md)
    return payload


@router.get("/chats")
async def list_chats(
    request: Request,
    service: Annotated[ConversationService, Depends(get_service)],
    user: Annotated[User, Depends(get_current_user)],
    limit: Annotated[int, Query(ge=1, le=50)] = 15,
    cursor: str | None = None,
) -> dict:
    """Чаты владельца сессии, самые свежие первыми."""
    try:
        chats, next_cursor = await service.list_chats(user.id, limit=limit, cursor=cursor)
    except ValueError:
        return error_response(
            request,
            status_code=422,
            code="validation_error",
            message="Некорректный курсор пагинации",
        )
    return {
        "items": [chat_payload(chat) for chat in chats],
        "next_cursor": next_cursor,
    }


@router.get("/chats/{chat_id}/messages")
async def list_messages(
    request: Request,
    chat_id: int,
    service: Annotated[ConversationService, Depends(get_service)],
    user: Annotated[User, Depends(get_current_user)],
    limit: Annotated[int, Query(ge=1, le=40)] = 20,
    before_seq: Annotated[int | None, Query(ge=1)] = None,
) -> dict:
    """Лента сообщений владельца по возрастанию `seq`."""
    try:
        page = await service.list_messages(chat_id, user.id, limit=limit, before_seq=before_seq)
    except ChatNotFound:
        return error_response(
            request,
            status_code=404,
            code="not_found",
            message="Чат не найден",
        )
    ratings = await RatingService(service.session).by_message_ids(
        [message.id for message in page.items]
    )
    return {
        "items": [message_payload(message, ratings.get(message.id)) for message in page.items],
        "has_more": page.has_more,
        "oldest_seq": page.oldest_seq,
    }


@router.delete("/chats/{chat_id}", status_code=204)
async def delete_chat(
    request: Request,
    chat_id: int,
    service: Annotated[ConversationService, Depends(get_service)],
    registry: Annotated[StreamRegistry, Depends(get_registry)],
    user: Annotated[User, Depends(get_current_user)],
    _csrf: Annotated[None, Depends(require_csrf)],
) -> Response:
    """Удалить один свой чат, кооперативно остановив его активный стрим."""

    def stop_stream(owner_chat_id: int) -> None:
        registry.stop(owner_chat_id)
        registry.detach(owner_chat_id)

    try:
        await service.delete_chat(chat_id, user.id, on_chat=stop_stream)
    except ChatNotFound:
        return error_response(
            request,
            status_code=404,
            code="not_found",
            message="Чат не найден",
        )
    return Response(status_code=204)


@router.post("/chats/{chat_id}/stop", status_code=204)
async def stop_generation(
    request: Request,
    chat_id: int,
    service: Annotated[ConversationService, Depends(get_service)],
    registry: Annotated[StreamRegistry, Depends(get_registry)],
    user: Annotated[User, Depends(get_current_user)],
    _csrf: Annotated[None, Depends(require_csrf)],
) -> Response:
    """Остановить генерацию; повторный вызов и отсутствие стрима — тоже 204."""
    try:
        await service.get_chat(chat_id, user.id)
    except ChatNotFound:
        return error_response(
            request,
            status_code=404,
            code="not_found",
            message="Чат не найден",
        )

    handle = registry.get(chat_id)
    if handle is not None and not handle.finished:
        handle.stop()
        if handle.message_id is not None:
            # Чат могли удалить между проверкой владения и сохранением ответа.
            with suppress(ChatNotFound):
                await service.finish_message(
                    handle.message_id,
                    user_id=user.id,
                    content_md=handle.partial_text,
                    status="stopped",
                    sources=[],
                    meta={},
                    reasoning_md=handle.partial_reasoning,
                )
    return Response(status_code=204)
