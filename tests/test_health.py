"""Health: схема ответа, семантика статусов, счётчики и qdrant без коллекции."""

import os
from datetime import UTC, datetime, timedelta

import httpx
import pytest
import respx
from app.api import health as health_module
from app.api.health import (
    KbStats,
    check_qdrant,
    kb_status,
    load_kb_stats,
    overall_status,
)
from app.db.base import Base
from app.db.models import KbDocument
from app.db.session import normalize_database_url
from app.main import create_app
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")
requires_db = pytest.mark.skipif(
    not TEST_DATABASE_URL, reason="TEST_DATABASE_URL не задан"
)

QDRANT_URL = "http://127.0.0.1:6333"


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(health_module, "check_db", _async_true)
    monkeypatch.setattr(health_module, "check_qdrant", _async_true)
    monkeypatch.setattr(
        health_module,
        "load_kb_stats",
        _stats_loader(KbStats(total=3, indexed=3, chunks=42, indexed_at=datetime.now(UTC))),
    )
    return TestClient(create_app())


@pytest.fixture(autouse=True)
def stub_probes(monkeypatch):
    """По умолчанию пробники не ходят в сеть: компоненты остаются `unknown`."""

    async def _probe():
        return ("unknown", "unknown")

    monkeypatch.setattr(health_module, "probe_components", _probe)


async def _async_true() -> bool:
    return True


async def _async_false() -> bool:
    return False


def _stats_loader(stats):
    async def _load():
        return stats

    return _load


def test_health_response_schema(client):
    response = client.get("/health")

    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"status", "version", "checked_at", "components"}
    assert set(body["components"]) == {"db", "qdrant", "embedding", "llm", "kb"}
    assert body["components"]["kb"] == {
        "status": "ok",
        "documents": 3,
        "chunks": 42,
        "indexed_at": body["components"]["kb"]["indexed_at"],
    }
    assert body["checked_at"].endswith("Z")
    assert body["status"] == "ok"
    assert body["components"]["llm"] == "unknown"
    assert body["components"]["embedding"] == "unknown"


@pytest.mark.parametrize(
    ("llm", "embedding", "expected"),
    [
        ("ok", "ok", "ok"),
        ("degraded", "ok", "degraded"),
        ("ok", "down", "degraded"),
        ("unknown", "unknown", "ok"),
    ],
)
def test_probe_statuses_affect_overall(monkeypatch, llm, embedding, expected):
    async def _probe():
        return (llm, embedding)

    monkeypatch.setattr(health_module, "probe_components", _probe)
    monkeypatch.setattr(health_module, "check_db", _async_true)
    monkeypatch.setattr(health_module, "check_qdrant", _async_true)
    monkeypatch.setattr(
        health_module, "load_kb_stats", _stats_loader(KbStats(total=1, indexed=1))
    )
    client = TestClient(create_app())

    body = client.get("/health").json()

    assert body["components"]["llm"] == llm
    assert body["components"]["embedding"] == embedding
    assert body["status"] == expected


def test_health_reports_timestamps_in_utc_z(client):
    response = client.get("/health")

    indexed_at = response.json()["components"]["kb"]["indexed_at"]
    assert indexed_at is None or indexed_at.endswith("Z")


def test_db_down_returns_503_and_down(monkeypatch):
    monkeypatch.setattr(health_module, "check_db", _async_false)
    monkeypatch.setattr(health_module, "check_qdrant", _async_true)
    client = TestClient(create_app())

    response = client.get("/health")

    assert response.status_code == 503
    assert response.json()["status"] == "down"
    assert response.json()["components"]["db"] == "down"


def test_qdrant_down_degrades(monkeypatch):
    monkeypatch.setattr(health_module, "check_db", _async_true)
    monkeypatch.setattr(health_module, "check_qdrant", _async_false)
    monkeypatch.setattr(
        health_module, "load_kb_stats", _stats_loader(KbStats(total=1, indexed=1))
    )
    client = TestClient(create_app())

    response = client.get("/health")

    assert response.status_code == 200
    assert response.json()["status"] == "degraded"
    assert response.json()["components"]["qdrant"] == "down"


