"""Пробники `/models`: статусы, авторизация и TTL-кэш."""

import httpx
import pytest
import respx
from app.api import probes

URL = "http://127.0.0.1:1234/v1/models"


@pytest.fixture(autouse=True)
def clear_probe_cache():
    probes.reset_cache()
    yield
    probes.reset_cache()


def _models(*identifiers: str) -> httpx.Response:
    return httpx.Response(200, json={"data": [{"id": identifier} for identifier in identifiers]})


async def _probe():
    return await probes.probe_provider(
        base_url="http://127.0.0.1:1234/v1", model="test-llm", api_key="test-key"
    )


@respx.mock
async def test_model_present_is_ok():
    respx.get(URL).mock(return_value=_models("other", "test-llm"))

    assert await _probe() == "ok"


@respx.mock
async def test_model_absent_is_degraded():
    respx.get(URL).mock(return_value=_models("other"))

    assert await _probe() == "degraded"


@respx.mock
async def test_5xx_is_down():
    respx.get(URL).mock(return_value=httpx.Response(500))

    assert await _probe() == "down"


@respx.mock
async def test_connection_error_is_down():
    respx.get(URL).mock(side_effect=httpx.ConnectTimeout("timeout"))

    assert await _probe() == "down"


@pytest.mark.parametrize("status", [404, 405])
@respx.mock
async def test_unsupported_models_endpoint_is_unknown(status):
    respx.get(URL).mock(return_value=httpx.Response(status))

    assert await _probe() == "unknown"


@respx.mock
async def test_malformed_models_payload_is_degraded():
    respx.get(URL).mock(return_value=httpx.Response(200, text="not json"))

    assert await _probe() == "degraded"


@respx.mock
async def test_non_list_models_payload_is_degraded():
    respx.get(URL).mock(return_value=httpx.Response(200, json={"data": {"id": "test-llm"}}))

    assert await _probe() == "degraded"


@respx.mock
async def test_result_is_cached_for_minute():
    route = respx.get(URL).mock(side_effect=[_models("test-llm"), httpx.Response(500)])

    first = await _probe()
    second = await _probe()

    assert first == second == "ok"
    assert route.call_count == 1


@respx.mock
async def test_api_key_is_sent_as_bearer():
    route = respx.get(URL).mock(return_value=_models("test-llm"))

    await _probe()

    assert route.calls[0].request.headers["authorization"] == "Bearer test-key"
