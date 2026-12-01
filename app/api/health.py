"""Health-эндпоинты: liveness и сводная проверка состояния сервиса.

Контракт: docs/research/03-cross-cutting-contracts.md §FR-10 (CC-08, CC-33,
CC-36). `llm`/`embedding` пока не опрашиваются и возвращают `unknown`;
`qdrant` считается `ok`, если HTTP-API отвечает, даже без коллекции.
"""

import asyncio
from dataclasses import dataclass
from datetime import UTC, datetime

import httpx
import structlog
from fastapi import APIRouter
from fastapi.responses import JSONResponse, PlainTextResponse
from sqlalchemy import case, func, select, text

from app.api.probes import probe_provider
from app.core.config import get_settings
from app.db.models import INTERMEDIATE_STATUSES, KbDocument
from app.db.session import get_engine, get_sessionmaker

logger = structlog.get_logger(__name__)

router = APIRouter(tags=["health"])

PROBE_TIMEOUT_SECONDS = 3
NOT_OK_VALUES = frozenset({"degraded", "down"})


@dataclass(frozen=True)
class KbStats:
    """Агрегаты `kb_documents` для `/health`."""

    total: int = 0
    indexed: int = 0
    chunks: int = 0
    indexed_at: datetime | None = None
    failed: int = 0
    in_progress: int = 0


def kb_status(stats: KbStats) -> str:
    """`degraded` → `not_indexed` → `empty` → `ok` (по приоритету)."""
    if stats.failed > 0 or stats.in_progress > 0:
        return "degraded"
    if stats.total == 0:
        return "empty"
    if stats.indexed == 0:
        return "not_indexed"
    return "ok"


def overall_status(
    *,
    db_ok: bool,
    qdrant_ok: bool,
    llm: str,
    embedding: str,
    kb: str,
) -> str:
    """`down` только при `db: down`; `unknown` статус не понижает."""
    if not db_ok:
        return "down"
    if not qdrant_ok:
        return "degraded"
    if llm in NOT_OK_VALUES or embedding in NOT_OK_VALUES:
        return "degraded"
    if kb != "ok":
        return "degraded"
    return "ok"


async def check_db() -> bool:
    """Доступность PostgreSQL: `SELECT 1` с коротким таймаутом."""
    try:
        async with asyncio.timeout(PROBE_TIMEOUT_SECONDS):
            async with get_engine().connect() as connection:
                await connection.execute(text("SELECT 1"))
        return True
    except Exception:  # noqa: BLE001 — недоступность любой природы = down
        return False


async def check_qdrant() -> bool:
    """Доступность HTTP-API Qdrant (наличие коллекции не требуется)."""
    url = get_settings().QDRANT_URL.rstrip("/")
    try:
        async with httpx.AsyncClient(timeout=PROBE_TIMEOUT_SECONDS) as client:
            response = await client.get(f"{url}/collections")
        return response.status_code < 500
    except Exception:  # noqa: BLE001 — таймаут/соединение = down
        return False


async def probe_components() -> tuple[str, str]:
    """Статусы `llm` и `embedding` через `/models`; сбой не роняет health."""
    settings = get_settings()
    try:
        llm, embedding = await asyncio.gather(
            probe_provider(
                base_url=settings.LLM_BASE_URL,
                api_key=settings.LLM_API_KEY,
                model=settings.LLM_MODEL,
            ),
            probe_provider(
                base_url=settings.EMBEDDING_BASE_URL,
                api_key=settings.EMBEDDING_API_KEY,
                model=settings.EMBEDDING_MODEL,
            ),
        )
    except Exception:  # noqa: BLE001 — health не должен падать из-за пробника
        logger.exception("probe_failed")
        return "unknown", "unknown"
    return llm, embedding


async def load_kb_stats() -> KbStats | None:
    """Один агрегатный запрос по `kb_documents`."""
    try:
        async with get_sessionmaker()() as session:
            row = (
                await session.execute(
                    select(
                        func.count().label("total"),
                        func.count()
                        .filter(KbDocument.status == "indexed")
                        .label("indexed"),
                        func.coalesce(
                            func.sum(
                                case(
                                    (
                                        KbDocument.status == "indexed",
                                        KbDocument.chunks_count,
                                    ),
                                    else_=0,
                                )
                            ),
                            0,
                        ).label("chunks"),
                        func.max(KbDocument.indexed_at)
                        .filter(KbDocument.status == "indexed")
                        .label("indexed_at"),
                        func.count()
                        .filter(KbDocument.status == "failed")
                        .label("failed"),
                        func.count()
                        .filter(KbDocument.status.in_(INTERMEDIATE_STATUSES))
                        .label("in_progress"),
                    )
                )
            ).one()
        return KbStats(
            total=int(row.total),
            indexed=int(row.indexed),
            chunks=int(row.chunks or 0),
            indexed_at=row.indexed_at,
            failed=int(row.failed),
            in_progress=int(row.in_progress),
        )
    except Exception:  # noqa: BLE001 — health не должен падать из-за БД
        logger.exception("kb_stats_failed")
        return None


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


@router.get("/health/live", response_class=PlainTextResponse, include_in_schema=False)
async def health_live() -> PlainTextResponse:
    """Liveness: процесс жив и не зависит от БД, Qdrant, LLM и эмбеддингов."""
    return PlainTextResponse("ok")


@router.get("/health")
async def health() -> JSONResponse:
    """Сводная проверка состояния: `200` или `503` при `db: down`."""
    settings = get_settings()
    db_ok, qdrant_ok, (llm_status, embedding_status) = await asyncio.gather(
        check_db(), check_qdrant(), probe_components()
    )
    stats = await load_kb_stats() if db_ok else None

    if db_ok and stats is not None:
        corpus = kb_status(stats)
        documents = stats.indexed
        chunks = stats.chunks
        indexed_at = _iso(stats.indexed_at)
    else:
        corpus = "degraded"
        documents = 0
        chunks = 0
        indexed_at = None

    status = overall_status(
        db_ok=db_ok,
        qdrant_ok=qdrant_ok,
        llm=llm_status,
        embedding=embedding_status,
        kb=corpus,
    )
    body = {
        "status": status,
        "version": settings.APP_VERSION,
        "checked_at": _iso(datetime.now(UTC)),
        "components": {
            "db": "ok" if db_ok else "down",
            "qdrant": "ok" if qdrant_ok else "down",
            "embedding": embedding_status,
            "llm": llm_status,
            "kb": {
                "status": corpus,
                "documents": documents,
                "chunks": chunks,
                "indexed_at": indexed_at,
            },
        },
    }
    return JSONResponse(status_code=200 if db_ok else 503, content=body)
