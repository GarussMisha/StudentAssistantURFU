"""Retrieval по базе знаний: эмбеддинг вопроса и поиск в векторном индексе.

Контракт — `docs/research/05-rag-answering.md` FR-2: top-k и абсолютный порог
из настроек, только косинусная близость, payload без чтения `md/` в рантайме.
"""

from dataclasses import dataclass
from time import perf_counter
from typing import Any, Protocol

import structlog

from app.core.config import Settings, get_settings
from app.rag.qdrant import QdrantIndex

logger = structlog.get_logger(__name__)


class QueryEmbedder(Protocol):
    """Минимальный контракт клиента эмбеддингов для поиска."""

    async def embed_query(self, text: str) -> list[float]: ...


class RetrievalError(Exception):
    """Поиск по индексу недоступен (сеть, таймаут, ошибка Qdrant)."""


@dataclass(frozen=True)
class RetrievedChunk:
    """Фрагмент выдачи retrieval с полями payload."""

    chunk_id: str
    score: float
    doc_key: str
    document_title: str
    material_type: str
    heading_path: str
    chunk_index: int
    text: str
    source_file: str = ""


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


class RetrievalService:
    """Поиск фрагментов по вопросу с порогом и лимитом из настроек."""

    def __init__(
        self,
        *,
        embedder: QueryEmbedder,
        index: QdrantIndex,
        settings: Settings | None = None,
    ) -> None:
        self.embedder = embedder
        self.index = index
        self.settings = settings or get_settings()

    async def search(self, question: str) -> list[RetrievedChunk]:
        """Вернуть фрагменты не ниже порога, упорядоченные по score."""
        started = perf_counter()
        vector = await self.embedder.embed_query(question)
        try:
            points = await self.index.search(
                vector,
                limit=self.settings.RETRIEVAL_TOP_K,
                score_threshold=self.settings.RETRIEVAL_SCORE_THRESHOLD,
            )
        except Exception as exc:  # noqa: BLE001 — индекс недоступен целиком
            raise RetrievalError("поиск по индексу недоступен") from exc

        chunks = [
            _to_chunk(point)
            for point in points
            if point.payload and point.payload.get("text")
        ]
        chunks.sort(key=lambda chunk: chunk.score, reverse=True)
        duration_ms = int((perf_counter() - started) * 1000)
        logger.info(
            "rag_retrieval",
            chunks=len(chunks),
            top_score=chunks[0].score if chunks else None,
            duration_ms=duration_ms,
        )
        return chunks
