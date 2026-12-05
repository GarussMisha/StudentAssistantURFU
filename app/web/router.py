"""Страница чата: серверный каркас, статика и начальное состояние.

Без валидной сессии запрос перенаправляется `303` на `/auth?next=/` (web-chat).
"""

import asyncio
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse

from app.api.deps import AuthContext, get_auth
from app.api.health import kb_status, load_kb_stats
from app.core.config import get_settings
from app.web.templating import BASE_DIR, templates

router = APIRouter(tags=["web"])

EXAMPLES = (
    "Что такое Scrum и зачем он нужен?",
    "Какие процессы управления проектом включает ГОСТ Р 54869-2011?",
    "Чем Kanban отличается от Scrum?",
)


async def current_kb_status() -> str:
    """Статус корпуса для баннера; недоступная БД не ломает страницу."""
    try:
        async with asyncio.timeout(2):
            stats = await load_kb_stats()
    except Exception:  # noqa: BLE001 — страница важнее диагностики
        return "degraded"
    return kb_status(stats) if stats is not None else "degraded"


@router.get("/", response_class=HTMLResponse)
async def chat_page(
    request: Request,
    context: Annotated[AuthContext, Depends(get_auth)],
) -> HTMLResponse:
    """Каркас чата; лента и список подгружаются из API."""
    settings = get_settings()
    return templates.TemplateResponse(
        request=request,
        name="chat.html",
        context={
            "timezone": settings.APP_TIMEZONE,
            "kb_status": await current_kb_status(),
            "examples": EXAMPLES,
            "app_version": settings.APP_VERSION,
            "csrf_token": context.session.csrf_token,
            "email": context.user.email,
            "avatar": context.user.email[:1].upper(),
        },
    )


__all__ = ["BASE_DIR", "router"]
