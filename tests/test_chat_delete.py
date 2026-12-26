"""Удаление одного чата: контракт API, владение, CSRF и остановка стрима."""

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

pytestmark = pytest.mark.requires_db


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

        student_chats: list[Chat] = []
        assistant_ids: list[int] = []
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
                MessageRating(message_id=assistant.id, user_id=student.id, value="like")
            )
            student_chats.append(chat)
            assistant_ids.append(assistant.id)

        foreign = Chat(user_id=other.id, title="Чужой", messages_count=2)
        session.add(foreign)
        await session.flush()
        session.add(
            Message(chat_id=foreign.id, seq=1, role="user", content_md="чужой вопрос")
        )

        service = SessionService(session)
        raw_token, row = await service.create(student)
        await session.commit()
    factory.raw_token = raw_token  # type: ignore[attr-defined]
    factory.csrf = row.csrf_token  # type: ignore[attr-defined]
    factory.student_chats = [chat.id for chat in student_chats]  # type: ignore[attr-defined]
    factory.assistant_ids = assistant_ids  # type: ignore[attr-defined]
    factory.other_chat = foreign.id  # type: ignore[attr-defined]
    factory.student_id = student.id  # type: ignore[attr-defined]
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


async def _delete(
    factory,
    registry,
    chat_id,
    *,
    auth: bool = True,
    csrf: str | None = "valid",
):
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=_app(factory, registry)),
        base_url="http://test",
    ) as client:
        if auth:
            client.cookies.set("sa_session", factory.raw_token)
        headers = {}
        if csrf == "valid":
            headers["X-CSRF-Token"] = factory.csrf
        elif csrf is not None:
            headers["X-CSRF-Token"] = csrf
        return await client.delete(f"/api/chats/{chat_id}", headers=headers)


async def test_delete_chat_removes_one_chat_with_cascade(db):
    registry = StreamRegistry()
    chat_id = db.student_chats[0]
    kept_id = db.student_chats[1]

    response = await _delete(db, registry, chat_id)

    assert response.status_code == 204
    assert response.content == b""
    async with db() as session:
        chats = (await session.scalars(select(Chat).order_by(Chat.id))).all()
        messages = (await session.scalars(select(Message))).all()
        ratings = (await session.scalars(select(MessageRating))).all()
    assert {chat.id for chat in chats} == {kept_id, db.other_chat}
    assert {message.chat_id for message in messages} == {kept_id, db.other_chat}
    assert len(ratings) == 1


async def test_delete_chat_rejects_foreign_unknown_and_repeated(db):
    registry = StreamRegistry()
    own_id = db.student_chats[0]
    foreign_handle = registry.start(db.other_chat)
    own_handle = registry.start(own_id)

    foreign = await _delete(db, registry, db.other_chat)
    unknown = await _delete(db, registry, 999_999)
    assert foreign.status_code == 404
    assert foreign.json()["error"]["code"] == "not_found"
    assert unknown.status_code == 404
    assert unknown.json()["error"]["code"] == "not_found"
    assert foreign_handle.stopped is False
    assert registry.get(db.other_chat) is foreign_handle
    assert own_handle.stopped is False
    assert registry.get(own_id) is own_handle

    first = await _delete(db, registry, own_id)
    repeated = await _delete(db, registry, own_id)

    assert first.status_code == 204
    assert own_handle.stopped is True
    assert registry.get(own_id) is None
    assert repeated.status_code == 404
    assert repeated.json()["error"]["code"] == "not_found"
    async with db() as session:
        remaining = set((await session.scalars(select(Chat.id))).all())
    assert remaining == {db.student_chats[1], db.other_chat}


async def test_delete_chat_requires_session(db):
    registry = StreamRegistry()
    chat_id = db.student_chats[0]

    response = await _delete(db, registry, chat_id, auth=False)

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "unauthorized"
    async with db() as session:
        assert await session.get(Chat, chat_id) is not None


async def test_delete_chat_requires_valid_csrf(db):
    registry = StreamRegistry()
    chat_id = db.student_chats[0]

    missing = await _delete(db, registry, chat_id, csrf=None)
    wrong = await _delete(db, registry, chat_id, csrf="wrong-token")

    assert missing.status_code == 403
    assert missing.json()["error"]["code"] == "csrf_invalid"
    assert wrong.status_code == 403
    assert wrong.json()["error"]["code"] == "csrf_invalid"
    async with db() as session:
        assert await session.get(Chat, chat_id) is not None


async def test_delete_chat_stops_active_stream(db):
    registry = StreamRegistry()
    chat_id = db.student_chats[0]
    handle = registry.start(chat_id)

    response = await _delete(db, registry, chat_id)

    assert response.status_code == 204
    assert handle.stopped is True
    assert registry.get(chat_id) is None
    async with db() as session:
        with pytest.raises(ChatNotFound):
            await ConversationService(session).finish_message(
                db.assistant_ids[0],
                user_id=db.student_id,
                content_md="поздний ответ",
                status="grounded",
            )
