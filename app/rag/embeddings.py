"""Клиент эмбеддингов: OpenAI-совместимый `/embeddings` через httpx.

Батчи размером `EMBEDDING_BATCH_SIZE` (по умолчанию 32), одновременно не более
`EMBEDDING_CONCURRENCY` (по умолчанию 1 — последовательно); порядок векторов
совпадает с порядком текстов. До трёх повторов (четыре попытки) с задержками
1/2/4 с на 429, 5xx и сетевые сбои (таймаут, обрыв соединения); нестандартный
ответ провайдера (не-JSON, отсутствующий или нечисловой `embedding`) и битый URL
(`httpx.InvalidURL`) — сразу `EmbeddingError` без ретраев.
Таймаут из `EMBEDDING_TIMEOUT_SECONDS` (04 FR-8).

Решение об отказе от `langchain_openai.OpenAIEmbeddings` (design D8):
установленный `openai` 3.x ходит через собственный `httpx2`, который не
перехватывается `respx`; задача 6.1 требует проверок именно через respx.
Протокол тот же, поэтому поведение сервиса не меняется.
"""

import asyncio
from collections.abc import Sequence

import httpx
import structlog

from app.core.config import Settings, get_settings

logger = structlog.get_logger(__name__)

RETRY_DELAYS = (1.0, 2.0, 4.0)
RETRYABLE_STATUSES = frozenset({429, 500, 502, 503, 504})

_sleep = asyncio.sleep


class EmbeddingError(Exception):
    """Эмбеддинги не получены после всех повторов."""


