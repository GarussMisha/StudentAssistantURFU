"""Эмбеддинги: батчи, повторы на 429/5xx, исчерпание попыток, терминальный close."""

import asyncio
import json

import httpx
import pytest
import respx
from app.rag import embeddings
from app.rag.embeddings import EmbeddingClient, EmbeddingError

URL = "http://127.0.0.1:1234/v1/embeddings"


def _ok(count: int) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "object": "list",
            "data": [
                {"object": "embedding", "index": index, "embedding": [0.1, 0.2, 0.3]}
                for index in range(count)
            ],
            "model": "test-embedding",
            "usage": {"prompt_tokens": 1, "total_tokens": 1},
        },
    )


def _vectors(values: list[float]) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "object": "list",
            "data": [
                {"object": "embedding", "index": index, "embedding": [value]}
                for index, value in enumerate(values)
            ],
            "model": "test-embedding",
            "usage": {"prompt_tokens": 1, "total_tokens": 1},
        },
    )


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    async def _noop(_seconds: float) -> None:
        return None

    monkeypatch.setattr(embeddings, "_sleep", _noop)


@respx.mock
async def test_retry_after_429_then_success():
    route = respx.post(URL).mock(side_effect=[httpx.Response(429, json={"error": "rate"}), _ok(2)])

    vectors = await EmbeddingClient().embed_documents(["a", "b"])

    assert vectors == [[0.1, 0.2, 0.3], [0.1, 0.2, 0.3]]
    assert route.call_count == 2


@respx.mock
async def test_four_5xx_responses_fail_document():
    route = respx.post(URL).mock(return_value=httpx.Response(500, json={"error": "boom"}))

    with pytest.raises(EmbeddingError):
        await EmbeddingClient().embed_documents(["a"])

    assert route.call_count == 4


@respx.mock
async def test_transport_error_is_retried_then_success():
    """Сетевой сбой (reset) ретраится тем же backoff и не валяет сразу (п. 10)."""
    route = respx.post(URL).mock(side_effect=[httpx.ConnectError("reset"), _ok(2)])

    vectors = await EmbeddingClient().embed_documents(["a", "b"])

    assert vectors == [[0.1, 0.2, 0.3], [0.1, 0.2, 0.3]]
    assert route.call_count == 2


@respx.mock
async def test_timeouts_are_retried_and_exhaust_attempts():
    """Таймауты ретраятся; после четырёх попыток — EmbeddingError."""
    route = respx.post(URL).mock(
        side_effect=[httpx.ReadTimeout("timeout") for _ in range(4)]
    )

    with pytest.raises(EmbeddingError):
        await EmbeddingClient().embed_documents(["a"])

    assert route.call_count == 4


@respx.mock
async def test_malformed_json_raises_embedding_error():
    """Не-JSON на 200 — EmbeddingError сразу, без ретраев (п. 10)."""
    route = respx.post(URL).mock(return_value=httpx.Response(200, text="не json"))

    with pytest.raises(EmbeddingError):
        await EmbeddingClient().embed_documents(["a"])

    assert route.call_count == 1


@respx.mock
async def test_missing_embedding_key_raises_embedding_error():
    """Элемент data без `embedding` — EmbeddingError, а не KeyError наружу."""
    route = respx.post(URL).mock(
        return_value=httpx.Response(200, json={"data": [{"object": "embedding", "index": 0}]})
    )

    with pytest.raises(EmbeddingError):
        await EmbeddingClient().embed_documents(["a"])

    assert route.call_count == 1


@respx.mock
async def test_invalid_url_raises_embedding_error_without_retry():
    """Битый URL (InvalidURL — не подкласс HTTPError) — EmbeddingError сразу (п. 10)."""
    route = respx.post(URL).mock(side_effect=httpx.InvalidURL("broken"))

    with pytest.raises(EmbeddingError):
        await EmbeddingClient().embed_documents(["a"])

    assert route.call_count == 1


