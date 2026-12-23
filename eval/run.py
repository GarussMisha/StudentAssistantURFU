"""Прогон качества ответов по датасету и multi-turn диалогам.

In-process вызов `RagService.ask` по `eval/dataset.yaml` и `eval/multi_turn.yaml`,
формальные проверки и артефакты `eval/runs/<ts>/answers.json`,
`multi_turn.json`, `worksheet.md`. Пороги и вердикт считает `eval/report.py`.
Коды возврата: 0 — прогон завершён, 2 — ошибка датасета/конфигурации/зависимостей.
"""

import argparse
import asyncio
import json
import os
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

import httpx  # noqa: E402
from app.core.config import Settings, get_settings  # noqa: E402
from app.db.models import KbDocument  # noqa: E402
from app.db.session import dispose_engine, get_sessionmaker  # noqa: E402
from app.rag import ids  # noqa: E402
from app.rag.answer import RagResult  # noqa: E402
from app.rag.embeddings import EmbeddingError  # noqa: E402
from app.rag.history import ChatMessage  # noqa: E402
from app.rag.llm import LLMError  # noqa: E402
from app.rag.retrieval import RetrievalError  # noqa: E402
from app.services.rag_answer import build_rag_service  # noqa: E402
from sqlalchemy import select  # noqa: E402

from eval.checks import aggregate, evaluate, multi_turn_aggregate  # noqa: E402
from eval.dataset import (  # noqa: E402
    GROUNDED,
    DatasetError,
    Question,
    load_dataset,
)
from eval.multi_turn import Dialogue, load_multi_turn  # noqa: E402

EVAL_DIR = ROOT / "eval"
DATASET_PATH = EVAL_DIR / "dataset.yaml"
MULTI_TURN_PATH = EVAL_DIR / "multi_turn.yaml"
RUNS_DIR = EVAL_DIR / "runs"

EXIT_OK = 0
EXIT_INPUT = 2

HTTP_SMOKE_QUESTIONS = 5

