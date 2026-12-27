import asyncio
import json
import unittest
from unittest.mock import Mock

import pytest
from starlette.testclient import TestClient

from agentarts.sdk.runtime import (
    AgentArtsRuntimeApp,
    ChatExecution,
    create_agui_agent,
    mount_managed_chat_http,
)
from agentarts.sdk.service import RuntimeClient, RuntimeProtocolError, RuntimeStreamError
from agentarts.sdk.service.http_client import RequestResult, SignMode
from agentarts.sdk.utils.protocol_wire import frames

RUN = {"threadId": "thread", "runId": "run", "messages": [], "tools": [], "context": []}
HEADERS = {"Authorization": "Bearer fixture", "x-hw-agentarts-session-id": "one"}


def feed(response):
    assert response.status_code == 200, response.text
    return list(frames([response.content]))


class Adapter:
    async def start_chat(self, body, ctx):
        self.turn = ctx.request_id
        yield self.ask("Q1")

    def ask(self, q):
        return {
            "id": self.turn,
            "event": "chat.ask_user_question",
            "data": {
                "request_id": q,
                "source": "permission_interrupt",
                "questions": [{"question": "Continue?"}],
            },
        }

    def answer_question(self, body, ctx):
        async def events():
            if ctx.request_id == "Q1":
                yield self.ask("Q2")
            else:
                yield {
                    "id": self.turn,
                    "event": "chat.final",
                    "data": {
                        "request_id": self.turn,
                        "session_id": ctx.session_id,
                        "content": "ok",
                        "final_mode": "replace_turn",
                    },
                }

        return ChatExecution(events(), self.turn)

    async def start_playground(self, body, ctx, headers):
        yield {
            "event": "chat.error",
            "data": {"error": "secret", "request_id": ctx.request_id, "session_id": ctx.session_id},
        }

    def read_history(self, page, ctx):
        return {"messages": [], "total_pages": 1}

    def interrupt(self, body, ctx):
        return {"ok": body["intent"] == "cancel", "request_id": "T"}


