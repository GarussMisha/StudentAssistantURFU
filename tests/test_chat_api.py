"""API чатов: SSE, создание пары, список, stop и ошибки (нужен TEST_DATABASE_URL)."""

import asyncio
import json
import os
from collections.abc import AsyncIterator
from dataclasses import asdict
from datetime import UTC, datetime

import httpx
import pytest
from app.api.deps import get_current_user, require_csrf
from app.db.base import Base
from app.db.models import Chat, Message, User
from app.db.session import get_session, get_session_factory
from app.main import create_app
from app.rag.answer import AnswerMeta, RagCompleted, RagDelta, RagReasoningDelta
from app.rag.citations import Source
from app.services.conversations import ConversationService
from app.services.streams import (
    LLMScheduler,
    StreamRegistry,
    get_registry,
    get_scheduler,
)
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")
requires_db = pytest.mark.requires_db

SOURCE = Source(
    source_no=1,
    marker_no=1,
    chunk_id="chunk-1",
    doc_key="doc-1",
    document_title="Документ 1",
    material_type="book",
    heading_path="Документ 1 > Раздел",
    snippet="фрагмент",
)


class FakeRag:
    def __init__(self, *, text="Ответ по фрагменту [1].", reasoning=None):
        self.text = text
        self.reasoning = reasoning or []
        self.questions = []
        self.histories = []

    async def ask_stream(self, question, history=None, cancel=None):
        self.questions.append(question)
        self.histories.append(list(history or []))
        for fragment in self.reasoning:
            yield RagReasoningDelta(fragment)
        yield RagDelta(self.text)
        yield RagCompleted(
            status="grounded",
            content_md=self.text,
            sources=[SOURCE],
            meta=AnswerMeta(
                attempts=1,
                rewrite_used=False,
                chunks_in_context=1,
                top_score=0.9,
                tokens_in=100,
                duration_ms=10,
                model="test-llm",
            ),
        )


@pytest.fixture
async def db():
    engine = create_async_engine(TEST_DATABASE_URL or "")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.drop_all)
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session:
        user = User(
            email="student@urfu.ru",
            password_hash="hash",
            consent_at=datetime.now(UTC),
            consent_version="2026-11-25",
        )
        session.add(user)
        await session.commit()
    factory.user = user  # type: ignore[attr-defined]
    yield factory
    await engine.dispose()


def _app(factory, registry, scheduler):
    app = create_app()

    async def override_session() -> AsyncIterator[AsyncSession]:
        async with factory() as session:
            yield session

    app.dependency_overrides[get_session] = override_session
    app.dependency_overrides[get_session_factory] = lambda: factory
    app.dependency_overrides[get_registry] = lambda: registry
    app.dependency_overrides[get_scheduler] = lambda: scheduler
    app.dependency_overrides[get_current_user] = lambda: factory.user
    app.dependency_overrides[require_csrf] = lambda: None
    return app


def _parse_sse(body: str) -> list[tuple[str, dict]]:
    events: list[tuple[str, dict]] = []
    for block in body.strip().split("\n\n"):
        if not block or block.startswith(":"):
            continue
        event = ""
        data: list[str] = []
        for line in block.splitlines():
            if line.startswith("event: "):
                event = line[len("event: ") :]
            elif line.startswith("data: "):
                data.append(line[len("data: ") :])
        if event:
            events.append((event, json.loads("\n".join(data))))
    return events


def _fake_rag(settings=None):
    return FakeRag()


async def _stream(client, payload):
    async with client.stream("POST", "/api/messages", json=payload) as response:
        assert response.status_code == 200, await response.aread()
        body = "".join([chunk async for chunk in response.aiter_text()])
    return _parse_sse(body)


@requires_db
async def test_first_message_creates_chat_and_streams(db, monkeypatch):
    from app.api import messages as messages_module

    monkeypatch.setattr(messages_module, "get_rag_service", _fake_rag)
    registry = StreamRegistry()
    app = _app(db, registry, LLMScheduler(timeout_seconds=1))
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        events = await _stream(client, {"chat_id": None, "text": "Что такое Scrum?"})

    names = [name for name, _ in events]
    assert names[0] == "meta"
    assert names[-1] == "done"
    assert "delta" in names
    assert "sources" in names
    meta = events[0][1]
    assert meta["chat_title"] == "Что такое Scrum?"
    assert meta["seq"] == 1
    done = events[-1][1]
    assert done["status"] == "grounded"
    assert done["sources_count"] == 1
    assert "<p>" in done["content_html"]

    async with db() as session:
        chats = list((await session.scalars(select(Chat))).all())
        messages = list((await session.scalars(select(Message).order_by(Message.seq))).all())
    assert len(chats) == 1
    assert chats[0].messages_count == 2
    assert [message.seq for message in messages] == [1, 2]
    assert messages[1].status == "grounded"


