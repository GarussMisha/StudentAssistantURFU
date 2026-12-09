"""Бюджет контекста: токены, fallback, усечение истории и чанков."""

from dataclasses import replace

from app.core.config import get_settings
from app.rag import budget
from app.rag.history import ChatMessage
from app.rag.retrieval import RetrievedChunk


def _chunk(index: int, text: str = "текст фрагмента") -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=f"id-{index}",
        score=1.0 - index / 100,
        doc_key=f"doc-{index}",
        document_title=f"Документ {index}",
        material_type="book",
        heading_path=f"Документ {index} > Раздел",
        chunk_index=index,
        text=text,
    )


def _settings(**overrides):
    return get_settings().model_copy(update=overrides)


def test_empty_text_has_zero_tokens():
    assert budget.count_tokens("") == 0


def test_count_tokens_uses_encoding():
    assert budget.count_tokens("привет мир") > 0


def test_count_tokens_falls_back_to_heuristic(monkeypatch):
    def broken():
        raise RuntimeError("нет кодировки")

    monkeypatch.setattr(budget, "_get_encoding", broken)

    assert budget.count_tokens("abcdef") == 2
    assert budget.count_tokens("a") == 1


def test_encoding_failure_is_cached(monkeypatch):
    calls: list[str] = []

    def broken(name: str):
        calls.append(name)
        raise RuntimeError("нет кодировки")

    monkeypatch.setattr(budget.tiktoken, "get_encoding", broken)
    budget._get_encoding.cache_clear()
    try:
        assert budget.count_tokens("abcdef") == 2
        assert budget.count_tokens("abcdef") == 2
    finally:
        budget._get_encoding.cache_clear()

    assert calls == ["cl100k_base"]


def test_trimming_does_not_rescan_prompt_quadratically(monkeypatch):
    history = [ChatMessage("user", "длинная реплика " * 40) for _ in range(128)]
    chunks = [_chunk(index, "фрагмент " * 100) for index in range(1, 33)]
    settings = _settings(CONTEXT_TOKEN_BUDGET=500, CONTEXT_CHUNK_MAX_CHARS=10_000)
    calls = 0
    original = budget._tokens

    def counting(*args, **kwargs):
        nonlocal calls
        calls += 1
        return original(*args, **kwargs)

    monkeypatch.setattr(budget, "_tokens", counting)

    prepared = budget.fit_context(
        system="система",
        question="вопрос",
        history=history,
        chunks=chunks,
        settings=settings,
    )

    assert calls <= 20
    assert len(prepared.history) < len(history)
    assert len(prepared.chunks) == budget.MIN_CONTEXT_CHUNKS


def test_chunk_text_is_clipped_in_prompt_but_not_in_source():
    original = _chunk(1, "x" * 2000)
    settings = _settings(CONTEXT_CHUNK_MAX_CHARS=1500, CONTEXT_TOKEN_BUDGET=100000)

    prepared = budget.fit_context(
        system="система",
        question="вопрос",
        history=[],
        chunks=[original],
        settings=settings,
    )

    assert len(prepared.chunks[0].text) == 1500
    assert len(original.text) == 2000
    assert prepared.tokens_in > 0


def test_oldest_history_is_dropped_first():
    history = [
        ChatMessage("user", "первый вопрос"),
        ChatMessage("assistant", "первый ответ"),
        ChatMessage("user", "второй вопрос"),
    ]
    chunks = [_chunk(1)]
    full = budget._tokens("система", "вопрос", history, chunks)
    settings = _settings(CONTEXT_TOKEN_BUDGET=full - 1)

    prepared = budget.fit_context(
        system="система",
        question="вопрос",
        history=history,
        chunks=chunks,
        settings=settings,
    )

    assert len(prepared.history) == 2
    assert [item.role for item in prepared.history] == ["assistant", "user"]
    assert len(prepared.chunks) == 1


def test_three_chunks_are_always_kept():
    history = [ChatMessage("user", "длинный вопрос " * 50)]
    chunks = [_chunk(index) for index in range(1, 6)]
    settings = _settings(CONTEXT_TOKEN_BUDGET=1)

    prepared = budget.fit_context(
        system="система",
        question="вопрос",
        history=history,
        chunks=chunks,
        settings=settings,
    )

    assert prepared.history == []
    assert len(prepared.chunks) == 3
    assert [chunk.chunk_id for chunk in prepared.chunks] == ["id-1", "id-2", "id-3"]


def test_tokens_in_matches_prepared_context():
    history = [ChatMessage("user", "вопрос")]
    chunks = [_chunk(1), _chunk(2)]
    settings = _settings(CONTEXT_TOKEN_BUDGET=100000)

    prepared = budget.fit_context(
        system="система",
        question="вопрос",
        history=history,
        chunks=chunks,
        settings=settings,
    )

    assert prepared.tokens_in == budget._tokens(
        "система", "вопрос", prepared.history, prepared.chunks
    )


def test_fit_context_returns_copies_of_chunks():
    original = _chunk(1, "текст")
    prepared = budget.fit_context(
        system="система",
        question="вопрос",
        history=[],
        chunks=[original],
        settings=_settings(CONTEXT_TOKEN_BUDGET=100000),
    )

    assert prepared.chunks[0] == replace(original)
    assert prepared.chunks[0] is not original
