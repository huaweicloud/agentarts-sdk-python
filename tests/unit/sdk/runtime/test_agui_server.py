import asyncio
import json

import httpx
import pytest
from starlette.testclient import TestClient

from agentarts.sdk.runtime import (
    AgentArtsRuntimeApp,
    AguiExecutionError,
    ThreadStore,
    mount_agui_agent,
)

PATH = "/ag-ui/agent"
IDS = {"threadId": "t", "runId": "r"}
HEAD = {"X-Hw-Agentarts-Session-Id": "t", "Authorization": "Bearer test"}
RUN = {
    **IDS,
    "tools": [],
    "context": [],
    "state": {},
    "forwardedProps": {},
    "messages": [{"id": "m", "role": "user", "content": "Hello"}],
}
STOP = PATH + "/stop"


def mount(execute, **kwargs):
    app = AgentArtsRuntimeApp(max_concurrency=1)
    agent = mount_agui_agent(
        app,
        authenticate=lambda req: ("tenant", req.headers.get("user", "alice")),
        execute=execute,
        **kwargs,
    )
    return app, agent


def attach(after=0):
    return {
        **RUN,
        "messages": [],
        "forwardedProps": {"agentarts": {"attach": {"afterSequence": after}}},
    }


def events(response):
    assert response.status_code == 200, response.text
    assert response.headers["x-hw-agentarts-session-id"] == "t"
    frames = response.text.strip().split("\n\n")
    for index, frame in enumerate(frames):
        assert frame.startswith(f"id: {index}\ndata: ")
    return [json.loads(frame.split("data: ", 1)[1]) for frame in frames]


def test_wire_and_history_removal(tmp_path):
    calls = []

    def execute(body, ctx):
        calls.append(body)
        ctx.emit_text("hi")
        return {"usage": [{"totalTokens": 3}]}

    for attempt in range(2):
        app, agent = mount(execute, storage=ThreadStore(tmp_path / "test.db"))
        with TestClient(app, headers=HEAD) as c:
            if not attempt:
                reply = c.post(PATH, json=RUN)
                stream = events(reply)
                assert reply.headers["cache-control"] == "no-cache"
                assert [e["type"] for e in stream] == [
                    "RUN_STARTED",
                    "TEXT_MESSAGE_START",
                    "TEXT_MESSAGE_CONTENT",
                    "TEXT_MESSAGE_END",
                    "RUN_FINISHED",
                ]
                assert stream[-1]["usage"] == [{"totalTokens": 3}]
                assert stream[-1]["outcome"]["type"] == "success"
            assert c.post(PATH, json=RUN).json()["error"]["code"] == "RUN_ALREADY_EXISTS"
            assert c.post(PATH, json=attach()).json()["error"]["code"] == "RUN_ALREADY_TERMINAL"
            for _ in range(2):
                reply = c.post(STOP, json=IDS)
                assert reply.status_code == 204
                assert reply.content == b""
            assert c.post(STOP, json=IDS, headers={"user": "bob"}).status_code == 404
            for url in ("/ag-ui", "/ag-ui/history", "/ag-ui/stop", PATH + "/history"):
                assert c.post(url, json=RUN).status_code == 404
                assert c.get(url).status_code == 404
        agent.storage.close()
    assert len(calls) == 1


def test_session_validation_and_errors():
    app, _ = mount(lambda *_: None)
    with TestClient(app, headers={"Authorization": "Bearer test"}) as c:
        assert c.post(PATH, json=RUN).status_code == 400
        assert (
            c.post(PATH, json=RUN, headers={"X-Hw-Agentarts-Session-Id": "x"}).json()["error"][
                "code"
            ]
            == "SESSION_ID_MISMATCH"
        )
        assert c.post(STOP, json=IDS).json()["error"]["code"] == "SESSION_ID_MISMATCH"
        assert c.post(STOP, json={}, headers=HEAD).json()["error"]["code"] == "INVALID_STOP"
        c.headers.update(HEAD)
        for item in [True, None, -1, 2**63, "1", 1.5]:
            assert c.post(PATH, json=attach(item)).json()["error"]["code"] == "INVALID_ATTACH"
        assert c.post(PATH, json=attach()).status_code == 404
        assert c.post(PATH, json=IDS).json()["error"]["code"] == "INVALID_AG_UI_REQUEST"
        assert c.post(PATH, json={**IDS, "messages": []}).status_code == 400
        assert (
            c.post(PATH, content="{", headers={"Content-Type": "application/json"}).json()["error"][
                "code"
            ]
            == "INVALID_JSON"
        )


