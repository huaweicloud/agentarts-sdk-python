"""Request-level extraction options for add_messages."""

from unittest.mock import Mock

import pytest

from agentarts.sdk.memory import AddMessagesRequest, MessageRequest


@pytest.fixture
def message():
    part = Mock()
    part.to_dict.return_value = {"type": "text", "text": "hello"}
    return MessageRequest(role="user", parts=[part])


@pytest.mark.parametrize("prompt", ["", "好" * 5000], ids=["empty", "5000-characters"])
def test_forced_extraction_preserves_prompt(message, prompt):
    payload = AddMessagesRequest(
        messages=[message], is_force_extract=True, custom_extract_prompt=prompt,
        timestamp=123, idempotency_key="batch-1",
    ).to_dict()

    assert payload == {
        "messages": [message.to_dict()],
        "is_force_extract": True,
        "custom_extract_prompt": prompt,
        "timestamp": 123,
        "idempotency_key": "batch-1",
    }


@pytest.mark.parametrize("options", [
    {},
    {"custom_extract_prompt": ""},
    {"custom_extract_prompt": "Remember preferences"},
    {"is_force_extract": True},
    {"is_force_extract": True, "custom_extract_prompt": None},
])
def test_prompt_omitted(message, options):
    payload = AddMessagesRequest(messages=[message], **options).to_dict()
    assert "custom_extract_prompt" not in payload


@pytest.mark.parametrize("force", [True, False])
@pytest.mark.parametrize("prompt", ["好" * 5001, 42], ids=["too-long", "non-string"])
def test_invalid_prompt_rejected(message, force, prompt):
    with pytest.raises(ValueError, match="custom_extract_prompt"):
        AddMessagesRequest(
            messages=[message], is_force_extract=force, custom_extract_prompt=prompt,
        ).to_dict()
