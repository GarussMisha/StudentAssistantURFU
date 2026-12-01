"""Веб-страница чата: каркас, статика и баннер пустой базы."""

from app.api.health import KbStats
from app.main import create_app
from app.web import router as web_router
from fastapi.testclient import TestClient


async def _ready_stats():
    return KbStats(total=1, indexed=1, chunks=10)


async def _empty_stats():
    return KbStats()


def test_chat_page_renders_shell(monkeypatch):
    monkeypatch.setattr(web_router, "load_kb_stats", _ready_stats)
    client = TestClient(create_app())

    response = client.get("/")

    assert response.status_code == 200
    assert "Чем помочь с проектом?" in response.text
    assert 'id="chat-list"' in response.text
    assert 'href="/static/app.css"' in response.text
    assert 'src="/static/chat.js"' in response.text
    assert 'data-timezone="Asia/Yekaterinburg"' in response.text
    assert 'id="kb-banner"' in response.text
    assert "База знаний пока не проиндексирована" in response.text


def test_empty_kb_shows_banner(monkeypatch):
    monkeypatch.setattr(web_router, "load_kb_stats", _empty_stats)
    client = TestClient(create_app())

    response = client.get("/")

    assert response.status_code == 200
    assert 'id="kb-banner"' in response.text
    assert 'data-ready="1"' in response.text


def test_static_assets_are_served():
    client = TestClient(create_app())

    css = client.get("/static/app.css")
    js = client.get("/static/chat.js")

    assert css.status_code == 200
    assert css.headers["content-type"].startswith("text/css")
    assert js.status_code == 200
    assert "javascript" in js.headers["content-type"]
    assert "postMessage" in js.text
