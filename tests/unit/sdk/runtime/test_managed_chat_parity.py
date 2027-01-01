"""Managed Agent chat control, lifecycle, and Playground contract tests."""

import asyncio

import httpx
import pytest

from agentarts.sdk.runtime import AgentArtsRuntimeApp, ChatExecution, mount_managed_chat_http
from agentarts.sdk.runtime.protocols import ProtocolFailure
from agentarts.sdk.utils.protocol_wire import frames

pytestmark = pytest.mark.asyncio
DEBUG = "/v1/chat/playground"
CHAT = "/v1/chat/completions"
CONTROL = "/v1/chat/interrupt"
SESSION = "x-hw-agentarts-session-id"
INPUT = {
    "query": "question",
    "skills": [{"obs": {"name": "skill", "obs_url": "https://x/a?Signature=PRIVATE"}}],
}


def answer(q):
    return {"request_id": q, "source": "permission_interrupt", "status": "skipped"}


def feed(response):
    assert response.status_code == 200, response.text
    return list(frames([response.content]))


class Adapter:
    done = None
    reject = mismatch = False
    success = True
    entered = gate = None

    def start_playground(self, body, ctx, headers):
        self.ctx = ctx
        if "x-test" in headers:
            raise ProtocolFailure(502, headers["x-test"])
        return ChatExecution(self.ask("PRIVATE"), execution_done=self.done)

    async def ask(self, q):
        yield {
            "event": "chat.invocation_paused",
            "data": {"request_id": q, "awaiting_user_input": True},
        }
        yield {
            "event": "chat.ask_user_question",
            "data": {
                "request_id": q,
                "source": "permission_interrupt",
                "questions": [{"question": "OK?"}],
            },
        }

    async def answer_question(self, body, ctx):
        assert body["request_id"] == ctx.request_id
        if self.reject:
            raise ValueError("PRIVATE")
        if self.entered:
            self.entered.set()
            await self.gate.wait()
        if ctx.request_id == "PRIVATE":
            return ChatExecution(self.ask("next"), self.ctx.request_id)

        async def finish():
            yield {
                "event": "chat.error",
                "id": ctx.request_id,
                "data": {"request_id": ctx.request_id, "error": "PRIVATE"},
            }

        return finish()

    async def start_chat(self, body, ctx):
        await asyncio.sleep(0.04)
        for i, name in enumerate(("bash", "read_file")):
            yield {
                "event": "chat.tool_call",
                "data": {"tool_call": {"name": name, "tool_call_id": str(i)}},
            }
            yield {
                "event": "chat.tool_update",
                "data": {"tool_name": name, "tool_call_id": str(i), "status": "in_progress"},
            }
            yield {
                "event": "chat.tool_result",
                "data": {"tool_name": name, "tool_call_id": str(i), "result": "ok"},
            }
        raise RuntimeError("PRIVATE")

    def interrupt(self, body, ctx):
        return {
            "request_id": self.ctx.request_id,
            "ok": True,
            "data": {
                "result": {
                    "intent": "wrong" if self.mismatch else body["intent"],
                    "success": self.success,
                    "event_type": "chat.interrupt_result",
                    "message": "done",
                }
            },
        }

    async def read_history(self, page, ctx):
        self.entered.set()
        await self.gate.wait()
        return {"messages": [], "total_pages": 1}


def mount(adapter, **options):
    app = AgentArtsRuntimeApp(max_concurrency=1)
    registration = mount_managed_chat_http(
        app,
        adapter,
        authenticate=lambda r: ("tenant", r.headers.get("user", "alice")),
        trusted_gateway=True,
        **options,
    )
    return registration, httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://host", headers={SESSION: "s"}
    )


async def test_limits_and_public_errors_are_frozen_at_mount():
    limits = {"max_skills": 0, "max_allowed_tools": 100, "max_plugins": 0, "max_mcp_servers": 0}
    errors = {"expected": "Safe"}
    _, client = mount(Adapter(), playground_limits=limits, playground_error_messages=errors)
    limits.clear()
    errors.clear()
    async with client:
        for body in [
            INPUT,
            {"query": "q", "plugins": [{"name": "abc", "obs_url": "https://x/a"}]},
            {
                "query": "q",
                "tools": {
                    "mcp_config": [
                        {
                            "name": "ab",
                            "id": "a" * 8 + "-aaaa-aaaa-aaaa-" + "a" * 12,
                            "endpoint": "https://x",
                        }
                    ]
                },
            },
        ]:
            assert (await client.post(DEBUG, json=body)).status_code == 400
        for code in ("expected", "PRIVATE"):
            response = await client.post(
                DEBUG, json={"query": "q", "allowed_tools": ["a"] * 100}, headers={"x-test": code}
            )
            expected = {"code": 502, "message": "Bad Gateway"}
            if code == "expected":
                expected.update(error_code=code, error_msg="Safe")
            assert response.json() == expected


