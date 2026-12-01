"""Smoke-прогон качества ответов (M1).

In-process вызов `RagService.ask` по `eval/dataset.yaml`, формальные проверки,
`eval/runs/<ts>/answers.json` + `worksheet.md` и `eval/report.md`.
Коды возврата: 0 — пороги выполнены, 1 — не выполнены, 2 — ошибка входа.
"""

import argparse
import asyncio
import json
import subprocess
import sys
from collections.abc import Callable, Mapping, Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from time import perf_counter
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import yaml  # noqa: E402
from app.core.config import Settings, get_settings  # noqa: E402
from app.db.models import KbDocument  # noqa: E402
from app.db.session import dispose_engine, get_sessionmaker  # noqa: E402
from app.rag import ids  # noqa: E402
from app.rag.answer import RagResult  # noqa: E402
from app.rag.embeddings import EmbeddingError  # noqa: E402
from app.rag.llm import LLMError  # noqa: E402
from app.rag.retrieval import RetrievalError  # noqa: E402
from app.services.rag_answer import build_rag_service  # noqa: E402
from sqlalchemy import select  # noqa: E402

from eval.checks import aggregate, evaluate, threshold_failures  # noqa: E402
from eval.dataset import DatasetError, Question, load_dataset  # noqa: E402

EVAL_DIR = ROOT / "eval"
DATASET_PATH = EVAL_DIR / "dataset.yaml"
RUNS_DIR = EVAL_DIR / "runs"
REPORT_PATH = EVAL_DIR / "report.md"

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_INPUT = 2

DEPENDENCY_ERRORS = (LLMError, EmbeddingError, RetrievalError)
ServiceFactory = Callable[[Settings | None], AbstractAsyncContextManager[Any]]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="run.py",
        description="Smoke-прогон ответов по базе знаний (M1)",
    )
    parser.add_argument(
        "--dataset",
        default=str(DATASET_PATH),
        help="путь к YAML-датасету (по умолчанию eval/dataset.yaml)",
    )
    parser.add_argument(
        "--only",
        default="",
        metavar="ID,ID",
        help="прогнать только перечисленные вопросы",
    )
    return parser


def _hex(value: Any) -> str:
    if isinstance(value, (bytes, bytearray, memoryview)):
        return bytes(value).hex()
    return str(value or "")


async def load_corpus() -> tuple[dict[str, str], str]:
    """Индексированные документы (`doc_key → material_type`) и хеш корпуса."""
    try:
        async with get_sessionmaker()() as session:
            rows = (
                await session.execute(
                    select(KbDocument.doc_key, KbDocument.material_type, KbDocument.content_sha256)
                    .where(KbDocument.status == "indexed")
                )
            ).all()
    finally:
        await dispose_engine()

    indexed = {str(doc_key): str(material_type) for doc_key, material_type, _ in rows}
    items = [
        (str(doc_key), _hex(content))
        for doc_key, _material_type, content in rows
        if content is not None
    ]
    return indexed, ids.corpus_content_hash(items)


def _source_payload(result: RagResult) -> list[dict[str, Any]]:
    return [asdict(source) for source in result.sources]


def make_record(
    question: Question,
    *,
    result: RagResult | None,
    duration_ms: int,
    error: str | None = None,
) -> dict[str, Any]:
    """Запись ответа с формальными проверками и вердиктом."""
    status = result.status if result is not None else "error"
    sources = _source_payload(result) if result is not None else []
    checks = evaluate(
        subset=question.subset,
        status=status,
        expected_documents=question.expected_documents,
        sources=sources,
        error=error,
    )
    return {
        "id": question.id,
        "subset": question.subset,
        "question": question.question,
        "expected_documents": list(question.expected_documents),
        "expected_heading": question.expected_heading,
        "status": status,
        "content_md": result.content_md if result is not None else "",
        "sources": sources,
        "meta": asdict(result.meta) if result is not None else {},
        "duration_ms": duration_ms,
        "error": error,
        "checks": checks,
        "passed": all(checks.values()),
    }


