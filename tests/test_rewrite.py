"""Rewrite: только с историей, очистка, fallback и таймаут."""

import asyncio

from app.core.config import get_settings
from app.rag.history import ChatMessage
from app.rag.prompts import REWRITE_SYSTEM_PROMPT
from app.rag.rewrite import QueryRewriter, clean_rewrite


class FakeLLM:
    model_name = "fake-model"

    def __init__(self, response="", error=None, delay=0):
        self.response = response
        self.error = error
        self.delay = delay
        self.calls = []

    async def complete(self, *, system, user, temperature=None):
        self.calls.append({"system": system, "user": user, "temperature": temperature})
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.error:
            raise self.error
        return self.response


def _settings(**overrides):
    return get_settings().model_copy(update=overrides)


def _history():
    return [
        ChatMessage("user", "Что такое проект?"),
        ChatMessage("assistant", "Проект — это уникальный набор процессов [1]."),
    ]


async def test_rewrite_without_history_returns_question():
    llm = FakeLLM("переформулировка")
    rewriter = QueryRewriter(llm=llm)

    assert await rewriter.rewrite("А что такое фаза?", []) == "А что такое фаза?"
    assert llm.calls == []


async def test_rewrite_uses_history_and_zero_temperature():
    llm = FakeLLM("Что такое фаза проекта?")
    rewriter = QueryRewriter(llm=llm)

    result = await rewriter.rewrite("А что такое фаза?", _history())

    assert result == "Что такое фаза проекта?"
    call = llm.calls[0]
    assert call["system"] == REWRITE_SYSTEM_PROMPT
    assert call["temperature"] == 0
    assert "Что такое проект?" in call["user"]
    assert "ТЕКУЩИЙ ВОПРОС: А что такое фаза?" in call["user"]


async def test_rewrite_falls_back_on_error():
    rewriter = QueryRewriter(llm=FakeLLM(error=RuntimeError("нет LLM")))

    assert await rewriter.rewrite("А что такое фаза?", _history()) == "А что такое фаза?"


async def test_rewrite_falls_back_on_empty_answer():
    rewriter = QueryRewriter(llm=FakeLLM("   "))

    assert await rewriter.rewrite("А что такое фаза?", _history()) == "А что такое фаза?"


async def test_rewrite_falls_back_on_too_long_answer():
    rewriter = QueryRewriter(llm=FakeLLM("очень длинная переформулировка " * 10))

    assert await rewriter.rewrite("А что такое фаза?", _history()) == "А что такое фаза?"


async def test_rewrite_falls_back_on_timeout():
    rewriter = QueryRewriter(
        llm=FakeLLM("поздний ответ", delay=0.2),
        settings=_settings(REWRITE_TIMEOUT_SECONDS=0),
    )

    assert await rewriter.rewrite("А что такое фаза?", _history()) == "А что такое фаза?"


async def test_rewrite_disabled_skips_llm():
    llm = FakeLLM("переформулировка")
    rewriter = QueryRewriter(llm=llm, settings=_settings(REWRITE_ENABLED=False))

    assert await rewriter.rewrite("А что такое фаза?", _history()) == "А что такое фаза?"
    assert llm.calls == []


def test_clean_rewrite_strips_quotes_and_prefix():
    cleaned = clean_rewrite("«Запрос: Что такое проект?»", "исходный", _settings())

    assert cleaned == "Что такое проект?"


def test_clean_rewrite_trims_to_limit():
    question = "а" * 200
    cleaned = clean_rewrite("б" * 350, question, _settings(REWRITE_MAX_CHARS=300))

    assert len(cleaned) <= 300
    assert cleaned.endswith("…")


def test_clean_rewrite_replaces_newlines_with_spaces():
    cleaned = clean_rewrite("Что такое\nпроект?", "исходный", _settings())

    assert cleaned == "Что такое проект?"
