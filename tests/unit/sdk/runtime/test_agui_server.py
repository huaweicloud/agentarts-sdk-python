import asyncio
import json

import httpx
import pytest
from starlette.testclient import TestClient

from agentarts.sdk.runtime import (
    AgentArtsRuntimeApp,
    AguiExecutionError,
    ThreadStore,
    create_agui_adapter,
    mount_agui_agent,
)

PATH = "/ag-ui/agent"
IDS = {"threadId": "t", "runId": "r"}
HEAD = {"X-Hw-Agentarts-Session-Id": "t", "Authorization": "Bearer test"}
RUN = {
    **IDS,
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


@pytest.mark.parametrize("pending", [[], ["call-1"]])
def test_pending_tool_call_ids_are_not_published(pending):
    outcome = {"type": "success", "pendingToolCallIds": pending}

    def execute(body, ctx):
        return {"outcome": outcome, "result": "answer"}

    app, _ = mount(execute)
    with TestClient(app, headers=HEAD) as client:
        terminal = events(client.post(PATH, json=RUN))[-1]
    assert terminal["type"] == "RUN_FINISHED"
    assert terminal["outcome"] == {"type": "success"}
    assert terminal["result"] == "answer"
    assert outcome == {"type": "success", "pendingToolCallIds": pending}


@pytest.mark.parametrize(
    "extension",
    [
        {},
        {"protocolVersion": "1.0"},
        {"protocolVersion": "2.0"},
        {"protocolVersion": "custom"},
        {"protocolVersion": None},
        {"protocolVersion": {"major": 2}},
    ],
)
def test_request_protocol_version_is_opaque_to_runtime(extension):
    received = []
    missing = object()

    def execute(body, ctx):
        received.append(body.get("protocolVersion", missing))

    app, _ = mount(execute)
    with TestClient(app, headers=HEAD) as client:
        rows = events(client.post(PATH, json={**RUN, **extension}))
    assert received == [extension.get("protocolVersion", missing)]
    assert "protocolVersion" not in rows[0]
    assert rows[-1]["type"] == "RUN_FINISHED"


@pytest.mark.parametrize("extension", [{}, {"tools": {"custom": [None, False]}}])
def test_text_adapter_tools_passthrough(extension):
    app = AgentArtsRuntimeApp()
    received = []

    def execute(body, ctx):
        received.append(body)
        return "ok"

    create_agui_adapter(app, authenticate=lambda req: ("tenant", "alice"), execute=execute)
    with TestClient(app, headers=HEAD) as client:
        rows = events(client.post(PATH, json={**RUN, **extension}))
    assert rows[-1]["type"] == "RUN_FINISHED"
    assert {k: v for k, v in received[0].items() if k == "tools"} == extension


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
        return {"result": "partial", "usage": [{"totalTokens": 2}]}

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
        data = [
            json.loads(line[6:])
            for line in b"".join(rows).splitlines()
            if line.startswith(b"data: ")
        ]
        assert data[-2]["type"] == "TEXT_MESSAGE_END"
        assert data[-1] == {
            "type": "RUN_FINISHED",
            **IDS,
            "outcome": {"type": "cancelled"},
            "usage": [{"totalTokens": 2}],
        }
        assert (await c.post(STOP, json=IDS)).status_code == 204
    assert len(calls) == 1
    assert not agent.live


def test_interrupt_id_limit_does_not_consume_or_truncate_pending_answer():
    question = "问" * 128

    def execute(body, ctx):
        if not ctx.resume:
            return ctx.interrupt([{"id": question, "reason": "approval"}])
        return {"result": ctx.resume[0]["interruptId"]}

    app, _ = mount(execute)
    with TestClient(app, headers=HEAD) as client:
        start = {**RUN, "runId": "r" * 128, "parentRunId": "p" * 128}
        first = events(client.post(PATH, json=start))
        assert first[0]["parentRunId"] == start["parentRunId"]
        assert first[-1]["outcome"]["interrupts"][0]["id"] == question
        answer = {"interruptId": question, "status": "resolved"}
        resume = {**RUN, "messages": [], "runId": "answer", "resume": [answer]}
        for invalid in ("", question + "x"):
            bad = {**resume, "resume": [{**answer, "interruptId": invalid}]}
            response = client.post(PATH, json=bad)
            assert response.status_code == 400
            assert response.json()["error"]["code"] == "INVALID_AG_UI_REQUEST"
        assert events(client.post(PATH, json=resume))[-1]["result"] == question


def test_oversized_harness_interrupt_is_not_published_or_saved():
    def execute(body, ctx):
        if body["runId"] == "r":
            return ctx.interrupt([{"id": "q" * 129, "reason": "approval"}])
        return {"result": "ok"}

    app, _ = mount(execute)
    with TestClient(app, headers=HEAD) as client:
        result = events(client.post(PATH, json=RUN))[-1]
        assert result["type"] == "RUN_ERROR"
        assert result["code"] == "EXECUTION_FAILED"
        assert "q" * 128 not in json.dumps(result)
        assert events(client.post(PATH, json={**RUN, "runId": "next"}))[-1]["result"] == "ok"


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


@pytest.mark.parametrize("family", ["TEXT_MESSAGE", "REASONING_MESSAGE"])
@pytest.mark.parametrize("mode", ["CONTENT", "CHUNK"])
def test_long_delta_preserves_harness_boundaries(family, mode):
    parts = ["字" * 2049, "🚀ab中" * 1250]

    def execute(body, ctx):
        role = "assistant" if family == "TEXT_MESSAGE" else "reasoning"
        if mode == "CONTENT":
            ctx.emit({"type": family + "_START", "messageId": "a", "role": role})
        for part in parts:
            ctx.emit({"type": family + "_" + mode, "messageId": "a", "delta": part})
        if mode == "CONTENT":
            ctx.emit({"type": family + "_END", "messageId": "a"})

    app, _ = mount(execute)
    with TestClient(app, headers=HEAD) as client:
        stream = events(client.post(PATH, json=RUN))
    content = [e for e in stream if e["type"] == family + "_CONTENT"]
    assert [e["delta"] for e in content] == parts
    assert all(e["messageId"] == "a" for e in content)
    assert stream[-1]["type"] == "RUN_FINISHED"


@pytest.mark.parametrize("extra_byte", [0, 1])
def test_delta_limit_counts_utf8_event_bytes(extra_byte):
    event = {"type": "TEXT_MESSAGE_CONTENT", "messageId": "a", "delta": "中"}
    overhead = len(json.dumps(event, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    event["delta"] += "x" * (1024**2 - overhead + extra_byte)

    def execute(body, ctx):
        ctx.emit({"type": "TEXT_MESSAGE_START", "messageId": "a", "role": "assistant"})
        ctx.emit(event)
        ctx.emit({"type": "TEXT_MESSAGE_END", "messageId": "a"})

    app, _ = mount(execute)
    with TestClient(app, headers=HEAD) as client:
        stream = events(client.post(PATH, json=RUN))
    if extra_byte:
        assert stream[-1]["type"] == "RUN_ERROR"
        assert stream[-1]["code"] == "EXECUTION_FAILED"
        assert all("delta" not in item for item in stream)
    else:
        assert stream[-1]["type"] == "RUN_FINISHED"
        assert [item for item in stream if "delta" in item] == [event]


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
@pytest.mark.parametrize("path", [PATH, STOP])
async def test_http_errors_before_stream(path):
    async def slow_body():
        await asyncio.sleep(5)
        yield b"{}"

    app, agent = mount(lambda *_: None, max_body_bytes=256, body_timeout=0.05)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://local", headers=HEAD
    ) as client:
        for status, code, options in [
            (
                403,
                "ORIGIN_NOT_ALLOWED",
                {"json": IDS, "headers": {"Origin": "https://other.invalid"}},
            ),
            (
                415,
                "UNSUPPORTED_MEDIA_TYPE",
                {"content": "text", "headers": {"Content-Type": "text/plain"}},
            ),
            (413, "PAYLOAD_TOO_LARGE", {"json": {"x": "x" * 300}}),
            (
                408,
                "BODY_TIMEOUT",
                {"content": slow_body(), "headers": {"Content-Type": "application/json"}},
            ),
            (503, "RUNTIME_DRAINING", {"json": IDS}),
        ]:
            if status == 503:
                await agent.shutdown()
            res = await client.post(path, **options)
            assert res.status_code == status
            assert res.headers["content-type"] == "application/json"
            assert res.json() == {
                "error": {"code": code, "message": code.replace("_", " ").capitalize()}
            }
            assert not agent.live


@pytest.mark.asyncio
async def test_unclean_stop_reports_run_error():
    started = asyncio.Event()

    async def execute(body, ctx):
        ctx.emit({"type": "STEP_STARTED", "stepName": "unfinished"})
        started.set()
        await ctx.cancelled.wait()

    app, _ = mount(execute)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://local", headers=HEAD
    ) as client:
        request = asyncio.create_task(client.post(PATH, json=RUN))
        await asyncio.wait_for(started.wait(), 2)
        assert (await client.post(STOP, json=IDS)).status_code == 204
        rows = events(await asyncio.wait_for(request, 2))
        assert rows[-1]["type"] == "RUN_ERROR"
        assert rows[-1]["message"]
        assert not any(row["type"] == "RUN_FINISHED" for row in rows)


@pytest.mark.asyncio
async def test_timeout_and_limits():
    async def execute(body, ctx):
        await ctx.cancelled.wait()

    app, agent = mount(execute, execution_timeout=0.025, max_body_bytes=256)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://local", headers=HEAD
    ) as c:
        assert (await c.post(PATH, json={**RUN, "state": {"x": "y" * 300}})).status_code == 413
        assert events(await c.post(PATH, json=RUN))[-1] == {
            "type": "RUN_FINISHED",
            **IDS,
            "outcome": {"type": "cancelled"},
        }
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


