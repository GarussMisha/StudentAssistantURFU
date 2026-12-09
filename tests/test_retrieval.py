"""Retrieval: dense-порог, top-k, RRF-слияние и пустая коллекция."""

import os
from types import SimpleNamespace

import pytest
from app.core.config import get_settings
from app.rag.embeddings import EmbeddingError
from app.rag.qdrant import DENSE_VECTOR, QdrantIndex
from app.rag.retrieval import RetrievalError, RetrievalService
from qdrant_client.http import models as qmodels

TEST_QDRANT_URL = os.environ.get("TEST_QDRANT_URL")
requires_qdrant = pytest.mark.requires_qdrant

COLLECTION = "test_retrieval_chunks"


class FakeEmbedder:
    def __init__(self, vector=None, error=None):
        self.vector = vector or [0.1, 0.2, 0.3]
        self.error = error
        self.calls = []

    async def embed_query(self, text):
        self.calls.append(text)
        if self.error:
            raise self.error
        return self.vector


class FakeSparseEmbedder:
    def __init__(self, vector=None, error=None):
        self.vector = vector or qmodels.SparseVector(indices=[1, 2], values=[1.0, 1.0])
        self.error = error
        self.calls = []

    async def embed_query(self, text):
        self.calls.append(text)
        if self.error:
            raise self.error
        return self.vector

    async def embed_documents(self, texts):
        return [self.vector for _ in texts]


class FakeIndex:
    def __init__(self, points=None, error=None, sparse_points=None, sparse_error=None):
        self.points = points or []
        self.error = error
        self.sparse_points = sparse_points or []
        self.sparse_error = sparse_error
        self.calls = []
        self.sparse_calls = []

    async def search(self, vector, *, limit, score_threshold):
        self.calls.append({"vector": vector, "limit": limit, "score_threshold": score_threshold})
        if self.error:
            raise self.error
        return self.points

    async def search_sparse(self, vector, *, limit):
        self.sparse_calls.append({"vector": vector, "limit": limit})
        if self.sparse_error:
            raise self.sparse_error
        return self.sparse_points


def _point(chunk_id, score, text="текст", **payload):
    base = {
        "doc_key": "doc",
        "document_title": "Документ",
        "material_type": "book",
        "heading_path": "Документ > Раздел",
        "chunk_index": 1,
        "text": text,
        "source_file": "doc.md",
    }
    base.update(payload)
    return SimpleNamespace(id=chunk_id, score=score, payload=base)


def _service(index, embedder=None, sparse_embedder=None, **overrides):
    settings = get_settings().model_copy(update=overrides)
    return RetrievalService(
        embedder=embedder or FakeEmbedder(),
        index=index,
        settings=settings,
        sparse_embedder=sparse_embedder or FakeSparseEmbedder(),
    )


async def test_search_maps_payload_and_sorts_by_score():
    points = [_point("a", 0.7), _point("b", 0.9), _point("c", 0.8)]
    index = FakeIndex(points)

    chunks = await _service(index).search("вопрос")

    assert [chunk.chunk_id for chunk in chunks] == ["b", "c", "a"]
    assert chunks[0].doc_key == "doc"
    assert chunks[0].document_title == "Документ"
    assert chunks[0].material_type == "book"
    assert chunks[0].heading_path == "Документ > Раздел"
    assert chunks[0].chunk_index == 1
    assert chunks[0].source_file == "doc.md"


async def test_search_uses_dense_limit_and_threshold_from_settings():
    index = FakeIndex()

    await _service(
        index,
        RETRIEVAL_DENSE_CANDIDATES=5,
        RETRIEVAL_SCORE_THRESHOLD=0.5,
    ).search("вопрос")

    assert index.calls[0]["limit"] == 5
    assert index.calls[0]["score_threshold"] == 0.5


async def test_search_passes_question_through_query_embedder():
    embedder = FakeEmbedder()

    await _service(FakeIndex(), embedder=embedder).search("как составить ТЗ?")

    assert embedder.calls == ["как составить ТЗ?"]


async def test_empty_result_returns_empty_list():
    chunks = await _service(FakeIndex()).search("вопрос")

    assert chunks == []


async def test_points_without_text_are_skipped():
    points = [_point("a", 0.9, text=""), _point("b", 0.8)]

    chunks = await _service(FakeIndex(points)).search("вопрос")

    assert [chunk.chunk_id for chunk in chunks] == ["b"]


async def test_sparse_boosts_chunk_from_lower_dense_rank():
    dense = [_point("a", 0.9), _point("b", 0.7)]
    sparse = [_point("b", 4.2)]
    index = FakeIndex(dense, sparse_points=sparse)

    chunks = await _service(index).search("паттерны идемпотентности")

    assert [chunk.chunk_id for chunk in chunks] == ["b", "a"]
    assert chunks[0].score == 0.7  # absolute dense-score сохранён
    assert chunks[0].rank_score > chunks[1].rank_score


async def test_sparse_only_chunks_do_not_pass_dense_threshold():
    dense = [_point("a", 0.9)]
    sparse = [_point("z", 9.9)]
    index = FakeIndex(dense, sparse_points=sparse)

    chunks = await _service(index).search("вопрос")

    assert [chunk.chunk_id for chunk in chunks] == ["a"]


