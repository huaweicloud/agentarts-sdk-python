import json
from unittest.mock import Mock

import pytest

from agentarts.sdk.service import RuntimeClient, RuntimeProtocolError, RuntimeStreamError
from agentarts.sdk.service.http_client import RequestResult

CHAT = {"model": "fixture", "messages": [{"role": "user", "content": "hello"}]}
RUN = {
    "state": {},
    "context": [],
    "forwardedProps": {},
    "threadId": "T",
    "runId": "R",
    "messages": [{"id": "m", **CHAT["messages"][0]}],
}
IDENTITY = {"id": "c", "model": "fixture", "created": 1800000000}
ANSWER = {
    **IDENTITY,
    "object": "chat.completion",
    "choices": [
        {"message": {"role": "assistant", "content": "hi"}, "finish_reason": "stop", "index": 0}
    ],
}
CHUNK = {
    **IDENTITY,
    "object": "chat.completion.chunk",
    "choices": [
        {"index": 0, "delta": {"role": "assistant", "content": "中文"}, "finish_reason": "stop"}
    ],
}
START = {**CHUNK, "choices": [{**CHUNK["choices"][0], "finish_reason": None}]}
STOP = {**CHUNK, "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]}
USAGE = {"prompt_tokens": 3, "completion_tokens": 2, "total_tokens": 5}
STATS = {**CHUNK, "choices": [], "usage": USAGE}
DONE = "data: [DONE]\r\n\r\n"


@pytest.fixture
def client():
    sdk = RuntimeClient(
        data_endpoint="https://local.test",
        control_endpoint="https://local.test",
        access_token="fixture",
    )
    sdk._data = Mock()
    return sdk


def stream(client, content):
    raw = Mock()
    raw.iter_content.return_value = (bytes([x]) for x in content.encode())
    client._data.return_value = RequestResult(
        True,
        200,
        streaming=True,
        _raw_response=raw,
        headers={"content-type": "text/event-stream; charset=utf-8"},
    )
    return raw


def test_chat_json_and_guards(client):
    data = {**ANSWER, "usage": USAGE, "vendor": {"custom": True}}
    client._data.return_value = RequestResult(True, 200, data=data)
    assert client.invoke_openai_chat("demo", "one", CHAT) == data
    assert client._data.call_args.kwargs["headers"]["Accept"] == "application/json"
    assert client._data.call_args.args[1] == "/agents/demo/invocations/openai/v1/chat/completions"
    with pytest.raises(ValueError):
        client.invoke_openai_chat("demo", "one", {"query": "legacy"})
    with pytest.raises(ValueError):
        client.invoke_openai_chat("demo", "../one", CHAT)


@pytest.mark.parametrize(
    "field",
    [
        "id",
        "object",
        "created",
        "model",
        "choices",
        "index",
        "finish_reason",
        "message",
        "role",
        "content",
    ],
)
def test_openai_missing_required_json_field(client, field):
    data = json.loads(json.dumps(ANSWER))
    choice = data["choices"][0]
    target = data if field in data else choice if field in choice else choice["message"]
    del target[field]
    client._data.return_value = RequestResult(True, 200, data=data)
    with pytest.raises(RuntimeProtocolError):
        client.invoke_openai_chat("demo", "one", CHAT)


@pytest.mark.parametrize(
    "changes",
    [
        {"created": True},
        {"created": 2**63},
        {"choices": [{**ANSWER["choices"][0], "index": False}]},
        {"choices": [{**ANSWER["choices"][0], "message": {"role": "user", "content": "hi"}}]},
        {"choices": [{**ANSWER["choices"][0], "message": {"role": "assistant", "content": None}}]},
        {
            "choices": [
                {
                    **ANSWER["choices"][0],
                    "message": {"role": "assistant", "content": "hi", "extra": 1},
                }
            ]
        },
        {"usage": None},
        {"usage": {"total_tokens": 5}},
        {"usage": {**USAGE, "prompt_tokens": False}},
        {"usage": {**USAGE, "completion_tokens_details": {"reasoning_tokens": "2"}}},
    ],
)
def test_openai_invalid_json_response(client, changes):
    client._data.return_value = RequestResult(True, 200, data={**ANSWER, **changes})
    with pytest.raises(RuntimeProtocolError):
        client.invoke_openai_chat("demo", "one", CHAT)


def openai_stream(client, rows, *, usage=False):
    raw = stream(client, "".join("data: " + json.dumps(row) + "\n\n" for row in rows) + DONE)
    body = {**CHAT, "stream": True, "stream_options": {"include_usage": usage}}
    return raw, client.invoke_openai_chat("demo", "one", body)


@pytest.mark.parametrize("rows", [[], [START]])
def test_openai_done_requires_stop(client, rows):
    raw, result = openai_stream(client, rows)
    with pytest.raises(RuntimeStreamError, match="stop"):
        list(result)
    raw.close.assert_called_once()


@pytest.mark.parametrize(
    ("rows", "usage"),
    [
        ([STOP], False),
        (
            [
                {
                    **START,
                    "choices": [
                        {
                            "index": 0,
                            "delta": {"role": "assistant", "extra": 1},
                            "finish_reason": None,
                        }
                    ],
                },
                STOP,
            ],
            False,
        ),
        ([{**START, "created": None}, STOP], False),
        ([START, {**STOP, "id": "different"}], False),
        ([START, {**STOP, "model": "different"}], False),
        ([START, {**STOP, "created": 123}], False),
        ([START, {**STOP, "choices": [{**STOP["choices"][0], "index": 1}]}], False),
        ([START, {**STOP, "choices": [{"index": 0, "delta": {}}]}], False),
        ([START, {**STOP, "choices": [*STOP["choices"], *STOP["choices"]]}], False),
        ([START, STOP, STOP], False),
        ([START, STOP, START], False),
        ([START, STATS, STOP], True),
        ([START, STOP, STATS, STATS], True),
        ([START, STOP, STATS], False),
        ([{**START, "usage": None}, STOP], False),
        ([START, STOP, {**STATS, "usage": None}], True),
        ([START, STOP, {**STATS, "usage": {**USAGE, "prompt_tokens_details": []}}], True),
        ([START, STOP, {**STATS, "model": "different"}], True),
    ],
)
def test_openai_invalid_stream_response(client, rows, usage):
    raw, result = openai_stream(client, rows, usage=usage)
    with pytest.raises(RuntimeProtocolError):
        list(result)
    raw.close.assert_called_once()


@pytest.mark.parametrize("stats", [[], [STATS]])
def test_openai_stream_optional_usage_and_extensions(client, stats):
    rows = [
        {**START, "usage": None, "vendor": {"extra": [True, 1]}},
        {**START, "choices": [{"index": 0, "delta": {"content": "!"}, "finish_reason": None}]},
        {**STOP, "usage": None},
        *stats,
    ]
    raw, result = openai_stream(client, rows, usage=True)
    assert list(result) == rows
    raw.close.assert_called_once()


def test_openai_error_after_partial_answer(client):
    raw, result = openai_stream(client, [START, {"error": {"message": "server failed"}}])
    assert next(result) == START
    with pytest.raises(RuntimeStreamError, match="Chat completion failed"):
        next(result)
    raw.close.assert_called_once()


def test_openai_sse(client):
    raw = stream(
        client, ": ping\r\ndata: " + json.dumps(CHUNK, ensure_ascii=False) + "\r\n\r\n" + DONE
    )
    with client.invoke_openai_chat("demo", "one", {**CHAT, "stream": True}) as result:
        assert list(result) == [CHUNK]
    assert raw.close.called


def test_truncation(client):
    raw = stream(client, "data: " + json.dumps(CHUNK) + "\n\n")
    with pytest.raises(RuntimeStreamError):
        list(client.invoke_openai_chat("demo", "one", {**CHAT, "stream": True}))
    assert raw.close.called


@pytest.mark.parametrize("prefix", ["", "id: 0\n"])
def test_agui_accepts_initial_run_error_without_code(client, prefix):
    error = {"type": "RUN_ERROR", "message": "No agent available"}
    raw = stream(client, prefix + "data: " + json.dumps(error) + "\n\n")
    with client.invoke_agui("demo", "T", RUN) as result:
        assert [row["data"] for row in result] == [error]
    assert raw.close.called


def test_agui_rejects_non_string_error_code(client):
    error = {"type": "RUN_ERROR", "message": "failed", "code": 500}
    stream(
        client,
        'id: 0\ndata: {"type":"RUN_STARTED","threadId":"T","runId":"R"}\n\n'
        "id: 1\ndata: " + json.dumps(error) + "\n\n",
    )
    with client.invoke_agui("demo", "T", RUN) as result:
        next(result)
        with pytest.raises(RuntimeProtocolError):
            next(result)


@pytest.mark.parametrize("late_error", [False, True])
def test_agui_late_error_overrides_finish(client, late_error):
    rows = [
        {"type": "RUN_STARTED", "threadId": "T", "runId": "R"},
        {"type": "RUN_FINISHED", "threadId": "T", "runId": "R", "outcome": {"type": "success"}},
    ]
    if late_error:
        rows.append({"type": "RUN_ERROR", "message": "flush failed"})
    raw = stream(
        client, "".join(f"id: {i}\ndata: {json.dumps(row)}\n\n" for i, row in enumerate(rows))
    )
    result = list(client.invoke_agui("demo", "T", RUN))
    assert [row["data"] for row in result] == rows
    assert raw.close.called


@pytest.mark.parametrize("extension", [{}, {"tools": None}, {"tools": {"custom": [True, 1]}}])
def test_agui_client_tools_passthrough(client, extension):
    body = {**RUN, **extension}
    stream(client, 'data: {"type":"RUN_ERROR","message":"error"}\n\n')
    with client.invoke_agui("demo", "T", body):
        assert json.loads(client._data.call_args.kwargs["data"]) == body


@pytest.mark.parametrize("effort", [None, "none", "high"])
def test_client_normalizes_reasoning_effort_without_mutation(client, effort):
    original = {**CHAT, "reasoning_effort": effort}
    body = original.copy()
    client._data.return_value = RequestResult(True, 200, data=ANSWER)
    assert client.invoke_openai_chat("demo", "one", body) == ANSWER
    expected = CHAT if effort is None else original
    assert json.loads(client._data.call_args.kwargs["data"]) == expected
    assert body == original


def test_openai_client_file_fields_are_optional(client):
    part = {"type": "file", "file": {"filename": "report.pdf"}}
    body = {"messages": [{"role": "user", "content": [part]}]}
    client._data.return_value = RequestResult(True, 200, data=ANSWER)
    assert client.invoke_openai_chat("demo", "one", body) == ANSWER
    assert json.loads(client._data.call_args.kwargs["data"]) == body


def test_openai_client_image_url_passthrough(client):
    part = {"type": "image_url", "image_url": {"url": "  资源 01  "}}
    body = {"messages": [{"role": "user", "content": [part]}]}
    client._data.return_value = RequestResult(True, 200, data=ANSWER)
    assert client.invoke_openai_chat("demo", "one", body) == ANSWER
    assert json.loads(client._data.call_args.kwargs["data"]) == body


@pytest.mark.parametrize("value", [None, "", "\t ", False, []])
def test_openai_client_rejects_invalid_image_url(client, value):
    part = {"type": "image_url", "image_url": {"url": value}}
    body = {"messages": [{"role": "user", "content": [part]}]}
    with pytest.raises(ValueError, match=r"image_url\.url"):
        client.invoke_openai_chat("demo", "one", body)
    client._data.assert_not_called()


def test_agui_and_stop(client):
    raw = stream(
        client,
        'id: 0\ndata: {"type":"RUN_STARTED","threadId":"T","runId":"R"}\n\nid: 1\ndata: {"type":"RUN_ERROR","code":"RUN_CANCELLED","message":"cancelled"}\n\n',
    )
    events = list(client.invoke_agui("demo", "T", RUN))
    assert events[-1]["id"] == 1
    assert events[-1]["data"]["code"] == "RUN_CANCELLED"
    assert raw.close.called
    assert client._data.call_args.args[1].endswith("/ag-ui/agent")
    assert client._data.call_args.kwargs["headers"]["x-hw-agentarts-session-id"] == "T"
    client._data.return_value = RequestResult(True, 204)
    assert client.stop_agui("demo", "T", {"threadId": "T", "runId": "R"}) is None
    assert client._data.call_args.args[1].endswith("/ag-ui/agent/stop")


def test_agui_protocol_version_is_forwarded_but_event_type_is_checked(client):
    body = {**RUN, "protocolVersion": "2.0"}
    event = {"type": "RUN_STARTED", "threadId": "T", "runId": "R", "protocolVersion": 2}
    raw = stream(client, "id: 0\ndata: " + json.dumps(event) + "\n\n")
    with client.invoke_agui("demo", "T", body) as result:
        assert json.loads(client._data.call_args.kwargs["data"]) == body
        with pytest.raises(RuntimeProtocolError):
            next(result)
    assert raw.close.called


def test_agui_attach_and_validation(client):
    attach = {
        **RUN,
        "messages": [],
        "forwardedProps": {"agentarts": {"attach": {"afterSequence": 2}}},
    }
    stream(
        client,
        'id: 3\ndata: {"type":"RUN_FINISHED","threadId":"T","runId":"R","outcome":{"type":"success"}}\n\n',
    )
    with client.invoke_agui("demo", "T", attach) as result:
        assert next(result)["id"] == 3
    raw = stream(
        client,
        'id: 3\ndata: {"type":"RUN_FINISHED","threadId":"T","runId":"R","outcome":{"type":"interrupt","interrupts":[{}]}}\n\n',
    )
    with pytest.raises(RuntimeProtocolError):
        next(client.invoke_agui("demo", "T", attach))
    assert raw.close.called


def test_agui_session_must_match_body(client):
    with pytest.raises(ValueError, match="must match"):
        client.invoke_agui("demo", "different", RUN)
    client._data.assert_not_called()


def test_agui_rejects_invalid_media(client):
    raw = stream(client, "")
    client._data.return_value.headers = {"content-type": "text/event-stream-invalid"}
    with pytest.raises(RuntimeProtocolError, match="Expected text/event-stream"):
        client.invoke_agui("demo", "T", RUN)
    raw.close.assert_called_once()


def test_uses_agent_name_and_session(client):
    with pytest.raises(ValueError, match="session"):
        client.invoke_openai_chat("demo", None, CHAT)
    with pytest.raises(ValueError, match="agent"):
        client.invoke_chat("../other", "s", {"query": "hi"})
    with pytest.raises(ValueError, match="channel"):
        client.stop_agui("demo", "T", RUN, channel_id="x" * 65)
    with pytest.raises(ValueError, match="intent"):
        client.invoke_chat_interrupt("demo", "s", {"intent": "halt"})
    client._data.assert_not_called()
    client._data.return_value = RequestResult(True, 204)
    client.stop_agui(agent_name="demo", session_id="T", body=RUN, channel_id="web")
    assert client._data.call_args.kwargs["headers"]["X-Channel-Id"] == "web"
    assert client._data.call_args.args[1] == "/agents/demo/invocations/ag-ui/agent/stop"


def test_openai_client_forwards_undeclared_options(client):
    body = {
        **CHAT,
        "stream": True,
        "stream_options": {"include_obfuscation": "auto"},
        "temperature": 3,
        "n": 2,
        "vendor": {"values": [None, False, "中文"]},
    }
    stream(client, "data: " + json.dumps(CHUNK) + "\n\n" + DONE)
    with client.invoke_openai_chat("demo", "one", body) as result:
        assert list(result) == [CHUNK]
    assert json.loads(client._data.call_args.kwargs["data"]) == body


def test_openai_client_tool_parameters_blocked_locally(client):
    with pytest.raises(ValueError, match="tool_choice"):
        client.invoke_openai_chat("demo", "one", {**CHAT, "tool_choice": "auto"})
    client._data.assert_not_called()


def test_openai_client_rejects_external_tool_calls(client):
    choice = {
        "index": 0,
        "finish_reason": "tool_calls",
        "message": {"role": "assistant", "content": None, "tool_calls": [{}]},
    }
    client._data.return_value = RequestResult(True, 200, data={**ANSWER, "choices": [choice]})
    with pytest.raises(RuntimeProtocolError):
        client.invoke_openai_chat("demo", "one", CHAT)
    chunk = {
        **CHUNK,
        "choices": [{"index": 0, "finish_reason": None, "delta": {"tool_calls": [{}]}}],
    }
    raw = stream(client, "data: " + json.dumps(chunk) + "\n\n" + DONE)
    with pytest.raises(RuntimeProtocolError):
        next(client.invoke_openai_chat("demo", "one", {**CHAT, "stream": True}))
    assert raw.close.called