class EmbeddingClient:
    """Клиент `/embeddings` с явной политикой повторов."""

    def __init__(
        self, settings: Settings | None = None, client: httpx.AsyncClient | None = None
    ) -> None:
        settings = settings or get_settings()
        self.model = settings.EMBEDDING_MODEL
        self.url = f"{settings.EMBEDDING_BASE_URL.rstrip('/')}/embeddings"
        self._api_key = settings.EMBEDDING_API_KEY
        self.timeout = settings.EMBEDDING_TIMEOUT_SECONDS
        self.query_prefix = settings.EMBEDDING_QUERY_PREFIX
        self.batch_size = max(1, settings.EMBEDDING_BATCH_SIZE)
        self.concurrency = max(1, settings.EMBEDDING_CONCURRENCY)
        self._client = client
        self._closed = False

    @property
    def client(self) -> httpx.AsyncClient:
        if self._closed:
            # После shutdown клиент не пересоздаётся: честная деградация
            # (EmbeddingError → RetrievalError → 503), как у QdrantIndex.
            raise EmbeddingError("клиент эмбеддингов закрыт")
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=self.timeout)
        return self._client

    async def aclose(self) -> None:
        """Закрыть клиент (в том числе переданный извне) и запретить его
        пересоздание; повторный вызов — no-op (терминальный close)."""
        self._closed = True
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    def _headers(self) -> dict[str, str]:
        if not self._api_key:
            return {}
        return {"Authorization": f"Bearer {self._api_key}"}

    async def _embed_batch(self, batch: Sequence[str], batch_number: int) -> list[list[float]]:
        last_error: Exception | None = None
        for attempt in range(len(RETRY_DELAYS) + 1):
            try:
                response = await self.client.post(
                    self.url,
                    json={"model": self.model, "input": list(batch)},
                    headers=self._headers(),
                )
            except httpx.InvalidURL as exc:
                # Битый URL (ошибка конфигурации EMBEDDING_BASE_URL) — не подкласс
                # HTTPError; ретрай бессмысленен, сразу EmbeddingError.
                raise EmbeddingError(
                    f"не удалось получить эмбеддинги (батч {batch_number}): "
                    f"некорректный URL {type(exc).__name__}"
                ) from exc
            except httpx.TransportError as exc:
                # Сетевой сбой (таймаут, reset, обрыв) — ретрай с тем же backoff.
                if attempt >= len(RETRY_DELAYS):
                    raise EmbeddingError(
                        f"не удалось получить эмбеддинги (батч {batch_number}): "
                        f"сетевой сбой {type(exc).__name__}"
                    ) from exc
                delay = RETRY_DELAYS[attempt]
                logger.warning(
                    "embedding_retry",
                    batch=batch_number,
                    attempt=attempt + 1,
                    error=type(exc).__name__,
                    delay_seconds=delay,
                )
                await _sleep(delay)
                continue
            except httpx.HTTPError as exc:
                raise EmbeddingError(
                    f"не удалось получить эмбеддинги (батч {batch_number}): {type(exc).__name__}"
                ) from exc

            status = response.status_code
            if status < 400:
                try:
                    data = response.json().get("data") or []
                    if len(data) != len(batch):
                        raise EmbeddingError(
                            f"провайдер вернул {len(data)} векторов вместо {len(batch)}"
                        )
                    ordered = sorted(data, key=lambda item: item.get("index", 0))
                    vectors: list[list[float]] = []
                    for item in ordered:
                        raw = item["embedding"]
                        if not isinstance(raw, (list, tuple)) or not all(
                            isinstance(value, (int, float)) and not isinstance(value, bool)
                            for value in raw
                        ):
                            raise EmbeddingError(
                                f"провайдер вернул нестандартный вектор (батч {batch_number})"
                            )
                        vectors.append(list(raw))
                    return vectors
                except EmbeddingError:
                    raise
                except (ValueError, KeyError, TypeError, AttributeError) as exc:
                    raise EmbeddingError(
                        f"нестандартный ответ провайдера (батч {batch_number}): "
                        f"{type(exc).__name__}"
                    ) from exc

            last_error = EmbeddingError(f"HTTP {status}")
            if status not in RETRYABLE_STATUSES or attempt >= len(RETRY_DELAYS):
                break
            delay = RETRY_DELAYS[attempt]
            logger.warning(
                "embedding_retry",
                batch=batch_number,
                attempt=attempt + 1,
                status=status,
                delay_seconds=delay,
            )
            await _sleep(delay)

        raise EmbeddingError(
            f"не удалось получить эмбеддинги (батч {batch_number}): {last_error or 'ошибка'}"
        )

    async def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        """Посчитать эмбеддинги для всех текстов батчами.

        Батчи отправляются одновременно, но не более `EMBEDDING_CONCURRENCY` в
        полёте; порядок векторов совпадает с порядком входных текстов. При сбое
        любого батча оставшиеся отменяются — как и при последовательном обходе,
        документ падает, не добивая все оставшиеся запросы.
        """
        if not texts:
            return []
        batches = [
            (number, list(texts[start : start + self.batch_size]))
            for number, start in enumerate(range(0, len(texts), self.batch_size), start=1)
        ]
        semaphore = asyncio.Semaphore(self.concurrency)
        results: list[list[list[float]]] = [[] for _ in batches]
        stop = False

        async def run_batch(index: int, number: int, batch: list[str]) -> None:
            nonlocal stop
            async with semaphore:
                if stop:
                    return
                try:
                    results[index] = await self._embed_batch(batch, number)
                except Exception:
                    stop = True
                    raise

        try:
            async with asyncio.TaskGroup() as group:
                for index, (number, batch) in enumerate(batches):
                    group.create_task(run_batch(index, number, batch))
        except ExceptionGroup as error:
            raise error.exceptions[0] from None

        vectors: list[list[float]] = []
        for batch_vectors in results:
            vectors.extend(batch_vectors)
        return vectors

    async def embed_query(self, text: str) -> list[float]:
        """Эмбеддинг вопроса: префикс модели (e5) и тот же `/embeddings`."""
        payload = f"{self.query_prefix}{text}" if self.query_prefix else text
        vectors = await self._embed_batch([payload], 1)
        return vectors[0]
