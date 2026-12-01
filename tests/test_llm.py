"""Клиент LLM: параметры адаптера, разбор ответа и маппинг ошибок."""

from types import SimpleNamespace

import pytest
from app.rag.llm import LangChainLLM, LLMError, message_text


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

    async def astream(self, messages):
        self.calls.append(messages)
        if self.error:
            raise self.error
        for part in self.parts if self.parts is not None else [self.content]:
            yield SimpleNamespace(content=part)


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


async def test_stream_yields_text_parts():
    model = FakeModel(parts=["Ответ", " [1].", ""])
    llm = LangChainLLM(model=model)

    parts = [part async for part in llm.stream(system="s", user="u")]

    assert parts == ["Ответ", " [1]."]
    assert [message.type for message in model.calls[0]] == ["system", "human"]


async def test_stream_overrides_temperature():
    model = FakeModel(parts=["Ответ"])
    llm = LangChainLLM(model=model)

    parts = [part async for part in llm.stream(system="s", user="u", temperature=0)]

    assert parts == ["Ответ"]
    assert model.bound == {"temperature": 0}


async def test_stream_error_becomes_llm_error():
    llm = LangChainLLM(model=FakeModel(error=RuntimeError("boom")))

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
