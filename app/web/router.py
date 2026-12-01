"""Страница чата: серверный каркас, статика и начальное состояние.

До M3 страница открыта без сессии; после появления auth здесь появится
редирект на `/auth?next=/` (web-chat spec).
"""

import asyncio
from pathlib import Path

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

from app.api.health import kb_status, load_kb_stats
from app.core.config import get_settings

BASE_DIR = Path(__file__).resolve().parent
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))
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
async def chat_page(request: Request) -> HTMLResponse:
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
        },
    )
