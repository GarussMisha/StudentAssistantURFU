"""CLI ответа: Markdown, JSON и коды возврата."""

import json
from contextlib import asynccontextmanager

import pytest
from app.rag.answer import AnswerMeta, RagResult
from app.rag.citations import Source
from app.rag.llm import LLMError
from scripts.ask import EXIT_CONFIG, EXIT_FAILED, EXIT_OK, main


class FakeService:
    def __init__(self, result=None, error=None):
        self.result = result
        self.error = error
        self.questions = []

    async def ask(self, question):
        self.questions.append(question)
        if self.error:
            raise self.error
        return self.result


def _result(status="grounded") -> RagResult:
    sources = (
        [
            Source(
                source_no=1,
                chunk_id="chunk-1",
                doc_key="doc",
                document_title="Документ",
                material_type="book",
                heading_path="Документ > Раздел",
                snippet="фрагмент",
            )
        ]
        if status == "grounded"
        else []
    )
    content = {
        "grounded": "Ответ по фрагменту [1].",
        "ungrounded": "> ⚠️ Ответ не основан на базе знаний проекта\n\nОбщий ответ.",
        "no_answer": "Не могу ответить: в базе знаний нет достаточных сведений.",
    }[status]
    return RagResult(
        status=status,
        content_md=content,
        sources=sources,
        meta=AnswerMeta(
            attempts=1,
            rewrite_used=False,
            chunks_in_context=1,
            top_score=0.9,
            tokens_in=100,
            duration_ms=10,
            model="test-llm",
        ),
    )


def _factory(service=None, error=None):
    @asynccontextmanager
    async def factory(settings=None):
        if error:
            raise error
        yield service

    return factory


def test_markdown_output(capsys):
    code = main(["что такое Scrum?"], service_factory=_factory(FakeService(_result())))

    out = capsys.readouterr().out
    assert code == EXIT_OK
    assert "Ответ по фрагменту" in out
    assert "**Источники:**" in out
    assert "1. Документ — Документ > Раздел" in out


def test_json_output(capsys):
    code = main(
        ["--json", "вопрос"], service_factory=_factory(FakeService(_result()))
    )

    out = capsys.readouterr().out
    payload = json.loads(out)
    assert code == EXIT_OK
    assert payload["status"] == "grounded"
    assert payload["sources"][0]["chunk_id"] == "chunk-1"
    assert payload["meta"]["attempts"] == 1


def test_ungrounded_is_still_success(capsys):
    code = main(
        ["вопрос"], service_factory=_factory(FakeService(_result("ungrounded")))
    )

    out = capsys.readouterr().out
    assert code == EXIT_OK
    assert "⚠️" in out
    assert "**Источники:**" not in out


def test_no_answer_is_still_success():
    code = main(
        ["вопрос"], service_factory=_factory(FakeService(_result("no_answer")))
    )

    assert code == EXIT_OK


def test_dependency_error_returns_one(capsys):
    code = main(
        ["секретный вопрос"],
        service_factory=_factory(FakeService(error=LLMError("LLM недоступна"))),
    )

    captured = capsys.readouterr()
    assert code == EXIT_FAILED
    assert "не удалось получить ответ" in captured.err
    assert "секретный вопрос" not in captured.out + captured.err


def test_configuration_error_returns_two(capsys):
    def broken_factory():
        raise RuntimeError("нет EMBEDDING_MODEL")

    code = main(["вопрос"], service_factory=broken_factory)

    assert code == EXIT_CONFIG
    assert "нет EMBEDDING_MODEL" in capsys.readouterr().err


def test_missing_question_exits_with_two():
    with pytest.raises(SystemExit) as excinfo:
        main([], service_factory=_factory(FakeService(_result())))

    assert excinfo.value.code == 2
