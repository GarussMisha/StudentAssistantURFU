"""Гибридный retrieval по базе знаний: dense-поиск + sparse BM25 и слияние RRF.

Контракт — `openspec/specs/rag-answering/spec.md` («Поиск по базе знаний»):
dense-кандидаты ограничены `RETRIEVAL_DENSE_CANDIDATES` и абсолютным порогом
`RETRIEVAL_SCORE_THRESHOLD`, sparse-кандидаты — `RETRIEVAL_SPARSE_CANDIDATES`;
выдачи сливаются взаимным ранговым слиянием, итог — `RETRIEVAL_TOP_K`.

Порог остаётся dense-семантикой: кандидат ниже порога в контекст не попадает,
поэтому честный отказ на нерелевантные вопросы не меняется. Сбой эмбеддингов
вопроса или индекса — единый `RetrievalError` (review-action-plan, п. 10).
"""

from dataclasses import dataclass, replace
from time import perf_counter
from typing import Any, Protocol

import structlog
from qdrant_client.http import models as qmodels

from app.core.config import Settings, get_settings
from app.rag.embeddings import EmbeddingError
from app.rag.qdrant import QdrantIndex
from app.rag.sparse import FastEmbedSparseEmbedder, SparseEmbedder

logger = structlog.get_logger(__name__)

# Константа RRF из практики поиска: сглаживает вклад первых мест.
RRF_K = 60


class QueryEmbedder(Protocol):
    """Минимальный контракт клиента эмбеддингов для поиска."""

    async def embed_query(self, text: str) -> list[float]: ...


class RetrievalError(Exception):
    """Поиск по индексу недоступен (сеть, таймаут, ошибка Qdrant)."""


@dataclass(frozen=True)
class RetrievedChunk:
    """Фрагмент выдачи retrieval с полями payload.

    `score` — dense-близость (абсолютная, сравнима с порогом);
    `rank_score` — итоговый ранг RRF, по нему упорядочена выдача.
    """

    chunk_id: str
    score: float
    doc_key: str
    document_title: str
    material_type: str
    heading_path: str
    chunk_index: int
    text: str
    source_file: str = ""
    rank_score: float = 0.0


def _to_chunk(point: Any) -> RetrievedChunk:
    payload = point.payload or {}
    return RetrievedChunk(
        chunk_id=str(point.id),
        score=float(point.score),
        doc_key=str(payload.get("doc_key", "")),
        document_title=str(payload.get("document_title", "")),
        material_type=str(payload.get("material_type", "")),
        heading_path=str(payload.get("heading_path", "")),
        chunk_index=int(payload.get("chunk_index", 0) or 0),
        text=str(payload.get("text", "")),
        source_file=str(payload.get("source_file", "")),
    )


def _rank(ids: list[str]) -> dict[str, int]:
    """Позиции (с единицы) в списке выдачи без повторов."""
    ranks: dict[str, int] = {}
    for position, chunk_id in enumerate(ids, start=1):
        ranks.setdefault(chunk_id, position)
    return ranks


class RetrievalService:
    """Гибридный поиск фрагментов с dense-порогом и лимитами из настроек."""

    def __init__(
        self,
        *,
        embedder: QueryEmbedder,
        index: QdrantIndex,
        settings: Settings | None = None,
        sparse_embedder: SparseEmbedder | None = None,
    ) -> None:
        self.embedder = embedder
        self.index = index
        self.settings = settings or get_settings()
        self.sparse_embedder = sparse_embedder

    def _sparse(self) -> SparseEmbedder:
        if self.sparse_embedder is None:
            self.sparse_embedder = FastEmbedSparseEmbedder(self.settings)
        return self.sparse_embedder

    async def _sparse_points(self, question: str) -> list[qmodels.ScoredPoint]:
        vector = await self._sparse().embed_query(question)
        return await self.index.search_sparse(
            vector,
            limit=self.settings.RETRIEVAL_SPARSE_CANDIDATES,
        )

    async def search(self, question: str) -> list[RetrievedChunk]:
        """Вернуть до `RETRIEVAL_TOP_K` фрагментов, прошедших dense-порог."""
        started = perf_counter()
        try:
            vector = await self.embedder.embed_query(question)
        except EmbeddingError as exc:
            raise RetrievalError("эмбеддинги недоступны") from exc
        try:
            points = await self.index.search(
                vector,
                limit=self.settings.RETRIEVAL_DENSE_CANDIDATES,
                score_threshold=self.settings.RETRIEVAL_SCORE_THRESHOLD,
            )
        except Exception as exc:  # индекс недоступен целиком
            raise RetrievalError("поиск по индексу недоступен") from exc

        dense = [point for point in points if point.payload and point.payload.get("text")]
        dense.sort(key=lambda point: point.score, reverse=True)
        if not dense:
            logger.info(
                "rag_retrieval",
                chunks=0,
                dense_candidates=0,
                sparse_candidates=0,
                hybrid=self.settings.HYBRID_ENABLED,
                top_score=None,
                duration_ms=int((perf_counter() - started) * 1000),
            )
            return []

        sparse: list[qmodels.ScoredPoint] = []
        if self.settings.HYBRID_ENABLED:
            try:
                sparse = await self._sparse_points(question)
                sparse.sort(key=lambda point: point.score, reverse=True)
            except Exception as exc:  # noqa: BLE001 — доступность важнее полноты
                logger.warning("rag_sparse_unavailable", error=type(exc).__name__)

        dense_ranks = _rank([str(point.id) for point in dense])
        sparse_ranks = _rank([str(point.id) for point in sparse])

        chunks: list[RetrievedChunk] = []
        for point in dense:
            chunk = _to_chunk(point)
            dense_rank = dense_ranks[chunk.chunk_id]
            rank_score = 1.0 / (RRF_K + dense_rank)
            sparse_rank = sparse_ranks.get(chunk.chunk_id)
            if sparse_rank is not None:
                rank_score += 1.0 / (RRF_K + sparse_rank)
            chunks.append(replace(chunk, rank_score=rank_score))

        chunks.sort(key=lambda chunk: (chunk.rank_score, chunk.score), reverse=True)
        chunks = chunks[: self.settings.RETRIEVAL_TOP_K]
        duration_ms = int((perf_counter() - started) * 1000)
        logger.info(
            "rag_retrieval",
            chunks=len(chunks),
            dense_candidates=len(dense),
            sparse_candidates=len(sparse),
            hybrid=self.settings.HYBRID_ENABLED,
            top_score=max((chunk.score for chunk in chunks), default=None),
            duration_ms=duration_ms,
        )
        return chunks
