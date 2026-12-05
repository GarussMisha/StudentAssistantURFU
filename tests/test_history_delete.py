"""Удаление истории: подтверждение, каскад и остановка стрима."""

import os
from collections.abc import AsyncIterator
from datetime import UTC, datetime

import httpx
import pytest
from app.db.base import Base
from app.db.models import Chat, Message, MessageRating, User
from app.db.session import get_session, normalize_database_url
from app.main import create_app
from app.services.conversations import ChatNotFound, ConversationService
from app.services.sessions import SessionService
from app.services.streams import StreamRegistry, get_registry
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

pytestmark = pytest.mark.skipif(
    not os.environ.get("TEST_DATABASE_URL"),
    reason="TEST_DATABASE_URL не задан",
)


@pytest.fixture
async def db() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine = create_async_engine(normalize_database_url(os.environ["TEST_DATABASE_URL"]))
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.drop_all)
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session:
        student = User(
            email="student@urfu.ru",
            password_hash="hash",
            consent_at=datetime.now(UTC),
            consent_version="2026-11-25",
        )
        other = User(
            email="other@urfu.ru",
            password_hash="hash",
            consent_at=datetime.now(UTC),
            consent_version="2026-11-25",
        )
        session.add_all([student, other])
        await session.flush()

        chats = []
        for index in range(2):
            chat = Chat(user_id=student.id, title=f"Чат {index}", messages_count=2)
            session.add(chat)
            await session.flush()
            user_message = Message(
                chat_id=chat.id, seq=1, role="user", content_md="вопрос"
            )
            assistant = Message(
                chat_id=chat.id,
                seq=2,
                role="assistant",
                content_md="ответ",
                status="grounded",
            )
            session.add_all([user_message, assistant])
            await session.flush()
            session.add(
                MessageRating(
                    message_id=assistant.id, user_id=student.id, value="like"
                )
            )
            chats.append(chat)
        foreign = Chat(user_id=other.id, title="Чужой", messages_count=2)
        session.add(foreign)
        await session.flush()

        service = SessionService(session)
        raw_token, row = await service.create(student)
        await session.commit()
    factory.raw_token = raw_token  # type: ignore[attr-defined]
    factory.csrf = row.csrf_token  # type: ignore[attr-defined]
    factory.chats = [chat.id for chat in chats]  # type: ignore[attr-defined]
    factory.assistant_id = assistant.id  # type: ignore[attr-defined]
    factory.user_id = student.id  # type: ignore[attr-defined]
    yield factory
    await engine.dispose()


def _app(factory, registry):
    app = create_app()

    async def override_session():
        async with factory() as session:
            yield session

    app.dependency_overrides[get_session] = override_session
    app.dependency_overrides[get_registry] = lambda: registry
    return app


async def _post_delete(factory, registry, payload):
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=_app(factory, registry)),
        base_url="http://test",
    ) as client:
        client.cookies.set("sa_session", factory.raw_token)
        return await client.post(
            "/api/profile/history/delete",
            json=payload,
            headers={"X-CSRF-Token": factory.csrf},
        )


async def test_delete_history_removes_chats_messages_and_ratings(db):
    registry = StreamRegistry()
    response = await _post_delete(db, registry, {"confirm": True})

    assert response.status_code == 200
    assert response.json() == {"deleted_chats": 2}

    async with db() as session:
        chats = (await session.scalars(select(Chat))).all()
        messages = (await session.scalars(select(Message))).all()
        ratings = (await session.scalars(select(MessageRating))).all()
    assert [chat.title for chat in chats] == ["Чужой"]
    assert messages == []
    assert ratings == []


async def test_delete_empty_history_returns_zero(db):
    registry = StreamRegistry()
    await _post_delete(db, registry, {"confirm": True})

    second = await _post_delete(db, registry, {"confirm": True})

    assert second.status_code == 200
    assert second.json() == {"deleted_chats": 0}


async def test_delete_without_confirm_keeps_history(db):
    registry = StreamRegistry()
    response = await _post_delete(db, registry, {})

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"

    async with db() as session:
        chats = (await session.scalars(select(Chat))).all()
    assert len(chats) == 3


async def test_delete_stops_active_stream(db):
    registry = StreamRegistry()
    handle = registry.start(db.chats[0])
    handle.message_id = db.assistant_id

    response = await _post_delete(db, registry, {"confirm": True})

    assert response.status_code == 200
    assert handle.stopped is True
    assert registry.get(db.chats[0]) is None
    async with db() as session:
        with pytest.raises(ChatNotFound):
            await ConversationService(session).finish_message(
                db.assistant_id,
                user_id=db.user_id,
                content_md="поздний ответ",
                status="grounded",
            )
