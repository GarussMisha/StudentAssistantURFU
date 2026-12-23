"""In-process очередь LLM и реестр активных стримов.

Контракт — docs/research/03 §FR-3, §FR-5 (CC-03, CC-21): 4 слота, буфер 8,
ожидание 60 с; один активный стрим на чат, остановка идемпотентна. Состояние
живёт в процессе, поэтому приложение запускается одним воркером.
"""

from __future__ import annotations

import asyncio
from contextlib import suppress
from dataclasses import dataclass, field

from app.core.config import get_settings


class SchedulerBusy(Exception):
    """Свободных слотов нет, и буфер ожидания заполнен."""


class SchedulerTimeout(Exception):
    """Ожидание слота истекло."""


class SchedulerStopped(Exception):
    """Ожидание слота прервано остановкой генерации."""


class StreamInProgress(Exception):
    """В чате уже идёт генерация."""


class SchedulerTicket:
    """Разрешение на слот: активный сразу либо ожидающий до `acquire()`."""

    def __init__(self, scheduler: LLMScheduler, state: str) -> None:
        self._scheduler = scheduler
        self._state = state

    @property
    def acquired(self) -> bool:
        return self._state == "active"

    async def acquire(self, stop_event: asyncio.Event | None = None) -> None:
        """Дождаться слота; таймаут и остановка прерывают ожидание.

        Если передан `stop_event` и он сработал до получения слота, место в
        очереди освобождается, а ожидание завершается `SchedulerStopped`.
        """
        if self._state == "active":
            return
        if self._state != "waiting":
            raise RuntimeError("билет уже освобождён")
        if stop_event is not None and stop_event.is_set():
            self._state = "released"
            self._scheduler._waiting -= 1
            raise SchedulerStopped("ожидание слота LLM остановлено")

        try:
            if stop_event is None:
                await self._scheduler._acquire_slot()
            else:
                await self._acquire_or_stop(stop_event)
        except TimeoutError as exc:
            self._state = "released"
            raise SchedulerTimeout("ожидание слота LLM истекло") from exc
        except SchedulerStopped:
            self._state = "released"
            raise
        except BaseException:
            self._state = "released"
            raise
        self._state = "active"

    async def _acquire_or_stop(self, stop_event: asyncio.Event) -> None:
        acquire = asyncio.create_task(self._scheduler._acquire_slot())
        stopped = asyncio.create_task(stop_event.wait())
        try:
            done, _ = await asyncio.wait(
                {acquire, stopped}, return_when=asyncio.FIRST_COMPLETED
            )
            if acquire in done:
                await acquire
                return
            acquire.cancel()
            with suppress(asyncio.CancelledError):
                await acquire
            raise SchedulerStopped("ожидание слота LLM остановлено")
        finally:
            for task in (acquire, stopped):
                if not task.done():
                    task.cancel()
                    with suppress(asyncio.CancelledError):
                        await task

    async def release(self) -> None:
        """Освободить слот или место в очереди; повторный вызов безопасен."""
        if self._state == "active":
            self._state = "released"
            await self._scheduler._release_slot()
        elif self._state == "waiting":
            self._state = "released"
            self._scheduler._waiting -= 1


class LLMScheduler:
    """Семафор с ограниченным буфером ожидания."""

    def __init__(
        self,
        *,
        max_concurrency: int = 4,
        max_queue: int = 8,
        timeout_seconds: float = 60,
    ) -> None:
        self._max_concurrency = max(1, max_concurrency)
        self._max_queue = max(0, max_queue)
        self._timeout = timeout_seconds
        self._active = 0
        self._waiting = 0
        self._condition = asyncio.Condition()

    @property
    def active(self) -> int:
        return self._active

    @property
    def waiting(self) -> int:
        return self._waiting

    def admit(self) -> SchedulerTicket:
        """Занять слот сразу или место в очереди; иначе `SchedulerBusy`."""
        if self._active < self._max_concurrency and self._waiting == 0:
            self._active += 1
            return SchedulerTicket(self, "active")
        if self._waiting >= self._max_queue:
            raise SchedulerBusy("очередь LLM заполнена")
        self._waiting += 1
        return SchedulerTicket(self, "waiting")

    async def _acquire_slot(self) -> None:
        try:
            async with asyncio.timeout(self._timeout):
                async with self._condition:
                    while self._active >= self._max_concurrency:
                        await self._condition.wait()
                    self._active += 1
        except BaseException:
            self._waiting -= 1
            raise
        else:
            self._waiting -= 1

    async def _release_slot(self) -> None:
        async with self._condition:
            self._active = max(0, self._active - 1)
            self._condition.notify_all()


@dataclass
class StreamHandle:
    """Активная генерация в чате: флаг остановки, накопленные текст и размышления."""

    chat_id: int
    message_id: int | None = None
    partial_text: str = ""
    partial_reasoning: str = ""
    stop_event: asyncio.Event = field(default_factory=asyncio.Event)
    finished: bool = False

    def stop(self) -> None:
        self.stop_event.set()

    @property
    def stopped(self) -> bool:
        return self.stop_event.is_set()


class StreamRegistry:
    """Один активный стрим на `chat_id`."""

    def __init__(self) -> None:
        self._streams: dict[int, StreamHandle] = {}

    def start(self, chat_id: int) -> StreamHandle:
        if chat_id in self._streams:
            raise StreamInProgress(chat_id)
        handle = StreamHandle(chat_id=chat_id)
        self._streams[chat_id] = handle
        return handle

    def get(self, chat_id: int) -> StreamHandle | None:
        return self._streams.get(chat_id)

    def stop(self, chat_id: int) -> bool:
        """Выставить флаг; `False`, если генерации нет."""
        handle = self._streams.get(chat_id)
        if handle is None:
            return False
        handle.stop()
        return True

    def finish(self, chat_id: int, handle: StreamHandle) -> None:
        if self._streams.get(chat_id) is handle:
            handle.finished = True
            self._streams.pop(chat_id, None)

    def detach(self, chat_id: int) -> None:
        """Снять стрим с учёта, не трогая сам генератор (удаление чата)."""
        self._streams.pop(chat_id, None)

    def clear(self) -> None:
        self._streams.clear()


_registry = StreamRegistry()
_scheduler: LLMScheduler | None = None


def get_registry() -> StreamRegistry:
    """Общий реестр процесса."""
    return _registry


def get_scheduler() -> LLMScheduler:
    """Общая очередь процесса, параметры берутся из настроек один раз."""
    global _scheduler
    if _scheduler is None:
        settings = get_settings()
        _scheduler = LLMScheduler(
            max_concurrency=settings.LLM_MAX_CONCURRENCY,
            max_queue=settings.LLM_QUEUE_MAX,
            timeout_seconds=settings.LLM_QUEUE_TIMEOUT_SECONDS,
        )
    return _scheduler


def reset_streams() -> None:
    """Сбросить глобальное состояние (тесты, перезапуск)."""
    global _scheduler
    _registry.clear()
    _scheduler = None
