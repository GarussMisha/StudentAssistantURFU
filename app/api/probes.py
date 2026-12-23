"""Пробники LLM и эмбеддингов через `GET {BASE_URL}/models`.

Контракт — `docs/research/03-cross-cutting-contracts.md` FR-10: таймаут 3 с,
кэш 60 с, `ok` при наличии модели, `degraded` без неё, `down` при недоступности,
`unknown` при 404/405 (провайдер не поддерживает `/models`).
"""

import asyncio
import time

import httpx

PROBE_TIMEOUT_SECONDS = 3.0
CACHE_TTL_SECONDS = 60.0

_cache: dict[str, tuple[float, str]] = {}
_locks: dict[tuple[asyncio.AbstractEventLoop, str], asyncio.Lock] = {}
_clients: dict[asyncio.AbstractEventLoop, httpx.AsyncClient] = {}


def reset_cache() -> None:
    """Очистить кэш пробников (используется в тестах)."""
    _cache.clear()


async def close_probe_client() -> None:
    """Закрыть HTTP-клиенты пробников при остановке приложения."""
    clients = list(_clients.values())
    _clients.clear()
    _locks.clear()
    for client in clients:
        await client.aclose()


def _lock_for_running_loop(key: str) -> asyncio.Lock:
    loop = asyncio.get_running_loop()
    lock_key = (loop, key)
    lock = _locks.get(lock_key)
    if lock is None:
        lock = asyncio.Lock()
        _locks[lock_key] = lock
    return lock


def _client_for_running_loop() -> httpx.AsyncClient:
    loop = asyncio.get_running_loop()
    client = _clients.get(loop)
    if client is None or client.is_closed:
        client = httpx.AsyncClient(timeout=PROBE_TIMEOUT_SECONDS)
        _clients[loop] = client
    return client


async def probe_provider(
    *,
    base_url: str,
    model: str,
    api_key: str = "",
) -> str:
    """Статус провайдера с кэшем на 60 секунд."""
    key = f"{base_url.rstrip('/')}|{model}"
    async with _lock_for_running_loop(key):
        cached = _cache.get(key)
        now = time.monotonic()
        if cached is not None and now - cached[0] < CACHE_TTL_SECONDS:
            return cached[1]
        status = await _probe(base_url=base_url, model=model, api_key=api_key)
        _cache[key] = (now, status)
        return status


async def _probe(*, base_url: str, model: str, api_key: str) -> str:
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    url = f"{base_url.rstrip('/')}/models"
    try:
        response = await _client_for_running_loop().get(url, headers=headers)
    except httpx.HTTPError:  # сеть/таймаут = down
        return "down"

    if response.status_code in (404, 405):
        return "unknown"
    if response.status_code != 200:
        return "down"

    try:
        payload = response.json()
    except ValueError:
        return "degraded"
    if not isinstance(payload, dict):
        return "degraded"
    data = payload.get("data")
    if data is None:
        data = []
    if not isinstance(data, list):
        return "degraded"
    identifiers = {item.get("id") for item in data if isinstance(item, dict) and item.get("id")}
    return "ok" if model in identifiers else "degraded"