@respx.mock
async def test_non_numeric_vector_raises_embedding_error():
    """Вектор-строка вместо списка чисел — EmbeddingError, а не «вектор» из символов."""
    route = respx.post(URL).mock(
        return_value=httpx.Response(200, json={"data": [{"index": 0, "embedding": "abc"}]})
    )

    with pytest.raises(EmbeddingError):
        await EmbeddingClient().embed_documents(["a"])

    assert route.call_count == 1


@respx.mock
async def test_three_5xx_then_success():
    responses = [httpx.Response(503, json={"error": "boom"}) for _ in range(3)]
    route = respx.post(URL).mock(side_effect=[*responses, _ok(1)])

    vectors = await EmbeddingClient().embed_documents(["a"])

    assert len(vectors) == 1
    assert route.call_count == 4


@respx.mock
async def test_batches_are_limited_to_32():
    route = respx.post(URL).mock(
        side_effect=[
            httpx.Response(
                200,
                json={
                    "object": "list",
                    "data": [
                        {"object": "embedding", "index": index, "embedding": [0.0]}
                        for index in range(32)
                    ],
                    "model": "test",
                    "usage": {"prompt_tokens": 1, "total_tokens": 1},
                },
            ),
            _ok(5),
        ]
    )

    vectors = await EmbeddingClient().embed_documents([f"text-{index}" for index in range(37)])

    assert len(vectors) == 37
    assert route.call_count == 2
    first_payload = json.loads(route.calls[0].request.content)
    second_payload = json.loads(route.calls[1].request.content)
    assert len(first_payload["input"]) == 32
    assert len(second_payload["input"]) == 5


@respx.mock
async def test_batch_size_is_configurable(monkeypatch):
    monkeypatch.setenv("EMBEDDING_BATCH_SIZE", "10")
    route = respx.post(URL).mock(side_effect=[_ok(10), _ok(10), _ok(5)])

    vectors = await EmbeddingClient().embed_documents([f"text-{index}" for index in range(25)])

    assert len(vectors) == 25
    assert route.call_count == 3
    sizes = [len(json.loads(call.request.content)["input"]) for call in route.calls]
    assert sizes == [10, 10, 5]