DEPENDENCY_ERRORS = (LLMError, EmbeddingError, RetrievalError)
ServiceFactory = Callable[[Settings | None], AbstractAsyncContextManager[Any]]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="run.py",
        description="Прогон ответов по базе знаний (M4): датасет и multi-turn",
    )
    parser.add_argument(
        "--dataset",
        default=str(DATASET_PATH),
        help="путь к YAML-датасету (по умолчанию eval/dataset.yaml)",
    )
    parser.add_argument(
        "--multi-turn",
        default=str(MULTI_TURN_PATH),
        help="путь к multi-turn датасету (по умолчанию eval/multi_turn.yaml)",
    )
    parser.add_argument(
        "--only",
        default="",
        metavar="ID,ID",
        help="прогнать только перечисленные вопросы (multi-turn пропускается)",
    )
    parser.add_argument(
        "--repeat",
        type=int,
        default=1,
        metavar="N",
        help="число повторных прогонов для оценки стабильности",
    )
    parser.add_argument(
        "--http",
        default="",
        metavar="URL",
        help="smoke 5 вопросов против развёрнутого сервиса (вне порогов)",
    )
    parser.add_argument(
        "--allow-stale-corpus",
        action="store_true",
        help="не сверять датасет с локальной БД, если индекс недоступен с этой машины",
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
                    select(
                        KbDocument.doc_key,
                        KbDocument.material_type,
                        KbDocument.content_sha256,
                    ).where(KbDocument.status == "indexed")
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
    """Запись ответа с формальными проверками (без ручной оценки)."""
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


def make_turn_record(
    question: str,
    *,
    result: RagResult | None,
    duration_ms: int,
    error: str | None = None,
) -> dict[str, Any]:
    """Одна реплика multi-turn диалога."""
    return {
        "question": question,
        "status": result.status if result is not None else "error",
        "content_md": result.content_md if result is not None else "",
        "sources": _source_payload(result) if result is not None else [],
        "meta": asdict(result.meta) if result is not None else {},
        "duration_ms": duration_ms,
        "error": error,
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
        records.append(make_record(question, result=result, duration_ms=duration_ms))
    return records


async def run_dialogue(dialogue: Dialogue, service: Any) -> dict[str, Any]:
    """Диалог с накоплением истории; финальный ответ получает проверки."""
    history: list[ChatMessage] = []
    turns: list[dict[str, Any]] = []
    error: str | None = None
    for question in dialogue.turns:
        started = perf_counter()
        try:
            result = await service.ask(question, history=history)
        except DEPENDENCY_ERRORS as exc:
            duration_ms = int((perf_counter() - started) * 1000)
            turns.append(
                make_turn_record(
                    question,
                    result=None,
                    duration_ms=duration_ms,
                    error=f"{type(exc).__name__}: {exc}",
                )
            )
            error = turns[-1]["error"]
            break
        duration_ms = int((perf_counter() - started) * 1000)
        turns.append(make_turn_record(question, result=result, duration_ms=duration_ms))
        history.append(ChatMessage(role="user", content=question))
        history.append(ChatMessage(role="assistant", content=result.content_md))

    final = turns[-1] if turns else None
    checks = evaluate(
        subset=GROUNDED,
        status=final["status"] if final is not None else "error",
        expected_documents=dialogue.expected_documents,
        sources=final["sources"] if final is not None else [],
        error=final["error"] if final is not None else "no_turns",
    )
    return {
        "id": dialogue.id,
        "expected_documents": list(dialogue.expected_documents),
        "criterion": dialogue.criterion,
        "notes": dialogue.notes,
        "turns": turns,
        "final": final,
        "error": error,
        "checks": checks,
        "passed": all(checks.values()),
    }


async def run_dialogues(dialogues: Sequence[Dialogue], service: Any) -> list[dict[str, Any]]:
    """Последовательный прогон диалогов; сбой не останавливает остальные."""
    records: list[dict[str, Any]] = []
    for number, dialogue in enumerate(dialogues, start=1):
        print(f"[mt {number}/{len(dialogues)}] {dialogue.id}: {dialogue.criterion}")
        records.append(await run_dialogue(dialogue, service))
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
    except OSError, subprocess.SubprocessError:
        return "unknown"
    return output.stdout.strip() or "unknown"


def _config_snapshot(settings: Settings) -> dict[str, Any]:
    commit = _git_commit()
    if commit == "unknown":
        commit = settings.APP_VERSION
    return {
        "commit": commit,
        "llm_model": settings.LLM_MODEL,
        "embedding_model": settings.EMBEDDING_MODEL,
        "retrieval_score_threshold": settings.RETRIEVAL_SCORE_THRESHOLD,
        "retrieval_top_k": settings.RETRIEVAL_TOP_K,
        "llm_temperature": settings.LLM_TEMPERATURE,
        "llm_max_tokens": settings.LLM_MAX_TOKENS,
    }


def _cell(value: Any) -> str:
    return str(value).replace("|", "\\|").replace("\n", "<br>")


def _checks_summary(checks: Mapping[str, bool]) -> str:
    failed = [name for name, value in checks.items() if not value]
    return "ok" if not failed else ", ".join(failed)


def write_worksheet(
    path: Path,
    records: Sequence[Mapping[str, Any]],
    multi_turn: Sequence[Mapping[str, Any]],
) -> None:
    lines = [
        "# Прогон M4: worksheet",
        "",
        "## Одиночные вопросы",
        "",
        "| id | subset | вопрос | статус | источники | проверки | ответ | Оценка | Комментарий |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for record in records:
        documents = ", ".join(str(source.get("doc_key", "")) for source in record["sources"])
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
                    "",
                    "",
                ]
            )
            + " |"
        )
    if multi_turn:
        lines.extend(
            [
                "",
                "## Multi-turn диалоги",
                "",
                "| id | критерий | реплики | финальный ответ | источники | проверки |"
                " Оценка | Комментарий |",
                "|---|---|---|---|---|---|---|---|",
            ]
        )
        for record in multi_turn:
            turns = "<br>".join(
                f"{number}. {_cell(turn['question'])}"
                for number, turn in enumerate(record["turns"], start=1)
            )
            final = record.get("final") or {}
            documents = ", ".join(
                str(source.get("doc_key", "")) for source in final.get("sources", [])
            )
            lines.append(
                "| "
                + " | ".join(
                    [
                        _cell(record["id"]),
                        _cell(record["criterion"]),
                        turns,
                        _cell(final.get("content_md", "")),
                        _cell(documents),
                        _cell(_checks_summary(record["checks"])),
                        "",
                        "",
                    ]
                )
                + " |"
            )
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


