"""Прогон M4: артефакты, multi-turn, --repeat, --only и сбои вопросов."""

import json
from contextlib import asynccontextmanager

import pytest
from app.core.config import get_settings
from app.rag.answer import AnswerMeta, RagResult
from app.rag.citations import Source
from app.rag.llm import LLMError
from eval import run as run_module
from eval.dataset import Dataset, Question
from eval.multi_turn import Dialogue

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
            id=f"g{index:02d}",
            subset="grounded",
            question=f"Вопрос g{index:02d}?",
            expected_documents=(DOCS[index % len(DOCS)],),
            expected_heading="Раздел",
        )
        for index in range(20)
    ]
    questions += [
        Question(id=f"u{index:02d}", subset="ungrounded", question=f"Вопрос u{index:02d}?")
        for index in range(20)
    ]
    return Dataset(version=1, corpus_content_hash=HASH, questions=tuple(questions))


def _dialogues() -> tuple[Dialogue, ...]:
    return tuple(
        Dialogue(
            id=f"mt{index:02d}",
            expected_documents=("m1",),
            criterion="Контекст сохранён",
            turns=(f"Реплика {index}-1?", f"Реплика {index}-2?", f"Реплика {index}-3?"),
        )
        for index in range(1, 6)
    )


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


def _grounded(question_id: str) -> RagResult:
    index = int(question_id[1:]) % len(DOCS)
    document = DOCS[index]
    return RagResult(
        status="grounded",
        content_md="Ответ по фрагменту [1].",
        sources=[
            Source(
                source_no=1,
                marker_no=1,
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
        self.histories = []

    async def ask(self, question_text, history=None):
        self.calls.append(question_text)
        self.histories.append(len(history or []))
        if question_text in self.errors:
            raise LLMError("LLM недоступна")
        if question_text in self.overrides:
            return self.overrides[question_text]
        if "Реплика" in question_text:
            return _grounded("g00")
        question_id = question_text.split()[1].rstrip("?")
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
    monkeypatch.setattr(run_module, "load_dataset", lambda *a, **k: _dataset())
    monkeypatch.setattr(run_module, "load_multi_turn", lambda *a, **k: _dialogues())
    return tmp_path


def _run(eval_paths, service, *args):
    return run_module.main(
        list(args),
        service_factory=_factory(service),
        indexed=INDEXED,
        corpus_hash=HASH,
        settings=get_settings(),
    )


def _run_without_corpus(service, *args):
    return run_module.main(
        list(args),
        service_factory=_factory(service),
        indexed=None,
        corpus_hash=None,
        settings=get_settings(),
    )


def _run_dirs(eval_paths):
    return sorted((eval_paths / "runs").iterdir())


def test_full_run_writes_artifacts_without_report(eval_paths):
    service = FakeService()

    code = _run(eval_paths, service)

    assert code == run_module.EXIT_OK
    assert len(service.calls) == 55
    run_dir = _run_dirs(eval_paths)[0]
    answers = json.loads((run_dir / "answers.json").read_text("utf-8"))
    multi = json.loads((run_dir / "multi_turn.json").read_text("utf-8"))
    assert len(answers["questions"]) == 40
    assert len(multi["dialogues"]) == 5
    assert answers["main"] is True
    assert answers["corpus_validated"] is True
    assert multi["corpus_validated"] is True
    assert (run_dir / "worksheet.md").is_file()
    worksheet = (run_dir / "worksheet.md").read_text("utf-8")
    assert "Multi-turn диалоги" in worksheet
    assert "Оценка" in worksheet
    assert not (eval_paths / "report.md").exists()


def test_question_error_does_not_stop_run(eval_paths):
    service = FakeService(errors={"Вопрос g01?"})

    code = _run(eval_paths, service)

    assert code == run_module.EXIT_OK
    assert len(service.calls) == 55
    answers = json.loads((_run_dirs(eval_paths)[0] / "answers.json").read_text("utf-8"))
    first = next(item for item in answers["questions"] if item["id"] == "g01")
    assert first["status"] == "error"
    assert first["error"].startswith("LLMError")
    assert answers["metrics"]["failures"] == 1


def test_all_errors_return_two(eval_paths):
    service = FakeService(errors=set(service_questions()))

    code = _run(eval_paths, service)

    assert code == run_module.EXIT_INPUT


def service_questions() -> list[str]:
    return [f"Вопрос g{index:02d}?" for index in range(20)] + [
        f"Вопрос u{index:02d}?" for index in range(20)
    ]


def test_only_skips_multi_turn(eval_paths):
    service = FakeService()

    code = _run(eval_paths, service, "--only", "g01,u01")

    assert code == run_module.EXIT_OK
    assert service.calls == ["Вопрос g01?", "Вопрос u01?"]
    run_dir = _run_dirs(eval_paths)[0]
    answers = json.loads((run_dir / "answers.json").read_text("utf-8"))
    assert len(answers["questions"]) == 2
    assert not (run_dir / "multi_turn.json").exists()


def test_multi_turn_uses_history(eval_paths):
    service = FakeService()

    _run(eval_paths, service)

    mt_histories = [
        length
        for question, length in zip(service.calls, service.histories, strict=True)
        if "Реплика" in question
    ]
    assert mt_histories[:3] == [0, 2, 4]


def test_repeat_creates_two_runs(eval_paths):
    service = FakeService()

    code = _run(eval_paths, service, "--repeat", "2")

    assert code == run_module.EXIT_OK
    directories = _run_dirs(eval_paths)
    assert len(directories) == 2
    main_flags = []
    for directory in directories:
        answers = json.loads((directory / "answers.json").read_text("utf-8"))
        main_flags.append(answers["main"])
        assert len(answers["questions"]) == 40
    assert main_flags == [True, False]


def test_http_mode_skips_local_corpus(eval_paths, monkeypatch):
    async def forbidden():
        raise AssertionError("в --http локальная БД не нужна")

    monkeypatch.setattr(run_module, "load_corpus", forbidden)
    seen: dict[str, object] = {}

    async def fake_smoke(url, questions):
        seen["url"] = url
        seen["questions"] = list(questions)
        return run_module.EXIT_OK

    monkeypatch.setattr(run_module, "run_http_smoke", fake_smoke)

    code = _run_without_corpus(FakeService(), "--http", "http://stand:8000")

    assert code == run_module.EXIT_OK
    assert seen["url"] == "http://stand:8000"
    assert len(seen["questions"]) == 40


def test_allow_stale_corpus_runs_without_db(eval_paths, monkeypatch):
    async def unavailable():
        raise RuntimeError("БД недоступна")

    monkeypatch.setattr(run_module, "load_corpus", unavailable)

    code = _run_without_corpus(FakeService(), "--allow-stale-corpus")

    assert code == run_module.EXIT_OK
    answers = json.loads((_run_dirs(eval_paths)[0] / "answers.json").read_text("utf-8"))
    assert answers["corpus_content_hash"] == HASH
    assert answers["corpus_validated"] is False


def test_missing_corpus_without_flag_returns_two(eval_paths, monkeypatch):
    async def unavailable():
        raise RuntimeError("БД недоступна")

    monkeypatch.setattr(run_module, "load_corpus", unavailable)

    code = _run_without_corpus(FakeService())

    assert code == run_module.EXIT_INPUT
