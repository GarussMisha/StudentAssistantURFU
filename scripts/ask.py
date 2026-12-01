"""CLI ответа на вопрос по базе знаний.

Запуск: `uv run python scripts/ask.py "вопрос"` или `--json`.
Коды возврата: 0 — ответ получен (`grounded`, `ungrounded` или `no_answer`),
1 — сбой LLM, эмбеддингов или индекса, 2 — ошибка конфигурации.
"""

import argparse
import asyncio
import json
import sys
from collections.abc import Callable, Sequence
from dataclasses import asdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.rag.answer import RagResult  # noqa: E402
from app.rag.embeddings import EmbeddingError  # noqa: E402
from app.rag.llm import LLMError  # noqa: E402
from app.rag.retrieval import RetrievalError  # noqa: E402
from app.services.rag_answer import build_rag_service  # noqa: E402
from pydantic import ValidationError  # noqa: E402

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_CONFIG = 2

ServiceFactory = Callable[..., object]


class ConfigError(Exception):
    """Сервис не удалось собрать из-за конфигурации."""


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ask.py",
        description="Ответ на вопрос по проиндексированной базе знаний",
    )
    parser.add_argument("question", help="вопрос пользователя")
    parser.add_argument(
        "--json", action="store_true", help="вывести RagResult в JSON"
    )
    return parser


def format_answer(result: RagResult) -> str:
    """Markdown-ответ с текстом и списком использованных источников."""
    lines = [result.content_md]
    if result.sources:
        lines.extend(["", "**Источники:**", ""])
        for source in result.sources:
            lines.append(
                f"{source.source_no}. {source.document_title} — {source.heading_path}"
            )
    return "\n".join(lines)


async def run_cli(args: argparse.Namespace, service) -> int:
    result = await service.ask(args.question)
    if args.json:
        print(json.dumps(asdict(result), ensure_ascii=False, indent=2))
    else:
        print(format_answer(result))
    return EXIT_OK


async def _run(args: argparse.Namespace, factory: ServiceFactory) -> int:
    try:
        context = factory()
    except Exception as exc:  # noqa: BLE001 — не удалось собрать сервис
        raise ConfigError(str(exc)) from exc
    async with context as service:  # type: ignore[attr-defined]
        return await run_cli(args, service)


def main(
    argv: Sequence[str] | None = None,
    *,
    service_factory: ServiceFactory | None = None,
) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    factory = service_factory or build_rag_service

    try:
        return asyncio.run(_run(args, factory))
    except (ConfigError, ValidationError) as exc:
        print(f"ошибка конфигурации: {exc}", file=sys.stderr)
        return EXIT_CONFIG
    except (LLMError, EmbeddingError, RetrievalError) as exc:
        print(f"не удалось получить ответ: {exc}", file=sys.stderr)
        return EXIT_FAILED


if __name__ == "__main__":
    sys.exit(main())