def print_summary(metrics: Mapping[str, Any], multi: Mapping[str, Any]) -> None:
    print()
    print(
        f"grounded: {metrics['grounded_pass']}/{metrics['grounded_total']}  "
        f"ungrounded: {metrics['ungrounded_pass']}/{metrics['ungrounded_total']}  "
        f"citation_validity: {float(metrics['citation_validity']):.0%}  "
        f"failures: {metrics['failures']}  "
        f"multi_turn: {multi['multi_turn_pass']}/{multi['multi_turn_total']}"
    )
    print("ручные оценки: заполните scores.yaml и запустите eval/report.py")


async def _run_repeat(
    *,
    number: int,
    repeat: int,
    questions: Sequence[Question],
    dialogues: Sequence[Dialogue],
    factory: ServiceFactory,
    settings: Settings,
    corpus_hash: str,
    corpus_validated: bool,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], Path]:
    async with factory(settings) as service:
        records = await run_questions(questions, service)
        multi_records = await run_dialogues(dialogues, service) if dialogues else []

    metrics = aggregate(records)
    multi = multi_turn_aggregate(multi_records)
    now = datetime.now(UTC)
    run_dir = _unique_run_dir(now)
    (run_dir / "answers.json").write_text(
        json.dumps(
            {
                "generated_at": now.isoformat(),
                "corpus_content_hash": corpus_hash,
                "corpus_validated": corpus_validated,
                "config": _config_snapshot(settings),
                "repeat_index": number,
                "repeat_total": repeat,
                "main": number == 0,
                "metrics": metrics,
                "questions": records,
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
        newline="\n",
    )
    if multi_records:
        (run_dir / "multi_turn.json").write_text(
            json.dumps(
                {
                    "generated_at": now.isoformat(),
                    "corpus_content_hash": corpus_hash,
                    "corpus_validated": corpus_validated,
                    "metrics": multi,
                    "dialogues": multi_records,
                },
                ensure_ascii=False,
                indent=2,
            )
            + "\n",
            encoding="utf-8",
            newline="\n",
        )
    write_worksheet(run_dir / "worksheet.md", records, multi_records)
    print_summary(metrics, multi)
    print(f"артефакты прогона: {run_dir}")
    return records, multi_records, run_dir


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

    if args.http:
        # На машине без индекса локальной БД нет: проверяем только структуру
        # датасета, а соответствие корпусу подтверждает сам стенд.
        try:
            dataset = load_dataset(dataset_path)
            questions = dataset.select(only)
        except DatasetError as exc:
            print(f"ошибка датасета: {exc}", file=sys.stderr)
            return EXIT_INPUT
        return await run_http_smoke(args.http, questions)

    if indexed is None or corpus_hash is None:
        try:
            loaded_indexed, loaded_hash = await load_corpus()
        except Exception as exc:  # noqa: BLE001 — БД недоступна
            if not args.allow_stale_corpus:
                print(f"не удалось прочитать корпус: {exc}", file=sys.stderr)
                return EXIT_INPUT
            print(
                "корпус не провалидирован (--allow-stale-corpus): "
                f"{type(exc).__name__}",
                file=sys.stderr,
            )
            loaded_indexed, loaded_hash = None, None
        indexed = loaded_indexed
        corpus_hash = loaded_hash

    try:
        dataset = load_dataset(dataset_path, indexed=indexed, corpus_hash=corpus_hash)
        questions = dataset.select(only)
        dialogues = () if only else load_multi_turn(Path(args.multi_turn), indexed=indexed)
    except DatasetError as exc:
        print(f"ошибка датасета: {exc}", file=sys.stderr)
        return EXIT_INPUT

    # В режиме без валидации пишем в артефакты hash, заявленный датасетом,
    # но явно помечаем, что сверка с живым индексом не выполнялась.
    corpus_validated = indexed is not None
    corpus_hash = corpus_hash or dataset.corpus_content_hash

    factory = service_factory or build_rag_service
    repeat = max(1, args.repeat)
    all_records: list[dict[str, Any]] = []
    for number in range(repeat):
        records, _multi, _run_dir = await _run_repeat(
            number=number,
            repeat=repeat,
            questions=questions,
            dialogues=dialogues,
            factory=factory,
            settings=settings,
            corpus_hash=corpus_hash,
            corpus_validated=corpus_validated,
        )
        all_records.extend(records)

    if all_records and all(record["error"] for record in all_records):
        print("все вопросы завершились ошибкой зависимостей", file=sys.stderr)
        return EXIT_INPUT
    return EXIT_OK


def _parse_sse(lines: list[str]) -> tuple[str | None, dict[str, Any]]:
    event = "message"
    data: list[str] = []
    terminal: str | None = None
    payload: dict[str, Any] = {}
    for line in lines:
        if not line:
            if event in {"done", "error"}:
                terminal = event
                try:
                    payload = json.loads("\n".join(data)) if data else {}
                except json.JSONDecodeError:
                    payload = {}
                if terminal == "done":
                    return terminal, payload
            event = "message"
            data = []
            continue
        if line.startswith("event:"):
            event = line[len("event:") :].strip()
        elif line.startswith("data:"):
            data.append(line[len("data:") :].strip())
    return terminal, payload


async def run_http_smoke(url: str, questions: Sequence[Question]) -> int:
    """Smoke 5 вопросов против развёрнутого сервиса; вне порогов приёмки."""
    email = os.environ.get("EVAL_HTTP_EMAIL", "")
    password = os.environ.get("EVAL_HTTP_PASSWORD", "")
    if not email or not password:
        print(
            "для --http задайте EVAL_HTTP_EMAIL и EVAL_HTTP_PASSWORD",
            file=sys.stderr,
        )
        return EXIT_INPUT

    base = url.rstrip("/")
    selected = list(questions)[:HTTP_SMOKE_QUESTIONS]
    try:
        async with httpx.AsyncClient(base_url=base, timeout=60.0, follow_redirects=False) as client:
            await client.get("/auth")
            csrf = client.cookies.get("csrf_token") or ""
            response = await client.post(
                "/auth/login",
                data={"email": email, "password": password, "csrf_token": csrf},
            )
            if response.status_code not in {302, 303}:
                print(f"вход не удался: HTTP {response.status_code}", file=sys.stderr)
                return EXIT_INPUT
            csrf = client.cookies.get("csrf_token") or ""
            failures = 0
            for question in selected:
                try:
                    async with client.stream(
                        "POST",
                        "/api/messages",
                        json={"text": question.question},
                        headers={"Accept": "text/event-stream", "X-CSRF-Token": csrf},
                    ) as stream:
                        if stream.status_code != 200:
                            print(
                                f"{question.id}: HTTP {stream.status_code}",
                                file=sys.stderr,
                            )
                            failures += 1
                            continue
                        lines = [line async for line in stream.aiter_lines()]
                except httpx.HTTPError as exc:
                    print(f"{question.id}: транспорт: {exc}", file=sys.stderr)
                    failures += 1
                    continue
                terminal, payload = _parse_sse(lines)
                if terminal != "done":
                    print(
                        f"{question.id}: поток завершился {terminal or 'без события'}"
                        f" {payload.get('code', '')}".rstrip(),
                        file=sys.stderr,
                    )
                    failures += 1
    except httpx.HTTPError as exc:
        print(f"стенд недоступен: {exc}", file=sys.stderr)
        return EXIT_INPUT

    print(f"HTTP smoke: {len(selected) - failures}/{len(selected)} без сбоев")
    return EXIT_OK if failures == 0 else EXIT_INPUT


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
