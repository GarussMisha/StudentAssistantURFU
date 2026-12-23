"""Потоковый RAG: фрагменты, сентинел, повтор, отмена и таймауты."""

import asyncio
from dataclasses import asdict

import pytest
from app.core.config import get_settings
from app.rag.answer import RagCompleted, RagDelta, RagReasoningDelta, RagService
from app.rag.history import ChatMessage
from app.rag.llm import LLMError, LLMPiece
from app.rag.prompts import SENTINEL, UNGROUNDED_WARNING
from app.rag.retrieval import RetrievedChunk


class FakeRetrieval:
    def __init__(self, *responses):
        self.responses = [list(response) for response in responses]
        self.questions = []

    async def search(self, question):
        self.questions.append(question)
        if not self.responses:
            return []
        return self.responses.pop(0)


class FakeStreamLLM:
    model_name = "fake-stream"

    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = []

    def _next(self):
        return self.responses.pop(0)

    async def complete(self, *, system, user, temperature=None):
        self.calls.append({"system": system, "user": user, "temperature": temperature})
        response = self._next()
        return "".join(response) if isinstance(response, list) else response

    async def stream(self, *, system, user, temperature=None):
        self.calls.append({"system": system, "user": user, "temperature": temperature})
        response = self._next()
        parts = response if isinstance(response, list) else [response]
        for part in parts:
            await asyncio.sleep(0)
            yield part if isinstance(part, LLMPiece) else LLMPiece(text=part)


class SlowStreamLLM(FakeStreamLLM):
    async def stream(self, *, system, user, temperature=None):
        self.calls.append({"system": system, "user": user, "temperature": temperature})
        await asyncio.sleep(10)
        yield LLMPiece(text="поздно")


class StoppingStreamLLM(FakeStreamLLM):
    def __init__(self):
        super().__init__(["Первый ", "Второй"])
        self.stop_event = asyncio.Event()

    async def stream(self, *, system, user, temperature=None):
        self.calls.append({"system": system, "user": user, "temperature": temperature})
        yield LLMPiece(text="Первый ")
        self.stop_event.set()
        yield LLMPiece(text="Второй")


def _chunk(index: int = 1) -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=f"id-{index}",
        score=0.9,
        doc_key=f"doc-{index}",
        document_title=f"Документ {index}",
        material_type="book",
        heading_path=f"Документ {index} > Раздел",
        chunk_index=index,
        text=f"текст фрагмента {index}",
    )


def _history():
    return [ChatMessage("user", "Что такое проект?")]


def _service(responses, retrieval_responses, *, llm=None, **settings_overrides):
    settings = get_settings()
    if settings_overrides:
        settings = settings.model_copy(update=settings_overrides)
    return RagService(
        retrieval=FakeRetrieval(*retrieval_responses),
        llm=llm or FakeStreamLLM(*responses),
        settings=settings,
    )


async def _collect(service, question, history=None, cancel=None):
    events = []
    async for event in service.ask_stream(question, history, cancel):
        events.append(event)
    return events


async def test_streams_grounded_answer_with_citation():
    service = _service(
        [["Ответ по фрагменту [1].", "\nИСТОЧНИКИ: 1"]],
        [[_chunk()]],
    )

    events = await _collect(service, "Что такое проект?")

    deltas = [event.text for event in events if isinstance(event, RagDelta)]
    completed = events[-1]
    assert isinstance(completed, RagCompleted)
    assert "".join(deltas) == "Ответ по фрагменту [1].\nИСТОЧНИКИ: 1"
    assert completed.status == "grounded"
    assert completed.content_md == "Ответ по фрагменту [1]."
    assert [source.source_no for source in completed.sources] == [1]
    assert completed.meta.attempts == 1


async def test_sentinel_only_goes_ungrounded():
    service = _service(
        [SENTINEL, "Ответ из общих знаний."],
        [[_chunk()]],
    )

    events = await _collect(service, "Вопрос")

    deltas = [event.text for event in events if isinstance(event, RagDelta)]
    completed = events[-1]
    assert deltas
    assert deltas[0].startswith(UNGROUNDED_WARNING)
    assert completed.status == "ungrounded"
    assert completed.content_md.startswith(UNGROUNDED_WARNING)
    assert completed.sources == []
    assert completed.meta.attempts == 1


