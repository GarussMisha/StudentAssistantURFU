"""Формальные проверки прогона и пороги M4."""

from eval import checks


def _source(no=1, doc="doc", chunk="id", snippet="текст"):
    return {
        "source_no": no,
        "doc_key": doc,
        "chunk_id": chunk,
        "snippet": snippet,
    }


def _record(subset="grounded", passed=True, status="grounded", citation=True, failure=False):
    return {
        "subset": subset,
        "status": status,
        "passed": passed,
        "checks": {
            "status_match": passed,
            "sources_resolvable": citation,
            "expected_doc_hit": passed,
            "no_links_in_ungrounded": True,
            "no_failure": not failure,
        },
    }


def _questions(grounded=20, ungrounded=20, failed_grounded=0):
    records = [_record() for _ in range(grounded - failed_grounded)]
    records += [_record(passed=False) for _ in range(failed_grounded)]
    records += [
        _record(subset="ungrounded", status="ungrounded") for _ in range(ungrounded)
    ]
    return records


def test_sources_resolvable_requires_sequence_and_content():
    assert checks.sources_resolvable([]) is True
    assert checks.sources_resolvable([_source(1), _source(2)]) is True
    assert checks.sources_resolvable([_source(2)]) is False
    assert checks.sources_resolvable([_source(snippet="")]) is False
    assert checks.sources_resolvable([_source(chunk="")]) is False


def test_status_match():
    assert checks.status_match("grounded", "grounded") is True
    assert checks.status_match("grounded", "ungrounded") is False
    assert checks.status_match("ungrounded", "ungrounded") is True
    assert checks.status_match("ungrounded", "no_answer") is False


def test_expected_doc_hit_requires_all_documents():
    assert checks.expected_doc_hit("grounded", ["a"], [_source(doc="a")]) is True
    assert checks.expected_doc_hit("grounded", ["a", "b"], [_source(doc="a")]) is False
    assert checks.expected_doc_hit("ungrounded", [], []) is True


def test_no_links_in_ungrounded():
    assert checks.no_links_in_ungrounded("ungrounded", []) is True
    assert checks.no_links_in_ungrounded("ungrounded", [_source()]) is False
    assert checks.no_links_in_ungrounded("grounded", [_source()]) is True


def test_no_failure():
    assert checks.no_failure("grounded", None) is True
    assert checks.no_failure("no_answer", None) is True
    assert checks.no_failure("error", "LLM недоступна") is False
    assert checks.no_failure("grounded", "boom") is False


def test_evaluate_and_pass():
    result = checks.evaluate(
        subset="grounded",
        status="grounded",
        expected_documents=["doc"],
        sources=[_source()],
    )

    assert all(result.values())
    assert checks.evaluate(
        subset="ungrounded", status="grounded", expected_documents=[], sources=[]
    )["status_match"] is False


def test_aggregate_and_thresholds_pass():
    metrics = checks.aggregate(_questions())
    metrics.update(checks.multi_turn_aggregate([{"passed": True}] * 5))

    assert metrics["grounded_pass"] == 20
    assert metrics["ungrounded_pass"] == 20
    assert metrics["citation_validity"] == 1.0
    assert metrics["failures"] == 0
    assert metrics["multi_turn_pass"] == 5
    assert checks.threshold_failures(metrics) == []


def test_thresholds_report_grounded_failure():
    metrics = checks.aggregate(_questions(failed_grounded=2))
    metrics.update(checks.multi_turn_aggregate([{"passed": True}] * 5))

    failures = checks.threshold_failures(metrics)

    assert any("grounded_pass 18/20" in failure for failure in failures)


def test_thresholds_report_multi_turn_failure():
    metrics = checks.aggregate(_questions())
    metrics.update(
        checks.multi_turn_aggregate(
            [{"passed": True}] * 3 + [{"passed": False}] * 2
        )
    )

    failures = checks.threshold_failures(metrics)

    assert any("multi_turn_pass 3/5" in failure for failure in failures)


def test_thresholds_report_citation_and_failures():
    records = [_record(citation=False, failure=True) for _ in range(20)]
    records += [_record(subset="ungrounded", status="ungrounded") for _ in range(20)]
    metrics = checks.aggregate(records)
    metrics.update(checks.multi_turn_aggregate([{"passed": True}] * 5))

    failures = checks.threshold_failures(metrics)

    assert metrics["citation_validity"] < 1.0
    assert any("citation_validity" in failure for failure in failures)
    assert any("failures" in failure for failure in failures)
