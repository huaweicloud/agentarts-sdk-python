import pytest

from agentarts.sdk.utils.protocol_wire import check_event, check_input


def test_invalid_parts_and_roles_are_not_silently_discarded():
    body = {
        "threadId": "t",
        "runId": "r",
        "state": {},
        "tools": [],
        "context": [],
        "forwardedProps": {"open": 1},
    }
    msg = {"id": "x", "role": "user", "content": [{"type": "text", "text": "hello"}]}
    for messages in ([msg, {"role": "future"}], [{**msg, "content": [{"type": "future"}]}]):
        with pytest.raises(ValueError):
            check_input({**body, "messages": messages})
    check_input({**body, "messages": [msg]})


def test_bounded_content_details():
    body = {
        "threadId": "t",
        "runId": "r",
        "messages": [{"role": "user", "id": "x", "content": ["private"]}] * 12,
        "state": {},
        "forwardedProps": {},
        "tools": [],
        "context": [],
    }
    with pytest.raises(ValueError) as error:
        check_input(body)
    assert len(error.value.detail) == 8
    assert error.value.detail[0] == {
        "path": ["messages", 0, "content", 0],
        "message": "Invalid input",
        "code": "invalid_union",
    }
    assert "private" not in str(error.value.detail)


@pytest.mark.parametrize(
    "field,value",
    [
        ("messages", [{"role": "user", "id": "x", "content": 123}]),
        ("tools", [{"name": "n"}]),
        ("context", [{}]),
        ("threadId", "x\\n".replace("\\n", "\n")),
        ("resume", [{}]),
    ],
)
def test_malformed_input(field, value):
    with pytest.raises(ValueError):
        check_input(
            {
                "threadId": "t",
                "runId": "r",
                "messages": [],
                "state": {},
                "forwardedProps": {},
                "tools": [],
                "context": [],
                field: value,
            }
        )


@pytest.mark.parametrize(
    "event",
    [
        {"type": "UNKNOWN"},
        {"type": "REASONING_START"},
        {"type": "ACTIVITY_DELTA"},
        {"type": "SUBAGENT_STARTED"},
        {"type": "RUN_ERROR", "message": "x", "usage": "wrong"},
    ],
)
def test_event_fields(event):
    with pytest.raises(ValueError):
        check_event(event)