@pytest.mark.parametrize(
    "options",
    [
        {"playground_limits": {"max_skills": -1}},
        {"playground_limits": {"max_plugins": True}},
        {"playground_limits": {"bad": 1}},
        {"max_requests": 0},
        {"heartbeat_ms": 2**31},
        {"playground_question_timeout_ms": 0},
    ],
)
async def test_invalid_settings_fail_before_mount(options):
    with pytest.raises(ValueError):
        mount(Adapter(), **options)


async def test_alias_atomic_retry_and_repeated_approval():
    adapter = Adapter()
    _, client = mount(adapter)
    async with client:
        paused, ask = feed(await client.post(DEBUG, json=INPUT))
        alias = ask["data"]["request_id"]
        assert paused["data"]["request_id"] == alias != "PRIVATE"
        for headers in ({SESSION: "other"}, {"user": "other"}):
            assert (
                await client.post(CHAT, json=answer("PRIVATE"), headers=headers)
            ).status_code == 404
        adapter.reject = True
        assert (await client.post(CHAT, json=answer(alias))).status_code == 500
        adapter.reject = False
        adapter.entered, adapter.gate = asyncio.Event(), asyncio.Event()
        task = asyncio.create_task(client.post(CHAT, json=answer("PRIVATE")))
        await asyncio.wait_for(adapter.entered.wait(), 1)
        try:
            assert (await client.post(CHAT, json=answer(alias))).status_code == 404
        finally:
            adapter.gate.set()
        alias2 = feed(await task)[-1]["data"]["request_id"]
        for q in ("PRIVATE", alias):
            assert (await client.post(CHAT, json=answer(q))).status_code == 404
        result = feed(await client.post(CHAT, json=answer(alias2)))[0]
        assert result["data"]["error"] == "[REDACTED]"
        assert result["id"] == result["data"]["request_id"] == adapter.ctx.request_id


async def test_timeout_and_detached_cleanup():
    adapter = Adapter()
    registration, client = mount(adapter, playground_question_timeout_ms=20)
    async with client:
        alias = feed(await client.post(DEBUG, json=INPUT))[-1]["data"]["request_id"]
        await asyncio.wait_for(adapter.ctx.cancelled.wait(), 1)
        for q in ("PRIVATE", alias):
            assert (await client.post(CHAT, json=answer(q))).status_code == 404
        adapter.done = asyncio.get_running_loop().create_future()
        feed(await client.post(DEBUG, json=INPUT))
        await asyncio.sleep(0.04)
        assert not adapter.ctx.cancelled.is_set()
        assert (await client.post(CHAT, json={"query": "busy"})).status_code == 503
        drain = asyncio.create_task(registration.dispose())
        await asyncio.wait_for(adapter.ctx.cancelled.wait(), 1)
        assert not drain.done()
        adapter.done.set_result(None)
        await asyncio.wait_for(drain, 1)
        assert (await client.post(DEBUG, json=INPUT)).status_code == 404


async def test_independent_route_limits_and_stream_errors():
    adapter = Adapter()
    adapter.entered, adapter.gate = asyncio.Event(), asyncio.Event()
    _, client = mount(adapter, max_requests=1, heartbeat_ms=5)
    async with client:
        history = asyncio.create_task(client.get("/v1/chat/history"))
        await asyncio.wait_for(adapter.entered.wait(), 1)
        try:
            assert (await client.get("/v1/chat/history")).status_code == 503
            response = await client.post(CHAT, json={"query": "tools"})
            assert "PRIVATE" not in response.text
            events = feed(response)
            assert events[0]["event"] == "keepalive"
            assert [e["event"] for e in events if e["event"] != "keepalive"] == [
                "chat.tool_call",
                "chat.tool_update",
                "chat.tool_result",
                "chat.tool_call",
                "chat.tool_update",
                "chat.tool_result",
                "chat.error",
            ]
        finally:
            adapter.gate.set()
        feed(await history)
        feed(await client.get("/v1/chat/history"))


@pytest.mark.parametrize("intent", ["pause", "resume", "cancel", "supplement"])
async def test_interrupt_receipts(intent):
    adapter = Adapter()
    _, client = mount(adapter)
    async with client:
        alias = feed(await client.post(DEBUG, json=INPUT))[-1]["data"]["request_id"]
        adapter.mismatch = True
        assert (await client.post(CONTROL, json={"intent": intent})).status_code == 500
        adapter.mismatch = False
        adapter.success = intent != "cancel"
        result = await client.post(CONTROL, json={"intent": intent})
        assert result.json()["data"]["result"]["intent"] == intent
        expected = 404 if intent == "supplement" else 200
        assert (await client.post(CHAT, json=answer(alias))).status_code == expected


