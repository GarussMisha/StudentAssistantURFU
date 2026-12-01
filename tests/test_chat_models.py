"""Схема чатов: ограничения роли/статуса, seq и каскад (нужен TEST_DATABASE_URL)."""

import os
from collections.abc import AsyncIterator
from datetime import UTC, datetime

import pytest
from app.db.base import Base
from app.db.models import Chat, Message, User
from app.db.session import normalize_database_url
from sqlalchemy import select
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


async def _user(session: AsyncSession) -> User:
    user = User(
        email="system@urfu.local",
        password_hash="!disabled",
        consent_at=datetime.now(UTC),
        consent_version="2026-11-25",
    )
    session.add(user)
    await session.flush()
    return user


async def _chat(session: AsyncSession, user: User) -> Chat:
    chat = Chat(user_id=user.id, title="Новый чат")
    session.add(chat)
    await session.flush()
    return chat


@requires_db
async def test_duplicate_user_email_is_rejected(session: AsyncSession):
    await _user(session)
    session.add(
        User(
            email="system@urfu.local",
            password_hash="!disabled",
            consent_at=datetime.now(UTC),
            consent_version="2026-11-25",
        )
    )

    with pytest.raises(IntegrityError):
        await session.commit()


@requires_db
async def test_message_role_is_limited(session: AsyncSession):
    user = await _user(session)
    chat = await _chat(session, user)
    session.add(
        Message(
            chat_id=chat.id,
            seq=1,
            role="system",
            content_md="текст",
            status="grounded",
        )
    )

    with pytest.raises(IntegrityError):
        await session.commit()


@requires_db
async def test_user_message_has_no_status(session: AsyncSession):
    user = await _user(session)
    chat = await _chat(session, user)
    session.add(
        Message(
            chat_id=chat.id,
            seq=1,
            role="user",
            content_md="вопрос",
            status="grounded",
        )
    )

    with pytest.raises(IntegrityError):
        await session.commit()


@requires_db
async def test_assistant_message_requires_status(session: AsyncSession):
    user = await _user(session)
    chat = await _chat(session, user)
    session.add(
        Message(chat_id=chat.id, seq=1, role="assistant", content_md=None)
    )

    with pytest.raises(IntegrityError):
        await session.commit()


@requires_db
async def test_seq_is_unique_inside_chat(session: AsyncSession):
    user = await _user(session)
    chat = await _chat(session, user)
    session.add_all(
        [
            Message(
                chat_id=chat.id,
                seq=1,
                role="user",
                content_md="вопрос",
            ),
            Message(
                chat_id=chat.id,
                seq=1,
                role="assistant",
                status="no_reply",
            ),
        ]
    )

    with pytest.raises(IntegrityError):
        await session.commit()


@requires_db
async def test_deleting_user_cascades_to_chats_and_messages(
    session: AsyncSession,
):
    user = await _user(session)
    chat = await _chat(session, user)
    session.add(
        Message(
            chat_id=chat.id,
            seq=1,
            role="user",
            content_md="вопрос",
        )
    )
    await session.commit()

    await session.delete(user)
    await session.commit()

    assert (await session.execute(select(Chat))).scalars().all() == []
    assert (await session.execute(select(Message))).scalars().all() == []
