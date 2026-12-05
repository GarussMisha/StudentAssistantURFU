"""CSRF: заголовок, форма и сравнение с токеном сессии."""

from app.services.csrf import (
    anonymous_double_submit_valid,
    request_csrf_token,
    session_csrf_valid,
)
from starlette.requests import Request


def _request(headers: dict[str, str]) -> Request:
    raw_headers = [
        (key.lower().encode(), value.encode()) for key, value in headers.items()
    ]
    return Request({"type": "http", "method": "POST", "headers": raw_headers})


async def test_token_from_header():
    request = _request({"X-CSRF-Token": "abc"})

    assert await request_csrf_token(request) == "abc"


async def test_token_absent():
    request = _request({"Content-Type": "application/json"})

    assert await request_csrf_token(request) == ""


async def test_anonymous_double_submit():
    valid = _request(
        {"cookie": "csrf_token=abc", "X-CSRF-Token": "abc"}
    )
    missing = _request({"cookie": "csrf_token=abc"})
    foreign = _request({"cookie": "csrf_token=abc", "X-CSRF-Token": "zzz"})

    assert await anonymous_double_submit_valid(valid) is True
    assert await anonymous_double_submit_valid(missing) is False
    assert await anonymous_double_submit_valid(foreign) is False


def test_session_token_comparison():
    assert session_csrf_valid("abc", "abc") is True
    assert session_csrf_valid("abc", "zzz") is False
    assert session_csrf_valid("", "abc") is False
    assert session_csrf_valid("abc", "") is False
