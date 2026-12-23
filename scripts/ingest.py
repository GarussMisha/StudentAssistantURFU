"""CLI индексации корпуса базы знаний.

Запуск: `uv run python scripts/ingest.py [--doc KEY] [--force] [--dry-run]
[--verify] [--recreate-collection]`. Коды возврата: 0 — все indexed/skip,
1 — есть failed или расхождения `--verify`, 2 — конфигурация/манифест/пустой
корпус/БД/размерность (04 FR-10).
"""

import argparse
import asyncio
import sys
from collections.abc import Callable, Sequence
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.db.session import dispose_engine  # noqa: E402
from app.rag.manifest import ManifestError  # noqa: E402
from app.rag.qdrant import DimensionMismatchError  # noqa: E402
from app.services.kb_ingest import (  # noqa: E402
    IngestConfigError,
    IngestReport,
    KbIngestService,
)
from sqlalchemy.exc import SQLAlchemyError  # noqa: E402

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_CONFIG = 2


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ingest.py",
        description="Индексация корпуса базы знаний (data/kb → md/ → Qdrant + PostgreSQL)",
    )
    parser.add_argument("--doc", metavar="DOC_KEY", help="обработать один документ")
    parser.add_argument(
        "--force", action="store_true", help="игнорировать хеши и переиндексировать всё"
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="конвертация и чанкинг без записи в PostgreSQL и Qdrant",
    )
    parser.add_argument(
        "--verify",
        action="store_true",
        help="сверить PostgreSQL ↔ Qdrant ↔ md/ без изменений",
    )
    parser.add_argument(
        "--recreate-collection",
        action="store_true",
        help="пересоздать коллекцию Qdrant (полная переиндексация)",
    )
    return parser


def format_report(report: IngestReport) -> str:
    """Таблица `doc_key | статус | чанков | время | причина`."""
    headers = ("doc_key", "статус", "чанков", "время", "причина")
    rows: list[tuple[str, str, str, str, str]] = []
    for result in report.results:
        reason = result.reason or ""
        rows.append(
            (
                result.doc_key,
                result.status,
                str(result.chunks),
                f"{result.duration_ms:.1f} мс",
                reason,
            )
        )

    widths = [
        max([len(headers[index]), *(len(row[index]) for row in rows)])
        for index in range(len(headers))
    ]
    lines = [" | ".join(headers[i].ljust(widths[i]) for i in range(len(headers)))]
    lines.append("-+-".join("-" * width for width in widths))
    for row in rows:
        lines.append(" | ".join(row[i].ljust(widths[i]) for i in range(len(headers))))
    if report.corpus_content_hash:
        lines.append("")
        lines.append(f"corpus_content_hash: {report.corpus_content_hash}")
    return "\n".join(lines)


async def _close_service(service: KbIngestService) -> None:
    embedder = getattr(service, "embedder", None)
    index = getattr(service, "index", None)
    try:
        if embedder is not None and hasattr(embedder, "aclose"):
            await embedder.aclose()
    finally:
        try:
            # Ошибка закрытия эмбеддера не должна пропускать index и движок БД.
            if index is not None and hasattr(index, "close"):
                await index.close()
        finally:
            await dispose_engine()


async def run_cli(args: argparse.Namespace, service: KbIngestService) -> int:
    try:
        report = await service.run(
            doc_key=args.doc,
            force=args.force,
            dry_run=args.dry_run,
            verify=args.verify,
            recreate_collection=args.recreate_collection,
        )
    finally:
        await _close_service(service)

    print(format_report(report))

    if args.verify:
        if report.discrepancies:
            print("\nрасхождения:")
            for discrepancy in report.discrepancies:
                print(f"- {discrepancy}")
            return EXIT_FAILED
        print("\nрасхождений нет")
        return EXIT_OK

    if args.dry_run:
        print("\ndry-run: записи в PostgreSQL и Qdrant не выполнялись")
    return EXIT_FAILED if report.has_failed else EXIT_OK


def main(
    argv: Sequence[str] | None = None,
    *,
    service_factory: Callable[[], KbIngestService] | None = None,
) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    factory = service_factory or KbIngestService

    try:
        service = factory()
    except Exception as exc:  # noqa: BLE001 — ошибка конфигурации
        print(f"ошибка конфигурации: {exc}", file=sys.stderr)
        return EXIT_CONFIG

    try:
        return asyncio.run(run_cli(args, service))
    except ManifestError as exc:
        print(f"ошибка манифеста: {exc}", file=sys.stderr)
        return EXIT_CONFIG
    except IngestConfigError as exc:
        print(f"ошибка запуска: {exc}", file=sys.stderr)
        return EXIT_CONFIG
    except DimensionMismatchError as exc:
        print(f"ошибка индекса: {exc}", file=sys.stderr)
        return EXIT_CONFIG
    except SQLAlchemyError as exc:
        print(f"ошибка базы данных: {type(exc).__name__}", file=sys.stderr)
        return EXIT_CONFIG
    except Exception as exc:  # Qdrant/сеть и прочие внешние сбои
        import httpx
        from qdrant_client.http.exceptions import ResponseHandlingException, UnexpectedResponse

        if isinstance(exc, (httpx.HTTPError, UnexpectedResponse, ResponseHandlingException)):
            print(f"ошибка индекса: {type(exc).__name__}", file=sys.stderr)
            return EXIT_CONFIG
        raise


if __name__ == "__main__":
    sys.exit(main())
