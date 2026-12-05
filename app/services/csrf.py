"""CSRF: double-submit для гостя и сравнение с токеном сессии.

Контракт — docs/research/03 §5.3 (CC-34): токен приходит в `X-CSRF-Token` или
hidden-поле формы, cookie `csrf_token` — только транспорт, источник истины — БД.
"""

import secrets

from fastapi import Request

FORM_CONTENT_TYPES = (
    "application/x-www-form-urlencoded",
    "multipart/form-data",
)


async def request_csrf_token(request: Request) -> str:
    """Достать токен из заголовка или поля формы."""
    header = request.headers.get("X-CSRF-Token")
    if header:
        return header
    content_type = request.headers.get("content-type", "")
    if content_type.startswith(FORM_CONTENT_TYPES):
        form = await request.form()
        value = form.get("csrf_token")
        if isinstance(value, str):
            return value
    return ""


async def anonymous_double_submit_valid(request: Request) -> bool:
    """Проверить анонимный double-submit: cookie и представленный токен равны."""
    cookie = request.cookies.get("csrf_token") or ""
    token = await request_csrf_token(request)
    if not cookie or not token:
        return False
    return secrets.compare_digest(cookie, token)


def session_csrf_valid(expected: str, presented: str) -> bool:
    """Сравнить представленный токен с CSRF-токеном сессии."""
    if not expected or not presented:
        return False
    return secrets.compare_digest(expected, presented)
