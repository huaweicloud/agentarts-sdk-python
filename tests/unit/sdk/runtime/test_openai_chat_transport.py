"""OpenAI transport cancellation, cleanup and error boundaries."""

import asyncio
import json

import httpx
import pytest
from starlette.testclient import TestClient

from agentarts.sdk.runtime import AgentArtsRuntimeApp, OpenAIChatExecution, mount_openai_chat_http

PATH = "/openai/v1/chat/completions"
REQUEST = {"model": "m", "messages": [{"role": "user", "content": "hello"}]}
HEAD = {"Authorization": "Bearer test", "X-Hw-Agentarts-Session-Id": "one"}


def make(callback):
    app = AgentArtsRuntimeApp(max_concurrency=1)

    class Adapter:
        start_chat = staticmethod(callback)

    registration = mount_openai_chat_http(
        app, Adapter(), bound_model="m", authenticate=lambda req: ("tenant", "user"), max_requests=1
    )
    return app, registration


def chunk(ctx, finish=None):
    return {
        "id": ctx.request_id,
        "model": "m",
        "created": 1,
        "object": "chat.completion.chunk",
        "choices": [
            {"index": 0, "delta": {"role": "assistant", "content": "x"}, "finish_reason": finish}
        ],
    }


@pytest.mark.parametrize("kind", ["empty", "before", "after", "truncated", "invalid"])
def test_error_boundary(kind):
    async def execute(body, ctx):
        if kind == "empty":
            return
        if kind == "invalid":
            yield {"event": "chat.final"}
        if kind in ("after", "truncated"):
            yield chunk(ctx)
        if kind != "truncated":
            raise RuntimeError("private-value")

    app, _ = make(execute)
    with TestClient(app, headers=HEAD) as client:
        response = client.post(PATH, json={**REQUEST, "stream": True})
        assert "private-value" not in response.text
        if kind in ("after", "truncated"):
            assert response.status_code == 200
            assert "[DONE]" not in response.text
            assert (
                json.loads(response.text.strip().split("\n\n")[-1][6:])["error"]["type"]
                == "server_error"
            )
        else:
            assert response.status_code == 500
            assert response.json()["error"]["type"] == "server_error"
        assert not app._invocation_semaphore.locked()


@pytest.mark.asyncio
async def test_disconnect_releases_slot():
    started = asyncio.Event()
    finalized = asyncio.Event()

    async def execute(body, ctx):
        try:
            yield chunk(ctx)
            started.set()
            await ctx.cancelled.wait()
        finally:
            finalized.set()

    app, registration = make(execute)
    inbox = asyncio.Queue()
    inbox.put_nowait(
        {"type": "http.request", "body": json.dumps({**REQUEST, "stream": True}).encode()}
    )

    async def send(message):
        pass

    scope = {
        "type": "http",
        "asgi": {"spec_version": "2.4"},
        "method": "POST",
        "path": PATH,
        "headers": [(b"authorization", b"Bearer test"), (b"x-hw-agentarts-session-id", b"one")],
        "query_string": b"",
    }
    task = asyncio.create_task(app(scope, inbox.get, send))
    await asyncio.wait_for(started.wait(), 2)
    inbox.put_nowait({"type": "http.disconnect"})
    await asyncio.wait_for(task, 2)
    assert finalized.is_set()
    assert not app._invocation_semaphore.locked()
    await registration.dispose()


@pytest.mark.asyncio
async def test_cleanup_future_and_independent_unmount():
    done = asyncio.Future()

    async def execute(body, ctx):
        async def events():
            yield chunk(ctx, "stop")

        return OpenAIChatExecution(events(), execution_done=done)

    app, registration = make(execute)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test", headers=HEAD
    ) as client:
        response = await client.post(PATH, json={**REQUEST, "stream": True})
        assert response.text.endswith("data: [DONE]\n\n")
        assert (await client.post(PATH, json=REQUEST)).status_code == 503
        assert (await client.get("/openai/v1/chat/history")).status_code == 404
        done.set_result(None)
        await registration.dispose()
        assert not app._invocation_semaphore.locked()
        assert (await client.post(PATH, json=REQUEST)).status_code == 404


@pytest.mark.asyncio
async def test_lifespan_waits_for_adapter_cleanup():
    stopped = asyncio.Event()

    def execute(body, ctx):
        async def events():
            yield chunk(ctx, "stop")

        async def cleanup():
            await ctx.cancelled.wait()
            stopped.set()

        return OpenAIChatExecution(events(), execution_done=cleanup())

    app, registration = make(execute)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test", headers=HEAD
        ) as client:
            assert (await client.post(PATH, json={**REQUEST, "stream": True})).status_code == 200
            assert not stopped.is_set()
    assert stopped.is_set()
    assert registration.closed
    assert not app._invocation_semaphore.locked()