def test_resume_rejects_invalid_answers_without_consuming_pending_interrupts():
    def execute(body, ctx):
        if not ctx.resume:
            return ctx.interrupt(
                [
                    {"id": "q1", "reason": "approval"},
                    {"id": "q2", "reason": "approval", "expiresAt": "2000-01-01T00:00:00Z"},
                ]
            )
        return {"result": ctx.resume}

    app, _ = mount(execute)
    first = {"interruptId": "q1", "status": "resolved", "payload": False, "metadata": {"v": 1}}
    second = {"interruptId": "q2", "status": "cancelled"}
    with TestClient(app, headers=HEAD) as client:
        assert events(client.post(PATH, json=RUN))[-1]["outcome"]["type"] == "interrupt"
        body = {**RUN, "runId": "next", "messages": [], "resume": [first, second]}
        for change, status, code in [
            ({"runId": RUN["runId"]}, 409, "RUN_ALREADY_EXISTS"),
            ({"forwardedProps": attach()["forwardedProps"]}, 400, "INVALID_ATTACH"),
            ({"resume": [first]}, 400, "INCOMPLETE_RESUME"),
            ({"resume": [first, first]}, 400, "INVALID_RESUME"),
            ({"resume": [{**first, "status": "approved"}, second]}, 400, "INVALID_AG_UI_REQUEST"),
            ({"resume": [first, {**second, "status": "resolved"}]}, 400, "EXPIRED_INTERRUPT"),
        ]:
            response = client.post(PATH, json={**body, **change})
            assert response.status_code == status
            assert response.json()["error"]["code"] == code
        assert events(client.post(PATH, json=body))[-1]["result"] == [first, second]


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


