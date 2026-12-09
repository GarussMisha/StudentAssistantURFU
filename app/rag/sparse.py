"""Sparse-эмбеддинги BM25 для гибридного поиска.

Модель `Qdrant/bm25` из `fastembed` (русский Snowball-стеммер и стоп-слова)
считает TF-часть BM25; IDF добавляет Qdrant (`Modifier.IDF`). Модель грузится
лениво, поэтому импорт приложения не зависит от fastembed и сети.

Контракт — `openspec/specs/rag-answering/spec.md` (гибридный поиск) и
`openspec/specs/knowledge-base/spec.md` (оба вектора в точке).
"""

import asyncio
import threading
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any, Protocol

import structlog
from qdrant_client.http import models as qmodels

from app.core.config import Settings, get_settings

logger = structlog.get_logger(__name__)


class SparseEmbeddingError(Exception):
    """Sparse-вектор не получен (модель недоступна, ошибка fastembed)."""


class SparseEmbedder(Protocol):
    """Минимальный контракт sparse-эмбеддера для индексации и поиска."""

    async def embed_documents(self, texts: Sequence[str]) -> list[qmodels.SparseVector]: ...

    async def embed_query(self, text: str) -> qmodels.SparseVector: ...


def to_sparse_vector(embedding: Any) -> qmodels.SparseVector:
    """Перевести `SparseEmbedding` fastembed (numpy-массивы) в формат Qdrant."""
    return qmodels.SparseVector(
        indices=[int(index) for index in embedding.indices],
        values=[float(value) for value in embedding.values],
    )


ModelFactory = Callable[..., Any]


class FastEmbedSparseEmbedder:
    """BM25-эмбеддер на `fastembed.SparseTextEmbedding` (ленивая загрузка).

    Экземпляр общий на процесс (синглтон `get_rag_service()`), а загрузка
    модели может стартовать из нескольких воркер-потоков одновременно —
    двойная проверка под блокировкой гарантирует одну загрузку.
    """

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        model_factory: ModelFactory | None = None,
    ) -> None:
        settings = settings or get_settings()
        self.model_name = settings.SPARSE_MODEL
        self.language = settings.SPARSE_LANGUAGE
        self.cache_dir = settings.SPARSE_CACHE_DIR or str(Path(settings.KB_DATA_DIR) / ".fastembed")
        self._model_factory = model_factory
        self._model: Any = None
        self._model_lock = threading.Lock()

    def _model_instance(self) -> Any:
        if self._model is None:
            with self._model_lock:
                if self._model is None:
                    factory = self._model_factory
                    if factory is None:
                        from fastembed import SparseTextEmbedding

                        factory = SparseTextEmbedding
                    self._model = factory(
                        model_name=self.model_name,
                        language=self.language,
                        cache_dir=self.cache_dir,
                    )
                    logger.info(
                        "sparse_model_loaded",
                        model=self.model_name,
                        language=self.language,
                        cache_dir=self.cache_dir,
                    )
        return self._model

    async def embed_documents(self, texts: Sequence[str]) -> list[qmodels.SparseVector]:
        """Sparse-векторы документов (чанков) для индексации."""
        if not texts:
            return []
        try:
            embeddings = await asyncio.to_thread(
                lambda: list(self._model_instance().embed(list(texts)))
            )
        except Exception as exc:  # модель/сеть недоступны целиком
            raise SparseEmbeddingError(f"не удалось получить sparse-эмбеддинги: {exc}") from exc
        if len(embeddings) != len(texts):
            raise SparseEmbeddingError(
                f"sparse-модель вернула {len(embeddings)} векторов вместо {len(texts)}"
            )
        return [to_sparse_vector(embedding) for embedding in embeddings]

    async def embed_query(self, text: str) -> qmodels.SparseVector:
        """Sparse-вектор вопроса (знаки термов, вес 1.0 у каждого)."""
        try:
            embeddings = await asyncio.to_thread(
                lambda: list(self._model_instance().query_embed(text))
            )
        except Exception as exc:  # модель/сеть недоступны целиком
            raise SparseEmbeddingError(f"не удалось получить sparse-запрос: {exc}") from exc
        if not embeddings:
            raise SparseEmbeddingError("sparse-модель вернула пустой запрос")
        return to_sparse_vector(embeddings[0])
