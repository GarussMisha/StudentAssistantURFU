"""Формальные проверки smoke-прогона и агрегаты порогов.

Контракт — `docs/research/08-quality-evaluation.md` FR-4, FR-5: автоматика
проверяет статус, разрешимость цитат, ожидаемый документ и отсутствие сбоев,
но не выставляет содержательные оценки 0/1/2.
"""

from collections.abc import Mapping, Sequence
from typing import Any

GROUNDED = "grounded"
UNGROUNDED = "ungrounded"
FAILED_STATUSES = frozenset({"error", "no_reply"})

M4_GROUNDED_MIN = 19
M4_UNGROUNDED_MIN = 16
M4_MULTI_TURN_MIN = 4
CITATION_VALIDITY_MIN = 1.0
FAILURES_MAX = 0


def sources_resolvable(sources: Sequence[Mapping[str, Any]]) -> bool:
    """Номера источников идут 1…k, у каждого есть chunk_id и snippet."""
    for expected_no, source in enumerate(sources, start=1):
        if int(source.get("source_no", -1)) != expected_no:
            return False
        if not source.get("chunk_id") or not source.get("snippet"):
            return False
    return True


def status_match(subset: str, status: str) -> bool:
    """Grounded-вопрос должен дать `grounded`, ungrounded — `ungrounded`."""
    if subset == GROUNDED:
        return status == GROUNDED
    if subset == UNGROUNDED:
        return status == UNGROUNDED
    return False


def expected_doc_hit(
    subset: str,
    expected_documents: Sequence[str],
    sources: Sequence[Mapping[str, Any]],
) -> bool:
    """Все ожидаемые документы присутствуют среди источников ответа."""
    if subset != GROUNDED:
        return True
    found = {str(source.get("doc_key", "")) for source in sources}
    return set(expected_documents) <= found


def no_links_in_ungrounded(
    subset: str, sources: Sequence[Mapping[str, Any]]
) -> bool:
    """У ответа без подтверждения не должно быть источников."""
    if subset != UNGROUNDED:
        return True
    return not sources


def no_failure(status: str, error: str | None) -> bool:
    """Сбой генерации или поиска делает вопрос непройденным."""
    return error is None and status not in FAILED_STATUSES


def evaluate(
    *,
    subset: str,
    status: str,
    expected_documents: Sequence[str],
    sources: Sequence[Mapping[str, Any]],
    error: str | None = None,
) -> dict[str, bool]:
    """Все формальные проверки одного вопроса."""
    return {
        "status_match": status_match(subset, status),
        "sources_resolvable": sources_resolvable(sources),
        "expected_doc_hit": expected_doc_hit(subset, expected_documents, sources),
        "no_links_in_ungrounded": no_links_in_ungrounded(subset, sources),
        "no_failure": no_failure(status, error),
    }


def aggregate(records: Sequence[Mapping[str, Any]]) -> dict[str, float | int]:
    """Агрегаты smoke: прошедшие вопросы, цитаты и сбои."""
    grounded = [record for record in records if record["subset"] == GROUNDED]
    ungrounded = [record for record in records if record["subset"] == UNGROUNDED]
    citation_valid = sum(
        1 for record in records if record["checks"]["sources_resolvable"]
    )
    return {
        "total": len(records),
        "grounded_total": len(grounded),
        "grounded_pass": sum(1 for record in grounded if record["passed"]),
        "ungrounded_total": len(ungrounded),
        "ungrounded_pass": sum(1 for record in ungrounded if record["passed"]),
        "citation_validity": (citation_valid / len(records)) if records else 0.0,
        "failures": sum(
            1 for record in records if not record["checks"]["no_failure"]
        ),
    }


def multi_turn_aggregate(records: Sequence[Mapping[str, Any]]) -> dict[str, int]:
    """Агрегат multi-turn: пройденные диалоги по автоматическим проверкам."""
    return {
        "multi_turn_total": len(records),
        "multi_turn_pass": sum(1 for record in records if record.get("passed")),
    }


def threshold_failures(metrics: Mapping[str, Any]) -> list[str]:
    """Список невыполненных порогов M4 (пусто — приёмка пройдена)."""
    failures: list[str] = []
    if int(metrics["grounded_pass"]) < M4_GROUNDED_MIN:
        failures.append(
            f"grounded_pass {metrics['grounded_pass']}/{metrics['grounded_total']} "
            f"< {M4_GROUNDED_MIN}"
        )
    if int(metrics["ungrounded_pass"]) < M4_UNGROUNDED_MIN:
        failures.append(
            f"ungrounded_pass {metrics['ungrounded_pass']}/"
            f"{metrics['ungrounded_total']} < {M4_UNGROUNDED_MIN}"
        )
    if float(metrics["citation_validity"]) < CITATION_VALIDITY_MIN:
        failures.append(
            f"citation_validity {float(metrics['citation_validity']):.0%} "
            f"< {CITATION_VALIDITY_MIN:.0%}"
        )
    if int(metrics["failures"]) > FAILURES_MAX:
        failures.append(f"failures {metrics['failures']} > {FAILURES_MAX}")
    if int(metrics.get("multi_turn_pass", 0)) < M4_MULTI_TURN_MIN:
        failures.append(
            f"multi_turn_pass {metrics.get('multi_turn_pass', 0)}/"
            f"{metrics.get('multi_turn_total', 0)} < {M4_MULTI_TURN_MIN}"
        )
    return failures
