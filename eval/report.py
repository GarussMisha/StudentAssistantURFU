"""Отчёт по прогону и ручным оценкам (`eval/runs/<ts>/scores.yaml`).

Склеивает `answers.json`/`multi_turn.json` с оценками 0/1/2, проверяет полноту,
пишет `eval/report.md` и `eval/runs/<ts>/report.json`.
Коды возврата: 0 — пороги выполнены, 1 — не выполнены, 2 — неполные оценки или
некорректный вход.
"""

import argparse
import json
import re
import sys
from collections import Counter
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import yaml  # noqa: E402

from eval.checks import (  # noqa: E402
    aggregate,
    multi_turn_aggregate,
    threshold_failures,
)

EVAL_DIR = Path(__file__).resolve().parent
RUNS_DIR = EVAL_DIR / "runs"
REPORT_PATH = EVAL_DIR / "report.md"

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_INPUT = 2

SCORE_VALUES = frozenset({0, 1, 2})
SCORE_KEYS = frozenset({"value", "comment", "citation_semantic_miss"})


class ReportError(Exception):
    """Неполные оценки, некорректный вход или отсутствующие артефакты."""


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="report.py",
        description="Отчёт по прогону и ручным оценкам (M4)",
    )
    parser.add_argument(
        "--run",
        default="",
        help="каталог прогона eval/runs/<ts> (по умолчанию последний)",
    )
    return parser


