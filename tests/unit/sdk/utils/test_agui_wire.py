import pytest

from agentarts.sdk.utils.protocol_wire import check_event, check_input


@pytest.mark.parametrize("field,limit", [("threadId", 64), ("runId", 128), ("parentRunId", 128)])
def test_run_identifier_limits(field, limit):
    for size in (0, 1, limit, limit + 1):
        ids = {"threadId": "t", "runId": "r", field: "a" * size}
        event = {"type": "RUN_STARTED", **ids}
        body = {
            **ids,
            "messages": [{"id": "m", "role": "user", "content": "hello"}],
            "tools": [],
            "context": [],
            "state": {},
            "forwardedProps": {},
        }
        if 1 <= size <= limit:
            check_input(body)
            check_event(event)
        else:
            with pytest.raises(ValueError):
                check_input(body)
            with pytest.raises(ValueError):
                check_event(event)


@pytest.mark.parametrize("size", [0, 1, 128, 129])
def test_interrupt_identifier_limits(size):
    ids = {"threadId": "t", "runId": "r"}
    ident = "q" * size
    event = {
        "type": "RUN_FINISHED",
        **ids,
        "outcome": {"type": "interrupt", "interrupts": [{"id": ident, "reason": "approval"}]},
    }
    body = {
        **ids,
        "runId": "second",
        "messages": [],
        "tools": [],
        "context": [],
        "state": {},
        "forwardedProps": {},
        "resume": [{"interruptId": ident, "status": "resolved"}],
    }
    if 1 <= size <= 128:
        check_input(body)
        check_event(event)
    else:
        with pytest.raises(ValueError):
            check_event(event)
        with pytest.raises(ValueError) as exc:
            check_input(body)
        assert exc.value.detail[0]["path"] == ["resume", 0, "interruptId"]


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
                "messages": [{"role": "user", "id": "x", "content": "hi"}],
                "state": {},
                "forwardedProps": {},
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
