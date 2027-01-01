"""Public Managed Agent routes exercised against one local Harness."""

import pytest
from starlette.testclient import TestClient

from agentarts.sdk.runtime import AgentArtsRuntimeApp, mount_managed_agent
from agentarts.sdk.utils.protocol_wire import frames

HEAD = {"Authorization": "Bearer local", "X-Hw-Agentarts-Session-Id": "session"}
CHAT = "/v1/chat/completions"
AI = "/openai/v1/chat/completions"
AG = "/ag-ui/agent"
MSG = {"role": "user", "content": "hi"}
RUN = {
    "threadId": "session",
    "runId": "r",
    "messages": [{"id": "x", **MSG}],
    "context": [],
    "state": {},
    "forwardedProps": {},
}


class Harness:
    async def start_chat(self, body, ctx):
        yield {"event": "chat.delta", "data": {"content": body["query"]}}
        yield {"event": "chat.final", "data": {}}

    async def start_playground(self, body, ctx, headers):
        yield {"event": "chat.final", "data": {"content": body["system_prompt"]}}

    async def answer_question(self, body, ctx):
        raise AssertionError

    def read_history(self, page, ctx):
        return {"messages": [MSG], "total_pages": 1}

    def interrupt(self, body, ctx):
        return {"ok": False, "request_id": ctx.request_id}

    def run_agui(self, body, ctx):
        self.received = body
        ctx.emit_text(f"{ctx.channel_id}/{ctx.user_id}")

    def openai_chat(self, body, ctx):
        self.received = body
        base = {"id": ctx.request_id, "created": 1, "model": "bound"}
        if not body.get("stream"):
            return {
                **base,
                "object": "chat.completion",
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": "ok"},
                        "finish_reason": "stop",
                    }
                ],
            }

        async def chunks():
            chunk = {**base, "object": "chat.completion.chunk"}
            for delta, reason in [
                ({"role": "assistant"}, None),
                ({"content": "ok"}, None),
                ({}, "stop"),
            ]:
                yield {**chunk, "choices": [{"index": 0, "delta": delta, "finish_reason": reason}]}
            yield {
                **chunk,
                "choices": [],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
            }

        return chunks()


@pytest.fixture
def client():
    app = AgentArtsRuntimeApp()
    harness = Harness()
    mount_managed_agent(
        app,
        harness,
        authenticate=lambda req: ("tenant", "alice"),
        bound_model="bound",
        reasoning_efforts=["low", "high"],
    )
    with TestClient(app, headers=HEAD) as http:
        yield http, harness


def test_all_routes(client):
    http, harness = client
    result = list(frames([http.post(CHAT, json={"query": "hi"}).content]))
    assert [e["event"] for e in result] == ["chat.delta", "chat.final"]
    for e in result:
        assert e["data"]["session_id"] == "session"
        assert e["data"]["request_id"] == result[0]["data"]["request_id"]
    assert (
        "debug"
        in http.post("/v1/chat/playground", json={"query": "hi", "system_prompt": "debug"}).text
    )
    assert not http.post("/v1/chat/interrupt").json()["ok"]
    history = list(frames([http.get("/v1/chat/history").content]))
    assert history[0]["data"]["message"] == MSG
    assert history[-1]["data"]["status"] == "done"
    body = {"messages": [MSG, MSG], "reasoning_effort": "high", "metadata": {"x": 1}}
    assert http.post(AI, json=body).json()["model"] == "bound"
    assert harness.received == body
    response = http.post(
        AG, json=RUN, headers={"X-Channel-Id": "webhook", "X-Hw-Agentgateway-User-Id": "bob"}
    )
    assert "webhook/bob" in response.text
    assert http.post(AG + "/stop", json={"threadId": "session", "runId": "r"}).status_code == 204


@pytest.mark.parametrize("stream", [False, True])
def test_null_reasoning_effort_omitted_before_dispatch(client, stream):
    http, harness = client
    expected = {"messages": [MSG], "stream": stream, "extra": {"reasoning_effort": None}}
    response = http.post(AI, json={**expected, "reasoning_effort": None})
    assert response.status_code == 200
    assert harness.received == expected


def test_none_reasoning_effort_still_checks_capabilities(client):
    http, harness = client
    response = http.post(AI, json={"messages": [MSG], "reasoning_effort": "none"})
    assert response.status_code == 400
    assert response.json()["error"]["param"] == "reasoning_effort"
    assert not hasattr(harness, "received")


