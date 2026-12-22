"""Сборка RAG-сервиса ответа из настроек для HTTP и CLI.

HTTP-приложение переиспользует один сервис на процесс: ленивый синглтон
`get_rag_service()` (по образцу `get_scheduler()`), клиенты httpx/Qdrant/openai
и веса sparse-модели не пересоздаются на каждый запрос и закрываются в
`shutdown_rag_service()` при остановке приложения (lifespan).

CLI и eval остаются на `build_rag_service()` — свежие ресурсы на один прогон
и закрытие после него: процесс одноразовый, синглтон там не нужен.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import structlog

from app.core.config import Settings, get_settings
from app.rag.answer import RagService
from app.rag.embeddings import EmbeddingClient
from app.rag.llm import LangChainLLM
from app.rag.qdrant import QdrantIndex
from app.rag.retrieval import RetrievalService
from app.rag.sparse import FastEmbedSparseEmbedder

logger = structlog.get_logger(__name__)

_rag: tuple[RagService, EmbeddingClient, QdrantIndex, LangChainLLM] | None = None


def _build(
    settings: Settings,
) -> tuple[RagService, EmbeddingClient, QdrantIndex, LangChainLLM]:
    """Собрать сервис и сетевые ресурсы, которые надо закрыть при остановке."""
    embedder = EmbeddingClient(settings)
    index = QdrantIndex(url=settings.QDRANT_URL, collection=settings.QDRANT_COLLECTION)
    # Sparse-эмбеддер общий: веса BM25-модели грузятся один раз на процесс,
    # а не на каждый поиск (review-action-plan, п. 11).
    sparse = FastEmbedSparseEmbedder(settings)
    llm = LangChainLLM(settings)
    service = RagService(
        retrieval=RetrievalService(
            embedder=embedder, index=index, settings=settings, sparse_embedder=sparse
        ),
        llm=llm,
        settings=settings,
    )
    return service, embedder, index, llm


async def _close(
    embedder: EmbeddingClient, index: QdrantIndex, llm: LangChainLLM
) -> None:
    try:
        await embedder.aclose()
    finally:
        try:
            await index.close()
        finally:
            await llm.aclose()


def get_rag_service(settings: Settings | None = None) -> RagService:
    """Синглтон процесса: ресурсы создаются один раз и живут до shutdown.

    Настройки первого вызова фиксируются; в процессе они и так едины
    (`get_settings()` под `lru_cache`).
    """
    global _rag
    if _rag is None:
        _rag = _build(settings or get_settings())
    return _rag[0]


async def shutdown_rag_service() -> None:
    """Закрыть сетевые клиенты синглтона и сбросить его (lifespan, тесты)."""
    global _rag
    if _rag is None:
        return
    _, embedder, index, llm = _rag
    _rag = None
    try:
        await _close(embedder, index, llm)
    except Exception:
        # Ошибка закрытия не должна обрывать остальную уборку lifespan.
        logger.exception("rag_shutdown_error")


@asynccontextmanager
async def build_rag_service(settings: Settings | None = None) -> AsyncIterator[RagService]:
    """Создать сервис со свежими ресурсами и освободить их после работы."""
    settings = settings or get_settings()
    service, embedder, index, llm = _build(settings)
    try:
        yield service
    finally:
        await _close(embedder, index, llm)
