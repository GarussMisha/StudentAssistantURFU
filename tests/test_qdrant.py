"""Адаптер Qdrant (интеграционные тесты — при заданном TEST_QDRANT_URL)."""

import os
from uuid import uuid4

import pytest
from app.rag.qdrant import (
    DENSE_VECTOR,
    SPARSE_VECTOR,
    CollectionSchemaMismatchError,
    DimensionMismatchError,
    QdrantIndex,
)
from qdrant_client.http import models as qmodels

TEST_QDRANT_URL = os.environ.get("TEST_QDRANT_URL")
requires_qdrant = pytest.mark.skipif(not TEST_QDRANT_URL, reason="TEST_QDRANT_URL не задан")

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
