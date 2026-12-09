"""Адаптер коллекции Qdrant: создание, upsert, удаление, прокрутка, поиск.

Коллекция `kb_chunks`: именованный dense-вектор `dense` (`Cosine`, размерность из
первого вектора), именованный sparse-вектор `sparse` (BM25, `modifier=idf`) и
`on_disk_payload=true` (04 FR-8, FR-9; гибридный поиск — add-hybrid-search).
"""

from collections.abc import Iterable, Sequence
from time import monotonic
from typing import Any

from qdrant_client import AsyncQdrantClient
from qdrant_client.http import models as qmodels

from app.core.config import get_settings

DEFAULT_COLLECTION = "kb_chunks"
DENSE_VECTOR = "dense"
SPARSE_VECTOR = "sparse"

# Кэш существования коллекции для search-пути: короткий TTL ограничивает окно
# устаревания после пересоздания коллекции ingest-ом (review-action-plan, п. 11).
# Ingest-пути кэш не используют — там важна точность, а не round-trip.
COLLECTION_EXISTS_CACHE_TTL = 30.0

# Лимит тела запроса Qdrant по умолчанию — 32 MB; точка с вектором 1024 измерения
# занимает ~25 KB JSON, поэтому батчи режем с запасом до 8 MB (крупные документы
# иначе не проходят: например, 1500+ чанков одним upsert дают >32 MB).
MAX_UPSERT_BATCH_BYTES = 8 * 1024 * 1024
_FLOAT_JSON_BYTES = 24  # худший случай длины float в JSON (repr + разделитель)


class DimensionMismatchError(Exception):
    """Размерность dense-вектора не совпадает с существующей коллекцией (код 2)."""


class CollectionSchemaMismatchError(DimensionMismatchError):
    """Коллекция не имеет нужной схемы dense+sparse (код 2)."""


def _point_bytes(point: qmodels.PointStruct) -> int:
    """Оценка размера точки в JSON: вектор (~24 байта на float) + payload + id."""
    vector = point.vector
    if isinstance(vector, dict):
        floats = 0
        for values in vector.values():
            if isinstance(values, qmodels.SparseVector):
                floats += 2 * len(values.indices)  # индекс и вес
            elif isinstance(values, Sequence):
                floats += len(values)
    elif isinstance(vector, Sequence):
        floats = len(vector)
    else:
        floats = 0
    payload_bytes = sum(len(str(value)) for value in (point.payload or {}).values())
    return _FLOAT_JSON_BYTES * floats + payload_bytes + len(str(point.id)) + 64