async def test_dispose_drains_late_opener_and_iterator_cleanup():
    entered, accept = asyncio.Event(), asyncio.Event()
    closing, closed = asyncio.Event(), asyncio.Event()
    done = asyncio.get_running_loop().create_future()

    class LateIterator:
        def __aiter__(self):
            return self

        async def __anext__(self):
            raise AssertionError("The disconnected client cannot consume any events")

        async def aclose(self):
            closing.set()
            await closed.wait()

    class Slow(Adapter):
        async def start_chat(self, body, ctx):
            self.ctx = ctx
            entered.set()
            await accept.wait()
            return ChatExecution(LateIterator(), execution_done=done)

    adapter = Slow()
    registration, client = mount(adapter)
    async with client:
        start = asyncio.create_task(client.post(CHAT, json={"query": "q"}))
        await asyncio.wait_for(entered.wait(), 1)
        disposal = asyncio.create_task(registration.dispose())
        await asyncio.wait_for(adapter.ctx.cancelled.wait(), 1)
        await asyncio.gather(start, return_exceptions=True)
        accept.set()
        try:
            await asyncio.wait_for(closing.wait(), 1)
            assert not disposal.done()
            done.set_result(None)
            await asyncio.sleep(0)
            assert not disposal.done()
        finally:
            closed.set()
        await asyncio.wait_for(disposal, 1)


@pytest.mark.parametrize("trusted", [False, True])
async def test_direct_and_gateway_preflight(trusted):
    class Reject(Adapter):
        async def start_playground(self, body, ctx, headers):
            raise ProtocolFailure(502, "PUBLIC")

    app = AgentArtsRuntimeApp()
    mount_managed_chat_http(
        app,
        Reject(),
        authenticate=lambda r: ("tenant", "alice") if "deny" not in r.headers else None,
        trusted_gateway=trusted,
        playground_error_messages={"PUBLIC": "safe"},
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://host", headers={SESSION: "s"}
    ) as client:
        response = await client.post(DEBUG, json=INPUT)
        assert response.status_code == (502 if trusted else 401)
        assert response.json()["error_code"] == ("PUBLIC" if trusted else "AgentArts.03005001")
        assert (
            await client.post(
                DEBUG, json=INPUT, headers={"deny": "y", "authorization": "Bearer ok"}
            )
        ).status_code == 401
        signed = {"authorization": "V11-HMAC-SHA256 missing"}
        assert (await client.post(DEBUG, json=INPUT, headers=signed)).status_code == (
            502 if trusted else 400
        )


async def test_malformed_tool_events_do_not_escape_on_wire():
    class Invalid(Adapter):
        async def start_chat(self, body, ctx):
            yield {
                "event": "chat.tool_call",
                "data": {"tool_call": {"name": "PRIVATE tool", "tool_call_id": "id"}},
            }

    _, client = mount(Invalid())
    async with client:
        response = await client.post(CHAT, json={"query": "q"})
        assert response.status_code == 500
        assert "PRIVATE" not in response.text


async def test_pause_resume_and_supplement_keep_the_original_turn():
    class Live(Adapter):
        async def start_chat(self, body, ctx):
            self.ctx = ctx
            for intent in ("pause", "resume", "supplement", "cancel"):
                yield {
                    "event": "chat.interrupt_result",
                    "id": ctx.request_id,
                    "data": {"intent": intent, "success": True, "message": "ok"},
                }

    adapter = Live()
    _, client = mount(adapter)
    async with client:
        events = feed(await client.post(CHAT, json={"query": "q"}))
        assert [event["data"]["intent"] for event in events] == ["pause", "resume", "supplement"]
        assert all(event["id"] == adapter.ctx.request_id for event in events)


async def test_invalid_resumed_turn_still_drains_execution():
    done = asyncio.get_running_loop().create_future()

    class WrongTurn(Adapter):
        def answer_question(self, body, ctx):
            self.resumed = ctx
            return ChatExecution(self.ask("unused"), "different-turn", done)

    adapter = WrongTurn()
    registration, client = mount(adapter)
    async with client:
        alias = feed(await client.post(DEBUG, json=INPUT))[-1]["data"]["request_id"]
        assert (await client.post(CHAT, json=answer(alias))).status_code == 500
        assert adapter.resumed.cancelled.is_set()
        drain = asyncio.create_task(registration.dispose())
        await asyncio.sleep(0)
        try:
            assert not drain.done()
        finally:
            done.set_result(None)
        await asyncio.wait_for(drain, 1)
