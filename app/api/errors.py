"""Конверт ошибок JSON API `/api/*`.

Контракт — `docs/research/03-cross-cutting-contracts.md` FR-1, FR-9: код,
сообщение на русском и `details.request_id` с заголовком `X-Request-ID`.
"""

from typing import Any

from fastapi import Request
from fastapi.responses import JSONResponse


def request_id(request: Request) -> str:
    """Идентификатор из middleware или пустая строка."""
    return getattr(request.state, "request_id", "") or ""


def error_response(
    request: Request,
    *,
    status_code: int,
    code: str,
    message: str,
    details: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    """Собрать ответ в конверте ошибок и запомнить код для access-лога."""
    current_id = request_id(request)
    request.state.error_code = code
    payload_details: dict[str, Any] = {"request_id": current_id}
    if details:
        payload_details.update(details)
    response_headers = {"X-Request-ID": current_id}
    if headers:
        response_headers.update(headers)
    return JSONResponse(
        status_code=status_code,
        content={
            "error": {
                "code": code,
                "message": message,
                "details": payload_details,
            }
        },
        headers=response_headers,
    )