class QdrantIndex:
    """Тонкая обёртка над async-клиентом Qdrant."""

    def __init__(
        self,
        *,
        url: str | None = None,
        collection: str | None = None,
        client: AsyncQdrantClient | None = None,
    ) -> None:
        settings = get_settings()
        self.url = url or settings.QDRANT_URL
        self.collection = collection or settings.QDRANT_COLLECTION or DEFAULT_COLLECTION
        self._client = client
        self._owns_client = client is None
        self._exists_cache: tuple[bool, float] | None = None

    @property
    def client(self) -> AsyncQdrantClient:
        if self._client is None:
            self._client = AsyncQdrantClient(url=self.url)
        return self._client

    async def close(self) -> None:
        if self._client is not None and self._owns_client:
            await self._client.close()

    async def _collection_exists_cached(self) -> bool:
        """Существование коллекции с коротким TTL — только для поиска (п. 11)."""
        cached = self._exists_cache
        now = monotonic()
        if cached is not None and now - cached[1] < COLLECTION_EXISTS_CACHE_TTL:
            return cached[0]
        exists = await self.client.collection_exists(self.collection)
        self._exists_cache = (exists, now)
        return exists

    async def collection_dimension(self) -> int | None:
        """Размерность dense-вектора существующей коллекции или `None`."""
        if not await self.client.collection_exists(self.collection):
            return None
        info = await self.client.get_collection(self.collection)
        vectors = info.config.params.vectors
        if isinstance(vectors, dict):
            dense = vectors.get(DENSE_VECTOR)
            if dense is None:
                return None
            return int(dense.size)
        return int(vectors.size)  # type: ignore[union-attr]

    async def ensure_collection(self, vector_size: int, *, sparse: bool = False) -> None:
        """Создать коллекцию или проверить схему dense (+ sparse) векторов."""
        self._exists_cache = None
        if not await self.client.collection_exists(self.collection):
            sparse_config = (
                {
                    SPARSE_VECTOR: qmodels.SparseVectorParams(
                        modifier=qmodels.Modifier.IDF,
                    )
                }
                if sparse
                else None
            )
            await self.client.create_collection(
                collection_name=self.collection,
                vectors_config={
                    DENSE_VECTOR: qmodels.VectorParams(
                        size=vector_size, distance=qmodels.Distance.COSINE
                    )
                },
                sparse_vectors_config=sparse_config,
                on_disk_payload=True,
            )
            return

        info = await self.client.get_collection(self.collection)
        vectors = info.config.params.vectors
        dense = vectors.get(DENSE_VECTOR) if isinstance(vectors, dict) else None
        if dense is None:
            raise CollectionSchemaMismatchError(
                f"коллекция {self.collection} создана без именованного вектора "
                f"{DENSE_VECTOR!r}: пересоздайте коллекцию флагом --recreate-collection"
            )
        if int(dense.size) != vector_size:
            raise DimensionMismatchError(
                f"размерность коллекции {self.collection} ({dense.size}) не совпадает "
                f"с размерностью нового вектора ({vector_size}): сменилась модель "
                "эмбеддингов, пересоздайте коллекцию флагом --recreate-collection"
            )
        if sparse:
            sparse_vectors = info.config.params.sparse_vectors or {}
            if SPARSE_VECTOR not in sparse_vectors:
                raise CollectionSchemaMismatchError(
                    f"коллекция {self.collection} создана без sparse-вектора "
                    f"{SPARSE_VECTOR!r}: пересоздайте коллекцию флагом "
                    "--recreate-collection"
                )

    async def recreate_collection(self) -> None:
        """Удалить коллекцию (если есть); создастся при первом upsert."""
        self._exists_cache = None
        if await self.client.collection_exists(self.collection):
            await self.client.delete_collection(self.collection)

    async def upsert(self, points: Iterable[qmodels.PointStruct]) -> None:
        """Upsert батчами по оценке размера JSON (лимит Qdrant — 32 MB на запрос)."""
        batch: list[qmodels.PointStruct] = []
        batch_bytes = 0
        for point in points:
            size = _point_bytes(point)
            if batch and batch_bytes + size > MAX_UPSERT_BATCH_BYTES:
                await self._upsert_batch(batch)
                batch, batch_bytes = [], 0
            batch.append(point)
            batch_bytes += size
        if batch:
            await self._upsert_batch(batch)

    async def _upsert_batch(self, batch: Sequence[qmodels.PointStruct]) -> None:
        await self.client.upsert(collection_name=self.collection, points=list(batch), wait=True)

    async def delete_doc(self, doc_key: str) -> None:
        if not await self.client.collection_exists(self.collection):
            return
        await self.client.delete(
            collection_name=self.collection,
            points_selector=qmodels.FilterSelector(filter=self._doc_filter(doc_key)),
            wait=True,
        )

    async def scroll_doc_keys(self) -> set[str]:
        """Все `doc_key`, встречающиеся в индексе."""
        if not await self.client.collection_exists(self.collection):
            return set()
        keys: set[str] = set()
        offset: Any = None
        while True:
            points, offset = await self.client.scroll(
                collection_name=self.collection,
                limit=256,
                offset=offset,
                with_payload=["doc_key"],
                with_vectors=False,
            )
            for point in points:
                payload = point.payload or {}
                if payload.get("doc_key"):
                    keys.add(str(payload["doc_key"]))
            if offset is None:
                return keys

    async def search(
        self,
        vector: Sequence[float],
        *,
        limit: int,
        score_threshold: float | None = None,
    ) -> list[qmodels.ScoredPoint]:
        """Dense-поиск; отсутствие коллекции даёт пустую выдачу."""
        if not await self._collection_exists_cached():
            return []
        result = await self.client.query_points(
            collection_name=self.collection,
            query=list(vector),
            using=DENSE_VECTOR,
            limit=limit,
            score_threshold=score_threshold,
            with_payload=True,
            with_vectors=False,
        )
        return list(result.points)

    async def search_sparse(
        self,
        vector: qmodels.SparseVector,
        *,
        limit: int,
    ) -> list[qmodels.ScoredPoint]:
        """Sparse (BM25)-поиск; порог не применяется."""
        if not await self._collection_exists_cached():
            return []
        result = await self.client.query_points(
            collection_name=self.collection,
            query=vector,
            using=SPARSE_VECTOR,
            limit=limit,
            with_payload=True,
            with_vectors=False,
        )
        return list(result.points)

    async def count_doc(self, doc_key: str) -> int:
        if not await self.client.collection_exists(self.collection):
            return 0
        result = await self.client.count(
            collection_name=self.collection,
            count_filter=self._doc_filter(doc_key),
            exact=True,
        )
        return int(result.count)

    @staticmethod
    def _doc_filter(doc_key: str) -> qmodels.Filter:
        return qmodels.Filter(
            must=[qmodels.FieldCondition(key="doc_key", match=qmodels.MatchValue(value=doc_key))]
        )
