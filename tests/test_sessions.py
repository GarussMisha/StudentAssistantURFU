"""Сессии: токен, срок, `last_seen_at`, отзыв и уборка (нужен TEST_DATABASE_URL)."""

import os
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import pytest
from app.core.config import get_settings
from app.db.base import Base
from app.db.models import User, UserSession
from app.db.session import normalize_database_url
from app.services.sessions import (
    SessionService,
    clear_csrf_cookie,
    clear_session_cookie,
    generate_token,
    hash_token,
    set_csrf_cookie,
    set_session_cookie,
)
from fastapi import Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")
requires_db = pytest.mark.requires_db


@pytest.fixture
async def db() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine = create_async_engine(normalize_database_url(TEST_DATABASE_URL or ""))
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.drop_all)
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session:
        user = User(
            email="student@urfu.ru",
            password_hash="hash",
            consent_at=datetime.now(UTC),
            consent_version="2026-11-25",
        )
        session.add(user)
        await session.commit()
        yield factory
    await engine.dispose()


async def _user(factory) -> User:
    async with factory() as session:
        return (await session.scalars(select(User))).one()


def test_token_is_random_and_hashed():
    first = generate_token()
    second = generate_token()

    assert first != second
    assert len(first) >= 32
    assert hash_token(first) != first.encode()
    assert len(hash_token(first)) == 32


@requires_db
async def test_create_stores_only_hash(db):
    user = await _user(db)
    async with db() as session:
        service = SessionService(session)
        raw_token, row = await service.create(user)
        await session.commit()
        assert row.csrf_token
        assert row.token_hash == hash_token(raw_token)
        assert raw_token.encode() not in row.token_hash
        delta = row.expires_at - row.created_at
        assert timedelta(days=6, hours=23) < delta <= timedelta(days=7)


@requires_db
async def test_find_and_resolve(db):
    user = await _user(db)
    async with db() as session:
        service = SessionService(session)
        raw_token, _row = await service.create(user)
        await session.commit()

        assert await service.find(raw_token) is not None
        assert await service.find("чужой") is None
        resolved = await service.resolve(raw_token)
        assert resolved is not None
        assert resolved[0].id == user.id


@requires_db
async def test_expired_session_is_rejected_and_cleaned(db):
    user = await _user(db)
    async with db() as session:
        service = SessionService(session)
        raw_token, row = await service.create(user)
        row.expires_at = datetime.now(UTC) - timedelta(seconds=1)
        await session.commit()

        assert await service.find(raw_token) is None
        assert await service.resolve(raw_token) is None
        assert await service.cleanup_expired() == 1
        assert (await session.scalars(select(UserSession))).all() == []


@requires_db
async def test_last_seen_is_throttled_to_five_minutes(db):
    user = await _user(db)
    async with db() as session:
        service = SessionService(session)
        raw_token, row = await service.create(user)
        start = datetime.now(UTC)
        row.last_seen_at = start
        await session.commit()

        await service.resolve(raw_token, now=start + timedelta(minutes=1))
        await session.refresh(row)
        assert row.last_seen_at == start

        await service.resolve(raw_token, now=start + timedelta(minutes=6))
        await session.refresh(row)
        assert row.last_seen_at == start + timedelta(minutes=6)


@requires_db
async def test_revoke_all_keeps_current_session(db):
    user = await _user(db)
    async with db() as session:
        service = SessionService(session)
        first_token, first_row = await service.create(user)
        await service.create(user)
        await service.create(user)
        await session.commit()

        removed = await service.revoke_all(user.id, except_session_id=first_row.id)
        assert removed == 2
        rows = (await session.scalars(select(UserSession))).all()
        assert [row.id for row in rows] == [first_row.id]
        assert await service.find(first_token) is not None


def test_cookie_flags_follow_settings():
    settings = get_settings().model_copy(update={"COOKIE_SECURE": True, "SESSION_TTL_DAYS": 7})
    response = Response()

    set_session_cookie(response, "raw", settings)
    set_csrf_cookie(response, "csrf", settings)

    headers = response.headers.getlist("set-cookie")
    session_cookie = next(header for header in headers if header.startswith("sa_session="))
    csrf_cookie = next(header for header in headers if header.startswith("csrf_token="))
    assert "HttpOnly" in session_cookie
    assert "SameSite=lax" in session_cookie
    assert "Secure" in session_cookie
    assert "Max-Age=604800" in session_cookie
    assert "HttpOnly" not in csrf_cookie

    cleared = Response()
    clear_session_cookie(cleared, settings)
    assert "sa_session=" in cleared.headers["set-cookie"]

    cleared_csrf = Response()
    clear_csrf_cookie(cleared_csrf, settings)
    csrf_header = cleared_csrf.headers["set-cookie"]
    assert csrf_header.startswith("csrf_token=")
    assert "Secure" in csrf_header
    assert "SameSite=lax" in csrf_header
    assert "HttpOnly" not in csrf_header