def test_empty_corpus_is_degraded(monkeypatch):
    monkeypatch.setattr(health_module, "check_db", _async_true)
    monkeypatch.setattr(health_module, "check_qdrant", _async_true)
    monkeypatch.setattr(health_module, "load_kb_stats", _stats_loader(KbStats()))
    client = TestClient(create_app())

    response = client.get("/health")

    assert response.status_code == 200
    assert response.json()["status"] == "degraded"
    assert response.json()["components"]["kb"]["status"] == "empty"


@pytest.mark.parametrize(
    ("stats", "expected"),
    [
        (KbStats(total=2, indexed=1, failed=1), "degraded"),
        (KbStats(total=1, indexed=0, in_progress=1), "degraded"),
        (KbStats(total=2, indexed=0), "not_indexed"),
        (KbStats(total=0), "empty"),
        (KbStats(total=2, indexed=2), "ok"),
    ],
)
def test_kb_status_priority(stats, expected):
    assert kb_status(stats) == expected


def _status(**overrides) -> dict:
    base = {
        "db_ok": True,
        "qdrant_ok": True,
        "llm": "unknown",
        "embedding": "unknown",
        "kb": "ok",
    }
    base.update(overrides)
    return base


@pytest.mark.parametrize(
    ("kwargs", "expected"),
    [
        (_status(), "ok"),
        (_status(qdrant_ok=False), "degraded"),
        (_status(llm="down"), "degraded"),
        (_status(kb="empty"), "degraded"),
        (_status(db_ok=False), "down"),
        (
            _status(
                db_ok=False, qdrant_ok=False, llm="down", embedding="down", kb="degraded"
            ),
            "down",
        ),
    ],
)
def test_overall_status_combinations(kwargs, expected):
    assert overall_status(**kwargs) == expected


@respx.mock
async def test_qdrant_ok_without_collection(monkeypatch):
    monkeypatch.setenv("QDRANT_URL", QDRANT_URL)
    from app.core.config import get_settings

    get_settings.cache_clear()
    respx.get(f"{QDRANT_URL}/collections").mock(
        return_value=httpx.Response(200, json={"result": {"collections": []}})
    )

    assert await check_qdrant() is True


@respx.mock
async def test_qdrant_down_on_connection_error(monkeypatch):
    monkeypatch.setenv("QDRANT_URL", QDRANT_URL)
    from app.core.config import get_settings

    get_settings.cache_clear()
    respx.get(f"{QDRANT_URL}/collections").mock(
        side_effect=httpx.ConnectError("нет соединения")
    )

    assert await check_qdrant() is False


@requires_db
async def test_load_kb_stats_aggregates(monkeypatch):
    engine = create_async_engine(normalize_database_url(TEST_DATABASE_URL or ""))
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.drop_all)
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    indexed_at = datetime.now(UTC) - timedelta(minutes=5)
    async with factory() as session:
        session.add_all(
            [
                KbDocument(
                    doc_key="a",
                    file="a.md",
                    title="A",
                    material_type="book",
                    status="indexed",
                    source_sha256=b"x",
                    chunks_count=3,
                    indexed_at=indexed_at,
                ),
                KbDocument(
                    doc_key="b",
                    file="b.md",
                    title="B",
                    material_type="book",
                    status="indexed",
                    source_sha256=b"y",
                    chunks_count=2,
                    indexed_at=indexed_at,
                ),
                KbDocument(
                    doc_key="c",
                    file="c.md",
                    title="C",
                    material_type="book",
                    status="failed",
                    source_sha256=b"z",
                ),
            ]
        )
        await session.commit()

    monkeypatch.setattr(health_module, "get_sessionmaker", lambda: factory)
    stats = await load_kb_stats()
    await engine.dispose()

    assert stats is not None
    assert stats.total == 3
    assert stats.indexed == 2
    assert stats.chunks == 5
    assert stats.failed == 1
    assert stats.indexed_at is not None
    assert kb_status(stats) == "degraded"


@requires_db
async def test_db_probe_with_real_database(monkeypatch):
    engine = create_async_engine(normalize_database_url(TEST_DATABASE_URL or ""))
    async with engine.connect() as connection:
        assert (await connection.execute(text("SELECT 1"))).scalar() == 1
    await engine.dispose()