async def test_empty_dense_skips_sparse_search():
    sparse_embedder = FakeSparseEmbedder()
    index = FakeIndex()

    chunks = await _service(index, sparse_embedder=sparse_embedder).search("вопрос")

    assert chunks == []
    assert sparse_embedder.calls == []
    assert index.sparse_calls == []


async def test_sparse_error_falls_back_to_dense_only(caplog):
    import logging

    index = FakeIndex([_point("a", 0.9)], sparse_error=RuntimeError("sparse down"))
    service = _service(index)

    with caplog.at_level(logging.WARNING):
        chunks = await service.search("вопрос")

    assert [chunk.chunk_id for chunk in chunks] == ["a"]
    assert any("rag_sparse_unavailable" in record.getMessage() for record in caplog.records)


async def test_sparse_search_uses_sparse_candidates_limit():
    index = FakeIndex([_point("a", 0.9)])

    await _service(index, RETRIEVAL_SPARSE_CANDIDATES=7).search("вопрос")

    assert index.sparse_calls[0]["limit"] == 7


async def test_hybrid_disabled_skips_sparse():
    index = FakeIndex([_point("a", 0.9)])

    await _service(index, HYBRID_ENABLED=False).search("вопрос")

    assert index.sparse_calls == []


async def test_logs_counts_without_question(caplog):
    import logging

    service = _service(FakeIndex([_point("a", 0.9)]))

    with caplog.at_level(logging.INFO):
        await service.search("УНИКАЛЬНЫЙ_ВОПРОС_777")

    assert "УНИКАЛЬНЫЙ_ВОПРОС_777" not in caplog.text
    assert any("rag_retrieval" in record.getMessage() for record in caplog.records)


async def test_index_error_becomes_retrieval_error():
    service = _service(FakeIndex(error=RuntimeError("qdrant down")))

    with pytest.raises(RetrievalError):
        await service.search("вопрос")


async def test_embedding_error_becomes_retrieval_error():
    """Сбой эмбеддингов вопроса — единый RetrievalError из search() (п. 10)."""
    service = _service(FakeIndex(), embedder=FakeEmbedder(error=EmbeddingError("нет эмбеддингов")))

    with pytest.raises(RetrievalError):
        await service.search("вопрос")


class FakeQdrantClient:
    def __init__(self, exists=True, points=None):
        self.exists = exists
        self.points = points or []
        self.query_calls = []

    async def collection_exists(self, name):
        return self.exists

    async def query_points(self, **kwargs):
        self.query_calls.append(kwargs)
        return SimpleNamespace(points=self.points)


async def test_index_search_passes_options():
    point = _point("a", 0.9)
    client = FakeQdrantClient(points=[point])
    index = QdrantIndex(url="http://unused", collection="c", client=client)

    result = await index.search([0.1, 0.2], limit=4, score_threshold=0.65)

    assert result == [point]
    assert client.query_calls[0]["limit"] == 4
    assert client.query_calls[0]["score_threshold"] == 0.65
    assert client.query_calls[0]["using"] == DENSE_VECTOR
    assert client.query_calls[0]["with_payload"] is True
    assert client.query_calls[0]["with_vectors"] is False


async def test_index_sparse_search_passes_options():
    point = _point("a", 4.2)
    client = FakeQdrantClient(points=[point])
    index = QdrantIndex(url="http://unused", collection="c", client=client)
    vector = qmodels.SparseVector(indices=[1, 2], values=[1.0, 1.0])

    result = await index.search_sparse(vector, limit=6)

    assert result == [point]
    assert client.query_calls[0]["limit"] == 6
    assert client.query_calls[0]["using"] == "sparse"
    assert client.query_calls[0]["query"] is vector
    assert "score_threshold" not in client.query_calls[0]


async def test_index_search_without_collection_skips_query():
    client = FakeQdrantClient(exists=False)
    index = QdrantIndex(url="http://unused", collection="c", client=client)

    assert await index.search([0.1], limit=4, score_threshold=0.65) == []
    assert client.query_calls == []


@pytest.fixture
async def real_index():
    instance = QdrantIndex(url=TEST_QDRANT_URL, collection=COLLECTION)
    await instance.recreate_collection()
    await instance.ensure_collection(3)
    yield instance
    await instance.recreate_collection()
    await instance.close()


@requires_qdrant
async def test_search_real_collection(real_index):
    await real_index.upsert(
        [
            qmodels.PointStruct(
                id="11111111-1111-1111-1111-111111111111",
                vector={DENSE_VECTOR: [1.0, 0.0, 0.0]},
                payload={"doc_key": "doc1", "text": "релевантный"},
            ),
            qmodels.PointStruct(
                id="22222222-2222-2222-2222-222222222222",
                vector={DENSE_VECTOR: [0.0, 1.0, 0.0]},
                payload={"doc_key": "doc2", "text": "нерелевантный"},
            ),
        ]
    )
    service = _service(
        real_index,
        embedder=FakeEmbedder([1.0, 0.0, 0.0]),
        RETRIEVAL_TOP_K=10,
        RETRIEVAL_SCORE_THRESHOLD=0.65,
    )

    chunks = await service.search("вопрос")

    assert [chunk.doc_key for chunk in chunks] == ["doc1"]
