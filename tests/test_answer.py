"""Пайплайн ответа: grounded, ungrounded, sentinel, no_answer, multi-turn и meta."""

import asyncio

import pytest
from app.core.config import get_settings
from app.rag.answer import (
    NO_ANSWER_MESSAGE,
    RagService,
    _strip_warning,
    ensure_warning,
    merge_chunks,
)
from app.rag.history import ChatMessage
from app.rag.llm import LLMError
from app.rag.prompts import (
    GROUNDED_SYSTEM_PROMPT,
    REWRITE_SYSTEM_PROMPT,
    SENTINEL,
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


class SequenceRetrieval:
    """Выдача по попыткам: первый вызов — первый список и т.д."""

    def __init__(self, *responses):
        self.responses = [list(response) for response in responses]
        self.questions = []

    async def search(self, question):
        self.questions.append(question)
        if not self.responses:
            return []
        return self.responses.pop(0)


class FakeLLM:
    model_name = "fake-model"

    def __init__(self, *responses, delay=0):
        self.responses = list(responses)
        self.delay = delay
        self.calls = []

    async def complete(self, *, system, user, temperature=None):
        self.calls.append({"system": system, "user": user, "temperature": temperature})
        if self.delay:
            await asyncio.sleep(self.delay)
        return self.responses.pop(0)


def _chunk(
    index: int, score: float = 0.9, text: str | None = None, rank_score: float = 0.0
) -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=f"id-{index}",
        score=score,
        doc_key=f"doc-{index}",
        document_title=f"Документ {index}",
        material_type="book",
        heading_path=f"Документ {index} > Раздел",
        chunk_index=index,
        text=text if text is not None else f"текст фрагмента {index}",
        rank_score=rank_score,
    )


def _history():
    return [
        ChatMessage("user", "Что такое проект?"),
        ChatMessage("assistant", "Проект — это уникальный набор процессов [1]."),
    ]


def _service(chunks, *responses, delay=0, retrieval=None, **overrides):
    retrieval = retrieval or FakeRetrieval(chunks)
    llm = FakeLLM(*responses, delay=delay)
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
    service, _, _ = _service([_chunk(1, score=0.87)], "Содержательный ответ [1].\nИСТОЧНИКИ: 1")

    result = await service.ask("вопрос")

    assert result.meta.attempts == 1
    assert result.meta.rewrite_used is False
    assert result.meta.chunks_in_context == 1
    assert result.meta.top_score == 0.87
    assert result.meta.tokens_in > 0
    assert result.meta.model == "fake-model"
    assert result.meta.duration_ms >= 0


async def test_grounded_answer_top_score_is_max_dense_with_hybrid_order():
    chunks = [_chunk(1, score=0.6, rank_score=0.05), _chunk(2, score=0.9, rank_score=0.01)]
    service, _, _ = _service(chunks, "Ответ [1].\nИСТОЧНИКИ: 1")

    result = await service.ask("вопрос")

    assert result.meta.top_score == 0.9


async def test_top_score_ignores_chunks_dropped_by_budget():
    chunks = [
        _chunk(1, score=0.7),
        _chunk(2, score=0.65),
        _chunk(3, score=0.6),
        _chunk(4, score=0.99),
    ]
    service, _, _ = _service(
        chunks,
        "Осмысленный содержательный ответ [1].\nИСТОЧНИКИ: 1",
        CONTEXT_TOKEN_BUDGET=10,
    )

    result = await service.ask("вопрос")

    assert result.status == "grounded"
    assert result.meta.chunks_in_context == 3
    assert result.meta.top_score == 0.7


async def test_empty_retrieval_answers_ungrounded():
    service, _, llm = _service([], "Ответ из общих знаний.")

    result = await service.ask("вопрос")

    assert result.status == "ungrounded"
    assert result.content_md.startswith(UNGROUNDED_WARNING)
    assert result.sources == []
    assert llm.calls[0]["system"] == UNGROUNDED_SYSTEM_PROMPT
    assert result.meta.chunks_in_context == 0
    assert result.meta.top_score is None