async def run_questions(
    questions: Sequence[Question],
    service: Any,
) -> list[dict[str, Any]]:
    """Последовательный прогон; сбой вопроса не останавливает остальные."""
    records: list[dict[str, Any]] = []
    for number, question in enumerate(questions, start=1):
        started = perf_counter()
        print(f"[{number}/{len(questions)}] {question.id}: {question.question}")
        try:
            result = await service.ask(question.question)
        except DEPENDENCY_ERRORS as exc:
            duration_ms = int((perf_counter() - started) * 1000)
            records.append(
                make_record(
                    question,
                    result=None,
                    duration_ms=duration_ms,
                    error=f"{type(exc).__name__}: {exc}",
                )
            )
            continue
        duration_ms = int((perf_counter() - started) * 1000)
        records.append(
            make_record(question, result=result, duration_ms=duration_ms)
        )
    return records


def _git_commit() -> str:
    try:
        output = subprocess.run(
            ["git", "-C", str(ROOT), "rev-parse", "--short", "HEAD"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    return output.stdout.strip() or "unknown"


def _config_snapshot(settings: Settings) -> dict[str, Any]:
    return {
        "commit": _git_commit(),
        "llm_model": settings.LLM_MODEL,
        "embedding_model": settings.EMBEDDING_MODEL,
        "retrieval_score_threshold": settings.RETRIEVAL_SCORE_THRESHOLD,
        "retrieval_top_k": settings.RETRIEVAL_TOP_K,
        "llm_temperature": settings.LLM_TEMPERATURE,
        "llm_max_tokens": settings.LLM_MAX_TOKENS,
    }


def _previous_config(report_path: Path) -> dict[str, Any] | None:
    if not report_path.is_file():
        return None
    text = report_path.read_text(encoding="utf-8")
    marker = "```yaml\n"
    start = text.find(marker)
    if start == -1:
        return None
    end = text.find("```", start + len(marker))
    if end == -1:
        return None
    try:
        data = yaml.safe_load(text[start + len(marker) : end])
    except yaml.YAMLError:
        return None
    return data if isinstance(data, dict) else None


def _cell(value: Any) -> str:
    return str(value).replace("|", "\\|").replace("\n", "<br>")


def _checks_summary(checks: Mapping[str, bool]) -> str:
    failed = [name for name, value in checks.items() if not value]
    return "ok" if not failed else ", ".join(failed)


def write_worksheet(path: Path, records: Sequence[Mapping[str, Any]]) -> None:
    lines = [
        "# Smoke-прогон: worksheet",
        "",
        "| id | subset | вопрос | статус | источники | проверки | ответ |",
        "|---|---|---|---|---|---|---|",
    ]
    for record in records:
        documents = ", ".join(
            str(source.get("doc_key", "")) for source in record["sources"]
        )
        lines.append(
            "| "
            + " | ".join(
                [
                    _cell(record["id"]),
                    _cell(record["subset"]),
                    _cell(record["question"]),
                    _cell(record["status"]),
                    _cell(documents),
                    _cell(_checks_summary(record["checks"])),
                    _cell(record["content_md"]),
                ]
            )
            + " |"
        )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")


def write_report(
    path: Path,
    *,
    config: Mapping[str, Any],
    corpus_hash: str,
    records: Sequence[Mapping[str, Any]],
    metrics: Mapping[str, Any],
    failures: Sequence[str],
) -> None:
    previous = _previous_config(path)
    incomparable = bool(
        previous
        and (
            previous.get("llm_model") != config.get("llm_model")
            or previous.get("corpus_content_hash") != corpus_hash
        )
    )
    verdict = "принято" if not failures else "не принято"

    lines = [
        "# Оценка качества: smoke-прогон (M1)",
        "",
        "```yaml",
        yaml.safe_dump(
            {**config, "corpus_content_hash": corpus_hash},
            allow_unicode=True,
            sort_keys=False,
        ).strip(),
        "```",
        "",
    ]
    if incomparable:
        lines.extend(
            [
                "> ⚠️ Результат несравним с предыдущим отчётом: изменились модель "
                "или корпус.",
                "",
            ]
        )
    lines.extend(
        [
            "## Вопросы",
            "",
            "| id | subset | вопрос | статус | источники | проверки | вердикт |",
            "|---|---|---|---|---|---|---|",
        ]
    )
    for record in records:
        documents = ", ".join(
            str(source.get("doc_key", "")) for source in record["sources"]
        )
        lines.append(
            "| "
            + " | ".join(
                [
                    _cell(record["id"]),
                    _cell(record["subset"]),
                    _cell(record["question"]),
                    _cell(record["status"]),
                    _cell(documents),
                    _cell(_checks_summary(record["checks"])),
                    _cell("пройден" if record["passed"] else "не пройден"),
                ]
            )
            + " |"
        )

    lines.extend(
        [
            "",
            "## Агрегаты",
            "",
            f"- grounded_pass: {metrics['grounded_pass']}/{metrics['grounded_total']}",
            f"- ungrounded_pass: {metrics['ungrounded_pass']}/"
            f"{metrics['ungrounded_total']}",
            f"- citation_validity: {float(metrics['citation_validity']):.0%}",
            f"- failures: {metrics['failures']}",
            "",
            f"**Вердикт: {verdict}.**",
        ]
    )
    if failures:
        lines.extend(["", "Не выполнены пороги:"])
        lines.extend(f"- {failure}" for failure in failures)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")


def _unique_run_dir(now: datetime) -> Path:
    base = RUNS_DIR / now.strftime("%Y-%m-%d_%H%M")
    candidate = base
    suffix = 2
    while candidate.exists():
        candidate = base.with_name(f"{base.name}_{suffix}")
        suffix += 1
    candidate.mkdir(parents=True)
    return candidate


def print_summary(metrics: Mapping[str, Any], failures: Sequence[str]) -> None:
    print()
    print(
        f"grounded_pass: {metrics['grounded_pass']}/{metrics['grounded_total']}  "
        f"ungrounded_pass: {metrics['ungrounded_pass']}/{metrics['ungrounded_total']}  "
        f"citation_validity: {float(metrics['citation_validity']):.0%}  "
        f"failures: {metrics['failures']}"
    )
    if failures:
        print("не принято:")
        for failure in failures:
            print(f"- {failure}")
    else:
        print("вердикт: принято")


async def _run(
    args: argparse.Namespace,
    *,
    service_factory: ServiceFactory | None,
    indexed: Mapping[str, str] | None,
    corpus_hash: str | None,
    settings: Settings | None,
) -> int:
    settings = settings or get_settings()
    dataset_path = Path(args.dataset)
    only = [item.strip() for item in args.only.split(",") if item.strip()]

    if indexed is None or corpus_hash is None:
        try:
            loaded_indexed, loaded_hash = await load_corpus()
        except Exception as exc:  # noqa: BLE001 — БД недоступна
            print(f"не удалось прочитать корпус: {exc}", file=sys.stderr)
            return EXIT_INPUT
        indexed = loaded_indexed
        corpus_hash = loaded_hash

    try:
        dataset = load_dataset(
            dataset_path, indexed=indexed, corpus_hash=corpus_hash
        )
        questions = dataset.select(only)
    except DatasetError as exc:
        print(f"ошибка датасета: {exc}", file=sys.stderr)
        return EXIT_INPUT

    factory = service_factory or build_rag_service
    async with factory(settings) as service:
        records = await run_questions(questions, service)

    metrics = aggregate(records)
    failures = threshold_failures(metrics)
    now = datetime.now(UTC)
    config = _config_snapshot(settings)
    run_dir = _unique_run_dir(now)
    answers = {
        "generated_at": now.isoformat(),
        "corpus_content_hash": corpus_hash,
        "config": config,
        "metrics": metrics,
        "questions": records,
    }
    (run_dir / "answers.json").write_text(
        json.dumps(answers, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    write_worksheet(run_dir / "worksheet.md", records)
    write_report(
        REPORT_PATH,
        config=config,
        corpus_hash=corpus_hash,
        records=records,
        metrics=metrics,
        failures=failures,
    )
    print_summary(metrics, failures)

    if all(record["error"] for record in records):
        print("все вопросы завершились ошибкой зависимостей", file=sys.stderr)
        return EXIT_INPUT
    return EXIT_OK if not failures else EXIT_FAILED


def main(
    argv: Sequence[str] | None = None,
    *,
    service_factory: ServiceFactory | None = None,
    indexed: Mapping[str, str] | None = None,
    corpus_hash: str | None = None,
    settings: Settings | None = None,
) -> int:
    args = build_parser().parse_args(argv)
    return asyncio.run(
        _run(
            args,
            service_factory=service_factory,
            indexed=indexed,
            corpus_hash=corpus_hash,
            settings=settings,
        )
    )


if __name__ == "__main__":
    sys.exit(main())
