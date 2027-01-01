import json
from unittest.mock import Mock

import pytest

from agentarts.sdk.service import RuntimeClient, RuntimeProtocolError, RuntimeStreamError
from agentarts.sdk.service.http_client import RequestResult

CHAT = {"model": "fixture", "messages": [{"role": "user", "content": "hello"}]}
RUN = {
    "state": {},
    "tools": [],
    "context": [],
    "forwardedProps": {},
    "threadId": "T",
    "runId": "R",
    "messages": [{"id": "m", **CHAT["messages"][0]}],
}
CHUNK = {
    "object": "chat.completion.chunk",
    "id": "c",
    "choices": [{"index": 0, "delta": {"content": "中文"}, "finish_reason": "stop"}],
}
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
    data = {"object": "chat.completion", "id": "c", "choices": [{"message": {"content": "hi"}}]}
    client._data.return_value = RequestResult(True, 200, data=data)
    assert client.invoke_openai_chat("demo", "one", CHAT) == data
    assert client._data.call_args.kwargs["headers"]["Accept"] == "application/json"
    assert client._data.call_args.args[1] == "/agents/demo/invocations/openai/v1/chat/completions"
    with pytest.raises(ValueError):
        client.invoke_openai_chat("demo", "one", {"query": "legacy"})
    with pytest.raises(ValueError):
        client.invoke_openai_chat("demo", "../one", CHAT)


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
    assert next(client.invoke_agui("demo", "T", attach))["id"] == 3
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
