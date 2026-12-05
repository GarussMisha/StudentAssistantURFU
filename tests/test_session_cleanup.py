"""Фоновая уборка сессий: задача в lifespan и удаление просроченных строк."""

import os
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import pytest
from app.db.base import Base
from app.db.models import User, UserSession
from app.db.session import normalize_database_url
from app.main import create_app
from app.services.session_cleanup import cleanup_expired_sessions
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")
requires_db = pytest.mark.skipif(
    not TEST_DATABASE_URL, reason="TEST_DATABASE_URL не задан"
)


def test_lifespan_starts_background_cleanup_task():
    app = create_app()
    with TestClient(app):
        task = app.state.session_cleanup_task
        assert task is not None
        assert not task.done()


@pytest.fixture
async def db() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine = create_async_engine(normalize_database_url(TEST_DATABASE_URL or ""))
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.drop_all)
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    yield factory
    await engine.dispose()


@requires_db
async def test_cleanup_removes_only_expired_sessions(db):
    async with db() as session:
        user = User(
            email="student@urfu.ru",
            password_hash="hash",
            consent_at=datetime.now(UTC),
            consent_version="2026-11-25",
        )
        session.add(user)
        await session.flush()
        now = datetime.now(UTC)
        session.add_all(
            [
                UserSession(
                    user_id=user.id,
                    token_hash=b"expired",
                    csrf_token="a",
                    expires_at=now - timedelta(minutes=1),
                ),
                UserSession(
                    user_id=user.id,
                    token_hash=b"active",
                    csrf_token="b",
                    expires_at=now + timedelta(days=1),
                ),
            ]
        )
        await session.commit()

    removed = await cleanup_expired_sessions(db)
    assert removed == 1

    async with db() as session:
        rows = (await session.scalars(select(UserSession))).all()
        assert [row.token_hash for row in rows] == [b"active"]
