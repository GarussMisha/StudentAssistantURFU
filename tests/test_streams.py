"""Очередь LLM и реестр стримов: слоты, буфер, отказ и остановка."""

import asyncio

import pytest
from app.services.streams import (
    LLMScheduler,
    SchedulerBusy,
    SchedulerStopped,
    SchedulerTimeout,
    StreamInProgress,
    StreamRegistry,
)


async def test_scheduler_admits_up_to_concurrency():
    scheduler = LLMScheduler(max_concurrency=2, max_queue=1, timeout_seconds=1)

    first = scheduler.admit()
    second = scheduler.admit()
    waiting = scheduler.admit()

    assert first.acquired and second.acquired
    assert waiting.acquired is False
    assert scheduler.active == 2
    assert scheduler.waiting == 1

    with pytest.raises(SchedulerBusy):
        scheduler.admit()

    await first.release()
    await second.release()
    await waiting.release()


async def test_waiting_ticket_acquires_after_release():
    scheduler = LLMScheduler(max_concurrency=1, max_queue=1, timeout_seconds=1)
    active = scheduler.admit()
    waiting = scheduler.admit()

    async def release_soon():
        await asyncio.sleep(0.01)
        await active.release()

    await asyncio.gather(waiting.acquire(), release_soon())

    assert waiting.acquired is True
    assert scheduler.active == 1
    await waiting.release()
    assert scheduler.active == 0


async def test_waiting_timeout_frees_queue_position():
    scheduler = LLMScheduler(max_concurrency=1, max_queue=1, timeout_seconds=0.01)
    active = scheduler.admit()
    waiting = scheduler.admit()

    with pytest.raises(SchedulerTimeout):
        await waiting.acquire()

    assert scheduler.waiting == 0
    assert scheduler.active == 1
    await active.release()


async def test_waiting_ticket_stops_before_acquire():
    scheduler = LLMScheduler(max_concurrency=1, max_queue=1, timeout_seconds=1)
    active = scheduler.admit()
    waiting = scheduler.admit()
    stop_event = asyncio.Event()
    stop_event.set()

    with pytest.raises(SchedulerStopped):
        await waiting.acquire(stop_event)

    assert scheduler.waiting == 0
    assert scheduler.active == 1
    await active.release()


async def test_waiting_ticket_stops_during_wait():
    scheduler = LLMScheduler(max_concurrency=1, max_queue=1, timeout_seconds=5)
    active = scheduler.admit()
    waiting = scheduler.admit()
    stop_event = asyncio.Event()

    async def stop_soon():
        await asyncio.sleep(0.01)
        stop_event.set()

    with pytest.raises(SchedulerStopped):
        await asyncio.gather(waiting.acquire(stop_event), stop_soon())

    assert scheduler.waiting == 0
    assert scheduler.active == 1
    await active.release()


async def test_release_before_acquire_frees_queue_position():
    scheduler = LLMScheduler(max_concurrency=1, max_queue=2, timeout_seconds=1)
    active = scheduler.admit()
    waiting = scheduler.admit()

    await waiting.release()

    assert scheduler.waiting == 0
    await active.release()


async def test_registry_prevents_second_stream_and_stops_idempotently():
    registry = StreamRegistry()
    handle = registry.start(7)

    with pytest.raises(StreamInProgress):
        registry.start(7)

    assert registry.stop(7) is True
    assert handle.stopped is True
    assert registry.stop(7) is True
    assert registry.stop(8) is False

    registry.finish(7, handle)
    assert handle.finished is True
    assert registry.get(7) is None
    assert registry.stop(7) is False


async def test_registry_finish_ignores_stale_handle():
    registry = StreamRegistry()
    first = registry.start(1)
    registry.finish(1, first)
    second = registry.start(1)

    registry.finish(1, first)

    assert registry.get(1) is second
