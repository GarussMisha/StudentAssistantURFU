"""Клиент LLM: параметры адаптера, разбор ответа, размышления и маппинг ошибок."""

from types import SimpleNamespace

import pytest
from app.rag.llm import LangChainLLM, LLMError, LLMPiece, message_text


class FakeModel:
    def __init__(self, content=" ответ ", error=None, parts=None):
        self.content = content
        self.error = error
        self.parts = parts
        self.calls = []
        self.bound = None

    def bind(self, **kwargs):
        self.bound = kwargs
        return self

    async def ainvoke(self, messages):
        self.calls.append(messages)
        if self.error:
            raise self.error
        return SimpleNamespace(content=self.content)


class FakeStream:
    """Имитация `AsyncStream` SDK `openai`: асинхронный контекст-менеджер и итератор."""

    def __init__(self, chunks):
        self.chunks = chunks

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return None

    async def __aiter__(self):
        for chunk in self.chunks:
            yield chunk


class FakeStreamClient:
    """Имитация `AsyncOpenAI`: `chat.completions.create(**params, stream=True)`."""

    def __init__(self, chunks, error=None):
        self.chunks = chunks
        self.requests = []
        self.error = error
        self.chat = SimpleNamespace(
            completions=SimpleNamespace(create=self._create)
        )

    async def _create(self, **params):
        self.requests.append(params)
        if self.error:
            raise self.error
        return FakeStream(self.chunks)


def _chunk(content=None, reasoning=None, no_choices=False):
    delta = SimpleNamespace(content=content)
    if reasoning is not None:
        delta.reasoning_content = reasoning
    choices = [] if no_choices else [SimpleNamespace(delta=delta)]
    return SimpleNamespace(choices=choices)


def test_adapter_uses_settings_parameters():
    llm = LangChainLLM()

    assert llm.model_name == "test-llm"
    assert llm._model.model_name == "test-llm"
    assert llm._model.temperature == 0.2
    assert llm._model.top_p == 0.9
    assert llm._model.max_tokens == 1200
    assert llm._model.request_timeout == 90.0


async def test_complete_sends_system_and_user_messages():
    model = FakeModel("ответ")
    llm = LangChainLLM(model=model)

    text = await llm.complete(system="система", user="вопрос")

    assert text == "ответ"
    roles = [message.type for message in model.calls[0]]
    assert roles == ["system", "human"]
    assert model.calls[0][1].content == "вопрос"


async def test_complete_overrides_temperature():
    model = FakeModel("ответ")
    llm = LangChainLLM(model=model)

    await llm.complete(system="система", user="вопрос", temperature=0)

    assert model.bound == {"temperature": 0}


async def test_complete_keeps_default_temperature():
    model = FakeModel("ответ")
    llm = LangChainLLM(model=model)

    await llm.complete(system="система", user="вопрос")

    assert model.bound is None


async def test_complete_reads_text_blocks():
    llm = LangChainLLM(
        model=FakeModel([{"type": "text", "text": "часть 1"}, {"type": "text", "text": " 2"}])
    )

    assert await llm.complete(system="s", user="u") == "часть 1 2"


async def test_provider_error_becomes_llm_error():
    llm = LangChainLLM(model=FakeModel(error=RuntimeError("connection refused")))

    with pytest.raises(LLMError):
        await llm.complete(system="s", user="u")


async def test_stream_yields_text_and_reasoning_parts():
    client = FakeStreamClient(
        [
            _chunk(reasoning="думаю"),
            _chunk(content="Ответ", reasoning=" дальше"),
            _chunk(content=" [1]."),
        ]
    )
    llm = LangChainLLM(model=FakeModel(), stream_client=client)

    parts = [part async for part in llm.stream(system="s", user="u")]

    assert parts == [
        LLMPiece(text="", reasoning="думаю"),
        LLMPiece(text="Ответ", reasoning=" дальше"),
        LLMPiece(text=" [1]."),
    ]
    params = client.requests[0]
    assert params["stream"] is True
    assert params["messages"] == [
        {"role": "system", "content": "s"},
        {"role": "user", "content": "u"},
    ]


async def test_stream_uses_settings_parameters():
    client = FakeStreamClient([_chunk(content="x")])
    llm = LangChainLLM(model=FakeModel(), stream_client=client)

    _ = [part async for part in llm.stream(system="s", user="u")]

    params = client.requests[0]
    assert params["model"] == "test-llm"
    assert params["temperature"] == 0.2
    assert params["top_p"] == 0.9
    assert params["max_tokens"] == 1200
    assert params["timeout"] == 90.0


async def test_stream_overrides_temperature():
    client = FakeStreamClient([_chunk(content="Ответ")])
    llm = LangChainLLM(model=FakeModel(), stream_client=client)

    parts = [part async for part in llm.stream(system="s", user="u", temperature=0)]

    assert parts == [LLMPiece(text="Ответ")]
    assert client.requests[0]["temperature"] == 0


async def test_stream_skips_empty_chunks():
    client = FakeStreamClient(
        [
            _chunk(no_choices=True),
            _chunk(content="", reasoning=""),
            _chunk(content="текст"),
        ]
    )
    llm = LangChainLLM(model=FakeModel(), stream_client=client)

    parts = [part async for part in llm.stream(system="s", user="u")]

    assert parts == [LLMPiece(text="текст")]


async def test_stream_error_becomes_llm_error():
    client = FakeStreamClient([], error=RuntimeError("boom"))
    llm = LangChainLLM(model=FakeModel(), stream_client=client)

    with pytest.raises(LLMError):
        async for _ in llm.stream(system="s", user="u"):
            pass


@pytest.mark.parametrize(
    ("content", "expected"),
    [
        (None, ""),
        ("текст", "текст"),
        ([{"type": "text", "text": "a"}, "b"], "ab"),
        ([{"type": "image", "url": "x"}], ""),
    ],
)
def test_message_text_formats(content, expected):
    assert message_text(content) == expected