def test_openai_harness_receives_stream_extensions(client):
    http, harness = client
    body = {
        "messages": [MSG],
        "stream": True,
        "stream_options": {"include_usage": True, "include_obfuscation": "custom"},
        "n": 2,
        "vendor_options": {"mode": "自定义", "values": [False, None, 3]},
    }
    response = http.post(AI, json=body)
    assert response.status_code == 200
    assert harness.received == body
    chunks = list(frames([response.content], openai=True))
    assert chunks[-2]["data"]["usage"]["total_tokens"] == 2
    assert chunks[-1] == {"done": True}


@pytest.mark.parametrize("option", [None, False, True])
def test_usage(client, option):
    http, _ = client
    body = {"messages": [MSG], "stream": True, "model": "agentarts"}
    if option is not None:
        body["stream_options"] = {"include_usage": option}
    stream = list(frames([http.post(AI, json=body).content], openai=True))
    assert stream.pop() == {"done": True}
    if option:
        last = stream.pop()["data"]
        assert last["choices"] == []
        assert last["usage"]["total_tokens"] == 2
        assert all(e["data"]["usage"] is None for e in stream)
    else:
        assert all("usage" not in e["data"] for e in stream)
    assert len(stream) == 3


@pytest.mark.parametrize(
    "field,value,param",
    [
        ("model", "other", "model"),
        ("model", " ", "model"),
        ("stream", 1, "stream"),
        ("messages", [{"role": "assistant", "content": "x"}], "messages[0].role"),
        ("reasoning_effort", "medium", "reasoning_effort"),
        ("reasoning_effort", "bogus", "reasoning_effort"),
        ("stream_options", {}, "stream_options"),
        ("agent_config", {}, "agent_config"),
    ],
)
def test_ai_before_dispatch(client, field, value, param):
    http, harness = client
    response = http.post(AI, json={"messages": [MSG], field: value})
    assert response.status_code == 400
    assert response.json()["error"]["param"] == param
    assert not hasattr(harness, "received")


@pytest.mark.parametrize("key", list(RUN))
def test_agui_required(client, key):
    http, _ = client
    assert http.post(AG, json={k: v for k, v in RUN.items() if k != key}).status_code == 400


@pytest.mark.parametrize(
    "extension",
    [
        {},
        {"tools": None},
        {"tools": []},
        {"tools": "custom"},
        {"tools": {"provider": {"options": [True, None, 3]}}},
        {"tools": [{"name": "x", "description": "d", "parameters": [], "extra": True}]},
        {"tools": [{"name": "n"}]},
        {"tools": [{"name": "x", "description": "d", "unknown": {"field": "kept"}}]},
    ],
)
def test_agui_tools_passthrough(client, extension):
    http, harness = client
    response = http.post(AG, json={**RUN, **extension})
    assert response.status_code == 200
    assert list(frames([response.content]))[-1]["data"]["type"] == "RUN_FINISHED"
    assert ("tools" in harness.received) == ("tools" in extension)
    assert harness.received.get("tools") == extension.get("tools")


@pytest.mark.parametrize(
    "file",
    [{}, {"filename": "report.pdf"}, {"file_data": "YQ=="}, {"file_id": "file-1"}],
)
def test_openai_file_fields_are_optional(client, file):
    http, harness = client
    body = {"messages": [{"role": "user", "content": [{"type": "file", "file": file}]}]}
    assert http.post(AI, json=body).status_code == 200
    assert harness.received == body


@pytest.mark.parametrize("file", [None, {"filename": 1}, {"file_id": False}, {"file_data": []}])
def test_openai_file_types_checked_before_dispatch(client, file):
    http, harness = client
    body = {"messages": [{"role": "user", "content": [{"type": "file", "file": file}]}]}
    assert http.post(AI, json=body).status_code == 400
    assert not hasattr(harness, "received")


@pytest.mark.parametrize(
    "value",
    ["https://example.invalid/a.png", "data:image/png;base64,YQ==", "  图片资源 01  "],
)
def test_image_url_preserved_for_harness(client, value):
    http, harness = client
    part = {"type": "image_url", "image_url": {"url": value, "detail": "auto"}}
    body = {"messages": [{"role": "user", "content": [part]}]}
    assert http.post(AI, json=body).status_code == 200
    assert harness.received == body


