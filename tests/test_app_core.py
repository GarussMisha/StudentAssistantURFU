"""Тесты каркаса: request_id, access-лог, конверт ошибок, liveness."""

import logging

import pytest
from app.core.config import get_settings
from app.main import create_app
from fastapi import HTTPException
from fastapi.testclient import TestClient


def _client(*, raise_server_exceptions: bool = True) -> TestClient:
    return TestClient(create_app(), raise_server_exceptions=raise_server_exceptions)


def test_request_id_is_echoed_and_logged(caplog):
    client = _client()

    with caplog.at_level(logging.INFO):
        response = client.get("/api/missing", headers={"X-Request-ID": "req-123"})

    assert response.status_code == 404
    assert response.headers["X-Request-ID"] == "req-123"
    assert "req-123" in caplog.text
    assert "request" in caplog.text


def test_generated_request_id_is_returned(caplog):
    client = _client()

    with caplog.at_level(logging.INFO):
        response = client.get("/api/missing")

    request_id = response.headers["X-Request-ID"]
    assert request_id
    assert request_id in caplog.text


def test_health_requests_are_not_logged(caplog):
    client = _client()

    with caplog.at_level(logging.DEBUG):
        caplog.clear()
        live = client.get("/health/live")
        health = client.get("/health")

    assert live.status_code == 200
    assert health.status_code in {200, 404, 503}
    assert not [r for r in caplog.records if r.name.startswith("app.")]


def test_health_live_does_not_touch_dependencies():
    client = _client()

    response = client.get("/health/live")

    assert response.status_code == 200
    assert response.text == "ok"
    assert response.headers["content-type"].startswith("text/plain")


def test_validation_error_envelope_has_request_id():
    app = create_app()

    @app.get("/api/_test/validate")
    async def _validate(value: int) -> dict[str, int]:
        return {"value": value}

    client = TestClient(app)
    response = client.get("/api/_test/validate?value=not-a-number")

    assert response.status_code == 422
    body = response.json()
    assert body["error"]["code"] == "validation_error"
    assert body["error"]["message"]
    assert body["error"]["details"]["request_id"]
    assert response.headers["X-Request-ID"] == body["error"]["details"]["request_id"]


def test_internal_error_envelope():
    app = create_app()

    @app.get("/api/_test/boom")
    async def _boom() -> None:
        raise RuntimeError("секретная деталь")

    client = TestClient(app, raise_server_exceptions=False)
    response = client.get("/api/_test/boom")

    assert response.status_code == 500
    body = response.json()
    assert body["error"]["code"] == "internal_error"
    assert body["error"]["details"]["request_id"]
    assert "секретная деталь" not in response.text


def test_http_exception_envelope_on_api():
    app = create_app()

    @app.get("/api/_test/not-found")
    async def _not_found() -> None:
        raise HTTPException(status_code=404, detail="не найдено")

    client = TestClient(app)
    response = client.get("/api/_test/not-found")

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"


def test_health_is_not_wrapped_in_error_envelope():
    client = _client()

    response = client.get("/health/live")

    assert response.text == "ok"
    assert "error" not in response.text


def test_multiturn_settings_defaults():
    settings = get_settings()

    assert settings.CONTEXT_CHUNK_MAX_CHARS == 1500
    assert settings.REWRITE_TIMEOUT_SECONDS == 15
    assert settings.REWRITE_MAX_CHARS == 300


def test_chat_settings_defaults():
    settings = get_settings()

    assert not hasattr(settings, "SERVICE_USER_EMAIL")
    assert settings.SESSION_TTL_DAYS == 7
    assert settings.CHAT_MAX_MESSAGES == 40
    assert settings.APP_TIMEZONE == "Asia/Yekaterinburg"


@pytest.mark.parametrize("path", ["/health/live"])
def test_health_paths_are_public(path):
    client = _client()

    response = client.get(path)

    assert response.status_code in {200, 503}
    assert "location" not in response.headers
