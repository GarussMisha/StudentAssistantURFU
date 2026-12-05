"""Оценки: upsert, владение, контракт API и лента (нужен TEST_DATABASE_URL)."""

import os
from collections.abc import AsyncIterator
from datetime import UTC, datetime

import httpx
import pytest
from app.db.base import Base
from app.db.models import Chat, Message, MessageRating, User
from app.db.session import get_session, normalize_database_url
from app.main import create_app
from app.services.ratings import (
    RatingCommentTooLong,
    RatingNotFound,
    RatingService,
)
from app.services.sessions import SessionService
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

        chat = Chat(user_id=student.id, title="Чат", messages_count=4)
        session.add(chat)
        await session.flush()
        question = Message(
            chat_id=chat.id, seq=1, role="user", content_md="вопрос"
        )
        answer = Message(
            chat_id=chat.id,
            seq=2,
            role="assistant",
            content_md="ответ",
            status="grounded",
        )
        failed = Message(
            chat_id=chat.id, seq=3, role="assistant", status="no_reply"
        )
        session.add_all([question, answer, failed])
        await session.flush()

        foreign_chat = Chat(user_id=other.id, title="Чужой", messages_count=2)
        session.add(foreign_chat)
        await session.flush()
        foreign = Message(
            chat_id=foreign_chat.id,
            seq=2,
            role="assistant",
            content_md="чужой ответ",
            status="grounded",
        )
        session.add(foreign)
        await session.flush()

        service = SessionService(session)
        raw_token, row = await service.create(student)
        await session.commit()
    factory.raw_token = raw_token  # type: ignore[attr-defined]
    factory.csrf = row.csrf_token  # type: ignore[attr-defined]
    factory.answer_id = answer.id  # type: ignore[attr-defined]
    factory.failed_id = failed.id  # type: ignore[attr-defined]
    factory.question_id = question.id  # type: ignore[attr-defined]
    factory.foreign_id = foreign.id  # type: ignore[attr-defined]
    factory.user_id = student.id  # type: ignore[attr-defined]
    factory.chat_id = chat.id  # type: ignore[attr-defined]
    yield factory
    await engine.dispose()


def _app(factory):
    app = create_app()

    async def override_session():
        async with factory() as session:
            yield session

    app.dependency_overrides[get_session] = override_session
    return app


def _client(factory) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=_app(factory)), base_url="http://test"
    )


async def test_upsert_creates_updates_and_deletes(db):
    async with db() as session:
        service = RatingService(session)
        created = await service.upsert(
            user_id=db.user_id, message_id=db.answer_id, value="like"
        )
        assert created.value == "like"

        updated = await service.upsert(
            user_id=db.user_id,
            message_id=db.answer_id,
            value="dislike",
            comment="неточно",
        )
        assert updated.value == "dislike"
        assert updated.comment == "неточно"

        removed = await service.upsert(
            user_id=db.user_id, message_id=db.answer_id, value=None
        )
        assert removed is None
        assert (await session.scalars(select(MessageRating))).all() == []


async def test_upsert_rejects_no_reply_user_and_foreign_messages(db):
    async with db() as session:
        service = RatingService(session)

        for message_id in (db.failed_id, db.question_id, db.foreign_id):
            with pytest.raises(RatingNotFound):
                await service.upsert(
                    user_id=db.user_id,
                    message_id=message_id,
                    value="like",
                )

        assert (await session.scalars(select(MessageRating))).all() == []


async def test_upsert_rejects_long_comment(db):
    async with db() as session:
        with pytest.raises(RatingCommentTooLong):
            await RatingService(session).upsert(
                user_id=db.user_id,
                message_id=db.answer_id,
                value="like",
                comment="x" * 1001,
            )


async def test_rating_api_contract_and_feed(db):
    async with _client(db) as client:
        client.cookies.set("sa_session", db.raw_token)
        headers = {"X-CSRF-Token": db.csrf}

        created = await client.put(
            f"/api/messages/{db.answer_id}/rating",
            json={"value": "like"},
            headers=headers,
        )
        assert created.status_code == 200
        body = created.json()
        assert body["value"] == "like"
        assert body["comment"] is None
        assert body["updated_at"]

        updated = await client.put(
            f"/api/messages/{db.answer_id}/rating",
            json={"value": "like", "comment": "полезно"},
            headers=headers,
        )
        assert updated.status_code == 200
        assert updated.json()["comment"] == "полезно"

        feed = await client.get(f"/api/chats/{db.chat_id}/messages?limit=40")
        assert feed.status_code == 200
        items = {item["id"]: item for item in feed.json()["items"]}
        assert items[db.answer_id]["rating"]["value"] == "like"
        assert items[db.answer_id]["rating"]["comment"] == "полезно"
        assert items[db.question_id]["rating"] is None
        assert items[db.failed_id]["rating"] is None

        removed = await client.put(
            f"/api/messages/{db.answer_id}/rating",
            json={"value": None},
            headers=headers,
        )
        assert removed.status_code == 200
        assert removed.json()["value"] is None


async def test_rating_api_errors(db):
    async with _client(db) as client:
        client.cookies.set("sa_session", db.raw_token)
        headers = {"X-CSRF-Token": db.csrf}

        missing = await client.put(
            f"/api/messages/{db.foreign_id}/rating",
            json={"value": "like"},
            headers=headers,
        )
        too_long = await client.put(
            f"/api/messages/{db.answer_id}/rating",
            json={"value": "like", "comment": "x" * 1001},
            headers=headers,
        )
        invalid = await client.put(
            f"/api/messages/{db.answer_id}/rating",
            json={"value": "neutral"},
            headers=headers,
        )
        no_csrf = await client.put(
            f"/api/messages/{db.answer_id}/rating", json={"value": "like"}
        )

    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "not_found"
    assert too_long.status_code == 422
    assert invalid.status_code == 422
    assert no_csrf.status_code == 403


def test_chat_js_has_rating_and_lazy_history_handlers():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    script = (root / "app" / "web" / "static" / "chat.js").read_text(
        encoding="utf-8"
    )

    assert "Лайк" in script
    assert "Дизлайк" in script
    assert "/rating" in script
    assert "loadOlder" in script
    assert "before_seq" in script
    assert "Загрузить ещё" in script
    assert "csrf-token" in script
    assert "/auth?next=" in script
