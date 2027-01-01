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


@pytest.mark.parametrize(
    "field,value",
    [
        ("temperature", 3),
        ("top_p", -1),
        ("max_tokens", "auto"),
        ("max_completion_tokens", True),
        ("frequency_penalty", 4),
        ("presence_penalty", -4),
        ("store", "provider-default"),
        ("logprobs", 5),
        ("response_format", {"type": "custom"}),
        ("stop", ["a", "b", "c", "d", "e"]),
        ("n", 0),
    ],
)
def test_undeclared_options_reach_adapter_unchanged(chat, field, value):
    client, adapter = chat
    body = {**REQUEST, field: value}
    response = client.post(PATH, json=body)
    assert response.status_code == 200
    assert adapter.last[0] == body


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


@pytest.mark.parametrize(
    "field,value",
    [
        ("tools", [{"type": "function", "function": {"name": "weather"}}]),
        ("tool_choice", "auto"),
        ("tool_choice", "none"),
        ("parallel_tool_calls", False),
        ("functions", [{"name": "weather"}]),
        ("function_call", "auto"),
    ],
)
def test_client_tool_parameters_rejected_before_dispatch(chat, field, value):
    client, adapter = chat
    res = client.post(PATH, json={**REQUEST, field: value})
    assert res.status_code == 400
    error = res.json()["error"]
    assert error["code"] == "unsupported_parameter"
    assert error["param"] == field
    assert not hasattr(adapter, "last")


@pytest.mark.parametrize(
    "extra",
    [
        {},
        {"usage": None},
        {"usage": {"prompt_tokens": 2, "completion_tokens": 0, "total_tokens": 2}},
    ],
    ids=["missing", "null", "counts"],
)
def test_non_streaming_usage(chat, extra):
    client, adapter = chat
    source = {}

    def answer(body, ctx):
        source.update(completion(ctx), **extra)
        return source

    adapter.start_chat = answer
    response = client.post(PATH, json=REQUEST)
    assert response.status_code == 200
    assert ("usage" in source) == ("usage" in extra)
    assert source.get("usage") == extra.get("usage")
    expected = dict(source)
    if extra.get("usage") is None:
        expected.pop("usage", None)
    assert response.json() == expected


def test_only_final_answer_leaves_harness(chat):
    client, adapter = chat

    def answer(body, ctx):
        result = completion(ctx)
        # A provider SDK may serialize unused optional fields as null.
        result["choices"][0]["message"].update(tool_calls=None, function_call=None)
        return result

    adapter.start_chat = answer
    response = client.post(PATH, json=REQUEST)
    assert response.status_code == 200
    assert response.json()["choices"] == [
        {"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": "hi"}}
    ]


@pytest.mark.parametrize(
    "reason,fields",
    [
        (
            "stop",
            {
                "tool_calls": [
                    {
                        "id": "c",
                        "type": "function",
                        "function": {"name": "private", "arguments": "{}"},
                    }
                ]
            },
        ),
        ("stop", {"function_call": {"name": "private", "arguments": "{}"}}),
        ("tool_calls", {}),
        ("length", {}),
        ("content_filter", {}),
    ],
)
def test_bad_completion_is_private(chat, reason, fields):
    client, adapter = chat

    def answer(body, ctx):
        result = completion(ctx)
        choice = result["choices"][0]
        choice["finish_reason"] = reason
        choice["message"].update(fields)
        return result

    adapter.start_chat = answer
    response = client.post(PATH, json=REQUEST)
    assert response.status_code == 500
    assert "private" not in response.text


@pytest.mark.parametrize(
    "patch",
    [
        {"query": "legacy"},
        {"messages": []},
        {"messages": [{"role": "bad", "content": "x"}]},
        {"messages": [{"role": "tool", "content": "x"}]},
        {"stream": "yes"},
        {"stream_options": {}},
        {"stream": True, "stream_options": {"include_usage": "yes"}},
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


@pytest.mark.parametrize(
    "delta,reason",
    [
        ({"tool_calls": [{"index": 0, "function": {"arguments": "private"}}]}, None),
        ({"function_call": {"arguments": "private"}}, None),
        ({}, "tool_calls"),
    ],
)
def test_client_tool_chunks_are_not_forwarded(chat, delta, reason):
    client, adapter = chat

    async def output(body, ctx):
        frame = {**completion(ctx), "object": "chat.completion.chunk"}
        yield {
            **frame,
            "choices": [
                {
                    "index": 0,
                    "delta": {"role": "assistant", "tool_calls": None},
                    "finish_reason": None,
                }
            ],
        }
        yield {**frame, "choices": [{"index": 0, "delta": delta, "finish_reason": reason}]}

    adapter.start_chat = output
    res = client.post(PATH, json={**REQUEST, "stream": True})
    assert res.status_code == 200
    assert "private" not in res.text
    assert "tool_calls" not in res.text
    assert "[DONE]" not in res.text
    assert '"error":' in res.text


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


def test_requested_usage_unavailable_still_finishes(chat):
    client, adapter = chat

    async def output(body, ctx):
        base = {**completion(ctx), "object": "chat.completion.chunk"}
        yield {
            **base,
            "choices": [
                {"index": 0, "delta": {"role": "assistant", "content": "hi"}, "finish_reason": None}
            ],
        }
        yield {**base, "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]}

    adapter.start_chat = output
    response = client.post(
        PATH, json={**REQUEST, "stream": True, "stream_options": {"include_usage": True}}
    )
    assert response.status_code == 200
    frames = response.text.strip().split("\n\n")
    assert frames.pop() == "data: [DONE]"
    chunks = [json.loads(line.removeprefix("data: ")) for line in frames]
    assert len(chunks) == 2
    assert chunks[0]["choices"][0]["delta"]["content"] == "hi"
    assert chunks[-1]["choices"][0]["finish_reason"] == "stop"
    assert all(row["usage"] is None for row in chunks)


@pytest.mark.parametrize(
    "patch",
    [
        {"id": "other"},
        {"created": 100},
        {"model": "other"},
        {"choices": []},
        {"choices": [{"index": 0, "delta": {}, "finish_reason": None}]},
        {"usage": {"total_tokens": -1}},
    ],
)
def test_incomplete_or_invalid_stream_does_not_signal_success(chat, patch):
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
