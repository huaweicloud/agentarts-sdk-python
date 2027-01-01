"""HTTP contract tests for the independent OpenAI Chat Completions route."""

import json

import pytest
from starlette.testclient import TestClient

from agentarts.sdk.runtime import AgentArtsRuntimeApp, mount_openai_chat_http

PATH = "/openai/v1/chat/completions"
REQUEST = {"model": "orders", "messages": [{"role": "user", "content": "hello"}]}
HEAD = {"Authorization": "Bearer test", "X-Hw-Agentarts-Session-Id": "one"}


def completion(ctx):
    return {
        "id": ctx.request_id,
        "created": 123,
        "model": "orders",
        "object": "chat.completion",
        "choices": [
            {"index": 0, "message": {"role": "assistant", "content": "hi"}, "finish_reason": "stop"}
        ],
    }


class Adapter:
    def start_chat(self, body, ctx):
        self.last = (body, ctx)
        if not body.get("stream"):
            return completion(ctx)

        async def events():
            frame = {**completion(ctx), "object": "chat.completion.chunk"}
            for delta, finish in [
                ({"role": "assistant"}, None),
                ({"content": "hello"}, None),
                ({}, "stop"),
            ]:
                yield {**frame, "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}
            if body.get("stream_options", {}).get("include_usage"):
                yield {
                    **frame,
                    "choices": [],
                    "usage": {"prompt_tokens": 2, "completion_tokens": 1, "total_tokens": 3},
                }

        return events()


@pytest.fixture
def chat():
    app = AgentArtsRuntimeApp()
    adapter = Adapter()
    mount_openai_chat_http(
        app,
        adapter,
        bound_model="orders",
        authenticate=lambda req: (
            ("tenant", "user")
            if req.headers.get("authorization") == HEAD["Authorization"]
            else None
        ),
    )
    with TestClient(app, headers=HEAD) as client:
        yield client, adapter


def test_direct_json_multimodal_and_passthrough(chat):
    client, adapter = chat
    body = {
        **REQUEST,
        "messages": [
            {"role": "user", "content": "hello"},
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": "hi"},
                    {"type": "image_url", "image_url": {"url": "https://example.org/x"}},
                ],
            },
        ],
        "temperature": 0.0,
        "top_p": 0.9,
        "max_completion_tokens": 10,
        "metadata": {"k": "v"},
        "response_format": {"type": "json_object"},
    }
    response = client.post(PATH, json=body)
    assert response.status_code == 200
    saved, ctx = adapter.last
    assert ctx.session_id == "one"
    assert saved == body
    assert response.json() == completion(ctx)
    assert not ctx.cancelled.is_set()
    assert client.get("/v1/models").status_code == 404


def test_stream_including_usage(chat):
    client, adapter = chat
    response = client.post(
        PATH, json={**REQUEST, "stream": True, "stream_options": {"include_usage": True}}
    )
    assert response.headers["content-type"].startswith("text/event-stream")
    frames = response.text.strip().split("\n\n")
    assert frames.pop() == "data: [DONE]"
    chunks = [json.loads(line.removeprefix("data: ")) for line in frames]
    assert chunks[-1]["usage"]["total_tokens"] == 3
    assert chunks[-1]["choices"] == []
    assert chunks[-2]["choices"][0]["finish_reason"] == "stop"
    assert not adapter.last[1].cancelled.is_set()


def test_tool_calls(chat):
    client, adapter = chat
    tool = {"type": "function", "function": {"name": "weather", "arguments": "{}"}, "id": "call_a"}
    request = {
        **REQUEST,
        "tools": [{"type": "function", "function": {"name": "weather"}}],
        "tool_choice": "auto",
    }

    def answer(body, ctx):
        response = completion(ctx)
        response["choices"][0].update(
            message={"role": "assistant", "content": None, "tool_calls": [tool]},
            finish_reason="tool_calls",
        )
        return response

    adapter.start_chat = answer
    message = client.post(PATH, json=request).json()["choices"][0]["message"]
    assert message["tool_calls"] == [tool]
    followup = [
        *REQUEST["messages"],
        message,
        {"role": "tool", "tool_call_id": "call_a", "content": "fine"},
    ]
    assert client.post(PATH, json={**REQUEST, "messages": followup}).status_code == 400


@pytest.mark.parametrize(
    "patch",
    [
        {"query": "legacy"},
        {"messages": []},
        {"messages": [{"role": "bad", "content": "x"}]},
        {"messages": [{"role": "tool", "content": "x"}]},
        {"stream": "yes"},
        {"temperature": 3},
        {"top_p": -1},
        {"max_completion_tokens": True},
        {"stream_options": {}},
        {"n": 0},
        {"model": None},
        {"tools": [{}]},
        {"tool_choice": {"type": "function", "function": {}}},
        {"tool_choice": {"type": "custom", "custom": {"name": ""}}},
        {"tool_choice": {"type": "allowed_tools", "allowed_tools": {}}},
        {"tool_choice": {"type": "allowed_tools", "allowed_tools": {"mode": "bogus", "tools": []}}},
        {
            "tool_choice": {
                "type": "allowed_tools",
                "allowed_tools": {"mode": "auto", "tools": [42]},
            }
        },
        {"agent_config": {}},
    ],
)
def test_invalid_request(chat, patch):
    client, adapter = chat
    res = client.post(PATH, json={**REQUEST, **patch})
    assert res.status_code == 400
    assert res.json()["error"]["type"] == "invalid_request_error"
    assert not hasattr(adapter, "last")


