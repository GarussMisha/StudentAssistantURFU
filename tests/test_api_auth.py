"""Защита `/api/*`: сессия, CSRF и владение объектами (нужен TEST_DATABASE_URL)."""

import os
from collections.abc import AsyncIterator
from datetime import UTC, datetime

import httpx
import pytest
from app.db.base import Base
from app.db.models import Chat, User
from app.db.session import get_session, get_session_factory, normalize_database_url
from app.main import create_app
from app.services.sessions import SessionService
from app.services.streams import LLMScheduler, StreamRegistry, get_registry, get_scheduler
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
        chat = Chat(user_id=student.id, title="Свой чат", messages_count=2)
        foreign = Chat(user_id=other.id, title="Чужой чат", messages_count=2)
        session.add_all([chat, foreign])
        await session.flush()
        service = SessionService(session)
        raw_token, row = await service.create(student)
        await session.commit()
    factory.raw_token = raw_token  # type: ignore[attr-defined]
    factory.csrf = row.csrf_token  # type: ignore[attr-defined]
    factory.chat_id = chat.id  # type: ignore[attr-defined]
    factory.foreign_chat_id = foreign.id  # type: ignore[attr-defined]
    yield factory
    await engine.dispose()


def _app(factory):
    app = create_app()

    async def override_session():
        async with factory() as session:
            yield session

    app.dependency_overrides[get_session] = override_session
    app.dependency_overrides[get_session_factory] = lambda: factory
    app.dependency_overrides[get_registry] = lambda: StreamRegistry()
    app.dependency_overrides[get_scheduler] = lambda: LLMScheduler(timeout_seconds=1)
    return app


def _client(factory) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=_app(factory)), base_url="http://test"
    )


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/api/chats"),
        ("GET", "/api/chats/1/messages"),
        ("POST", "/api/messages"),
        ("POST", "/api/chats/1/stop"),
        ("POST", "/api/ask"),
    ],
)
async def test_api_without_session_returns_401(db, method, path):
    async with _client(db) as client:
        response = await client.request(method, path, json={"text": "вопрос"})

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "unauthorized"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert "default-src 'self'" in response.headers["content-security-policy"]


async def test_mutating_api_without_csrf_returns_403(db):
    async with _client(db) as client:
        client.cookies.set("sa_session", db.raw_token)
        response = await client.post("/api/messages", json={"text": "вопрос"})

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "csrf_invalid"


async def test_authenticated_requests_work(db):
    async with _client(db) as client:
        client.cookies.set("sa_session", db.raw_token)
        chats = await client.get("/api/chats")
        messages = await client.get(f"/api/chats/{db.chat_id}/messages")
        stop = await client.post(
            f"/api/chats/{db.chat_id}/stop",
            headers={"X-CSRF-Token": db.csrf},
        )

    assert chats.status_code == 200
    assert [item["title"] for item in chats.json()["items"]] == ["Свой чат"]
    assert messages.status_code == 200
    assert messages.json()["items"] == []
    assert stop.status_code == 204


async def test_foreign_chat_returns_404(db):
    async with _client(db) as client:
        client.cookies.set("sa_session", db.raw_token)
        headers = {"X-CSRF-Token": db.csrf}
        messages = await client.get(f"/api/chats/{db.foreign_chat_id}/messages")
        stop = await client.post(f"/api/chats/{db.foreign_chat_id}/stop", headers=headers)
        post = await client.post(
            "/api/messages",
            json={"chat_id": db.foreign_chat_id, "text": "вопрос"},
            headers=headers,
        )

    for response in (messages, stop, post):
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "not_found"


async def test_health_remains_public(db):
    async with _client(db) as client:
        response = await client.get("/health/live")

    assert response.status_code == 200
    assert "location" not in response.headers