def test_message_normalization_and_public_failure():
    def execute(body, ctx):
        assert body["messages"] == RUN["messages"]
        raise AguiExecutionError("TIMEOUT", "Timed out")

    app, _ = mount(execute)
    messages = [
        {"role": "developer", "id": "sys", "content": "instruction"},
        {"id": "old", "role": "reasoning", "content": "secret"},
        *RUN["messages"],
    ]
    with TestClient(app, headers=HEAD) as c:
        assert c.post(PATH, json={**RUN, "messages": messages}).status_code == 400
        end = events(c.post(PATH, json=RUN))[-1]
        assert end["type"] == "RUN_ERROR"
        assert end["code"] == "TIMEOUT"


@pytest.mark.asyncio
async def test_disconnect_attach_and_cancel():
    calls = []

    async def execute(body, ctx):
        calls.append(body)
        ctx.emit_text("first")
        await ctx.cancelled.wait()

    app, agent = mount(execute)

    async def start(body):
        inbox, out = asyncio.Queue(), asyncio.Queue()
        inbox.put_nowait({"type": "http.request", "body": json.dumps(body).encode()})
        scope = {
            "type": "http",
            "method": "POST",
            "path": PATH,
            "query_string": b"",
            "headers": [
                (b"authorization", b"Bearer test"),
                (b"content-type", b"application/json"),
                (b"x-hw-agentarts-session-id", b"t"),
            ],
        }
        task = asyncio.create_task(app(scope, inbox.get, out.put))
        assert (await asyncio.wait_for(out.get(), 2))["status"] == 200
        return task, inbox, out

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://local", headers=HEAD
    ) as c:
        owner, inbox, out = await start(RUN)
        assert (await out.get())["body"].startswith(b"id: 0\n")
        assert (await c.post(PATH, json=attach())).json()["error"]["code"] == "RUN_ALREADY_ATTACHED"
        inbox.put_nowait({"type": "http.disconnect"})
        await asyncio.wait_for(owner, 2)
        assert (await c.post(PATH, json=attach(100))).status_code == 400
        second, _, out = await start(attach(1))
        assert (await asyncio.wait_for(out.get(), 2))["body"].startswith(b"id: 2\n")
        assert (await c.post(STOP, json=IDS, headers={"user": "bob"})).status_code == 404
        assert (await c.post(STOP, json=IDS)).status_code == 204
        await asyncio.wait_for(second, 2)
        rows = []
        while not out.empty():
            rows.append((await out.get())["body"])
        assert b"RUN_CANCELLED" in b"".join(rows)
        assert (await c.post(STOP, json=IDS)).status_code == 204
    assert len(calls) == 1
    assert not agent.live


def test_checkpoint_interrupt_resume():
    def execute(body, ctx):
        if not ctx.resume:
            return ctx.interrupt([{"id": "q", "reason": "approval"}], {"step": 1})
        return {"result": ctx.checkpoint}

    app, _ = mount(execute)
    with TestClient(app, headers=HEAD) as c:
        first = events(c.post(PATH, json=RUN))
        assert first[-1]["outcome"]["type"] == "interrupt"
        resumed = {
            **RUN,
            "runId": "second",
            "messages": [],
            "resume": [{"interruptId": "q", "status": "resolved", "payload": "yes"}],
        }
        assert events(c.post(PATH, json=resumed))[-1]["result"] == {"step": 1}


