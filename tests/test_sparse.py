"""Sparse-эмбеддинги BM25: обёртка fastembed и конвертация в формат Qdrant."""

from pathlib import Path
from types import SimpleNamespace

import pytest
from app.core.config import get_settings
from app.rag.sparse import (
    FastEmbedSparseEmbedder,
    SparseEmbeddingError,
    to_sparse_vector,
)


class FakeModel:
    """Стаб fastembed-модели: numpy-массивы заменены списками."""

    def __init__(self) -> None:
        self.error: Exception | None = None
        self.embed_calls: list[list[str]] = []
        self.query_calls: list[str] = []

    def embed(self, texts):
        self.embed_calls.append(list(texts))
        if self.error is not None:
            raise RuntimeError("модель недоступна")
        return [SimpleNamespace(indices=[1, 5], values=[1.0, 0.5]) for _ in texts]

    def query_embed(self, text):
        self.query_calls.append(text)
        if self.error is not None:
            raise RuntimeError("модель недоступна")
        return [SimpleNamespace(indices=[2], values=[1.0])]


def _embedder(factory, **overrides):
    settings = get_settings().model_copy(update=overrides)
    return FastEmbedSparseEmbedder(settings, model_factory=factory)


def test_to_sparse_vector_converts_indices_and_values():
    vector = to_sparse_vector(SimpleNamespace(indices=[3, 7], values=[1.0, 0.25]))

    assert vector.indices == [3, 7]
    assert vector.values == [1.0, 0.25]


async def test_embed_documents_returns_qdrant_vectors():
    model = FakeModel()

    vectors = await _embedder(lambda **kwargs: model).embed_documents(["а", "б"])

    assert [vector.indices for vector in vectors] == [[1, 5], [1, 5]]
    assert model.embed_calls == [["а", "б"]]


async def test_embed_query_returns_single_vector():
    model = FakeModel()

    vector = await _embedder(lambda **kwargs: model).embed_query("вопрос")

    assert vector.indices == [2]
    assert model.query_calls == ["вопрос"]


async def test_empty_documents_skip_model_loading():
    def factory(**kwargs):
        raise AssertionError("модель не должна загружаться")

    vectors = await _embedder(factory).embed_documents([])

    assert vectors == []


async def test_model_is_loaded_once():
    model = FakeModel()
    calls = []

    def factory(**kwargs):
        calls.append(kwargs)
        return model

    embedder = _embedder(factory)

    await embedder.embed_query("раз")
    await embedder.embed_documents(["два"])

    assert len(calls) == 1


def test_model_factory_receives_settings_and_cache_dir():
    captured = {}

    def factory(**kwargs):
        captured.update(kwargs)
        return FakeModel()

    _embedder(
        factory,
        KB_DATA_DIR="/data/kb",
        SPARSE_MODEL="Qdrant/bm25",
        SPARSE_LANGUAGE="russian",
        SPARSE_CACHE_DIR="",
    )._model_instance()

    assert captured == {
        "model_name": "Qdrant/bm25",
        "language": "russian",
        "cache_dir": str(Path("/data/kb") / ".fastembed"),
    }


async def test_embed_error_becomes_sparse_embedding_error():
    model = FakeModel()
    model.error = RuntimeError("boom")

    with pytest.raises(SparseEmbeddingError):
        await _embedder(lambda **kwargs: model).embed_documents(["текст"])

    with pytest.raises(SparseEmbeddingError):
        await _embedder(lambda **kwargs: model).embed_query("вопрос")
