"""Пайплайн ответа: grounded, ungrounded, sentinel, no_answer и метаданные."""

from app.core.config import get_settings
from app.rag.answer import (
    NO_ANSWER_MESSAGE,
    RagService,
    _strip_warning,
    ensure_warning,
)
from app.rag.prompts import (
    GROUNDED_SYSTEM_PROMPT,
    UNGROUNDED_SYSTEM_PROMPT,
    UNGROUNDED_WARNING,
)
from app.rag.retrieval import RetrievedChunk


class FakeRetrieval:
    def __init__(self, chunks=None):
        self.chunks = chunks or []
        self.questions = []

    async def search(self, question):
        self.questions.append(question)
        return self.chunks


class FakeLLM:
    model_name = "fake-model"

    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = []

    async def complete(self, *, system, user):
        self.calls.append({"system": system, "user": user})
        return self.responses.pop(0)


def _chunk(index: int, score: float = 0.9) -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=f"id-{index}",
        score=score,
        doc_key=f"doc-{index}",
        document_title=f"Документ {index}",
        material_type="book",
        heading_path=f"Документ {index} > Раздел",
        chunk_index=index,
        text=f"текст фрагмента {index}",
    )


def _service(chunks, *responses, **overrides):
    retrieval = FakeRetrieval(chunks)
    llm = FakeLLM(*responses)
    settings = get_settings()
    return (
        RagService(
            retrieval=retrieval,
            llm=llm,
            settings=settings.model_copy(update=overrides),
        ),
        retrieval,
        llm,
    )


async def test_grounded_answer_uses_cited_sources():
    service, retrieval, llm = _service(
        [_chunk(1), _chunk(2)],
        "Ответ по фрагменту [2].\nИСТОЧНИКИ: 2",
    )

    result = await service.ask("вопрос")

    assert result.status == "grounded"
    assert result.content_md == "Ответ по фрагменту [2]."
    assert [source.chunk_id for source in result.sources] == ["id-2"]
    assert result.sources[0].snippet == "текст фрагмента 2"
    assert retrieval.questions == ["вопрос"]
    assert llm.calls[0]["system"] == GROUNDED_SYSTEM_PROMPT
    assert "вопрос" in llm.calls[0]["user"]


async def test_grounded_answer_meta():
    service, _, _ = _service([_chunk(1, score=0.87)], "Ответ [1].\nИСТОЧНИКИ: 1")

    result = await service.ask("вопрос")

    assert result.meta.attempts == 1
    assert result.meta.rewrite_used is False
    assert result.meta.chunks_in_context == 1
    assert result.meta.top_score == 0.87
    assert result.meta.model == "fake-model"
    assert result.meta.duration_ms >= 0


async def test_empty_retrieval_answers_ungrounded():
    service, _, llm = _service([], "Ответ из общих знаний.")

    result = await service.ask("вопрос")

    assert result.status == "ungrounded"
    assert result.content_md.startswith(UNGROUNDED_WARNING)
    assert result.sources == []
    assert llm.calls[0]["system"] == UNGROUNDED_SYSTEM_PROMPT
    assert result.meta.chunks_in_context == 0
    assert result.meta.top_score is None


async def test_sentinel_triggers_ungrounded_pass():
    service, _, llm = _service(
        [_chunk(1)],
        "INSUFFICIENT_CONTEXT",
        "Ответ из общих знаний.",
    )

    result = await service.ask("вопрос")

    assert result.status == "ungrounded"
    assert "INSUFFICIENT_CONTEXT" not in result.content_md
    assert result.content_md.startswith(UNGROUNDED_WARNING)
    assert [call["system"] for call in llm.calls] == [
        GROUNDED_SYSTEM_PROMPT,
        UNGROUNDED_SYSTEM_PROMPT,
    ]


async def test_answer_without_valid_citations_becomes_ungrounded():
    service, _, _ = _service(
        [_chunk(1)],
        "Содержательный ответ без ссылок на фрагменты.",
    )

    result = await service.ask("вопрос")

    assert result.status == "ungrounded"
    assert result.sources == []
    assert "Содержательный ответ без ссылок" in result.content_md
    assert result.content_md.splitlines()[0] == UNGROUNDED_WARNING


async def test_empty_model_answer_is_no_answer():
    service, _, _ = _service([_chunk(1)], "")

    result = await service.ask("вопрос")

    assert result.status == "no_answer"
    assert result.content_md == NO_ANSWER_MESSAGE
    assert result.sources == []


async def test_short_answer_is_no_answer():
    service, _, _ = _service([_chunk(1)], "Да.")

    result = await service.ask("вопрос")

    assert result.status == "no_answer"


async def test_refusal_template_is_no_answer():
    service, _, _ = _service([], "Не могу ответить на этот вопрос.")

    result = await service.ask("вопрос")

    assert result.status == "no_answer"


async def test_existing_warning_is_not_duplicated():
    service, _, _ = _service([], f"{UNGROUNDED_WARNING}\n\nТекст ответа из общих знаний.")

    result = await service.ask("вопрос")

    assert result.content_md.count(UNGROUNDED_WARNING) == 1


async def test_warning_without_quote_is_normalized():
    service, _, _ = _service(
        [], "⚠️ Ответ не основан на базе знаний проекта\n\nТекст ответа из общих знаний."
    )

    result = await service.ask("вопрос")

    assert result.content_md.splitlines()[0] == UNGROUNDED_WARNING


async def test_sources_are_limited_by_max_sources():
    chunks = [_chunk(index) for index in range(1, 11)]
    service, _, _ = _service(
        chunks,
        "Ответ [1] [2] [3] [4] [5] [6] [7] [8] [9] [10].",
    )

    result = await service.ask("вопрос")

    assert result.status == "grounded"
    assert len(result.sources) == 8


async def test_logs_do_not_contain_question_or_answer(caplog):
    import logging

    question = "УНИКАЛЬНЫЙ_ВОПРОС_777"
    answer = "УНИКАЛЬНЫЙ_ОТВЕТ_888 [1]."
    service, _, _ = _service([_chunk(1)], f"{answer}\nИСТОЧНИКИ: 1")

    with caplog.at_level(logging.INFO):
        await service.ask(question)

    assert question not in caplog.text
    assert "УНИКАЛЬНЫЙ_ОТВЕТ_888" not in caplog.text
    assert any("rag_answer" in record.getMessage() for record in caplog.records)


def test_ensure_warning_and_strip_warning_roundtrip():
    text = ensure_warning("Полезный текст.")

    assert text.startswith(UNGROUNDED_WARNING)
    assert _strip_warning(text) == "Полезный текст."