async def test_sentinel_before_text_triggers_second_attempt_with_history():
    service = _service(
        [
            "перефразированный вопрос",
            SENTINEL,
            "перефразированный вопрос 2",
            "Ответ по фрагменту [1].",
        ],
        [[_chunk(1)], [_chunk(2)]],
    )

    events = await _collect(service, "А какие роли?", _history())

    completed = events[-1]
    assert completed.status == "grounded"
    assert completed.meta.attempts == 2
    assert completed.meta.rewrite_used is True


async def test_sentinel_after_sent_text_is_not_retried_and_is_stripped():
    service = _service(
        [["Начало ответа на вопрос. ", SENTINEL]],
        [[_chunk()]],
    )

    events = await _collect(service, "Вопрос")

    completed = events[-1]
    assert completed.status == "ungrounded"
    assert completed.meta.attempts == 1
    assert SENTINEL not in completed.content_md
    assert "Начало ответа на вопрос." in completed.content_md
    assert completed.content_md.startswith(UNGROUNDED_WARNING)


async def test_sentinel_in_middle_stream_matches_non_stream_trailing_whitespace():
    response = f"Начало ответа. {SENTINEL} Продолжение.   "
    full = await _service([response], [[_chunk()]]).ask("Вопрос")
    stream_completed = (await _collect(_service([response], [[_chunk()]]), "Вопрос"))[-1]

    assert full.status == "ungrounded"
    assert stream_completed.status == full.status
    assert stream_completed.content_md == full.content_md
    assert not stream_completed.content_md.endswith(" ")


async def test_sentinel_at_start_with_continuation_is_not_streamed():
    service = _service(
        [[SENTINEL, "\nОтвет по фрагменту [1]."]],
        [[_chunk()]],
    )

    events = await _collect(service, "Вопрос")

    deltas = [event.text for event in events if isinstance(event, RagDelta)]
    completed = events[-1]
    assert SENTINEL not in "".join(deltas)
    assert completed.status == "grounded"
    assert completed.content_md == "Ответ по фрагменту [1]."


async def test_sentinel_with_whitespace_case_and_punctuation_is_filtered():
    service = _service(
        [[" ", SENTINEL.lower(), ".\n"], "Ответ из общих знаний."],
        [[_chunk()]],
    )

    events = await _collect(service, "Вопрос")

    deltas = [event.text for event in events if isinstance(event, RagDelta)]
    completed = events[-1]
    assert completed.status == "ungrounded"
    assert all(SENTINEL.lower() not in delta for delta in deltas)
    assert completed.content_md.startswith(UNGROUNDED_WARNING)


async def test_ungrounded_stream_meta_matches_non_stream():
    responses = ["Ответ из общих знаний."]
    full = await _service(list(responses), [[]]).ask("Вопрос")

    service_stream = _service(list(responses), [[]])
    completed = (await _collect(service_stream, "Вопрос"))[-1]

    assert completed.status == full.status
    assert completed.content_md == full.content_md
    assert completed.meta.chunks_in_context == full.meta.chunks_in_context == 0
    assert completed.meta.top_score is None
    assert full.meta.top_score is None
    assert completed.meta.tokens_in == full.meta.tokens_in


async def test_stop_during_retrieval_skips_llm():
    event = asyncio.Event()

    class StoppingRetrieval(FakeRetrieval):
        async def search(self, question):
            result = await super().search(question)
            event.set()
            return result

    llm = FakeStreamLLM("Ответ")
    service = RagService(
        retrieval=StoppingRetrieval([[_chunk()]]),
        llm=llm,
        settings=get_settings(),
    )

    events = await _collect(service, "Вопрос", cancel=event.is_set)

    assert events[-1].stopped is True
    assert events[-1].status == "stopped"
    assert events[-1].content_md == ""
    assert llm.calls == []


async def test_ungrounded_warning_is_the_first_delta():
    service = _service(
        [["Короткий ответ из общих знаний."]],
        [[]],
    )

    events = await _collect(service, "Вопрос")

    deltas = [event.text for event in events if isinstance(event, RagDelta)]
    assert deltas[0] == (f"{UNGROUNDED_WARNING}\n\nКороткий ответ из общих знаний.")
    assert events[-1].status == "ungrounded"


async def test_stop_after_first_delta_returns_partial_text():
    llm = StoppingStreamLLM()
    service = _service([], [[_chunk()]], llm=llm)

    events = await _collect(service, "Вопрос", cancel=llm.stop_event.is_set)

    completed = events[-1]
    assert completed.stopped is True
    assert completed.status == "stopped"
    assert completed.content_md == "Первый "
    assert completed.sources == []


