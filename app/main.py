"""Фабрика FastAPI-приложения и глобальные обработчики ошибок.

Конверт ошибок `{"error": {code, message, details}}` применяется только к
`/api/*`; `/health` и `/health/live` отвечают собственными телами
(docs/research/03-cross-cutting-contracts.md §FR-1, §FR-10).
"""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from urllib.parse import quote

import structlog
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api.ask import router as ask_router
from app.api.auth import router as auth_router
from app.api.chats import router as chats_router
from app.api.deps import AuthRequired, CsrfInvalid
from app.api.errors import error_response
from app.api.errors import request_id as _request_id
from app.api.health import router as health_router
from app.api.messages import router as messages_router
from app.api.profile import router as profile_router
from app.core.config import get_settings
from app.core.logging import configure_logging
from app.core.request_id import RequestIDMiddleware
from app.core.security_headers import SecurityHeadersMiddleware, security_headers
from app.db.session import get_sessionmaker
from app.services.rag_answer import shutdown_rag_service
from app.services.session_cleanup import session_cleanup_loop, wait_stopped
from app.web.router import BASE_DIR as WEB_DIR
from app.web.router import router as web_router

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


async def _http_exception_handler(request: Request, exc: StarletteHTTPException) -> JSONResponse:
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
    fields = {".".join(str(part) for part in error["loc"]): error["msg"] for error in exc.errors()}
    if _is_api(request):
        return error_response(
            request,
            status_code=422,
            code="validation_error",
            message="Некорректные данные запроса",
            details={"fields": fields},
        )
    return JSONResponse(status_code=422, content={"detail": exc.errors()})


async def _auth_required_handler(
    request: Request, _exc: AuthRequired
) -> JSONResponse | RedirectResponse:
    """API без сессии — 401; страница — 303 на `/auth?next=<путь>`."""
    if _is_api(request):
        return error_response(
            request,
            status_code=401,
            code="unauthorized",
            message="Требуется вход в аккаунт",
        )
    path = request.url.path or "/"
    if request.url.query:
        path = f"{path}?{request.url.query}"
    return RedirectResponse(url=f"/auth?next={quote(path, safe='/')}", status_code=303)


async def _csrf_invalid_handler(request: Request, _exc: CsrfInvalid) -> JSONResponse:
    if _is_api(request):
        return error_response(
            request,
            status_code=403,
            code="csrf_invalid",
            message="CSRF-токен отсутствует или недействителен",
        )
    return JSONResponse(
        status_code=403,
        content={"detail": "CSRF-токен отсутствует или недействителен"},
        headers={"X-Request-ID": _request_id(request)},
    )


async def _unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    method = request.method
    route = request.url.path
    # ServerErrorMiddleware стоит снаружи user-middleware, поэтому заголовки
    # безопасности и X-Request-ID проставляем здесь вручную.
    request_id = _request_id(request)
    headers = security_headers(request.url.scheme)
    if request_id:
        headers["X-Request-ID"] = request_id
    if _is_api(request):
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
            headers=headers,
        )
    _error_logger.exception("unhandled_error", route=route, method=method, request_id=request_id)
    return JSONResponse(
        status_code=500, content={"detail": "Internal Server Error"}, headers=headers
    )


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Запустить суточную уборку сессий и остановить её при завершении."""
    task = asyncio.create_task(session_cleanup_loop(get_sessionmaker()))
    app.state.session_cleanup_task = task
    try:
        yield
    finally:
        task.cancel()
        await wait_stopped(task)
        await shutdown_rag_service()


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
        lifespan=lifespan,
    )
    app.add_middleware(RequestIDMiddleware)
    app.add_middleware(SecurityHeadersMiddleware)
    app.mount(
        "/static",
        StaticFiles(directory=str(WEB_DIR / "static")),
        name="static",
    )
    app.include_router(health_router)
    app.include_router(auth_router)
    app.include_router(profile_router)
    app.include_router(ask_router)
    app.include_router(messages_router)
    app.include_router(chats_router)
    app.include_router(web_router)

    app.add_exception_handler(StarletteHTTPException, _http_exception_handler)
    app.add_exception_handler(RequestValidationError, _validation_exception_handler)
    app.add_exception_handler(AuthRequired, _auth_required_handler)
    app.add_exception_handler(CsrfInvalid, _csrf_invalid_handler)
    app.add_exception_handler(Exception, _unhandled_exception_handler)
    return app


app = create_app()