@requires_db
async def test_unknown_chat_returns_404_without_saving(db, monkeypatch):
    from app.api import messages as messages_module

    monkeypatch.setattr(messages_module, "get_rag_service", _fake_rag)
    registry = StreamRegistry()
    app = _app(db, registry, LLMScheduler(timeout_seconds=1))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post("/api/messages", json={"chat_id": 999, "text": "Вопрос"})

    assert registry.get(999) is None
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"
    async with db() as session:
        assert list((await session.scalars(select(Message))).all()) == []


@requires_db
async def test_chat_limit_returns_409_without_new_messages(db):
    async with db() as session:
        service = ConversationService(session)
        turn = await service.create_turn("Вопрос", None, user_id=db.user.id)
        turn.chat.messages_count = 40
        await session.commit()
    registry = StreamRegistry()
    scheduler = LLMScheduler(timeout_seconds=1)
    app = _app(db, registry, scheduler)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post(
            "/api/messages",
            json={"chat_id": turn.chat.id, "text": "Ещё вопрос"},
        )

    assert registry.get(turn.chat.id) is None
    assert scheduler.active == 0
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "chat_limit_reached"
    async with db() as session:
        assert (
            await session.scalar(select(Message).where(Message.chat_id == turn.chat.id))
        ).seq == 1


@requires_db
async def test_generation_in_progress_returns_409(db):
    async with db() as session:
        turn = await ConversationService(session).create_turn("Вопрос", None, user_id=db.user.id)
    registry = StreamRegistry()
    registry.start(turn.chat.id)
    app = _app(db, registry, LLMScheduler(timeout_seconds=1))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post(
            "/api/messages",
            json={"chat_id": turn.chat.id, "text": "Ещё"},
        )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "generation_in_progress"


@requires_db
async def test_unknown_chat_with_active_stream_returns_404(db):
    registry = StreamRegistry()
    foreign_handle = registry.start(999)
    scheduler = LLMScheduler(timeout_seconds=1)
    app = _app(db, registry, scheduler)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post("/api/messages", json={"chat_id": 999, "text": "Вопрос"})

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"
    assert registry.get(999) is foreign_handle
    assert foreign_handle.stopped is False
    assert scheduler.active == 0


@requires_db
async def test_chat_deleted_during_generation_sends_terminal_error(db, monkeypatch):
    from app.api import messages as messages_module

    async with db() as session:
        turn = await ConversationService(session).create_turn(
            "Вопрос", None, user_id=db.user.id
        )
    chat_id = turn.chat.id

    class DeletingRag:
        async def ask_stream(self, question, history=None, cancel=None):
            yield RagDelta("Начало ответа")
            async with db() as session:
                chat = await session.get(Chat, chat_id)
                if chat is not None:
                    await session.delete(chat)
                    await session.commit()
            yield RagCompleted(
                status="grounded",
                content_md="Начало ответа",
                sources=[],
                meta=AnswerMeta(
                    attempts=1,
                    rewrite_used=False,
                    chunks_in_context=0,
                    top_score=None,
                    tokens_in=10,
                    duration_ms=10,
                    model="test-llm",
                ),
            )

    monkeypatch.setattr(
        messages_module, "get_rag_service", lambda settings=None: DeletingRag()
    )
    registry = StreamRegistry()
    scheduler = LLMScheduler(timeout_seconds=1)
    app = _app(db, registry, scheduler)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        events = await _stream(client, {"chat_id": chat_id, "text": "Ещё вопрос"})

    assert events[-1][0] == "error"
    assert events[-1][1]["code"] == "chat_deleted"
    assert all(name != "done" for name, _ in events)
    assert registry.get(chat_id) is None
    assert scheduler.active == 0


