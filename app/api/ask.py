"""Отладочный эндпоинт ответа на вопрос.

Контракт — `openspec/specs/api-contracts/spec.md`: нестриминговый JSON-ответ,
необязательная история диалога. Как и остальные `/api/*`, требует сессию и CSRF;
ошибки отдаются в общем конверте.
"""

from dataclasses import asdict
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, StringConstraints

from app.api.deps import get_current_user, require_csrf
from app.api.errors import error_response
from app.rag.answer import RagResult
from app.rag.embeddings import EmbeddingError
from app.rag.history import ChatMessage
from app.rag.llm import LLMError
from app.rag.retrieval import RetrievalError
from app.services.rag_answer import get_rag_service
from app.services.streams import (
    LLMScheduler,
    SchedulerBusy,
    SchedulerTimeout,
    get_scheduler,
)

router = APIRouter(prefix="/api", tags=["ask"])

AskText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
HistoryText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=800)]


class HistoryItem(BaseModel):
    """Реплика истории: роль и текст до 800 символов."""

    role: Literal["user", "assistant"]
    content: HistoryText


class AskRequest(BaseModel):
    """Вопрос и необязательная история; вопрос после `strip()` непустой."""

    text: AskText
    history: list[HistoryItem] = Field(default_factory=list, max_length=6)


def answer_payload(result: RagResult) -> dict[str, Any]:
    """Сериализовать `RagResult` в JSON-контракт `snake_case`."""
    return {
        "status": result.status,
        "content_md": result.content_md,
        "sources": [asdict(source) for source in result.sources],
        "meta": asdict(result.meta),
    }


@router.post("/ask")
async def ask(
    payload: AskRequest,
    request: Request,
    _user: Annotated[object, Depends(get_current_user)],
    _csrf: Annotated[None, Depends(require_csrf)],
    scheduler: Annotated[LLMScheduler, Depends(get_scheduler)],
) -> JSONResponse:
    """Ответ по базе знаний в контексте владельца сессии."""
    history = [ChatMessage(role=item.role, content=item.content) for item in payload.history]
    try:
        ticket = scheduler.admit()
    except SchedulerBusy:
        return error_response(
            request,
            status_code=503,
            code="llm_busy",
            message="Все слоты генерации заняты, попробуйте позже",
        )
    try:
        try:
            await ticket.acquire()
        except SchedulerTimeout:
            return error_response(
                request,
                status_code=503,
                code="llm_busy",
                message="Ожидание генерации истекло, попробуйте ещё раз",
            )
        try:
            service = get_rag_service()
            result = await service.ask(payload.text, history or None)
        except LLMError:
            return error_response(
                request,
                status_code=503,
                code="llm_unavailable",
                message="Сервис генерации временно недоступен",
            )
        except EmbeddingError, RetrievalError:
            return error_response(
                request,
                status_code=503,
                code="service_unavailable",
                message="Поиск по базе знаний временно недоступен",
            )
    finally:
        await ticket.release()
    return JSONResponse(content=answer_payload(result))
