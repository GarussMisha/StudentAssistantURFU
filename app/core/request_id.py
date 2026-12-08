"""Middleware идентификатора запроса.

Генерирует `request_id` (или берёт `X-Request-ID`), кладёт его в контекст логов
и в `request.state`, возвращает в заголовке ответа. Запросы `/health` и
`/health/live` не логируются (03 §FR-10, CC-20).
"""

import re
import time
from uuid import uuid4

import structlog
from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.logging import configure_logging

HEALTH_PATHS = frozenset({"/health", "/health/live"})

# Клиентский X-Request-ID принимается только по этому шаблону (п.23 плана).
_REQUEST_ID_RE = re.compile(r"[A-Za-z0-9._-]{1,64}")

_request_logger = structlog.get_logger("app.request")


class RequestIDMiddleware:
    """Чистый ASGI-middleware: идентификатор запроса + access-лог."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        configure_logging()
        headers = Headers(scope=scope)
        raw_request_id = (headers.get("x-request-id") or "").strip()
        request_id = raw_request_id if _REQUEST_ID_RE.fullmatch(raw_request_id) else uuid4().hex
        state: dict = scope.setdefault("state", {})
        state["request_id"] = request_id

        structlog.contextvars.clear_contextvars()
        structlog.contextvars.bind_contextvars(request_id=request_id)

        path = scope.get("path", "")
        method = scope.get("method", "")
        started = time.perf_counter()
        status_code = 500
        unhandled = False

        async def send_wrapper(message: Message) -> None:
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = int(message["status"])
                MutableHeaders(scope=message)["X-Request-ID"] = request_id
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        except Exception:
            unhandled = True
            raise
        finally:
            if path not in HEALTH_PATHS:
                duration_ms = round((time.perf_counter() - started) * 1000, 2)
                payload = {
                    "method": method,
                    "route": path,
                    "status": status_code,
                    "duration_ms": duration_ms,
                }
                if state.get("error_code"):
                    payload["error_code"] = state["error_code"]
                if unhandled:
                    payload["error_code"] = "internal_error"
                    _request_logger.exception("request_failed", **payload)
                elif status_code >= 500:
                    _request_logger.error("request", **payload)
                elif status_code >= 400:
                    _request_logger.warning("request", **payload)
                else:
                    _request_logger.info("request", **payload)
            structlog.contextvars.clear_contextvars()
