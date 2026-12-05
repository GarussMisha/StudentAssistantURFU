"""Схема аккаунтов и оценок: ограничения, каскады и миграция 0003.

Интеграционные тесты включаются `TEST_DATABASE_URL`.
"""

import asyncio
import os
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import pytest
from app.core.config import get_settings
from app.db.base import Base
from app.db.models import Chat, Message, MessageRating, User, UserSession
from app.db.session import normalize_database_url
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")
requires_db = pytest.mark.skipif(
    not TEST_DATABASE_URL, reason="TEST_DATABASE_URL не задан"
)


@pytest.fixture
async def session() -> AsyncIterator[AsyncSession]:
    engine = create_async_engine(normalize_database_url(TEST_DATABASE_URL or ""))
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.drop_all)
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as db:
        yield db
    await engine.dispose()


async def _user(session: AsyncSession, email: str = "student@urfu.ru") -> User:
    user = User(
        email=email,
        password_hash="hash",
        consent_at=datetime.now(UTC),
        consent_version="2026-11-25",
    )
    session.add(user)
    await session.flush()
    return user


async def _chat(session: AsyncSession, user: User) -> Chat:
    chat = Chat(user_id=user.id, title="Чат")
    session.add(chat)
    await session.flush()
    return chat


async def _assistant_message(
    session: AsyncSession, chat: Chat, seq: int = 2
) -> Message:
    message = Message(
        chat_id=chat.id,
        seq=seq,
        role="assistant",
        content_md="Ответ",
        status="grounded",
    )
    session.add(message)
    await session.flush()
    return message


@requires_db
async def test_message_rating_is_unique_per_message(session: AsyncSession):
    user = await _user(session)
    chat = await _chat(session, user)
    message = await _assistant_message(session, chat)
    session.add(
        MessageRating(
            message_id=message.id, user_id=user.id, value="like"
        )
    )
    await session.commit()

    session.add(
        MessageRating(
            message_id=message.id, user_id=user.id, value="dislike"
        )
    )

    with pytest.raises(IntegrityError):
        await session.commit()


@requires_db
async def test_message_rating_value_is_limited(session: AsyncSession):
    user = await _user(session)
    chat = await _chat(session, user)
    message = await _assistant_message(session, chat)
    session.add(
        MessageRating(
            message_id=message.id, user_id=user.id, value="neutral"
        )
    )

    with pytest.raises(IntegrityError):
        await session.commit()


@requires_db
async def test_deleting_message_cascades_to_rating(session: AsyncSession):
    user = await _user(session)
    chat = await _chat(session, user)
    message = await _assistant_message(session, chat)
    session.add(
        MessageRating(
            message_id=message.id, user_id=user.id, value="like"
        )
    )
    await session.commit()

    await session.delete(message)
    await session.commit()

    assert (await session.scalars(select(MessageRating))).all() == []


@requires_db
async def test_deleting_user_cascades_to_sessions_ratings_and_chats(
    session: AsyncSession,
):
    user = await _user(session)
    session.add(
        UserSession(
            user_id=user.id,
            token_hash=b"token",
            csrf_token="csrf",
            expires_at=datetime.now(UTC) + timedelta(days=7),
        )
    )
    chat = await _chat(session, user)
    message = await _assistant_message(session, chat)
    session.add(
        MessageRating(
            message_id=message.id, user_id=user.id, value="dislike"
        )
    )
    await session.commit()

    await session.delete(user)
    await session.commit()

    assert (await session.scalars(select(UserSession))).all() == []
    assert (await session.scalars(select(MessageRating))).all() == []
    assert (await session.scalars(select(Chat))).all() == []
    assert (await session.scalars(select(Message))).all() == []


@requires_db
async def test_migration_0003_removes_service_user(monkeypatch):
    """После `upgrade head` служебной записи нет, а новые таблицы созданы."""
    from alembic import command
    from alembic.config import Config

    url = TEST_DATABASE_URL or ""
    engine = create_async_engine(normalize_database_url(url))
    async with engine.begin() as connection:
        await connection.execute(text("DROP SCHEMA public CASCADE"))
        await connection.execute(text("CREATE SCHEMA public"))
    await engine.dispose()

    monkeypatch.setenv("DATABASE_URL", url)
    get_settings.cache_clear()
    config = Config(str(os.path.join(os.getcwd(), "alembic.ini")))
    await asyncio.to_thread(command.upgrade, config, "head")

    engine = create_async_engine(normalize_database_url(url))
    async with engine.connect() as connection:
        users = (
            await connection.execute(text("SELECT email FROM users"))
        ).scalars().all()
        tables = (
            await connection.execute(
                text(
                    "SELECT tablename FROM pg_tables "
                    "WHERE schemaname = 'public'"
                )
            )
        ).scalars().all()
    await engine.dispose()

    assert users == []
    assert {"sessions", "message_ratings", "users", "chats", "messages"} <= set(
        tables
    )
