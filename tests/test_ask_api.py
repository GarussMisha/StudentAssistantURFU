"""`POST /api/ask`: контракт ответа, валидация, ошибки и обязательная сессия."""

from datetime import UTC, datetime

import pytest
from app.api import ask as ask_module
from app.api.deps import get_current_user, require_csrf
from app.db.models import User
from app.main import create_app
from app.rag.answer import AnswerMeta, RagResult
from app.rag.citations import Source
from app.rag.embeddings import EmbeddingError
from app.rag.llm import LLMError
from app.rag.retrieval import RetrievalError
from app.services.streams import LLMScheduler, get_scheduler
from fastapi.testclient import TestClient


class FakeService:
    def __init__(self, result=None, error=None):
        self.result = result
        self.error = error
        self.questions = []
        self.histories = []

    async def ask(self, question, history=None):
        self.questions.append(question)
        self.histories.append(list(history or []))
        if self.error:
            raise self.error
        return self.result


def _result() -> RagResult:
    return RagResult(
        status="grounded",
        content_md="Ответ [1].",
        sources=[
            Source(
                source_no=1,
                marker_no=1,
                chunk_id="chunk-1",
                doc_key="doc",
                document_title="Документ",
                material_type="book",
                heading_path="Документ > Раздел",
                snippet="фрагмент",
            )
        ],
        meta=AnswerMeta(
            attempts=1,
            rewrite_used=False,
            chunks_in_context=1,
            top_score=0.9,
            tokens_in=100,
            duration_ms=12,
            model="test-llm",
        ),
    )


def _patch(monkeypatch, service):
    monkeypatch.setattr(ask_module, "get_rag_service", lambda settings=None: service)


@pytest.fixture
def client():
    app = create_app()
    user = User(
        id=1,
        email="student@urfu.ru",
        password_hash="hash",
        consent_at=datetime.now(UTC),
        consent_version="2026-11-25",
    )
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[require_csrf] = lambda: None
    return TestClient(app)


def test_answer_contract(monkeypatch, client):
    service = FakeService(_result())
    _patch(monkeypatch, service)

    response = client.post("/api/ask", json={"text": "  Как составить ТЗ?  "})

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/json")
    body = response.json()
    assert set(body) == {"status", "content_md", "sources", "meta"}
    assert body["status"] == "grounded"
    assert body["sources"][0]["chunk_id"] == "chunk-1"
    assert body["sources"][0]["source_no"] == 1
    assert body["sources"][0]["marker_no"] == 1
    assert body["meta"]["attempts"] == 1
    assert response.headers["X-Request-ID"]
    assert service.questions == ["Как составить ТЗ?"]
    assert service.histories == [[]]


def test_answer_with_history_passes_messages(monkeypatch, client):
    service = FakeService(_result())
    _patch(monkeypatch, service)
    history = [
        {"role": "user", "content": "Что такое проект?"},
        {"role": "assistant", "content": "Уникальный набор процессов."},
    ]

    response = client.post("/api/ask", json={"text": "А что такое фаза?", "history": history})

    assert response.status_code == 200
    assert service.questions == ["А что такое фаза?"]
    passed = service.histories[0]
    assert [(item.role, item.content) for item in passed] == [
        ("user", "Что такое проект?"),
        ("assistant", "Уникальный набор процессов."),
    ]


@pytest.mark.parametrize(
    "history",
    [
        [{"role": "user", "content": "вопрос"}] * 7,
        [{"role": "system", "content": "инструкция"}],
        [{"role": "user", "content": "   "}],
        [{"role": "user", "content": "x" * 801}],
    ],
)
def test_invalid_history_returns_validation_error(monkeypatch, client, history):
    _patch(monkeypatch, FakeService(_result()))

    response = client.post("/api/ask", json={"text": "вопрос", "history": history})

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"


@pytest.mark.parametrize("text", ["", "   ", "x" * 2001])
def test_invalid_text_returns_validation_error(monkeypatch, client, text):
    _patch(monkeypatch, FakeService(_result()))

    response = client.post("/api/ask", json={"text": text}, headers={"X-Request-ID": "req-42"})

    assert response.status_code == 422
    body = response.json()
    assert body["error"]["code"] == "validation_error"
    assert body["error"]["details"]["request_id"] == "req-42"
    assert response.headers["X-Request-ID"] == "req-42"


def test_scheduler_busy_returns_503(monkeypatch, client):
    _patch(monkeypatch, FakeService(_result()))
    scheduler = LLMScheduler(max_concurrency=1, max_queue=0, timeout_seconds=1)
    scheduler.admit()
    client.app.dependency_overrides[get_scheduler] = lambda: scheduler

    response = client.post("/api/ask", json={"text": "вопрос"})

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "llm_busy"


def test_scheduler_slot_released_after_answer(monkeypatch, client):
    _patch(monkeypatch, FakeService(_result()))
    scheduler = LLMScheduler(max_concurrency=1, max_queue=1, timeout_seconds=1)
    client.app.dependency_overrides[get_scheduler] = lambda: scheduler

    response = client.post("/api/ask", json={"text": "вопрос"})

    assert response.status_code == 200
    assert scheduler.active == 0
    assert scheduler.waiting == 0


def test_llm_unavailable_returns_503(monkeypatch, client):
    _patch(monkeypatch, FakeService(error=LLMError("нет LLM")))

    response = client.post("/api/ask", json={"text": "вопрос"})

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "llm_unavailable"
    assert response.headers["X-Request-ID"]


@pytest.mark.parametrize(
    "error", [EmbeddingError("нет эмбеддингов"), RetrievalError("нет индекса")]
)
def test_search_unavailable_returns_503(monkeypatch, client, error):
    _patch(monkeypatch, FakeService(error=error))

    response = client.post("/api/ask", json={"text": "вопрос"})

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "service_unavailable"


def test_endpoint_requires_session(monkeypatch):
    _patch(monkeypatch, FakeService(_result()))
    client = TestClient(create_app())

    response = client.post("/api/ask", json={"text": "вопрос"})

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "unauthorized"
    assert "location" not in response.headers


def test_response_does_not_expose_secrets(monkeypatch, client):
    _patch(monkeypatch, FakeService(_result()))

    response = client.post("/api/ask", json={"text": "вопрос"})

    text = response.text
    assert "test-key" not in text
    assert "127.0.0.1" not in text
    assert "api_key" not in text.lower()
