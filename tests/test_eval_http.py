"""HTTP smoke: вход с CSRF и разбор SSE против развёрнутого сервиса."""

import json

import httpx
import pytest
import respx
from eval.dataset import Question
from eval.run import EXIT_INPUT, EXIT_OK, run_http_smoke

BASE = "http://192.0.2.10:8000"
QUESTIONS = [
    Question(
        id=f"g{index:02d}",
        subset="grounded",
        question=f"Вопрос {index}?",
        expected_documents=("m1",),
    )
    for index in range(6)
]

SSE = (
    'event: meta\ndata: {"chat_id": 1}\n\n'
    'event: delta\ndata: {"text": "Ответ"}\n\n'
    'event: done\ndata: {"status": "grounded", "message_id": 2}\n\n'
)


@pytest.fixture(autouse=True)
def credentials(monkeypatch):
    monkeypatch.setenv("EVAL_HTTP_EMAIL", "eval@urfu.ru")
    monkeypatch.setenv("EVAL_HTTP_PASSWORD", "secret")
    return monkeypatch


@pytest.mark.asyncio
async def test_http_smoke_passes_with_login_and_sse():
    with respx.mock(base_url=BASE) as router:
        router.get("/auth").mock(
            return_value=httpx.Response(
                200,
                text="<html></html>",
                headers={"set-cookie": "csrf_token=anon; Path=/"},
            )
        )
        router.post("/auth/login").mock(
            return_value=httpx.Response(
                303,
                headers={
                    "set-cookie": "csrf_token=session; Path=/",
                    "location": "/",
                },
            )
        )
        route = router.post("/api/messages").mock(return_value=httpx.Response(200, text=SSE))

        code = await run_http_smoke(BASE, QUESTIONS)

    assert code == EXIT_OK
    assert route.call_count == 5
    sent = []
    for call in route.calls:
        assert call.request.headers["X-CSRF-Token"] == "session"
        assert call.request.headers["Accept"] == "text/event-stream"
        sent.append(json.loads(call.request.content)["text"])
    assert sent == [question.question for question in QUESTIONS[:5]]


@pytest.mark.asyncio
async def test_http_smoke_without_credentials_returns_two(credentials):
    credentials.delenv("EVAL_HTTP_EMAIL")

    code = await run_http_smoke(BASE, QUESTIONS)

    assert code == EXIT_INPUT


@pytest.mark.asyncio
async def test_http_smoke_login_failure_returns_two():
    with respx.mock(base_url=BASE) as router:
        router.get("/auth").mock(return_value=httpx.Response(200, text=""))
        router.post("/auth/login").mock(return_value=httpx.Response(401, text=""))

        code = await run_http_smoke(BASE, QUESTIONS)

    assert code == EXIT_INPUT


@pytest.mark.asyncio
async def test_http_smoke_error_event_returns_two():
    with respx.mock(base_url=BASE) as router:
        router.get("/auth").mock(return_value=httpx.Response(200, text=""))
        router.post("/auth/login").mock(
            return_value=httpx.Response(303, headers={"set-cookie": "csrf_token=session; Path=/"})
        )
        router.post("/api/messages").mock(
            return_value=httpx.Response(
                200,
                text='event: error\ndata: {"code": "llm_unavailable"}\n\n',
            )
        )

        code = await run_http_smoke(BASE, QUESTIONS)

    assert code == EXIT_INPUT


@pytest.mark.asyncio
async def test_http_smoke_unreachable_returns_two():
    with respx.mock(base_url=BASE) as router:
        router.get("/auth").mock(side_effect=httpx.ConnectError("down"))

        code = await run_http_smoke(BASE, QUESTIONS)

    assert code == EXIT_INPUT


@pytest.mark.asyncio
async def test_http_smoke_non_200_messages_returns_two():
    with respx.mock(base_url=BASE) as router:
        router.get("/auth").mock(
            return_value=httpx.Response(
                200,
                headers={"set-cookie": "csrf_token=anon; Path=/"},
            )
        )
        router.post("/auth/login").mock(
            return_value=httpx.Response(
                303,
                headers={
                    "set-cookie": "csrf_token=session; Path=/",
                    "location": "/",
                },
            )
        )
        router.post("/api/messages").mock(
            return_value=httpx.Response(503, json={"error": {"code": "llm_busy"}})
        )

        code = await run_http_smoke(BASE, QUESTIONS)

    assert code == EXIT_INPUT


@pytest.mark.asyncio
async def test_http_smoke_without_done_event_returns_two():
    with respx.mock(base_url=BASE) as router:
        router.get("/auth").mock(return_value=httpx.Response(200, text=""))
        router.post("/auth/login").mock(
            return_value=httpx.Response(303, headers={"set-cookie": "csrf_token=session; Path=/"})
        )
        router.post("/api/messages").mock(
            return_value=httpx.Response(
                200,
                text='event: meta\ndata: {"chat_id": 1}\n\n'
                'event: delta\ndata: {"text": "Ответ"}\n\n',
            )
        )

        code = await run_http_smoke(BASE, QUESTIONS)

    assert code == EXIT_INPUT


@pytest.mark.asyncio
async def test_http_smoke_broken_sse_stream_returns_two():
    with respx.mock(base_url=BASE) as router:
        router.get("/auth").mock(return_value=httpx.Response(200, text=""))
        router.post("/auth/login").mock(
            return_value=httpx.Response(303, headers={"set-cookie": "csrf_token=session; Path=/"})
        )
        router.post("/api/messages").mock(side_effect=httpx.ReadError("обрыв SSE"))

        code = await run_http_smoke(BASE, QUESTIONS)

    assert code == EXIT_INPUT
