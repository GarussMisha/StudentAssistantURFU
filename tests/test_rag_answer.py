"""Сборка RAG-сервиса: синглтон процесса, shutdown и свежие ресурсы CLI (п. 11).

HTTP-эндпоинты используют `get_rag_service()` (один сервис на процесс,
закрытие в lifespan); CLI/eval — `build_rag_service()` (свежие ресурсы на
прогон). Сетевые клиенты подменяются фейками: реальные httpx/Qdrant-клиенты
ленивые, но close должен вызываться именно наш код.
"""

import pytest
from app.services import rag_answer


class _FakeEmbedder:
    def __init__(self, settings):
        self.closed = False

    async def aclose(self):
        self.closed = True


class _FakeIndex:
    def __init__(self, **kwargs):
        self.closed = False

    async def close(self):
        self.closed = True


class _FakeLLM:
    """LangChainLLM не ходит в сеть при сборке, но тест не должен зависеть
    от LLM_API_KEY в окружении (чистый CI без .env)."""

    def __init__(self, settings=None, model=None):
        self.closed = False

    async def aclose(self):
        self.closed = True


@pytest.fixture(autouse=True)
async def _reset_singleton():
    """Не оставлять состояние синглтона между тестами."""
    yield
    await rag_answer.shutdown_rag_service()


@pytest.fixture
def fake_resources(monkeypatch):
    monkeypatch.setattr(rag_answer, "EmbeddingClient", _FakeEmbedder)
    monkeypatch.setattr(rag_answer, "QdrantIndex", _FakeIndex)
    monkeypatch.setattr(rag_answer, "LangChainLLM", _FakeLLM)


async def test_get_rag_service_reuses_singleton(fake_resources):
    first = rag_answer.get_rag_service()
    second = rag_answer.get_rag_service()

    assert first is second


async def test_shutdown_closes_resources_and_resets(fake_resources):
    service = rag_answer.get_rag_service()
    embedder = service.retrieval.embedder
    index = service.retrieval.index
    llm = service.llm

    await rag_answer.shutdown_rag_service()

    assert embedder.closed
    assert index.closed
    assert llm.closed
    assert rag_answer.get_rag_service() is not service


async def test_build_rag_service_closes_fresh_resources(fake_resources):
    async with rag_answer.build_rag_service() as service:
        embedder = service.retrieval.embedder
        index = service.retrieval.index
        llm = service.llm

    assert embedder.closed
    assert index.closed
    assert llm.closed


async def test_build_rag_service_does_not_touch_singleton(fake_resources):
    singleton = rag_answer.get_rag_service()

    async with rag_answer.build_rag_service():
        pass

    assert rag_answer.get_rag_service() is singleton


async def test_shutdown_swallows_close_errors(fake_resources):
    """Ошибка закрытия не ломает shutdown: синглтон сброшен, уборка продолжается."""
    service = rag_answer.get_rag_service()
    index = service.retrieval.index

    async def _boom():
        raise RuntimeError("close failed")

    service.retrieval.embedder.aclose = _boom

    await rag_answer.shutdown_rag_service()

    assert index.closed  # index закрыт даже при ошибке embedder (try/finally)
    assert rag_answer.get_rag_service() is not service