@pytest.mark.parametrize("direct", [False, True])
def test_tool_result_preserves_content_parts_in_stream_and_messages(direct):
    parts = [
        {"type": "text", "id": "part1", "text": "报告", "metadata": {"page": 1}},
        {"type": "image", "source": {"type": "url", "value": "https://example.invalid/a.png"}},
        {"type": "audio", "source": {"type": "data", "value": "YQ==", "mimeType": "audio/wav"}},
        {"type": "video", "source": {"type": "file", "value": "video-id", "provider": "demo"}},
        {"type": "document", "source": {"type": "file", "value": "report-id"}, "extra": True},
    ]
    messages = []

    def execute(body, ctx):
        call = ctx.call_tool("report", {})
        if direct:
            ctx.emit(
                {
                    "type": "TOOL_CALL_RESULT",
                    "messageId": "result",
                    "toolCallId": call,
                    "content": parts,
                }
            )
        else:
            ctx.tool_result(call, parts)
        messages.extend(ctx.messages)

    app, _ = mount(execute)
    with TestClient(app, headers=HEAD) as client:
        stream = events(client.post(PATH, json=RUN))
    result = next(e for e in stream if e["type"] == "TOOL_CALL_RESULT")
    assert result["content"] == parts
    assert messages[-1]["content"] == parts
    assert messages[-1]["toolCallId"] == result["toolCallId"]
    assert stream[-1]["outcome"] == {"type": "success"}


@pytest.mark.parametrize(
    "content,structured",
    [
        ([], True),
        ([{"type": "text", "text": "a"}] * 1000, True),
        ([{"type": "text", "text": "a"}] * 1001, False),
        ([{"order": 12}], False),
        ([{"type": "text", "text": "x"}, 42], False),
        ([{"type": "text", "text": "x", "metadata": "bad"}], False),
        ([{"type": "text", "text": "x", "id": "x" * 129}], False),
        ([{"type": "image", "source": {"type": "data", "value": "YQ=="}}], False),
    ],
)
def test_tool_result_distinguishes_parts_from_json_lists(content, structured):
    def execute(body, ctx):
        ctx.tool_result("tool", content)

    app, _ = mount(execute)
    with TestClient(app, headers=HEAD) as client:
        stream = events(client.post(PATH, json=RUN))
    result = next(e for e in stream if e["type"] == "TOOL_CALL_RESULT")
    if structured:
        assert result["content"] == content
    else:
        assert json.loads(result["content"]) == content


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
    }
    with TestClient(app, headers=HEAD) as client:
        stream = events(client.post(PATH, json=body))
        tool = next(item for item in stream if item["type"] == "TOOL_CALL_RESULT")
        assert json.loads(tool["content"]) == result
        assert stream[-1]["type"] == "RUN_FINISHED"
