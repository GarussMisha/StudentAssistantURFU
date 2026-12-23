"""Профиль владельца сессии: `/profile` и смена пароля.

Контракт — docs/research/01 FR-4 и docs/research/07 FR-3: аватар-буква, email,
дата регистрации, число чатов, согласие, смена пароля с ошибками под полями.
"""

from datetime import datetime
from typing import Annotated
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel, StringConstraints
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import AuthContext, get_auth, require_csrf
from app.api.errors import error_response
from app.core.config import get_settings
from app.db.models import Chat
from app.db.session import get_session
from app.services.auth import (
    AuthService,
    PasswordChangeError,
    PasswordChangeTooManyAttempts,
)
from app.services.conversations import ConversationService
from app.services.sessions import set_csrf_cookie
from app.services.streams import StreamRegistry, get_registry
from app.web.templating import templates

router = APIRouter(tags=["profile"])

PasswordText = Annotated[str, StringConstraints(min_length=1, max_length=128)]


class PasswordChangeRequest(BaseModel):
    """Текущий и новый пароль с подтверждением."""

    current_password: PasswordText
    new_password: PasswordText
    new_password_confirm: PasswordText


class HistoryDeleteRequest(BaseModel):
    """Удаление истории требует явного подтверждения."""

    confirm: bool = False


def _format_date(value: datetime, timezone: str) -> str:
    return value.astimezone(ZoneInfo(timezone)).strftime("%d.%m.%Y")


async def _chat_count(session: AsyncSession, user_id: int) -> int:
    return await session.scalar(select(func.count(Chat.id)).where(Chat.user_id == user_id)) or 0


@router.get("/profile", response_class=HTMLResponse)
async def profile_page(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
    context: Annotated[AuthContext, Depends(get_auth)],
) -> HTMLResponse:
    """Данные аккаунта и действия: пароль, история, выход."""
    settings = get_settings()
    user = context.user
    return templates.TemplateResponse(
        request=request,
        name="profile.html",
        context={
            "email": user.email,
            "avatar": user.email[:1].upper(),
            "registered_at": _format_date(user.created_at, settings.APP_TIMEZONE),
            "consent_at": _format_date(user.consent_at, settings.APP_TIMEZONE),
            "consent_version": user.consent_version,
            "chats_count": await _chat_count(session, user.id),
            "csrf_token": context.session.csrf_token,
            "support_email": settings.SUPPORT_EMAIL,
            "app_version": settings.APP_VERSION,
        },
    )


@router.post("/api/profile/password")
async def change_password(
    request: Request,
    payload: PasswordChangeRequest,
    session: Annotated[AsyncSession, Depends(get_session)],
    context: Annotated[AuthContext, Depends(get_auth)],
    _csrf: Annotated[None, Depends(require_csrf)],
) -> JSONResponse:
    """Сменить пароль, отозвать прочие сессии и вернуть новый CSRF-токен."""
    settings = get_settings()
    service = AuthService(session, settings)
    try:
        csrf_token = await service.change_password(
            context,
            current_password=payload.current_password,
            new_password=payload.new_password,
            new_password_confirm=payload.new_password_confirm,
        )
    except PasswordChangeTooManyAttempts as exc:
        return error_response(
            request,
            status_code=429,
            code="too_many_attempts",
            message=str(exc),
            headers={"Retry-After": str(exc.retry_after)},
        )
    except PasswordChangeError as exc:
        return error_response(
            request,
            status_code=422,
            code=exc.code,
            message=exc.message,
            details={"fields": {exc.field: exc.message}},
        )

    response = JSONResponse(content={"csrf_token": csrf_token})
    set_csrf_cookie(response, csrf_token, settings)
    return response


@router.post("/api/profile/history/delete")
async def delete_history(
    request: Request,
    payload: HistoryDeleteRequest,
    session: Annotated[AsyncSession, Depends(get_session)],
    context: Annotated[AuthContext, Depends(get_auth)],
    registry: Annotated[StreamRegistry, Depends(get_registry)],
    _csrf: Annotated[None, Depends(require_csrf)],
) -> JSONResponse:
    """Удалить все чаты владельца, остановив активные стримы."""
    if not payload.confirm:
        return error_response(
            request,
            status_code=422,
            code="validation_error",
            message="Подтвердите удаление истории",
            details={"fields": {"confirm": "Требуется confirm: true"}},
        )

    def stop_stream(chat_id: int) -> None:
        registry.stop(chat_id)
        registry.detach(chat_id)

    service = ConversationService(session)
    deleted = await service.delete_history(context.user.id, on_chat=stop_stream)
    return JSONResponse(content={"deleted_chats": deleted})
