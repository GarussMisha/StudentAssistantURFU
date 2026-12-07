"""Заголовки безопасности: HTML, JSON, ошибки, SSE и HSTS только по HTTPS."""

import httpx
from app.core.security_headers import (
    CONTENT_SECURITY_POLICY,
    STRICT_TRANSPORT_SECURITY,
    SecurityHeadersMiddleware,
)
from app.main import create_app
from fastapi import FastAPI
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse


def _app() -> FastAPI:
    app = FastAPI()
    app.add_middleware(SecurityHeadersMiddleware)

    @app.get("/html", response_class=HTMLResponse)
    async def html() -> str:
        return "<html></html>"

    @app.get("/json")
    async def json_response() -> JSONResponse:
        return JSONResponse({"ok": True})

    @app.get("/error")
    async def error() -> JSONResponse:
        return JSONResponse({"detail": "boom"}, status_code=500)

    @app.get("/sse")
    async def sse() -> StreamingResponse:
        async def events():
            yield b"data: one\n\n"
            yield b"data: two\n\n"

        return StreamingResponse(events(), media_type="text/event-stream")

    return app


def _client(
    app: FastAPI, base_url: str = "http://test", *, raise_app_exceptions: bool = True
) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app, raise_app_exceptions=raise_app_exceptions),
        base_url=base_url,
    )


def _assert_headers(response: httpx.Response) -> None:
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["referrer-policy"] == "same-origin"
    assert response.headers["content-security-policy"] == CONTENT_SECURITY_POLICY


async def test_html_json_and_errors_have_headers():
    async with _client(_app()) as client:
        for path in ("/html", "/json", "/error"):
            response = await client.get(path)
            _assert_headers(response)


async def test_sse_is_streamed_with_headers():
    async with _client(_app()) as client, client.stream("GET", "/sse") as response:
        _assert_headers(response)
        body = b"".join([chunk async for chunk in response.aiter_bytes()])

    assert response.headers["content-type"].startswith("text/event-stream")
    assert body == b"data: one\n\ndata: two\n\n"


async def test_hsts_only_over_https():
    app = _app()
    async with _client(app) as client:
        response = await client.get("/json")
    assert "strict-transport-security" not in response.headers

    async with _client(app, base_url="https://test") as client:
        secure = await client.get("/json")
    assert secure.headers["strict-transport-security"] == STRICT_TRANSPORT_SECURITY


async def test_real_app_live_health_has_headers():
    async with _client(create_app()) as client:
        response = await client.get("/health/live")

    assert response.status_code == 200
    _assert_headers(response)


async def test_unhandled_exception_has_headers():
    app = create_app()

    async def boom() -> None:
        raise RuntimeError("boom")

    app.add_api_route("/boom", boom, methods=["GET"])
    app.add_api_route("/api/boom", boom, methods=["GET"])

    async with _client(app, raise_app_exceptions=False) as client:
        for path in ("/boom", "/api/boom"):
            response = await client.get(path)
            assert response.status_code == 500
            _assert_headers(response)
            assert response.headers["x-request-id"]
