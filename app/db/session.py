"""Async-движок и фабрика сессий SQLAlchemy.

URL берётся из `DATABASE_URL` (asyncpg). Движок создаётся лениво, чтобы импорт
модуля не требовал доступного PostgreSQL.
"""

from collections.abc import AsyncIterator

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config import get_settings

_engine: AsyncEngine | None = None
_sessionmaker: async_sessionmaker[AsyncSession] | None = None


def normalize_database_url(url: str) -> str:
    """Привести `postgresql://` к драйверу asyncpg."""
    if url.startswith("postgresql://"):
        return "postgresql+asyncpg://" + url.removeprefix("postgresql://")
    return url


def migration_database_url() -> str:
    """URL БД для Alembic-миграций из настроек.

    %-кодировка пароля сохраняется как есть: повторное экранирование (`%%`)
    ломает подключение (п.27 плана ревью).
    """
    return normalize_database_url(get_settings().DATABASE_URL)


def get_engine() -> AsyncEngine:
    """Вернуть (и при необходимости создать) общий async-движок."""
    global _engine
    if _engine is None:
        _engine = create_async_engine(
            normalize_database_url(get_settings().DATABASE_URL),
            pool_pre_ping=True,
        )
    return _engine


def get_sessionmaker() -> async_sessionmaker[AsyncSession]:
    """Вернуть фабрику сессий, привязанную к общему движку."""
    global _sessionmaker
    if _sessionmaker is None:
        _sessionmaker = async_sessionmaker(
            get_engine(), expire_on_commit=False, class_=AsyncSession
        )
    return _sessionmaker


async def get_session() -> AsyncIterator[AsyncSession]:
    """FastAPI-зависимость: сессия на время запроса."""
    async with get_sessionmaker()() as session:
        yield session


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    """FastAPI-зависимость: фабрика для работы после старта StreamingResponse."""
    return get_sessionmaker()


async def dispose_engine() -> None:
    """Закрыть движок (тесты, завершение CLI)."""
    global _engine, _sessionmaker
    if _engine is not None:
        await _engine.dispose()
    _engine = None
    _sessionmaker = None
