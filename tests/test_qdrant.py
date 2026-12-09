"""Адаптер Qdrant: unit-тесты кэша существования и интеграционные (TEST_QDRANT_URL)."""

import os
from types import SimpleNamespace
from uuid import uuid4

import pytest
from app.rag import qdrant as qdrant_module
from app.rag.qdrant import (
    COLLECTION_EXISTS_CACHE_TTL,
    DENSE_VECTOR,
    SPARSE_VECTOR,
    CollectionSchemaMismatchError,
    DimensionMismatchError,
    QdrantIndex,
)
from qdrant_client.http import models as qmodels

TEST_QDRANT_URL = os.environ.get("TEST_QDRANT_URL")
requires_qdrant = pytest.mark.requires_qdrant

COLLECTION = "test_kb_chunks"


@pytest.fixture
async def index():
    instance = QdrantIndex(url=TEST_QDRANT_URL, collection=COLLECTION)
    await instance.recreate_collection()
    yield instance
    await instance.recreate_collection()
    await instance.close()


def _point(doc_key: str = "doc", vector: list[float] | None = None):
    return qmodels.PointStruct(
        id=str(uuid4()),
        vector={DENSE_VECTOR: vector or [0.1, 0.2, 0.3]},
        payload={"doc_key": doc_key, "text": "chunk"},
    )


@requires_qdrant
async def test_points_are_written_and_deleted(index: QdrantIndex):
    await index.ensure_collection(3)
    await index.upsert([_point("doc"), _point("doc"), _point("other")])

    assert await index.count_doc("doc") == 2
    assert await index.scroll_doc_keys() == {"doc", "other"}

    await index.delete_doc("doc")

    assert await index.count_doc("doc") == 0
    assert await index.scroll_doc_keys() == {"other"}


@requires_qdrant
async def test_dimension_mismatch_is_reported(index: QdrantIndex):
    await index.ensure_collection(3)

    with pytest.raises(DimensionMismatchError, match="--recreate-collection"):
        await index.ensure_collection(4)


@requires_qdrant
async def test_collection_has_sparse_schema(index: QdrantIndex):
    await index.ensure_collection(3, sparse=True)

    info = await index.client.get_collection(COLLECTION)

    sparse_vectors = info.config.params.sparse_vectors or {}
    assert SPARSE_VECTOR in sparse_vectors
    assert sparse_vectors[SPARSE_VECTOR].modifier == qmodels.Modifier.IDF


@requires_qdrant
async def test_missing_sparse_vector_requires_recreate(index: QdrantIndex):
    await index.ensure_collection(3)

    with pytest.raises(CollectionSchemaMismatchError, match="--recreate-collection"):
        await index.ensure_collection(3, sparse=True)


@requires_qdrant
async def test_recreate_collection_removes_points(index: QdrantIndex):
    await index.ensure_collection(3)
    await index.upsert([_point("doc")])

    await index.recreate_collection()
    await index.ensure_collection(3)

    assert await index.scroll_doc_keys() == set()


class _FakeClient:
    """Минимальный async-клиент Qdrant для unit-тестов кэша (п. 11)."""

    def __init__(self, exists=True):
        self.exists = exists
        self.exists_calls = 0
        self.query_calls = 0

    async def collection_exists(self, name):
        self.exists_calls += 1
        return self.exists

    async def query_points(self, **kwargs):
        self.query_calls += 1
        return SimpleNamespace(points=[])

    async def delete_collection(self, name):
        return None


class _Clock:
    """Управляемые `monotonic()` для проверки TTL."""

    def __init__(self):
        self.now = 1000.0

    def monotonic(self):
        return self.now


async def test_collection_exists_is_cached_within_ttl(monkeypatch):
    clock = _Clock()
    monkeypatch.setattr(qdrant_module, "monotonic", clock.monotonic)
    client = _FakeClient()
    index = QdrantIndex(client=client)

    await index.search([0.1], limit=5)
    await index.search([0.1], limit=5)

    assert client.exists_calls == 1
    assert client.query_calls == 2


async def test_collection_exists_cache_expires_after_ttl(monkeypatch):
    clock = _Clock()
    monkeypatch.setattr(qdrant_module, "monotonic", clock.monotonic)
    client = _FakeClient()
    index = QdrantIndex(client=client)

    await index.search([0.1], limit=5)
    clock.now += COLLECTION_EXISTS_CACHE_TTL + 1
    await index.search([0.1], limit=5)

    assert client.exists_calls == 2


async def test_recreate_collection_invalidates_cache(monkeypatch):
    clock = _Clock()
    monkeypatch.setattr(qdrant_module, "monotonic", clock.monotonic)
    client = _FakeClient()
    index = QdrantIndex(client=client)

    await index.search([0.1], limit=5)
    await index.recreate_collection()
    await index.search([0.1], limit=5)

    assert client.exists_calls == 3  # search → recreate → search (кэш сброшен)