@respx.mock
async def test_concurrent_batches_preserve_order(monkeypatch):
    monkeypatch.setenv("EMBEDDING_BATCH_SIZE", "2")
    monkeypatch.setenv("EMBEDDING_CONCURRENCY", "4")

    async def respond(request):
        payload = json.loads(request.content)
        values = [float(int(text.split("-")[1])) for text in payload["input"]]
        # Более ранний батч отвечает позже: порядок завершения обратен порядку
        # батчей, поэтому тест поймал бы сборку по времени завершения.
        await asyncio.sleep(0.02 * (4 - int(values[0]) // 2))
        return _vectors(values)

    respx.post(URL).mock(side_effect=respond)

    vectors = await EmbeddingClient().embed_documents([f"text-{index}" for index in range(7)])

    assert [int(vector[0]) for vector in vectors] == list(range(7))


@respx.mock
async def test_empty_input_returns_empty():
    route = respx.post(URL).mock(return_value=_ok(1))

    vectors = await EmbeddingClient().embed_documents([])

    assert vectors == []
    assert route.call_count == 0


@respx.mock
async def test_concurrency_limit_is_respected(monkeypatch):
    monkeypatch.setenv("EMBEDDING_BATCH_SIZE", "1")
    monkeypatch.setenv("EMBEDDING_CONCURRENCY", "2")

    in_flight = 0
    peak = 0
    lock = asyncio.Lock()

    async def respond(request):
        nonlocal in_flight, peak
        async with lock:
            in_flight += 1
            peak = max(peak, in_flight)
        await asyncio.sleep(0.01)
        async with lock:
            in_flight -= 1
        payload = json.loads(request.content)
        return _vectors([float(len(payload["input"]))])

    respx.post(URL).mock(side_effect=respond)

    vectors = await EmbeddingClient().embed_documents([f"text-{index}" for index in range(6)])

    assert len(vectors) == 6
    assert peak == 2


@respx.mock
async def test_concurrency_one_is_sequential(monkeypatch):
    monkeypatch.setenv("EMBEDDING_BATCH_SIZE", "1")
    monkeypatch.setenv("EMBEDDING_CONCURRENCY", "1")

    in_flight = 0
    peak = 0
    lock = asyncio.Lock()

    async def respond(request):
        nonlocal in_flight, peak
        async with lock:
            in_flight += 1
            peak = max(peak, in_flight)
        await asyncio.sleep(0.001)
        async with lock:
            in_flight -= 1
        return _vectors([1.0])

    respx.post(URL).mock(side_effect=respond)

    vectors = await EmbeddingClient().embed_documents(["a", "b", "c"])

    assert len(vectors) == 3
    assert peak == 1


@respx.mock
async def test_error_cancels_remaining_batches(monkeypatch):
    """Последовательный режим: сбой первого батча не добивает остальные."""
    monkeypatch.setenv("EMBEDDING_BATCH_SIZE", "1")
    monkeypatch.setenv("EMBEDDING_CONCURRENCY", "1")
    route = respx.post(URL).mock(return_value=httpx.Response(400, json={"error": "bad"}))

    with pytest.raises(EmbeddingError):
        await EmbeddingClient().embed_documents(["a", "b", "c"])

    assert route.call_count == 1


@respx.mock
async def test_concurrent_batch_failure_raises(monkeypatch):
    monkeypatch.setenv("EMBEDDING_BATCH_SIZE", "1")
    monkeypatch.setenv("EMBEDDING_CONCURRENCY", "2")
    respx.post(URL).mock(side_effect=[_ok(1), httpx.Response(400, json={"error": "bad request"})])

    with pytest.raises(EmbeddingError):
        await EmbeddingClient().embed_documents(["alpha", "beta"])


@respx.mock
async def test_non_retryable_error_fails_immediately():
    route = respx.post(URL).mock(return_value=httpx.Response(400, json={"error": "bad request"}))

    with pytest.raises(EmbeddingError):
        await EmbeddingClient().embed_documents(["a"])

    assert route.call_count == 1


@respx.mock
async def test_embed_query_applies_prefix(monkeypatch):
    monkeypatch.setenv("EMBEDDING_QUERY_PREFIX", "query: ")
    from app.core.config import get_settings

    get_settings.cache_clear()
    route = respx.post(URL).mock(return_value=_ok(1))

    vector = await EmbeddingClient().embed_query("что такое Scrum?")

    payload = json.loads(route.calls[0].request.content)
    assert payload["input"] == ["query: что такое Scrum?"]
    assert vector == [0.1, 0.2, 0.3]


@respx.mock
async def test_embed_query_without_prefix_keeps_text():
    route = respx.post(URL).mock(return_value=_ok(1))

    await EmbeddingClient().embed_query("вопрос")

    payload = json.loads(route.calls[0].request.content)
    assert payload["input"] == ["вопрос"]


@respx.mock
async def test_embed_query_error_raises():
    route = respx.post(URL).mock(return_value=httpx.Response(400, json={"error": "bad request"}))

    with pytest.raises(EmbeddingError):
        await EmbeddingClient().embed_query("вопрос")

    assert route.call_count == 1


async def test_aclose_is_terminal_and_idempotent():
    """aclose() закрывает клиент и запрещает пересоздание; повторный вызов — no-op."""
    client = EmbeddingClient()
    _ = client.client

    await client.aclose()
    await client.aclose()

    with pytest.raises(EmbeddingError):
        _ = client.client


@respx.mock
async def test_use_after_close_raises_without_network():
    """Использование после shutdown деградирует в EmbeddingError без сети."""
    route = respx.post(URL).mock(return_value=_ok(1))
    client = EmbeddingClient()
    await client.aclose()

    with pytest.raises(EmbeddingError):
        await client.embed_query("вопрос")

    assert route.call_count == 0
