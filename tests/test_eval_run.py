"""Smoke-runner: артефакты, сбои вопросов, --only и отчёт."""

import json
from contextlib import asynccontextmanager

import pytest
from app.core.config import get_settings
from app.rag.answer import AnswerMeta, RagResult
from app.rag.citations import Source
from app.rag.llm import LLMError
from eval import run as run_module
from eval.dataset import Dataset, Question

HASH = "hash"
INDEXED = {
    "m1": "methodical",
    "m2": "methodical",
    "g1": "gost",
    "g2": "gost",
    "b1": "book",
    "b2": "book",
    "s1": "standard",
    "s2": "standard",
    "a1": "article",
    "a2": "article",
}
DOCS = list(INDEXED)


def _dataset() -> Dataset:
    questions = [
        Question(
            id=f"g{index + 1:02d}",
            subset="grounded",
            question=f"Вопрос g{index + 1:02d}?",
            expected_documents=(DOCS[index],),
            expected_heading="Раздел",
        )
        for index in range(10)
    ]
    questions += [
        Question(id=f"u{index + 1:02d}", subset="ungrounded", question=f"Вопрос u{index + 1:02d}?")
        for index in range(3)
    ]
    return Dataset(version=1, corpus_content_hash=HASH, questions=tuple(questions))


def _meta() -> AnswerMeta:
    return AnswerMeta(
        attempts=1,
        rewrite_used=False,
        chunks_in_context=1,
        top_score=0.9,
        tokens_in=100,
        duration_ms=1,
        model="fake",
    )


def _doc_for(question_id: str) -> str:
    return DOCS[int(question_id[1:]) - 1]


def _grounded(question_id: str) -> RagResult:
    document = _doc_for(question_id)
    return RagResult(
        status="grounded",
        content_md="Ответ по фрагменту [1].",
        sources=[
            Source(
                source_no=1,
                chunk_id=f"chunk-{question_id}",
                doc_key=document,
                document_title="Документ",
                material_type=INDEXED[document],
                heading_path="Раздел",
                snippet="фрагмент",
            )
        ],
        meta=_meta(),
    )


def _ungrounded() -> RagResult:
    return RagResult(
        status="ungrounded",
        content_md="> ⚠️ Ответ не основан на базе знаний проекта\n\nОбщий ответ.",
        sources=[],
        meta=_meta(),
    )


class FakeService:
    def __init__(self, overrides=None, errors=None):
        self.overrides = overrides or {}
        self.errors = errors or set()
        self.calls = []

    async def ask(self, question_text):
        question_id = question_text.split()[1].rstrip("?")
        self.calls.append(question_id)
        if question_id in self.errors:
            raise LLMError("LLM недоступна")
        if question_id in self.overrides:
            return self.overrides[question_id]
        if question_id.startswith("u"):
            return _ungrounded()
        return _grounded(question_id)


def _factory(service):
    @asynccontextmanager
    async def factory(settings=None):
        yield service

    return factory


@pytest.fixture(autouse=True)
def eval_paths(tmp_path, monkeypatch):
    monkeypatch.setattr(run_module, "RUNS_DIR", tmp_path / "runs")
    monkeypatch.setattr(run_module, "REPORT_PATH", tmp_path / "report.md")
    return tmp_path


def _run(monkeypatch, eval_paths, service, *args):
    monkeypatch.setattr(
        run_module,
        "load_dataset",
        lambda path, *, indexed, corpus_hash: _dataset(),
    )
    return run_module.main(
        list(args),
        service_factory=_factory(service),
        indexed=INDEXED,
        corpus_hash=HASH,
        settings=get_settings(),
    )


def _run_dir(eval_paths):
    return next((eval_paths / "runs").iterdir())


def test_full_run_passes_and_writes_artifacts(monkeypatch, eval_paths):
    service = FakeService()

    code = _run(monkeypatch, eval_paths, service)

    assert code == run_module.EXIT_OK
    assert len(service.calls) == 13
    answers = json.loads((_run_dir(eval_paths) / "answers.json").read_text("utf-8"))
    assert len(answers["questions"]) == 13
    assert answers["metrics"]["grounded_pass"] == 10
    assert answers["metrics"]["ungrounded_pass"] == 3
    assert (_run_dir(eval_paths) / "worksheet.md").is_file()
    report = (eval_paths / "report.md").read_text("utf-8")
    assert "Вердикт: принято" in report
    assert "corpus_content_hash" in report
    assert "llm_model" in report


def test_three_grounded_failures_return_one(monkeypatch, eval_paths):
    overrides = {question_id: _ungrounded() for question_id in ("g01", "g02", "g03")}

    code = _run(monkeypatch, eval_paths, FakeService(overrides=overrides))

    assert code == run_module.EXIT_FAILED
    report = (eval_paths / "report.md").read_text("utf-8")
    assert "grounded_pass: 7/10" in report
    assert "Вердикт: не принято" in report


def test_question_error_does_not_stop_run(monkeypatch, eval_paths):
    service = FakeService(errors={"g01"})

    code = _run(monkeypatch, eval_paths, service)

    assert code == run_module.EXIT_FAILED
    assert len(service.calls) == 13
    answers = json.loads((_run_dir(eval_paths) / "answers.json").read_text("utf-8"))
    first = next(item for item in answers["questions"] if item["id"] == "g01")
    assert first["status"] == "error"
    assert first["error"].startswith("LLMError")
    assert answers["metrics"]["failures"] == 1


def test_all_errors_return_two(monkeypatch, eval_paths):
    service = FakeService(
        errors={f"g{index:02d}" for index in range(1, 11)} | {"u01", "u02", "u03"}
    )

    code = _run(monkeypatch, eval_paths, service)

    assert code == run_module.EXIT_INPUT


def test_unknown_only_id_returns_two(monkeypatch, eval_paths):
    service = FakeService()

    code = _run(monkeypatch, eval_paths, service, "--only", "nope")

    assert code == run_module.EXIT_INPUT
    assert service.calls == []


def test_only_runs_selected_questions(monkeypatch, eval_paths):
    service = FakeService()

    code = _run(monkeypatch, eval_paths, service, "--only", "g01,u01")

    assert code == run_module.EXIT_OK
    assert service.calls == ["g01", "u01"]
    answers = json.loads((_run_dir(eval_paths) / "answers.json").read_text("utf-8"))
    assert len(answers["questions"]) == 2


def test_report_marks_incomparable_after_model_change(monkeypatch, eval_paths):
    (eval_paths / "report.md").write_text(
        "```yaml\nllm_model: old-model\ncorpus_content_hash: old-hash\n```\n",
        encoding="utf-8",
    )

    _run(monkeypatch, eval_paths, FakeService())

    report = (eval_paths / "report.md").read_text("utf-8")
    assert "несравним" in report