async def test_sentinel_without_history_triggers_single_ungrounded_pass():
    service, retrieval, llm = _service(
        [_chunk(1)],
        SENTINEL,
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
    assert len(retrieval.questions) == 1
    assert result.meta.attempts == 1


async def test_leading_whitespace_case_and_punctuation_sentinel_is_ungrounded():
    service, _, _ = _service(
        [_chunk(1)],
        f"  {SENTINEL.lower()}.\n",
        "Ответ из общих знаний.",
    )

    result = await service.ask("вопрос")

    assert result.status == "ungrounded"
    assert SENTINEL.lower() not in result.content_md
    assert result.content_md.startswith(UNGROUNDED_WARNING)


async def test_sentinel_with_continuation_is_stripped_and_grounded():
    service, _, _ = _service(
        [_chunk(1)],
        f"{SENTINEL}\nОтвет по фрагменту [1].\nИСТОЧНИКИ: 1",
    )

    result = await service.ask("вопрос")

    assert result.status == "grounded"
    assert result.content_md == "Ответ по фрагменту [1]."
    assert [source.chunk_id for source in result.sources] == ["id-1"]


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


async def test_grounded_answer_with_caveat_is_not_replaced():
    """Оговорка с валидной цитатой — частичный ответ, а не отказ (п. 9)."""
    service, _, _ = _service(
        [_chunk(1)],
        "В базе знаний нет отдельного ГОСТ по этому вопросу; согласно [1] требования "
        "изложены в разделе 2.",
    )

    result = await service.ask("вопрос")

    assert result.status == "grounded"
    assert "согласно [1]" in result.content_md
    assert [source.chunk_id for source in result.sources] == ["id-1"]


async def test_refusal_with_invalid_marker_is_no_answer():
    """Отказ с невалидным маркером не grounded — шаблон отказа работает."""
    service, _, _ = _service([_chunk(1)], "Не могу ответить на этот вопрос [9].")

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
    history = [ChatMessage("user", "УНИКАЛЬНАЯ_ИСТОРИЯ_999")]
    service, _, _ = _service(
        None,
        "запрос 1",
        "запрос 2",
        answer,
        retrieval=SequenceRetrieval([], []),
    )

    with caplog.at_level(logging.INFO):
        await service.ask(question, history)

    assert question not in caplog.text
    assert "УНИКАЛЬНЫЙ_ОТВЕТ_888" not in caplog.text
    assert "УНИКАЛЬНАЯ_ИСТОРИЯ_999" not in caplog.text
    assert any("rag_answer" in record.getMessage() for record in caplog.records)


async def test_second_question_rewrites_and_uses_history():
    retrieval = SequenceRetrieval([_chunk(1)])
    service, _, llm = _service(
        None,
        "Что такое фаза проекта?",
        "Фаза — часть проекта [1].\nИСТОЧНИКИ: 1",
        retrieval=retrieval,
    )

    result = await service.ask("А что такое фаза?", _history())

    assert result.status == "grounded"
    assert result.meta.rewrite_used is True
    assert result.meta.attempts == 1
    assert retrieval.questions == ["Что такое фаза проекта?"]
    assert llm.calls[0]["system"] == REWRITE_SYSTEM_PROMPT
    assert llm.calls[0]["temperature"] == 0
    assert "ИСТОРИЯ ДИАЛОГА" in llm.calls[1]["user"]
    assert "А что такое фаза?" in llm.calls[1]["user"]


async def test_empty_retrieval_with_history_retries():
    retrieval = SequenceRetrieval([], [_chunk(1)])
    service, _, llm = _service(
        None,
        "запрос 1",
        "запрос 2",
        "Это содержательный ответ [1].\nИСТОЧНИКИ: 1",
        retrieval=retrieval,
    )

    result = await service.ask("А что такое фаза?", _history())

    assert result.status == "grounded"
    assert result.meta.attempts == 2
    assert result.meta.rewrite_used is True
    assert retrieval.questions == ["запрос 1", "запрос 2"]
    assert [call["system"] for call in llm.calls] == [
        REWRITE_SYSTEM_PROMPT,
        REWRITE_SYSTEM_PROMPT,
        GROUNDED_SYSTEM_PROMPT,
    ]


async def test_sentinel_with_history_retries_and_merges():
    retrieval = SequenceRetrieval([_chunk(1, score=0.8)], [_chunk(2, score=0.7)])
    service, _, llm = _service(
        None,
        "запрос 1",
        SENTINEL,
        "запрос 2",
        "Содержательный ответ [1] [2].\nИСТОЧНИКИ: 1, 2",
        retrieval=retrieval,
    )

    result = await service.ask("А что такое фаза?", _history())

    assert result.status == "grounded"
    assert result.meta.attempts == 2
    assert [source.chunk_id for source in result.sources] == ["id-1", "id-2"]
    assert [chunk for chunk in retrieval.questions] == ["запрос 1", "запрос 2"]
    assert result.meta.chunks_in_context == 2


async def test_second_sentinel_becomes_ungrounded():
    retrieval = SequenceRetrieval([_chunk(1)], [_chunk(2)])
    service, _, llm = _service(
        None,
        "запрос 1",
        SENTINEL,
        "запрос 2",
        SENTINEL,
        "Ответ из общих знаний.",
        retrieval=retrieval,
    )

    result = await service.ask("А что такое фаза?", _history())

    assert result.status == "ungrounded"
    assert result.meta.attempts == 2
    assert SENTINEL not in result.content_md
    assert llm.calls[-1]["system"] == UNGROUNDED_SYSTEM_PROMPT


async def test_rewrite_disabled_uses_original_question_without_retry():
    service, retrieval, _ = _service(
        None,
        "Ответ из общих знаний.",
        retrieval=SequenceRetrieval([]),
        REWRITE_ENABLED=False,
    )

    result = await service.ask("А что такое фаза?", _history())

    assert result.status == "ungrounded"
    assert result.meta.rewrite_used is False
    assert result.meta.attempts == 1
    assert retrieval.questions == ["А что такое фаза?"]


async def test_truncated_context_keeps_full_snippet():
    chunk = _chunk(1, text="А" * 50 + "Б" * 50)
    service, _, llm = _service(
        [chunk],
        "Содержательный ответ [1].\nИСТОЧНИКИ: 1",
        CONTEXT_CHUNK_MAX_CHARS=50,
        CONTEXT_TOKEN_BUDGET=100000,
    )

    result = await service.ask("вопрос")

    assert "Б" not in llm.calls[-1]["user"]
    assert "Б" in result.sources[0].snippet


async def test_deadline_exceeded_raises_llm_error():
    service, _, _ = _service(
        [],
        "поздний ответ",
        delay=0.2,
        RAG_DEADLINE_SECONDS=0,
    )

    with pytest.raises(LLMError):
        await service.ask("вопрос")


def test_merge_chunks_keeps_max_score_and_limit():
    first = [_chunk(1, score=0.7), _chunk(2, score=0.9)]
    second = [_chunk(2, score=0.8), _chunk(3, score=0.6)]

    merged = merge_chunks(first, second, limit=2)

    assert [chunk.chunk_id for chunk in merged] == ["id-2", "id-1"]
    assert merged[0].score == 0.9


def test_merge_chunks_orders_by_hybrid_rank():
    first = [_chunk(1, score=0.9, rank_score=0.01), _chunk(2, score=0.5, rank_score=0.03)]

    merged = merge_chunks(first, [], limit=2)

    assert [chunk.chunk_id for chunk in merged] == ["id-2", "id-1"]


def test_merge_chunks_keeps_max_rank_across_attempts():
    first = [_chunk(1, score=0.9, rank_score=0.01)]
    second = [_chunk(1, score=0.8, rank_score=0.05), _chunk(2, score=0.6)]

    merged = merge_chunks(first, second, limit=2)

    assert [chunk.chunk_id for chunk in merged] == ["id-1", "id-2"]
    assert merged[0].score == 0.9


def test_ensure_warning_and_strip_warning_roundtrip():
    text = ensure_warning("Полезный текст.")

    assert text.startswith(UNGROUNDED_WARNING)
    assert _strip_warning(text) == "Полезный текст."
