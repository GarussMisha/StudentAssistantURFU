"""Временный эндпоинт ответа на вопрос.

Контракт — `openspec/changes/add-rag-answering/specs/api-contracts/spec.md`:
нестриминговый JSON-ответ. До M2 (`POST /api/messages` + SSE) эндпоинт
доступен без сессии и будет заменён; ошибки отдаются в общем конверте.
"""

from dataclasses import asdict
from typing import Annotated, Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, StringConstraints

from app.api.errors import error_response
from app.rag.answer import RagResult
from app.rag.embeddings import EmbeddingError
from app.rag.llm import LLMError
from app.rag.retrieval import RetrievalError
from app.services.rag_answer import build_rag_service

router = APIRouter(prefix="/api", tags=["ask"])

AskText = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)
]


class AskRequest(BaseModel):
    """Вопрос пользователя; после `strip()` непустой и ≤ 2000 символов."""

    text: AskText


def answer_payload(result: RagResult) -> dict[str, Any]:
    """Сериализовать `RagResult` в JSON-контракт `snake_case`."""
    return {
        "status": result.status,
        "content_md": result.content_md,
        "sources": [asdict(source) for source in result.sources],
        "meta": asdict(result.meta),
    }


@router.post("/ask")
async def ask(payload: AskRequest, request: Request) -> JSONResponse:
    """Ответ по базе знаний; без сессии до появления аутентификации (M3)."""
    try:
        async with build_rag_service() as service:
            result = await service.ask(payload.text)
    except LLMError:
        return error_response(
            request,
            status_code=503,
            code="llm_unavailable",
            message="Сервис генерации временно недоступен",
        )
    except (EmbeddingError, RetrievalError):
        return error_response(
            request,
            status_code=503,
            code="service_unavailable",
            message="Поиск по базе знаний временно недоступен",
        )
    return JSONResponse(content=answer_payload(result))