async def test_stop_before_first_token_skips_llm():
    llm = FakeStreamLLM("Ответ")
    event = asyncio.Event()
    event.set()
    service = _service([], [[_chunk()]], llm=llm)

    events = await _collect(service, "Вопрос", cancel=event.is_set)

    assert events[-1].stopped is True
    assert events[-1].content_md == ""
    assert llm.calls == []


async def test_stop_while_waiting_first_token_returns_promptly():
    llm = SlowStreamLLM()
    stop_event = asyncio.Event()
    service = _service(
        [],
        [[_chunk()]],
        llm=llm,
        LLM_FIRST_TOKEN_TIMEOUT_SECONDS=5,
    )

    async def stop_soon():
        await asyncio.sleep(0.02)
        stop_event.set()

    events, _ = await asyncio.wait_for(
        asyncio.gather(_collect(service, "Вопрос", cancel=stop_event.is_set), stop_soon()),
        timeout=1,
    )

    assert llm.calls
    assert events[-1].stopped is True
    assert events[-1].status == "stopped"
    assert events[-1].content_md == ""


async def test_first_token_timeout_becomes_llm_error():
    service = _service(
        [],
        [[_chunk()]],
        llm=SlowStreamLLM(),
        LLM_FIRST_TOKEN_TIMEOUT_SECONDS=0.05,
    )

    with pytest.raises(LLMError):
        await _collect(service, "Вопрос")


async def test_stream_result_matches_non_stream_result():
    responses = ["Ответ по фрагменту [1]."]
    chunks = [[_chunk()]]
    service = _service(list(responses), chunks)
    full = await service.ask("Что такое проект?")

    service_stream = _service(list(responses), [[_chunk()]])
    events = await _collect(service_stream, "Что такое проект?")
    completed = events[-1]

    assert completed.status == full.status
    assert completed.content_md == full.content_md
    assert [asdict(source) for source in completed.sources] == [
        asdict(source) for source in full.sources
    ]
    assert completed.meta.attempts == full.meta.attempts
    assert completed.meta.tokens_in == full.meta.tokens_in


async def test_reasoning_deltas_precede_text_deltas():
    service = _service(
        [
            [
                LLMPiece(reasoning="Сначала думаю."),
                LLMPiece(text="Ответ по фрагменту [1].", reasoning=" и уточняю."),
                LLMPiece(text="\nИСТОЧНИКИ: 1"),
            ]
        ],
        [[_chunk()]],
    )

    events = await _collect(service, "Что такое проект?")

    reasoning = [event.text for event in events if isinstance(event, RagReasoningDelta)]
    deltas = [event.text for event in events if isinstance(event, RagDelta)]
    assert reasoning == ["Сначала думаю.", " и уточняю."]
    assert "".join(deltas) == "Ответ по фрагменту [1].\nИСТОЧНИКИ: 1"
    completed = events[-1]
    assert completed.status == "grounded"
    assert completed.content_md == "Ответ по фрагменту [1]."


async def test_ungrounded_reasoning_is_forwarded():
    service = _service(
        [
            [
                LLMPiece(reasoning="Подумаю."),
                LLMPiece(text="Короткий ответ из общих знаний."),
            ]
        ],
        [[]],
    )

    events = await _collect(service, "Вопрос")

    reasoning = [event.text for event in events if isinstance(event, RagReasoningDelta)]
    deltas = [event.text for event in events if isinstance(event, RagDelta)]
    assert reasoning == ["Подумаю."]
    assert deltas[0].startswith(UNGROUNDED_WARNING)
    assert events[-1].status == "ungrounded"


async def test_stop_keeps_reasoning_events():
    class StoppingReasoningLLM(FakeStreamLLM):
        def __init__(self):
            super().__init__([])
            self.stop_event = asyncio.Event()

        async def stream(self, *, system, user, temperature=None):
            self.calls.append(
                {"system": system, "user": user, "temperature": temperature}
            )
            yield LLMPiece(reasoning="Размышляю")
            self.stop_event.set()
            yield LLMPiece(text="Второй")

    llm = StoppingReasoningLLM()
    service = _service([], [[_chunk()]], llm=llm)

    events = await _collect(service, "Вопрос", cancel=llm.stop_event.is_set)

    reasoning = [event.text for event in events if isinstance(event, RagReasoningDelta)]
    assert reasoning == ["Размышляю"]
    assert events[-1].stopped is True
    assert events[-1].status == "stopped"
