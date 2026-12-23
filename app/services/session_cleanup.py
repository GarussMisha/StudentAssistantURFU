"""Фоновая уборка просроченных сессий раз в сутки.

Контракт — docs/research/07 FR-5 (SEC-07): просроченные строки удаляются при
каждом входе и суточной задачей, запускаемой в lifespan приложения.
"""

import asyncio
from contextlib import suppress

import structlog
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.services.sessions import SessionService

logger = structlog.get_logger(__name__)

CLEANUP_INTERVAL_SECONDS = 24 * 60 * 60


async def cleanup_expired_sessions(
    factory: async_sessionmaker[AsyncSession],
) -> int:
    """Удалить просроченные сессии; вернуть число строк."""
    async with factory() as session:
        removed = await SessionService(session).cleanup_expired()
        await session.commit()
        return removed


async def session_cleanup_loop(
    factory: async_sessionmaker[AsyncSession],
    *,
    interval_seconds: float = CLEANUP_INTERVAL_SECONDS,
) -> None:
    """Раз в сутки удалять просроченные сессии; ошибки не роняют процесс."""
    while True:
        await asyncio.sleep(interval_seconds)
        try:
            removed = await cleanup_expired_sessions(factory)
            if removed:
                logger.info("sessions_cleanup", removed=removed)
        except asyncio.CancelledError:
            raise
        except Exception:  # фоновая задача не должна падать
            logger.exception("sessions_cleanup_failed")


def stop_task(task: asyncio.Task | None) -> None:
    """Отменить фоновую задачу без ожидания (для lifespan)."""
    if task is not None and not task.done():
        task.cancel()


async def wait_stopped(task: asyncio.Task | None) -> None:
    """Дождаться отмены задачи, подавив `CancelledError`."""
    if task is None:
        return
    with suppress(asyncio.CancelledError):
        await task