class ProtocolTests(unittest.TestCase):
    def setUp(self):
        self.app = AgentArtsRuntimeApp(max_concurrency=1)
        self.calls = []

        async def execute(body, ctx):
            self.calls.append(ctx.principal)
            ctx.emit_text("中文")
            ctx.emit({"type": "STATE_SNAPSHOT", "snapshot": {"value": 1}})
            if body["runId"] == "pause":
                return ctx.interrupt([{"id": "P", "reason": "approval"}], {"saved": 1})
            return {"result": ctx.checkpoint}

        def auth(request):
            return ("tenant", "alice")

        self.store = create_agui_agent(
            self.app,
            authenticate=auth,
            execute=execute,
            resolve_session_scope=lambda r, p: r.headers.get("x-hw-agentarts-session-id"),
        )
        self.addCleanup(self.store.close)
        self.adapter = Adapter()
        mount_managed_chat_http(self.app, self.adapter, authenticate=auth)
        self.client = TestClient(self.app, headers=HEADERS)
        self.addCleanup(self.client.close)
        self.sdk = RuntimeClient(
            data_endpoint="https://local.test",
            control_endpoint="https://local.test",
            access_token="test",
        )
        self.sdk._data = Mock()

    def stream(self, content):
        raw = Mock()
        raw.iter_content.return_value = (bytes([x]) for x in content.encode())
        self.sdk._data.return_value = RequestResult(
            True,
            200,
            streaming=True,
            _raw_response=raw,
            headers={"content-type": "text/event-stream; charset=utf-8"},
        )
        return raw

    def test_replay_and_conflict(self):
        def invoke(**extra):
            return self.client.post("/ag-ui", json={**RUN, **extra})

        self.assertEqual(feed(invoke())[-1]["data"]["type"], "RUN_FINISHED")
        replay = feed(invoke())
        self.assertEqual(replay[1]["data"]["messages"][0]["content"], "中文")
        self.assertEqual(replay[2]["data"]["snapshot"]["value"], 1)
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(invoke(state={"value": 2}).status_code, 409)

    def test_state_delta_replay(self):
        app = AgentArtsRuntimeApp()

        def execute(body, run):
            run.emit(
                {"type": "STATE_DELTA", "delta": [{"op": "replace", "path": "/step", "value": 2}]}
            )
            return {"result": run.state}

        store = create_agui_agent(
            app, authenticate=lambda request: ("tenant", "alice"), execute=execute
        )
        self.addCleanup(store.close)
        data = {**RUN, "state": {"step": 1}}
        with TestClient(app, headers=HEADERS) as client:
            first = feed(client.post("/ag-ui", json=data))
            self.assertEqual(first[-1]["data"]["result"], {"step": 2})
            replay = feed(client.post("/ag-ui", json=data))
            self.assertEqual(replay[2]["data"]["snapshot"], {"step": 2})

    def test_checkpoint_isolation(self):
        def post(**kw):
            return self.client.post("/ag-ui", json={**RUN, **kw})

        self.assertEqual(feed(post(runId="pause"))[-1]["data"]["outcome"]["type"], "interrupt")
        self.assertEqual(post().status_code, 400)
        other = self.client.post("/ag-ui", json=RUN, headers={"x-hw-agentarts-session-id": "two"})
        self.assertIsNone(feed(other)[-1]["data"]["result"])
        resumed = post(resume=[{"interruptId": "P", "status": "resolved", "payload": True}])
        self.assertEqual(feed(resumed)[-1]["data"]["result"], {"saved": 1})

    def test_approvals(self):
        path = "/v1/chat/completions"
        first = feed(self.client.post(path, json={"query": "hi"}))[0]
        body = {"source": "permission_interrupt", "request_id": "Q1", "status": "skipped"}
        self.assertEqual(
            self.client.post(
                path, json=body, headers={"x-hw-agentarts-session-id": "two"}
            ).status_code,
            404,
        )
        second = feed(self.client.post(path, json=body))[0]
        self.assertEqual(self.client.post(path, json=body).status_code, 404)
        last = feed(self.client.post(path, json={**body, "request_id": "Q2"}))[0]
        self.assertEqual((first["id"], second["id"]), (last["id"], last["id"]))
        self.assertEqual(last["data"]["final_mode"], "replace_turn")

    def test_other_routes(self):
        self.assertTrue(self.client.post("/v1/chat/interrupt").json()["ok"])
        self.assertEqual(feed(self.client.get("/v1/chat/history"))[-1]["data"]["status"], "done")
        self.assertEqual(self.client.get("/v1/chat/history?page_idx=1&page_idx=2").status_code, 400)
        self.assertEqual(
            self.client.post(
                "/v1/chat/completions", json={"query": "X", "answers": []}
            ).status_code,
            400,
        )
        self.assertEqual(
            self.client.get("/v1/chat/history", headers={"Authorization": ""}).status_code, 401
        )
        response = self.client.post(
            "/v1/chat/playground",
            json={
                "query": "q",
                "skills": [
                    {"obs": {"name": "s", "obs_url": "https://example.test/a?Signature=secret"}}
                ],
            },
        )
        self.assertEqual(feed(response)[0]["data"]["error"], "[REDACTED]")

    def test_client(self):
        raw = self.stream(
            ': comment\r\nid: t\r\nevent: chat.delta\r\ndata: {"content":\r\ndata: "中文"}'
        )
        self.assertEqual(
            list(self.sdk.invoke_chat("demo", "one", {"query": "hi"})),
            [{"id": "t", "event": "chat.delta", "data": {"content": "中文"}}],
        )
        raw.close.assert_called_once()
        self.stream('event: history.message\ndata: {"status":"done"}')
        self.assertEqual(
            next(iter(self.sdk.show_chat_history("demo", "one", page_idx=2)))["data"]["status"],
            "done",
        )
        self.assertEqual(
            self.sdk._data.call_args.args, ("GET", "/runtimes/demo/invocations/v1/chat/history")
        )
        self.assertEqual(self.sdk._data.call_args.kwargs["params"], {"page_idx": 2})
        self.sdk._data.return_value = RequestResult(True, 200, {"request_id": "t", "ok": False})
        self.assertFalse(self.sdk.invoke_chat_interrupt("demo", "one")["ok"])
        self.assertIsNone(self.sdk._data.call_args.kwargs["data"])

    def test_agui_client(self):
        raw = self.stream('data: {"type":"RUN_ERROR","message":"stop"}\n\ndata: broken')
        stream = self.sdk.invoke_agui("demo", "one", RUN, endpoint="blue")
        self.assertEqual(next(stream)["type"], "RUN_ERROR")
        raw.close.assert_called_once()
        self.assertEqual(
            json.loads(self.sdk._data.call_args.kwargs["data"])["protocolVersion"], "1.0"
        )
        self.assertNotIn("protocolVersion", RUN)
        self.stream('data: {"type":"RUN_STARTED","threadId":"thread","runId":"run"}')
        with pytest.raises(RuntimeStreamError):
            list(self.sdk.invoke_agui("demo", "one", RUN))
        self.stream('data: {"type":"RUN_FINISHED","threadId":"thread","runId":"other"}')
        with pytest.raises(RuntimeProtocolError):
            list(self.sdk.invoke_agui("demo", "one", RUN))

    def test_client_guards(self):
        for n in [0, True, 10001]:
            with pytest.raises(ValueError):
                self.sdk.show_chat_history("demo", "one", page_idx=n)
        with pytest.raises(ValueError):
            self.sdk.invoke_chat_playground(
                "demo", "one", {"query": "q", "plugins": [{"obs_url": "https://x/y?sigNaturE=ABC"}]}
            )
        self.sdk._sign_mode = SignMode.V11_HMAC_SHA256
        with pytest.raises(ValueError):
            self.sdk.invoke_chat("demo", "one", {})
        self.sdk._data.assert_not_called()

    def test_close_and_redact(self):
        raw = self.stream("")
        self.sdk.invoke_chat("demo", "one", {"query": ""}).close()
        raw.close.assert_called_once()
        self.stream('event: chat.error\ndata: {"error":"A+B A%2BB","request_id":"T"}')
        e = next(
            self.sdk.invoke_chat_playground(
                "demo",
                "one",
                {"query": "q", "skills": [{"obs": {"obs_url": "https://x/y?Signature=A%2BB"}}]},
            )
        )
        self.assertEqual(e["data"], {"error": "[REDACTED] [REDACTED]", "request_id": "T"})

    def test_store_restart(self):
        import os
        import tempfile
        from pathlib import Path

        from cryptography.exceptions import InvalidTag

        from agentarts.sdk.runtime.agui import ThreadStore

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "threads.db")
            key = os.urandom(32)
            first = ThreadStore(path, key)
            first.write("thread", {"runs": [], "checkpoint": "private fixture"})
            first.close()
            self.assertNotIn(b"private fixture", path.read_bytes())
            reopened = ThreadStore(path, key)
            self.assertEqual(reopened.read("thread")["checkpoint"], "private fixture")
            reopened.close()
            wrong = ThreadStore(path, os.urandom(32))
            with pytest.raises(InvalidTag):
                wrong.read("thread")
            wrong.close()

    def test_execution_slot_cleanup(self):
        app = AgentArtsRuntimeApp(max_concurrency=1)

        class Deferred(Adapter):
            async def start_chat(self, body, ctx):
                self.ctx = ctx
                self.done = asyncio.get_running_loop().create_future()
                return ChatExecution(super().start_chat(body, ctx), execution_done=self.done)

        adapter = Deferred()
        mount_managed_chat_http(app, adapter, authenticate=lambda r: ("tenant", "user"))
        path = "/v1/chat/completions"
        with TestClient(app, headers=HEADERS) as client:
            first = feed(client.post(path, json={"query": "q"}))
            self.assertEqual(first[0]["data"]["request_id"], "Q1")
            self.assertEqual(client.post(path, json={"query": "other"}).status_code, 503)
            self.assertTrue(
                client.post("/v1/chat/interrupt", json={"intent": "cancel"}).json()["ok"]
            )
            following = feed(
                client.post(
                    path,
                    json={
                        "request_id": "Q1",
                        "status": "skipped",
                        "source": "permission_interrupt",
                    },
                )
            )
            self.assertEqual(following[0]["data"]["request_id"], "Q2")

            async def finish():
                adapter.done.set_result(None)
                await asyncio.sleep(0)

            client.portal.call(finish)
            self.assertFalse(adapter.ctx.cancelled.is_set())
            self.assertEqual(client.post(path, json={"query": "next"}).status_code, 200)
            client.portal.call(finish)
            self.assertFalse(adapter.ctx.cancelled.is_set())

    def test_invalid_event_and_media(self):
        self.stream('data: {"type":"TEXT_MESSAGE_CONTENT"}')
        with pytest.raises(RuntimeProtocolError):
            next(self.sdk.invoke_agui("demo", "one", RUN))
        raw = self.stream("")
        self.sdk._data.return_value.headers = {"content-type": "text/event-stream-invalid"}
        with pytest.raises(RuntimeProtocolError):
            self.sdk.invoke_agui("demo", "one", RUN)
        raw.close.assert_called_once()

    def test_stream_error_boundary(self):
        async def events(body, ctx):
            self.ctx = ctx
            if body["query"] == "empty":
                return
            if body["query"] == "wrong":
                yield {"event": "chat.final", "data": {"session_id": "other"}}
            if body["query"] == "after":
                yield {"event": "chat.delta", "data": {"content": "ok"}}
            msg = "private-fixture"
            raise RuntimeError(msg)

        self.adapter.start_chat = events
        path = "/v1/chat/completions"
        for query in ("before", "wrong", "empty"):
            response = self.client.post(path, json={"query": query})
            self.assertEqual(response.status_code, 500)
            self.assertEqual(response.json(), {"code": 500, "message": "Internal Server Error"})
            self.assertTrue(self.ctx.cancelled.is_set())
        response = self.client.post(path, json={"query": "after"})
        self.assertEqual([e["event"] for e in feed(response)], ["chat.delta", "chat.error"])
        self.assertNotIn("private-fixture", response.text)
        self.assertTrue(self.ctx.cancelled.is_set())

    def test_completion_preserves_turn_and_cancel_signal(self):
        def start(body, ctx):
            self.ctx = ctx

            async def events():
                yield {
                    "event": "chat.final",
                    "id": ctx.request_id,
                    "data": {"request_id": ctx.request_id},
                }

            return ChatExecution(events(), "vendor-start-metadata")

        self.adapter.start_chat = start
        frame = feed(self.client.post("/v1/chat/completions", json={"query": "ok"}))[0]
        self.assertEqual(frame["event"], "chat.final")
        self.assertEqual(frame["id"], self.ctx.request_id)
        self.assertFalse(self.ctx.cancelled.is_set())

    def test_resume_rejects_foreign_turn_once(self):
        path = "/v1/chat/completions"
        feed(self.client.post(path, json={"query": "q"}))
        body = {"source": "permission_interrupt", "request_id": "Q1", "status": "skipped"}

        def wrong(data, ctx):
            self.ctx = ctx
            return ChatExecution(self.adapter.start_chat(data, ctx), "other-turn")

        self.adapter.answer_question = wrong
        response = self.client.post(path, json=body)
        self.assertEqual(response.status_code, 500)
        self.assertNotIn("other-turn", response.text)
        self.assertTrue(self.ctx.cancelled.is_set())
        self.assertEqual(self.client.post(path, json=body).status_code, 404)

    def test_playground_boundaries_before_dispatch(self):
        debug = "/v1/chat/playground"
        spy = Mock(wraps=self.adapter.start_playground)
        self.adapter.start_playground = spy
        model = {"name": "m", "base_url": "https://x"}
        for fields in (
            {"model_config": {}},
            {"allowed_tools": ["x"] * 101},
            {"allowed_tools": [None]},
            {"skills": [{"obs": {"obs_url": "https://x/a"}}]},
            {"system_prompt": "😀" * 16384 + "a"},
            {"tools": {"mcp_config": [{}]}},
            {"tools": {"browser": None}},
            {"plugins": [{"obs_url": "https://x/a"}]},
            {"model_config": dict(model, credential_provider_type="api_key")},
        ):
            self.assertEqual(
                self.client.post(debug, json=dict(query="q", **fields)).status_code, 400
            )
        spy.assert_not_called()
        body = {
            "query": "q",
            "model_config": model,
            "system_prompt": "😀" * 16384,
            "allowed_tools": ["x"] * 100,
            "skills": [{"obs": {"name": "s", "obs_url": "https://x/a"}}],
        }
        self.assertEqual(self.client.post(debug, json=body).status_code, 200)
        spy.assert_called_once()