def _latest_run() -> Path:
    if not RUNS_DIR.is_dir():
        raise ReportError("нет ни одного прогона в eval/runs/")
    candidates: list[Path] = []
    for path in RUNS_DIR.iterdir():
        answers = path / "answers.json"
        if not answers.is_file():
            continue
        try:
            data = json.loads(answers.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(data, dict):
            continue
        main = data.get("main")
        repeat = data.get("repeat_index")
        if main is False or (repeat is not None and repeat != 0):
            continue
        candidates.append(path)
    if not candidates:
        raise ReportError("нет ни одного прогона в eval/runs/")
    return max(
        candidates,
        key=lambda path: tuple(int(part) for part in re.findall(r"\d+", path.name)),
    )


def load_run(run: str) -> Path:
    run_dir = RUNS_DIR / run if run else _latest_run()
    if not (run_dir / "answers.json").is_file():
        raise ReportError(f"нет answers.json в {run_dir}")
    return run_dir


def _read_json(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise ReportError(f"не удалось прочитать {path}: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise ReportError(f"некорректный JSON в {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise ReportError(f"{path}: ожидался JSON-объект")
    return data


def _parse_score(item_id: str, raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise ReportError(f"{item_id}: оценка должна быть объектом")
    extra = set(raw) - SCORE_KEYS
    if extra:
        raise ReportError(f"{item_id}: лишние ключи оценки: {', '.join(sorted(extra))}")
    value = raw.get("value")
    if value not in SCORE_VALUES:
        raise ReportError(f"{item_id}: оценка должна быть 0, 1 или 2")
    comment = raw.get("comment", "")
    if not isinstance(comment, str):
        raise ReportError(f"{item_id}: comment должен быть строкой")
    miss = raw.get("citation_semantic_miss", False)
    if not isinstance(miss, bool):
        raise ReportError(f"{item_id}: citation_semantic_miss должен быть bool")
    return {"value": value, "comment": comment, "citation_semantic_miss": miss}


def load_scores(path: Path) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise ReportError(f"не удалось прочитать оценки: {path}") from exc
    except yaml.YAMLError as exc:
        raise ReportError(f"некорректный YAML оценок: {exc}") from exc
    if not isinstance(raw, dict):
        raise ReportError("scores.yaml должен быть YAML-объектом")
    extra = set(raw) - {"scores", "multi_turn_scores"}
    if extra:
        raise ReportError(f"лишние ключи scores.yaml: {', '.join(sorted(extra))}")

    scores_raw = raw.get("scores")
    if not isinstance(scores_raw, dict) or not scores_raw:
        raise ReportError("в scores.yaml нет оценок questions")
    scores = {
        str(item_id): _parse_score(str(item_id), value) for item_id, value in scores_raw.items()
    }
    multi_raw = raw.get("multi_turn_scores") or {}
    if not isinstance(multi_raw, dict):
        raise ReportError("multi_turn_scores должен быть объектом")
    multi = {
        str(item_id): _parse_score(str(item_id), value) for item_id, value in multi_raw.items()
    }
    return scores, multi


def _require_complete(
    records: Sequence[Mapping[str, Any]],
    scores: Mapping[str, Mapping[str, Any]],
    *,
    subset: str,
) -> None:
    missing = [str(record["id"]) for record in records if record["id"] not in scores]
    extra = sorted(set(scores) - {str(record["id"]) for record in records})
    if missing:
        raise ReportError(f"{subset}: не оценены {', '.join(missing)}")
    if extra:
        raise ReportError(f"{subset}: лишние оценки {', '.join(extra)}")


def apply_scores(
    records: Sequence[Mapping[str, Any]],
    scores: Mapping[str, Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """Добавить ручные оценки и пересчитать прохождение вопросов."""
    scored: list[dict[str, Any]] = []
    for record in records:
        item = dict(record)
        score = scores[str(record["id"])]
        manual_pass = score["value"] == 2 if record["subset"] == "grounded" else score["value"] >= 1
        item["score"] = score["value"]
        item["comment"] = score["comment"]
        item["citation_semantic_miss"] = score["citation_semantic_miss"]
        item["passed"] = bool(all(record["checks"].values()) and manual_pass)
        scored.append(item)
    return scored


def apply_multi_scores(
    records: Sequence[Mapping[str, Any]],
    scores: Mapping[str, Mapping[str, Any]],
) -> list[dict[str, Any]]:
    scored: list[dict[str, Any]] = []
    for record in records:
        item = dict(record)
        score = scores[str(record["id"])]
        item["score"] = score["value"]
        item["comment"] = score["comment"]
        item["citation_semantic_miss"] = score["citation_semantic_miss"]
        item["passed"] = bool(all(record["checks"].values()) and score["value"] == 2)
        scored.append(item)
    return scored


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


def _distribution(records: Sequence[Mapping[str, Any]]) -> dict[int, int]:
    counts = Counter(int(record["score"]) for record in records)
    return {value: counts[value] for value in (0, 1, 2)}


def write_report(
    *,
    run_dir: Path,
    config: Mapping[str, Any],
    corpus_hash: str,
    questions: Sequence[Mapping[str, Any]],
    dialogues: Sequence[Mapping[str, Any]],
    metrics: Mapping[str, Any],
    failures: Sequence[str],
) -> None:
    previous = _previous_config(REPORT_PATH)
    incomparable = bool(
        previous
        and (
            previous.get("llm_model") != config.get("llm_model")
            or previous.get("corpus_content_hash") != corpus_hash
        )
    )
    verdict = "принято" if not failures else "не принято"

    lines = [
        "# Оценка качества: прогон M4",
        "",
        "```yaml",
        yaml.safe_dump(
            {**config, "corpus_content_hash": corpus_hash},
            allow_unicode=True,
            sort_keys=False,
        ).strip(),
        "```",
        "",
        f"Прогон: `{run_dir.name}`",
        "",
    ]
    if incomparable:
        lines.extend(
            [
                "> ⚠️ Результат несравним с предыдущим отчётом: изменились модель или корпус.",
                "",
            ]
        )
    lines.extend(
        [
            "## Одиночные вопросы",
            "",
            "| id | subset | вопрос | статус | источники | проверки | оценка |"
            " комментарий | вердикт |",
            "|---|---|---|---|---|---|---|---|---|",
        ]
    )
    for record in questions:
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
                    _cell(record["score"]),
                    _cell(record["comment"]),
                    _cell("пройден" if record["passed"] else "не пройден"),
                ]
            )
            + " |"
        )

    if dialogues:
        lines.extend(
            [
                "",
                "## Multi-turn диалоги",
                "",
                "| id | критерий | проверки | оценка | комментарий | вердикт |",
                "|---|---|---|---|---|---|",
            ]
        )
        for record in dialogues:
            lines.append(
                "| "
                + " | ".join(
                    [
                        _cell(record["id"]),
                        _cell(record["criterion"]),
                        _cell(_checks_summary(record["checks"])),
                        _cell(record["score"]),
                        _cell(record["comment"]),
                        _cell("пройден" if record["passed"] else "не пройден"),
                    ]
                )
                + " |"
            )

    question_dist = _distribution(questions)
    lines.extend(
        [
            "",
            "## Агрегаты",
            "",
            f"- grounded_pass: {metrics['grounded_pass']}/{metrics['grounded_total']}",
            f"- ungrounded_pass: {metrics['ungrounded_pass']}/{metrics['ungrounded_total']}",
            f"- citation_validity: {float(metrics['citation_validity']):.0%}",
            f"- failures: {metrics['failures']}",
            f"- multi_turn_pass: {metrics['multi_turn_pass']}/{metrics['multi_turn_total']}",
            f"- оценки вопросов: 0 — {question_dist[0]}, 1 — {question_dist[1]}, "
            f"2 — {question_dist[2]}",
            "",
            f"**Вердикт: {verdict}.**",
        ]
    )
    if failures:
        lines.extend(["", "Не выполнены пороги:"])
        lines.extend(f"- {failure}" for failure in failures)

    misses = [
        str(record["id"])
        for record in [*questions, *dialogues]
        if record.get("citation_semantic_miss")
    ]
    if misses:
        lines.extend(["", f"citation_semantic_miss: {', '.join(misses)}"])

    REPORT_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    (run_dir / "report.json").write_text(
        json.dumps(
            {
                "generated_at": datetime.now(UTC).isoformat(),
                "run": run_dir.name,
                "corpus_content_hash": corpus_hash,
                "config": config,
                "metrics": metrics,
                "failures": list(failures),
                "verdict": verdict,
                "distribution": question_dist,
                "citation_semantic_miss": misses,
                "questions": list(questions),
                "multi_turn": list(dialogues),
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
        newline="\n",
    )


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        run_dir = load_run(args.run)
        answers = _read_json(run_dir / "answers.json")
        multi_path = run_dir / "multi_turn.json"
        multi_run = _read_json(multi_path) if multi_path.is_file() else {"dialogues": []}
        scores, multi_scores = load_scores(run_dir / "scores.yaml")

        records = answers.get("questions")
        if not isinstance(records, list) or not records:
            raise ReportError("в answers.json нет вопросов")
        dialogues = multi_run.get("dialogues") or []
        if not isinstance(dialogues, list):
            raise ReportError("multi_turn.json: dialogues должен быть списком")

        _require_complete(records, scores, subset="questions")
        if dialogues:
            _require_complete(dialogues, multi_scores, subset="multi_turn")

        scored = apply_scores(records, scores)
        scored_multi = apply_multi_scores(dialogues, multi_scores)
    except ReportError as exc:
        print(f"ошибка отчёта: {exc}", file=sys.stderr)
        return EXIT_INPUT

    metrics: dict[str, Any] = dict(aggregate(scored))
    metrics.update(multi_turn_aggregate(scored_multi))
    failures = threshold_failures(metrics)
    write_report(
        run_dir=run_dir,
        config=answers.get("config", {}),
        corpus_hash=str(answers.get("corpus_content_hash", "")),
        questions=scored,
        dialogues=scored_multi,
        metrics=metrics,
        failures=failures,
    )
    print(
        f"grounded: {metrics['grounded_pass']}/{metrics['grounded_total']}  "
        f"ungrounded: {metrics['ungrounded_pass']}/{metrics['ungrounded_total']}  "
        f"citation_validity: {float(metrics['citation_validity']):.0%}  "
        f"failures: {metrics['failures']}  "
        f"multi_turn: {metrics['multi_turn_pass']}/{metrics['multi_turn_total']}"
    )
    if failures:
        print("не принято:")
        for failure in failures:
            print(f"- {failure}")
        return EXIT_FAILED
    print("вердикт: принято")
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
