"""Отчёт по ручным оценкам: полнота, пороги, коды и сравнимость."""

import json

import pytest
import yaml
from eval import report as report_module

CONFIG = {
    "commit": "abc",
    "llm_model": "model",
    "embedding_model": "embed",
    "retrieval_score_threshold": 0.65,
    "retrieval_top_k": 10,
    "llm_temperature": 0.2,
    "llm_max_tokens": 4000,
}


def _question(index: int, subset: str) -> dict:
    return {
        "id": f"g{index:02d}" if subset == "grounded" else f"u{index:02d}",
        "subset": subset,
        "question": f"Вопрос {index}?",
        "expected_documents": ["m1"] if subset == "grounded" else [],
        "status": "grounded" if subset == "grounded" else "ungrounded",
        "content_md": "Ответ",
        "sources": (
            [{"doc_key": "m1", "source_no": 1, "chunk_id": "c", "snippet": "s"}]
            if subset == "grounded"
            else []
        ),
        "meta": {},
        "duration_ms": 1,
        "error": None,
        "checks": {
            "status_match": True,
            "sources_resolvable": True,
            "expected_doc_hit": True,
            "no_links_in_ungrounded": True,
            "no_failure": True,
        },
        "passed": True,
    }


def _answers() -> dict:
    questions = [_question(index, "grounded") for index in range(20)]
    questions += [_question(index, "ungrounded") for index in range(20)]
    return {
        "generated_at": "2026-12-05T00:00:00Z",
        "corpus_content_hash": "hash",
        "config": CONFIG,
        "metrics": {},
        "questions": questions,
    }


def _multi() -> dict:
    return {
        "dialogues": [
            {
                "id": f"mt{index:02d}",
                "criterion": "Контекст",
                "turns": [],
                "final": {"content_md": "Ответ", "sources": []},
                "checks": {
                    "status_match": True,
                    "sources_resolvable": True,
                    "expected_doc_hit": True,
                    "no_links_in_ungrounded": True,
                    "no_failure": True,
                },
                "passed": True,
            }
            for index in range(1, 6)
        ]
    }


def _scores(value: int = 2) -> dict:
    return {
        "scores": {
            **{
                f"g{index:02d}": {"value": value, "comment": ""}
                for index in range(20)
            },
            **{
                f"u{index:02d}": {"value": value, "comment": ""}
                for index in range(20)
            },
        },
        "multi_turn_scores": {
            f"mt{index:02d}": {"value": value, "comment": ""} for index in range(1, 6)
        },
    }


@pytest.fixture(autouse=True)
def run_dir(tmp_path, monkeypatch):
    runs = tmp_path / "runs"
    run = runs / "2026-12-05_1200"
    run.mkdir(parents=True)
    (run / "answers.json").write_text(json.dumps(_answers(), ensure_ascii=False), encoding="utf-8")
    (run / "multi_turn.json").write_text(json.dumps(_multi(), ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(report_module, "RUNS_DIR", runs)
    monkeypatch.setattr(report_module, "REPORT_PATH", tmp_path / "report.md")
    return run


def _write_scores(run, data) -> None:
    (run / "scores.yaml").write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")


def test_report_passes_and_writes_artifacts(run_dir):
    _write_scores(run_dir, _scores())

    code = report_module.main(["--run", run_dir.name])

    assert code == report_module.EXIT_OK
    report = (run_dir.parent.parent / "report.md").read_text("utf-8")
    assert "Вердикт: принято" in report
    assert "grounded_pass: 20/20" in report
    assert "multi_turn_pass: 5/5" in report
    assert "оценки вопросов: 0 — 0, 1 — 0, 2 — 40" in report
    data = json.loads((run_dir / "report.json").read_text("utf-8"))
    assert data["verdict"] == "принято"
    assert data["metrics"]["grounded_pass"] == 20


def test_incomplete_scores_return_two(run_dir):
    scores = _scores()
    del scores["scores"]["g01"]
    _write_scores(run_dir, scores)

    code = report_module.main(["--run", run_dir.name])

    assert code == report_module.EXIT_INPUT


def test_missing_scores_return_two(run_dir):
    code = report_module.main(["--run", run_dir.name])

    assert code == report_module.EXIT_INPUT


def test_grounded_threshold_failure_returns_one(run_dir):
    scores = _scores()
    scores["scores"]["g01"]["value"] = 1
    scores["scores"]["g02"]["value"] = 1
    _write_scores(run_dir, scores)

    code = report_module.main(["--run", run_dir.name])

    assert code == report_module.EXIT_FAILED
    report = (run_dir.parent.parent / "report.md").read_text("utf-8")
    assert "grounded_pass 18/20" in report


def test_multi_turn_threshold_failure_returns_one(run_dir):
    scores = _scores()
    scores["multi_turn_scores"]["mt01"]["value"] = 1
    scores["multi_turn_scores"]["mt02"]["value"] = 1
    _write_scores(run_dir, scores)

    code = report_module.main(["--run", run_dir.name])

    assert code == report_module.EXIT_FAILED
    report = (run_dir.parent.parent / "report.md").read_text("utf-8")
    assert "multi_turn_pass 3/5" in report


def test_report_marks_incomparable_after_model_change(run_dir):
    path = run_dir.parent.parent / "report.md"
    path.write_text(
        "```yaml\nllm_model: old-model\ncorpus_content_hash: old-hash\n```\n",
        encoding="utf-8",
    )
    _write_scores(run_dir, _scores())

    report_module.main(["--run", run_dir.name])

    assert "несравним" in path.read_text("utf-8")


def test_latest_run_ignores_repeats_and_uses_numeric_suffix(run_dir):
    runs = run_dir.parent
    main_2 = runs / "2026-12-05_1200_2"
    main_2.mkdir()
    answers = _answers()
    answers["main"] = True
    (main_2 / "answers.json").write_text(
        json.dumps(answers, ensure_ascii=False), encoding="utf-8"
    )
    repeat = runs / "2026-12-05_1200_3"
    repeat.mkdir()
    repeat_answers = _answers()
    repeat_answers["main"] = False
    repeat_answers["repeat_index"] = 1
    (repeat / "answers.json").write_text(
        json.dumps(repeat_answers, ensure_ascii=False), encoding="utf-8"
    )
    # Старый формат без main/repeat_index допустим и тоже участвует в выборе.
    # Старый формат без main/repeat_index допустим и тоже участвует в выборе.
    legacy = runs / "2026-12-05_1300" / "answers.json"
    legacy.parent.mkdir()
    legacy.write_text(json.dumps(_answers(), ensure_ascii=False), encoding="utf-8")

    assert report_module._latest_run() == runs / "2026-12-05_1300"


def test_multi_turn_citation_semantic_miss_is_saved(run_dir):
    scores = _scores()
    scores["multi_turn_scores"]["mt02"]["citation_semantic_miss"] = True
    _write_scores(run_dir, scores)

    code = report_module.main(["--run", run_dir.name])

    assert code == report_module.EXIT_OK
    data = json.loads((run_dir / "report.json").read_text("utf-8"))
    assert data["citation_semantic_miss"] == ["mt02"]
    multi = {item["id"]: item for item in data["multi_turn"]}
    assert multi["mt02"]["citation_semantic_miss"] is True
