"""Батчинг upsert в Qdrant по оценке размера JSON (юнит-тесты, без TEST_QDRANT_URL).

Регресс: крупный документ (>1400 чанков × 1024 измерения) одним запросом
превышал лимит тела запроса Qdrant по умолчанию (32 MB) и получал HTTP 400.
"""

from uuid import uuid4

from app.rag.qdrant import (
    _FLOAT_JSON_BYTES,
    MAX_UPSERT_BATCH_BYTES,
    QdrantIndex,
    _point_bytes,
)
from qdrant_client.http import models as qmodels


class RecordingClient:
    """Стаб AsyncQdrantClient.upsert: запоминает батчи без сети."""

    def __init__(self) -> None:
        self.batches: list[list[qmodels.PointStruct]] = []

    async def upsert(self, *, collection_name: str, points, wait: bool) -> None:
        self.batches.append(list(points))


def _point(dim: int = 1024, text_chars: int = 3000) -> qmodels.PointStruct:
    return qmodels.PointStruct(
        id=str(uuid4()),
        vector=[0.01] * dim,
        payload={"doc_key": "doc", "text": "x" * text_chars},
    )


def _index(client: RecordingClient) -> QdrantIndex:
    return QdrantIndex(url="http://unused", collection="c", client=client)


async def test_small_input_is_single_batch():
    client = RecordingClient()

    await _index(client).upsert([_point(dim=3), _point(dim=3)])

    assert len(client.batches) == 1
    assert len(client.batches[0]) == 2


async def test_empty_input_makes_no_request():
    client = RecordingClient()

    await _index(client).upsert([])

    assert client.batches == []


async def test_large_documents_are_split_within_limit():
    points = [_point() for _ in range(650)]  # ~27 KB на точку → несколько батчей
    client = RecordingClient()

    await _index(client).upsert(points)

    assert len(client.batches) > 1
    flattened = [point for batch in client.batches for point in batch]
    assert flattened == points  # состав и порядок сохранены
    for batch in client.batches:
        size = sum(_point_bytes(point) for point in batch)
        assert size <= MAX_UPSERT_BATCH_BYTES


async def test_oversized_point_goes_alone():
    huge = _point(text_chars=MAX_UPSERT_BATCH_BYTES + 1)  # больше всего лимита
    small = _point(dim=3)
    client = RecordingClient()

    await _index(client).upsert([small, huge, small])

    assert [len(batch) for batch in client.batches] == [1, 1, 1]


def test_point_bytes_counts_sparse_vector_entries():
    payload = {"doc_key": "doc", "text": "x"}
    dense_only = qmodels.PointStruct(
        id=str(uuid4()), vector={"dense": [0.1, 0.2, 0.3]}, payload=payload
    )
    with_sparse = qmodels.PointStruct(
        id=dense_only.id,
        vector={
            "dense": [0.1, 0.2, 0.3],
            "sparse": qmodels.SparseVector(indices=[1, 2, 3], values=[1.0, 0.5, 0.25]),
        },
        payload=payload,
    )

    assert _point_bytes(with_sparse) - _point_bytes(dense_only) == 2 * 3 * _FLOAT_JSON_BYTES