def test_chunks_and_sequences():
    collected = []

    def execute(body, ctx):
        collected.append(ctx.messages)
        if body["runId"] == "bad":
            ctx.emit({"type": "STEP_STARTED", "stepName": "unclosed"})
            return None
        ctx.emit({"type": "REASONING_MESSAGE_CHUNK", "messageId": "why", "delta": "reason"})
        ctx.emit({"type": "TEXT_MESSAGE_CHUNK", "messageId": "a", "delta": "hel"})
        ctx.emit({"type": "TEXT_MESSAGE_CHUNK", "delta": "lo"})
        ctx.emit(
            {
                "type": "TOOL_CALL_CHUNK",
                "toolCallId": "x",
                "toolCallName": "fn",
                "parentMessageId": "a",
                "delta": "{}",
            }
        )
        ctx.tool_result("x", "ok")
        ctx.emit(
            {
                "type": "ACTIVITY_SNAPSHOT",
                "messageId": "p",
                "activityType": "progress",
                "content": {"n": 1},
            }
        )
        ctx.emit(
            {
                "type": "ACTIVITY_DELTA",
                "messageId": "p",
                "activityType": "progress",
                "patch": [{"op": "replace", "path": "/n", "value": 2}],
            }
        )
        return {"usage": [{"model": "a", "outputTokens": 0}]}

    app, _ = mount(execute)
    with TestClient(app, headers=HEAD) as client:
        stream = events(client.post(PATH, json=RUN))
        assert stream[-1]["usage"] == [{"model": "a", "outputTokens": 0}]
        assert not any(e["type"].endswith("_CHUNK") for e in stream)
        messages = collected[0][1:]
        assert [m["content"] for m in messages] == ["reason", "hello", "ok", {"n": 2}]
        assert messages[1]["toolCalls"][0]["function"]["arguments"] == "{}"
        assert (
            events(client.post(PATH, json={**RUN, "runId": "bad"}))[-1]["code"]
            == "EXECUTION_FAILED"
        )


@pytest.mark.parametrize("failure", ["too-large", "negative", "bad-public", "private"])
def test_unknown_and_invalid_failures_are_private(failure):
    def execute(*_):
        if failure == "too-large":
            return {"usage": [{"model": "x" * 262144}]}
        if failure == "negative":
            return {"usage": [{"inputTokens": -1}]}
        if failure == "bad-public":
            raise AguiExecutionError("bad code", "secret")
        raise ValueError("secret")

    app, _ = mount(execute)
    with TestClient(app, headers=HEAD) as client:
        assert events(client.post(PATH, json=RUN))[-1] == {
            "type": "RUN_ERROR",
            "code": "EXECUTION_FAILED",
            "message": "Agent execution failed",
        }


def test_text_adapter_preflight_and_output():
    from agentarts.sdk.runtime import create_agui_adapter

    app = AgentArtsRuntimeApp()
    create_agui_adapter(
        app,
        authenticate=lambda req: ("t", "u"),
        execute=lambda body, ctx: "response",
        allowed_origins=["https://example.org"],
    )
    with TestClient(app, headers=HEAD) as c:
        for path in [PATH, STOP]:
            h = {
                "Origin": "https://example.org",
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "X-Hw-Agentarts-Session-Id,X-Api-Key,Content-Type",
            }
            assert c.options(path, headers=h).status_code == 204
        assert c.post(PATH, json={**RUN, "state": {"x": 1}}).status_code == 400
        stream = events(c.post(PATH, json=RUN))
        assert stream[-1]["result"] == "response"
        assert c.post(STOP, json=IDS).status_code == 204


