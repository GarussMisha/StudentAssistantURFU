"""Серверные сессии: токен в cookie, SHA-256 в базе, CSRF и абсолютный срок.

Контракт — docs/research/03 §5.3 и docs/research/07 FR-5 (SEC-07): сырой токен
в базе не хранится, срок не продлевается, `last_seen_at` пишется не чаще 5 минут.
"""

import hashlib
import secrets
from datetime import UTC, datetime, timedelta

from fastapi import Response
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.db.models import User, UserSession

SESSION_COOKIE = "sa_session"
CSRF_COOKIE = "csrf_token"
TOKEN_BYTES = 32
LAST_SEEN_INTERVAL = timedelta(minutes=5)


def generate_token() -> str:
    """32 случайных байта в base64url (~43 символа)."""
    return secrets.token_urlsafe(TOKEN_BYTES)


def hash_token(raw_token: str) -> bytes:
    """SHA-256 сырого токена — единственное, что хранится в базе."""
    return hashlib.sha256(raw_token.encode("utf-8")).digest()


def generate_csrf_token() -> str:
    """CSRF-токен: 32 случайных байта, помещается в `varchar(64)`."""
    return secrets.token_urlsafe(TOKEN_BYTES)


def _now() -> datetime:
    return datetime.now(UTC)


class SessionService:
    """Операции над сессиями в рамках одной async-сессии."""

    def __init__(self, session: AsyncSession, settings: Settings | None = None) -> None:
        self.session = session
        self.settings = settings or get_settings()

    async def create(self, user: User) -> tuple[str, UserSession]:
        """Создать новую сессию; вернуть сырой токен и строку для cookie."""
        raw_token = generate_token()
        now = _now()
        row = UserSession(
            user_id=user.id,
            token_hash=hash_token(raw_token),
            csrf_token=generate_csrf_token(),
            created_at=now,
            last_seen_at=now,
            expires_at=now + timedelta(days=self.settings.SESSION_TTL_DAYS),
        )
        self.session.add(row)
        await self.session.flush()
        return raw_token, row

    async def find(self, raw_token: str | None) -> UserSession | None:
        """Найти действующую сессию по cookie; просроченная — `None`."""
        if not raw_token:
            return None
        row = await self.session.scalar(
            select(UserSession).where(UserSession.token_hash == hash_token(raw_token))
        )
        if row is None or row.expires_at <= _now():
            return None
        return row

    async def resolve(
        self, raw_token: str | None, *, now: datetime | None = None
    ) -> tuple[User, UserSession] | None:
        """Вернуть владельца действующей сессии и обновить `last_seen_at`."""
        row = await self.find(raw_token)
        if row is None:
            return None
        user = await self.session.get(User, row.user_id)
        if user is None:
            return None
        current = now or _now()
        if current - row.last_seen_at >= LAST_SEEN_INTERVAL:
            row.last_seen_at = current
            await self.session.commit()
        return user, row

    async def rotate_csrf(self, row: UserSession) -> str:
        """Ротировать CSRF-токен сессии (вход, смена пароля)."""
        row.csrf_token = generate_csrf_token()
        await self.session.flush()
        return row.csrf_token

    async def revoke_all(self, user_id: int, *, except_session_id: int | None = None) -> int:
        """Отозвать все сессии пользователя, кроме указанной."""
        stmt = delete(UserSession).where(UserSession.user_id == user_id)
        if except_session_id is not None:
            stmt = stmt.where(UserSession.id != except_session_id)
        result = await self.session.execute(stmt)
        return result.rowcount or 0

    async def delete(self, row: UserSession) -> None:
        """Удалить одну сессию (выход)."""
        await self.session.delete(row)

    async def cleanup_expired(self) -> int:
        """Удалить просроченные сессии; возвращает число строк."""
        result = await self.session.execute(
            delete(UserSession).where(UserSession.expires_at < _now())
        )
        await self.session.flush()
        return result.rowcount or 0


def set_session_cookie(response: Response, raw_token: str, settings: Settings) -> None:
    """Cookie сессии: HttpOnly, SameSite=Lax, Secure по настройке."""
    response.set_cookie(
        SESSION_COOKIE,
        raw_token,
        max_age=settings.SESSION_TTL_DAYS * 24 * 60 * 60,
        httponly=True,
        samesite="lax",
        secure=settings.COOKIE_SECURE,
        path="/",
    )


def clear_session_cookie(response: Response, settings: Settings) -> None:
    """Удалить cookie сессии."""
    response.delete_cookie(
        SESSION_COOKIE,
        path="/",
        httponly=True,
        samesite="lax",
        secure=settings.COOKIE_SECURE,
    )


def set_csrf_cookie(response: Response, token: str, settings: Settings) -> None:
    """CSRF-cookie читается браузерным JS, поэтому без HttpOnly."""
    response.set_cookie(
        CSRF_COOKIE,
        token,
        max_age=settings.SESSION_TTL_DAYS * 24 * 60 * 60,
        httponly=False,
        samesite="lax",
        secure=settings.COOKIE_SECURE,
        path="/",
    )


def clear_csrf_cookie(response: Response, settings: Settings) -> None:
    """Удалить CSRF-cookie с теми же атрибутами, что и при установке."""
    response.delete_cookie(
        CSRF_COOKIE,
        path="/",
        httponly=False,
        samesite="lax",
        secure=settings.COOKIE_SECURE,
    )
