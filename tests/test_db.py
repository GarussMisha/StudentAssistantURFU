"""Модели БД и подключение (интеграционные тесты — при заданном TEST_DATABASE_URL)."""

import os
from collections.abc import AsyncIterator

import pytest
from app.db.base import Base
from app.db.models import KbDocument
from app.db.session import normalize_database_url
from sqlalchemy import text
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


@requires_db
async def test_connection_with_test_database(session: AsyncSession):
    assert (await session.execute(text("SELECT 1"))).scalar() == 1


@requires_db
async def test_indexed_without_source_hash_is_rejected(session: AsyncSession):
    session.add(
        KbDocument(
            doc_key="doc",
            file="doc.md",
            title="Doc",
            material_type="book",
            status="indexed",
            source_sha256=None,
        )
    )

    with pytest.raises(IntegrityError):
        await session.commit()


@requires_db
async def test_pending_row_is_created_without_source(session: AsyncSession):
    session.add(
        KbDocument(
            doc_key="pending_doc",
            file="pending_doc.md",
            title="Pending",
            material_type="article",
        )
    )
    await session.commit()

    row = await session.get(KbDocument, 1)
    assert row is not None
    assert row.status == "pending"
    assert row.source_sha256 is None
    assert row.chunks_count == 0
