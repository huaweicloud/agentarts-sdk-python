"""Request-level extraction options for add_messages."""

from unittest.mock import AsyncMock, Mock, patch

import pytest

from agentarts.sdk.memory import (
    AddMessagesRequest,
    AsyncMemorySession,
    MemoryClient,
    MessageRequest,
    TextMessage,
)
from agentarts.sdk.service.http_client import MemoryAPIException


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
    {"is_force_extract": False, "custom_extract_prompt": None},
    {"is_force_extract": True},
    {"is_force_extract": True, "custom_extract_prompt": None},
])
def test_prompt_omitted(message, options):
    payload = AddMessagesRequest(messages=[message], **options).to_dict()
    assert "custom_extract_prompt" not in payload


@pytest.mark.parametrize("prompt", ["好" * 5001, 42], ids=["too-long", "non-string"])
def test_invalid_prompt_rejected(message, prompt):
    with pytest.raises(ValueError, match="custom_extract_prompt"):
        AddMessagesRequest(
            messages=[message], is_force_extract=True, custom_extract_prompt=prompt,
        ).to_dict()


@pytest.mark.parametrize("prompt", ["", "extract preferences", "好" * 5001], ids=["empty", "text", "too-long"])
def test_prompt_requires_force_extraction(message, prompt):
    with pytest.raises(MemoryAPIException, match="requires is_force_extract=True") as error:
        AddMessagesRequest(messages=[message], custom_extract_prompt=prompt).to_dict()
    assert error.value.status_code == 400


def test_sync_client_rejects_conflict_before_sending():
    client = MemoryClient(api_key="test")
    try:
        with patch.object(client._data_plane.client, "_make_request") as http:
            with pytest.raises(MemoryAPIException) as error:
                client.add_messages("space", "session", [TextMessage(content="hi")],
                                    is_force_extract=False, custom_extract_prompt="")
            assert error.value.status_code == 400
            http.assert_not_called()
    finally:
        client.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("force,prompt,exception", [
    (False, "extract", MemoryAPIException),
    (True, "x" * 5001, ValueError),
], ids=["conflict", "too-long"])
async def test_invalid_prompt_does_not_create_session(force, prompt, exception):
    session = AsyncMemorySession(space_id="space", actor_id="actor", api_key="test")
    try:
        with patch.object(session._async_data_plane.client, "_make_request", new_callable=AsyncMock) as http:
            with pytest.raises(exception) as error:
                await session.add_messages([TextMessage(content="hi")], is_force_extract=force,
                                           custom_extract_prompt=prompt)
            if not force:
                assert error.value.status_code == 400
            http.assert_not_awaited()
    finally:
        await session.close()
