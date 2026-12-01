"""Сборка RAG-сервиса ответа из настроек для HTTP и CLI.

Компоненты создаются на один запрос и закрываются после ответа: эмбеддинги
используют `httpx`, поиск — клиент Qdrant.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from app.core.config import Settings, get_settings
from app.rag.answer import RagService
from app.rag.embeddings import EmbeddingClient
from app.rag.llm import LangChainLLM
from app.rag.qdrant import QdrantIndex
from app.rag.retrieval import RetrievalService


@asynccontextmanager
async def build_rag_service(settings: Settings | None = None) -> AsyncIterator[RagService]:
    """Создать сервис ответа и освободить сетевые клиенты после работы."""
    settings = settings or get_settings()
    embedder = EmbeddingClient(settings)
    index = QdrantIndex(url=settings.QDRANT_URL, collection=settings.QDRANT_COLLECTION)
    try:
        yield RagService(
            retrieval=RetrievalService(
                embedder=embedder, index=index, settings=settings
            ),
            llm=LangChainLLM(settings),
            settings=settings,
        )
    finally:
        await embedder.aclose()
        await index.close()
