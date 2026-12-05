"""Зависимости FastAPI: пользователь сессии и CSRF.

Контракт — docs/research/03 §5.3 и docs/research/07 FR-5: API без сессии отвечает
`401 unauthorized`, страницы получают `303 /auth?next=…`, изменяющие запросы
проверяют CSRF. Health-эндпоинты зависимости не используют и остаются публичными.
"""

from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession
from structlog.contextvars import bind_contextvars

from app.db.models import User, UserSession
from app.db.session import get_session
from app.services.csrf import anonymous_double_submit_valid, session_csrf_valid
from app.services.csrf import (
    request_csrf_token as read_csrf_token,
)
from app.services.sessions import SESSION_COOKIE, SessionService

SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS", "TRACE"})


class AuthRequired(Exception):
    """Валидной сессии нет: API — 401, страница — редирект на `/auth`."""


class CsrfInvalid(Exception):
    """CSRF-токен отсутствует или не совпадает."""


@dataclass(frozen=True)
class AuthContext:
    """Владелец сессии и сама строка сессии (для выхода и смены пароля)."""

    user: User
    session: UserSession


async def get_auth_context(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> AuthContext | None:
    """Действующая сессия из cookie `sa_session` или `None`."""
    raw_token = request.cookies.get(SESSION_COOKIE)
    resolved = await SessionService(session).resolve(raw_token)
    if resolved is None:
        return None
    user, row = resolved
    request.state.user_id = user.id
    bind_contextvars(user_id=user.id)
    return AuthContext(user=user, session=row)


async def get_current_user(
    context: Annotated[AuthContext | None, Depends(get_auth_context)],
) -> User:
    """Владелец сессии; отсутствие — `AuthRequired`."""
    if context is None:
        raise AuthRequired
    return context.user


async def get_optional_user(
    context: Annotated[AuthContext | None, Depends(get_auth_context)],
) -> User | None:
    """Пользователь, если сессия валидна; иначе `None` (страница `/auth`)."""
    return context.user if context else None


async def get_auth(
    context: Annotated[AuthContext | None, Depends(get_auth_context)],
) -> AuthContext:
    """Полный контекст сессии; отсутствие — `AuthRequired`."""
    if context is None:
        raise AuthRequired
    return context


async def require_csrf(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> None:
    """Проверить CSRF для изменяющего запроса.

    С валидной сессией токен сравнивается со значением в БД; до входа для
    `/auth/*` действует анонимный double-submit из cookie `csrf_token`.
    """
    if request.method in SAFE_METHODS:
        return

    presented = await read_csrf_token(request)
    raw_token = request.cookies.get(SESSION_COOKIE)
    row = await SessionService(session).find(raw_token)
    if row is not None:
        if not session_csrf_valid(row.csrf_token, presented):
            raise CsrfInvalid
        return

    if request.url.path.startswith("/auth"):
        if not await anonymous_double_submit_valid(request):
            raise CsrfInvalid
        return

    raise AuthRequired