@pytest.mark.parametrize("image", [{}, {"url": None}, {"url": ""}, {"url": " \t\n　"}, {"url": 1}])
def test_image_url_requires_nonblank_string(client, image):
    http, harness = client
    part = {"type": "image_url", "image_url": image}
    body = {"messages": [{"role": "user", "content": [part]}]}
    response = http.post(AI, json=body)
    assert response.status_code == 400
    assert response.json()["error"]["param"] == "messages[0].content[0].image_url.url"
    assert not hasattr(harness, "received")


def test_agui_guards_and_default_channel(client):
    http, _ = client
    for patch in (
        {"messages": [{**MSG, "role": "assistant", "id": "a"}]},
        {"messages": [], "forwardedProps": {"agentcore": {"attach": {"afterSequence": 0}}}},
        {"forwardedProps": {"agentarts": {"attach": {"afterSequence": 1}}}},
    ):
        assert http.post(AG, json={**RUN, **patch}).status_code == 400
    assert http.post(AG, json=RUN, headers={"X-Channel-Id": "x" * 65}).status_code == 400
    assert "web/None" in http.post(AG, json=RUN).text
    assert (
        http.post(AG + "/stop", json=RUN, headers={"X-Hw-Agentarts-Session-Id": ""}).status_code
        == 400
    )


def test_mcp_limit(client):
    http, _ = client
    mcp = {
        "id": "f37216b9-43c2-42b1-8bc3-56e537fdc384",
        "name": "ab",
        "endpoint": "https://example.org",
    }
    for count, status in [(10, 200), (11, 400)]:
        body = {"query": "hi", "system_prompt": "ok", "tools": {"mcp_config": [mcp] * count}}
        assert http.post("/v1/chat/playground", json=body).status_code == status


@pytest.mark.parametrize(
    "method,path",
    [
        ("POST", CHAT),
        ("POST", "/v1/chat/playground"),
        ("POST", "/v1/chat/interrupt"),
        ("GET", "/v1/chat/history"),
        ("POST", AI),
        ("POST", AG),
        ("POST", AG + "/stop"),
    ],
)
def test_credentials_and_session(client, method, path):
    http, _ = client
    response = http.request(method, path, headers={"Authorization": ""})
    assert response.status_code == 401
    if path.startswith("/v1/"):
        assert response.json()["error_code"] == "AgentArts.03005001"
    elif path == AI:
        assert response.json()["error"]["type"] == "authentication_error"
    else:
        assert response.json()["error"]["code"] == "UNAUTHENTICATED"
    assert http.request(method, path, headers={"X-Hw-Agentarts-Session-Id": ""}).status_code == 400


def test_approval_validation_preserves_question(client):
    http, harness = client

    async def ask(body, ctx):
        yield {
            "event": "chat.ask_user_question",
            "data": {
                "request_id": "q",
                "source": "confirm_interrupt",
                "questions": [{"question": "OK?", "options": [{"label": "yes"}, {"label": "no"}]}],
            },
        }

    harness.start_chat = ask
    harness.answer_question = ask
    assert http.post(CHAT, json={"query": "ask"}).status_code == 200
    answer = {"request_id": "q", "source": "confirm_interrupt", "status": "answered"}
    for options in [["maybe"], ["yes", "no"], ["no", "no"]]:
        assert (
            http.post(CHAT, json={**answer, "answers": [{"selected_options": options}]}).status_code
            == 400
        )
    assert (
        http.post(CHAT, json={**answer, "answers": [{"selected_options": ["yes"]}]}).status_code
        == 200
    )


def test_agent_rejects_duplicate_or_partial_mount():
    app = AgentArtsRuntimeApp()
    with pytest.raises(ValueError, match="Missing Harness"):
        mount_managed_agent(app, object(), authenticate=lambda req: ("t", "u"))
    mount_managed_agent(app, Harness(), authenticate=lambda req: ("t", "u"))
    with pytest.raises(ValueError, match="already mounted"):
        mount_managed_agent(app, Harness(), authenticate=lambda req: ("t", "u"))


def test_agui_inline_source_without_mime_type(client):
    http, _ = client
    parts = [{"type": "image", "source": {"type": "data", "value": "YQ=="}}]
    body = {**RUN, "messages": [{"role": "user", "id": "m", "content": parts}]}
    assert http.post(AG, json=body).status_code == 200