@requires_db
async def test_chat_delete_endpoint_during_generation_sends_chat_deleted(db, monkeypatch):
    from app.api import messages as messages_module

    async with db() as session:
        turn = await ConversationService(session).create_turn(
            "Вопрос", None, user_id=db.user.id
        )
    chat_id = turn.chat.id
    started = asyncio.Event()

    class SlowRag:
        async def ask_stream(self, question, history=None, cancel=None):
            yield RagDelta("Начало ответа")
            started.set()
            while not cancel():  # noqa: ASYNC110 — опрос флага отмены RAG-стрима
                await asyncio.sleep(0.01)
            yield RagCompleted(
                status="stopped",
                content_md="Начало ответа",
                sources=[],
                meta=AnswerMeta(
                    attempts=1,
                    rewrite_used=False,
                    chunks_in_context=0,
                    top_score=None,
                    tokens_in=10,
                    duration_ms=10,
                    model="test-llm",
                ),
                stopped=True,
            )

    monkeypatch.setattr(
        messages_module, "get_rag_service", lambda settings=None: SlowRag()
    )
    registry = StreamRegistry()
    scheduler = LLMScheduler(timeout_seconds=1)
    app = _app(db, registry, scheduler)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        stream_task = asyncio.create_task(
            _stream(client, {"chat_id": chat_id, "text": "Ещё вопрос"})
        )
        await asyncio.wait_for(started.wait(), timeout=2)
        response = await client.delete(f"/api/chats/{chat_id}")
        events = await asyncio.wait_for(stream_task, timeout=2)

    assert response.status_code == 204
    assert events[-1][0] == "error"
    assert events[-1][1]["code"] == "chat_deleted"
    assert all(name != "done" for name, _ in events)
    assert registry.get(chat_id) is None
    assert scheduler.active == 0


@requires_db
async def test_busy_scheduler_returns_503(db):
    scheduler = LLMScheduler(max_concurrency=1, max_queue=0, timeout_seconds=1)
    ticket = scheduler.admit()
    app = _app(db, StreamRegistry(), scheduler)
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            response = await client.post("/api/messages", json={"text": "Вопрос"})
    finally:
        await ticket.release()

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "llm_busy"


@requires_db
async def test_stop_is_idempotent_and_saves_partial_text(db):
    async with db() as session:
        turn = await ConversationService(session).create_turn("Вопрос", None, user_id=db.user.id)
    registry = StreamRegistry()
    handle = registry.start(turn.chat.id)
    handle.message_id = turn.assistant_message.id
    handle.partial_text = "Частичный ответ"
    app = _app(db, registry, LLMScheduler(timeout_seconds=1))

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        first = await client.post(f"/api/chats/{turn.chat.id}/stop")
        second = await client.post(f"/api/chats/{turn.chat.id}/stop")
        unknown = await client.post("/api/chats/999/stop")

    assert first.status_code == 204
    assert second.status_code == 204
    assert unknown.status_code == 404
    async with db() as session:
        message = await session.get(Message, turn.assistant_message.id)
        assert message.status == "stopped"
        assert message.content_md == "Частичный ответ"


@requires_db
async def test_stop_returns_204_when_chat_disappears_during_finish(db, monkeypatch):
    from app.services.conversations import ChatNotFound

    async with db() as session:
        turn = await ConversationService(session).create_turn(
            "Вопрос", None, user_id=db.user.id
        )
    registry = StreamRegistry()
    handle = registry.start(turn.chat.id)
    handle.message_id = turn.assistant_message.id
    app = _app(db, registry, LLMScheduler(timeout_seconds=1))

    async def missing_chat(self, *args, **kwargs):
        raise ChatNotFound("Чат исчез")

    monkeypatch.setattr(ConversationService, "finish_message", missing_chat)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post(f"/api/chats/{turn.chat.id}/stop")

    assert response.status_code == 204


@requires_db
async def test_reasoning_event_is_streamed_and_persisted(db, monkeypatch):
    from app.api import messages as messages_module

    monkeypatch.setattr(
        messages_module,
        "get_rag_service",
        lambda settings=None: FakeRag(
            text="Ответ [1].", reasoning=["Думаю о запросе. ", "Уточняю."]
        ),
    )
    registry = StreamRegistry()
    app = _app(db, registry, LLMScheduler(timeout_seconds=1))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        events = await _stream(client, {"text": "Что такое Scrum?"})
        feed = await client.get(f"/api/chats/{events[0][1]['chat_id']}/messages")

    names = [name for name, _ in events]
    assert names.count("reasoning") == 2
    assert names.index("reasoning") < names.index("delta")
    reasoning_text = "".join(
        data["text"] for name, data in events if name == "reasoning"
    )
    assert reasoning_text == "Думаю о запросе. Уточняю."

    async with db() as session:
        messages = list(
            (await session.scalars(select(Message).order_by(Message.seq))).all()
        )
    assert messages[1].status == "grounded"
    assert messages[1].content_md == "Ответ [1]."
    assert messages[1].reasoning_md == "Думаю о запросе. Уточняю."

    payload = feed.json()
    assert payload["items"][0]["reasoning_md"] is None
    assert payload["items"][1]["reasoning_md"] == "Думаю о запросе. Уточняю."