def test_tool_call_chunks(chat):
    client, adapter = chat

    async def output(body, ctx):
        for i, arguments in enumerate(['{"arg":', '"value"}']):
            tool = {"index": 0, "function": {"arguments": arguments}}
            if not i:
                tool.update(id="call_1", type="function")
                tool["function"]["name"] = "demo"
            choice = {
                "index": 0,
                "delta": {"role": "assistant", "tool_calls": [tool]},
                "finish_reason": "tool_calls" if i else None,
            }
            yield {**completion(ctx), "object": "chat.completion.chunk", "choices": [choice]}

    adapter.start_chat = output
    result = client.post(PATH, json={**REQUEST, "stream": True})
    chunks = result.text.strip().split("\n\n")
    assert chunks.pop() == "data: [DONE]"
    choices = [json.loads(line[6:])["choices"][0] for line in chunks]
    assert choices[-1]["finish_reason"] == "tool_calls"
    arguments = "".join(c["delta"]["tool_calls"][0]["function"]["arguments"] for c in choices)
    assert json.loads(arguments) == {"arg": "value"}


def test_bad_delta_is_private(chat):
    client, adapter = chat

    async def output(body, ctx):
        yield {
            **completion(ctx),
            "object": "chat.completion.chunk",
            "choices": [
                {
                    "index": 0,
                    "delta": {"tool_calls": "private-value"},
                    "finish_reason": "tool_calls",
                }
            ],
        }

    adapter.start_chat = output
    result = client.post(PATH, json={**REQUEST, "stream": True})
    assert result.status_code == 500
    assert "private-value" not in result.text


def test_gateway_still_authenticates_and_requires_session():
    app = AgentArtsRuntimeApp()
    adapter = Adapter()
    mount_openai_chat_http(
        app,
        adapter,
        trusted_gateway=True,
        bound_model="orders",
        authenticate=lambda req: ("t", "s") if req.headers.get("x-demo-token") == "ok" else None,
    )
    with TestClient(app) as client:
        assert client.post(PATH, json=REQUEST).status_code == 401
        assert client.post(PATH, json=REQUEST, headers={"x-demo-token": "ok"}).status_code == 400
        assert (
            client.post(
                PATH, json=REQUEST, headers={"x-demo-token": "ok", "X-Hw-Agentarts-Session-Id": "s"}
            ).status_code
            == 200
        )
        assert adapter.last[1].principal == ("t", "s")


def test_legacy_body_and_invalid_token_are_rejected(chat):
    client, _ = chat
    assert client.post(PATH, json={"query": "old"}).status_code == 400
    assert (
        client.post(PATH, json=REQUEST, headers={"Authorization": "Bearer invalid"}).status_code
        == 401
    )


def test_explicit_public_adapter_error(chat):
    from agentarts.sdk.runtime import OpenAIChatError

    client, adapter = chat

    def unavailable(body, ctx):
        raise OpenAIChatError(404, "model_not_found", "Model is not available.", "model")

    adapter.start_chat = unavailable
    response = client.post(PATH, json=REQUEST)
    assert response.status_code == 404
    assert response.json()["error"] == {
        "code": "model_not_found",
        "type": "invalid_request_error",
        "message": "Model is not available.",
        "param": "model",
    }


@pytest.mark.parametrize(
    "status,kind",
    [
        (403, "permission_error"),
        (408, "timeout_error"),
        (429, "rate_limit_error"),
        (503, "server_error"),
    ],
)
def test_public_status(chat, status, kind):
    from agentarts.sdk.runtime import OpenAIChatError

    client, adapter = chat

    def fail(body, ctx):
        raise OpenAIChatError(status)

    adapter.start_chat = fail
    response = client.post(PATH, json=REQUEST)
    assert response.status_code == status
    assert response.json()["error"]["type"] == kind


@pytest.mark.parametrize(
    "patch", [{"id": "other"}, {"created": 100}, {"model": "other"}, {"choices": []}, {}]
)
def test_broken_or_missing_usage_does_not_signal_success(chat, patch):
    client, adapter = chat

    async def output(body, ctx):
        base = {**completion(ctx), "object": "chat.completion.chunk"}
        yield {
            **base,
            "choices": [{"index": 0, "delta": {"role": "assistant"}, "finish_reason": None}],
        }
        yield {**base, "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}], **patch}

    adapter.start_chat = output
    response = client.post(
        PATH, json={**REQUEST, "stream": True, "stream_options": {"include_usage": True}}
    )
    assert response.status_code == 200
    assert "[DONE]" not in response.text
    assert '"finish_reason":"stop"' not in response.text
    assert '"error":' in response.text