@pytest.mark.asyncio
async def test_timeout_and_limits():
    async def execute(body, ctx):
        await ctx.cancelled.wait()

    app, agent = mount(execute, execution_timeout=0.025, max_body_bytes=256)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://local", headers=HEAD
    ) as c:
        assert (await c.post(PATH, json={**RUN, "state": {"x": "y" * 300}})).status_code == 413
        assert events(await c.post(PATH, json=RUN))[-1]["code"] == "RUN_CANCELLED"
        assert not agent.live
        assert not app._invocation_semaphore.locked()
        await agent.unmount()
        assert (await c.post(PATH, json=RUN)).status_code == 404


def test_interrupt_ids_are_scoped_and_cannot_be_consumed_twice():
    starts = []

    def execute(body, ctx):
        starts.append(ctx.resume)
        if not ctx.resume:
            return ctx.interrupt(
                [
                    {"id": "question-one", "reason": "approval"},
                    {"id": "question-two", "reason": "approval"},
                ],
                {"step": 1},
            )
        return {"result": ctx.checkpoint}

    app, _ = mount(execute)
    with TestClient(app, headers=HEAD) as client:
        initial = events(client.post(PATH, json=RUN))
        pending = initial[-1]["outcome"]["interrupts"]
        assert [item["id"] for item in pending] == ["question-one", "question-two"]
        resume = {
            **RUN,
            "runId": "new",
            "messages": [],
            "resume": [
                {"interruptId": "question-one", "status": "resolved", "payload": "yes"},
                {"interruptId": "question-two", "status": "cancelled"},
            ],
        }
        other = {**resume, "threadId": "other"}
        response = client.post(PATH, json=other, headers={"X-Hw-Agentarts-Session-Id": "other"})
        assert response.status_code == 400
        assert response.json()["error"]["code"] == "INVALID_RESUME"
        assert events(client.post(PATH, json=resume))[-1]["result"] == {"step": 1}
        response = client.post(PATH, json={**resume, "runId": "newer"})
        assert response.status_code == 400
        assert response.json()["error"]["code"] == "INVALID_RESUME"
        assert len(starts) == 2


def test_stop_requires_matching_session_header():
    async def execute(body, ctx):
        assert ctx.session_id == "t"
        ctx.emit_text("ok")

    app, _ = mount(
        execute, resolve_session_scope=lambda r, _: r.headers.get("x-hw-agentarts-session-id")
    )
    with TestClient(app, headers={"Authorization": "Bearer test"}) as client:
        response = client.post(PATH, json=RUN, headers=HEAD)
        assert response.status_code == 200
        assert '"type":"RUN_FINISHED"' in response.text
        assert client.post(STOP, json=IDS).status_code == 400
        assert client.post(STOP, json=IDS, headers=HEAD).status_code == 204
        assert (
            client.post(STOP, json=IDS, headers={"X-Hw-Agentarts-Session-Id": "other"}).status_code
            == 400
        )


def test_attachment_forwarding_and_file_result():
    parts = [
        {"type": kind, "source": {"type": "url", "value": "https://example.invalid/" + file}}
        for kind, file in (
            ("image", "figure.png"),
            ("audio", "recording.wav"),
            ("video", "clip.mp4"),
            ("document", "input.pdf"),
        )
    ]
    result = {
        "status": "success",
        "files": [
            {
                "fileName": "report.csv",
                "mimeType": "text/csv",
                "downloadUrl": "https://example.invalid/report.csv",
                "expiresInSeconds": 3600,
            }
        ],
    }

    def execute(body, ctx):
        assert body["messages"][0]["content"] == parts
        assert ctx.messages[0]["content"] == parts
        call = ctx.call_tool("make_report", {})
        ctx.tool_result(call, result)

    app, _ = mount(execute)
    body = {
        **RUN,
        "messages": [{"id": "m", "role": "user", "content": parts}],
        "tools": [{"name": "make_report", "description": "Prepare a CSV result"}],
    }
    with TestClient(app, headers=HEAD) as client:
        stream = events(client.post(PATH, json=body))
        tool = next(item for item in stream if item["type"] == "TOOL_CALL_RESULT")
        assert json.loads(tool["content"]) == result
        assert stream[-1]["type"] == "RUN_FINISHED"
