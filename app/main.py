"""Фабрика FastAPI-приложения и глобальные обработчики ошибок.

Конверт ошибок `{"error": {code, message, details}}` применяется только к
`/api/*`; `/health` и `/health/live` отвечают собственными телами
(docs/research/03-cross-cutting-contracts.md §FR-1, §FR-10).
"""

from typing import Any

import structlog
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api.health import router as health_router
from app.core.config import get_settings
from app.core.logging import configure_logging
from app.core.request_id import RequestIDMiddleware

_error_logger = structlog.get_logger("app.errors")

_STATUS_CODES = {
    400: "bad_request",
    401: "unauthorized",
    403: "forbidden",
    404: "not_found",
    405: "method_not_allowed",
    409: "conflict",
    422: "validation_error",
    429: "too_many_requests",
    503: "service_unavailable",
}


def _is_api(request: Request) -> bool:
    return request.url.path.startswith("/api")


def _request_id(request: Request) -> str:
    return getattr(request.state, "request_id", "") or ""


def error_response(
    request: Request,
    *,
    status_code: int,
    code: str,
    message: str,
    details: dict[str, Any] | None = None,
) -> JSONResponse:
    """Собрать ответ в конверте ошибок и запомнить код для access-лога."""
    request_id = _request_id(request)
    request.state.error_code = code
    payload_details: dict[str, Any] = {"request_id": request_id}
    if details:
        payload_details.update(details)
    return JSONResponse(
        status_code=status_code,
        content={
            "error": {
                "code": code,
                "message": message,
                "details": payload_details,
            }
        },
        headers={"X-Request-ID": request_id},
    )


async def _http_exception_handler(
    request: Request, exc: StarletteHTTPException
) -> JSONResponse:
    if _is_api(request):
        return error_response(
            request,
            status_code=exc.status_code,
            code=_STATUS_CODES.get(exc.status_code, "http_error"),
            message=str(exc.detail),
        )
    headers = dict(exc.headers or {})
    if _request_id(request):
        headers.setdefault("X-Request-ID", _request_id(request))
    return JSONResponse(
        status_code=exc.status_code, content={"detail": exc.detail}, headers=headers
    )


async def _validation_exception_handler(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    fields = {
        ".".join(str(part) for part in error["loc"]): error["msg"]
        for error in exc.errors()
    }
    if _is_api(request):
        return error_response(
            request,
            status_code=422,
            code="validation_error",
            message="Некорректные данные запроса",
            details={"fields": fields},
        )
    return JSONResponse(status_code=422, content={"detail": exc.errors()})


async def _unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    method = request.method
    route = request.url.path
    if _is_api(request):
        request_id = _request_id(request)
        _error_logger.exception(
            "unhandled_error", route=route, method=method, request_id=request_id
        )
        request.state.error_code = "internal_error"
        return JSONResponse(
            status_code=500,
            content={
                "error": {
                    "code": "internal_error",
                    "message": "Внутренняя ошибка сервера",
                    "details": {"request_id": request_id},
                }
            },
            headers={"X-Request-ID": request_id},
        )
    _error_logger.exception(
        "unhandled_error", route=route, method=method, request_id=_request_id(request)
    )
    return JSONResponse(status_code=500, content={"detail": "Internal Server Error"})


def create_app() -> FastAPI:
    """Собрать приложение: логирование, middleware, роутеры, обработчики."""
    settings = get_settings()
    configure_logging()

    app = FastAPI(
        title="ИИ-ассистент по проектной деятельности",
        version=settings.APP_VERSION,
        docs_url="/docs" if settings.DEBUG else None,
        redoc_url=None,
        openapi_url="/openapi.json" if settings.DEBUG else None,
    )
    app.add_middleware(RequestIDMiddleware)
    app.include_router(health_router)

    app.add_exception_handler(StarletteHTTPException, _http_exception_handler)
    app.add_exception_handler(RequestValidationError, _validation_exception_handler)
    app.add_exception_handler(Exception, _unhandled_exception_handler)
    return app


app = create_app()