@requires_db
async def test_stop_saves_partial_reasoning(db):
    async with db() as session:
        turn = await ConversationService(session).create_turn("Вопрос", None, user_id=db.user.id)
    registry = StreamRegistry()
    handle = registry.start(turn.chat.id)
    handle.message_id = turn.assistant_message.id
    handle.partial_text = "Частичный ответ"
    handle.partial_reasoning = "Размышляю о части ответа"
    app = _app(db, registry, LLMScheduler(timeout_seconds=1))

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        stopped = await client.post(f"/api/chats/{turn.chat.id}/stop")

    assert stopped.status_code == 204
    async with db() as session:
        message = await session.get(Message, turn.assistant_message.id)
        assert message.status == "stopped"
        assert message.content_md == "Частичный ответ"
        assert message.reasoning_md == "Размышляю о части ответа"


@requires_db
async def test_cleanup_releases_slot_when_stream_never_iterated(db, monkeypatch):
    from app.api import messages as messages_module
    from fastapi import Request
    from starlette.requests import ClientDisconnect

    monkeypatch.setattr(messages_module, "get_rag_service", _fake_rag)
    registry = StreamRegistry()
    scheduler = LLMScheduler(timeout_seconds=1)
    async with db() as session:
        turn = await ConversationService(session).create_turn("Вопрос", None, user_id=db.user.id)

    request = Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/api/messages",
            "headers": [],
            "query_string": b"",
            "scheme": "http",
        }
    )
    response = await messages_module.create_message(
        request,
        messages_module.MessageCreate(chat_id=turn.chat.id, text="Ещё"),
        db,
        registry,
        scheduler,
        db.user,
        None,
    )

    started = []
    original = response.body_iterator

    async def tracking():
        started.append(True)
        async for item in original:
            yield item

    response.body_iterator = tracking()

    async def receive():
        return {"type": "http.disconnect"}

    async def send(message):
        raise OSError("клиент отключился до отправки заголовков")

    with pytest.raises(ClientDisconnect):
        await response({"type": "http", "asgi": {"spec_version": "2.4"}}, receive, send)

    assert started == []
    assert registry.get(turn.chat.id) is None
    assert scheduler.active == 0
    assert scheduler.waiting == 0


@requires_db
async def test_chats_and_messages_endpoints(db):
    async with db() as session:
        service = ConversationService(session)
        first = await service.create_turn("Первый чат", None, user_id=db.user.id)
        await service.finish_message(
            first.assistant_message.id,
            user_id=db.user.id,
            content_md="Ответ [1].",
            status="grounded",
            sources=[asdict(SOURCE)],
        )
        await service.create_turn("Второй чат", None, user_id=db.user.id)
    app = _app(db, StreamRegistry(), LLMScheduler(timeout_seconds=1))

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        chats = await client.get("/api/chats?limit=1")
        messages = await client.get(f"/api/chats/{first.chat.id}/messages?limit=40")
        invalid = await client.get("/api/chats?cursor=bad")
        missing = await client.get("/api/chats/999/messages")

    assert chats.status_code == 200
    body = chats.json()
    assert len(body["items"]) == 1
    assert body["next_cursor"]
    assert body["items"][0]["title"] == "Второй чат"

    assert messages.status_code == 200
    payload = messages.json()
    assert [item["seq"] for item in payload["items"]] == [1, 2]
    assert payload["items"][1]["status"] == "grounded"
    assert payload["items"][1]["sources"][0]["doc_key"] == "doc-1"
    assert payload["items"][1]["rating"] is None
    assert "content_html" in payload["items"][1]

    assert invalid.status_code == 422
    assert missing.status_code == 404


@requires_db
async def test_message_logs_do_not_contain_question_text(db, monkeypatch, caplog):
    from app.api import messages as messages_module

    monkeypatch.setattr(messages_module, "get_rag_service", _fake_rag)
    app = _app(db, StreamRegistry(), LLMScheduler(timeout_seconds=1))
    transport = httpx.ASGITransport(app=app)
    marker = "УНИКАЛЬНЫЙ_МАРКЕР_777"

    with caplog.at_level("INFO"):
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            await _stream(client, {"text": marker})

    assert marker not in caplog.text
