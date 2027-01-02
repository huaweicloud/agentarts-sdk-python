"""Unit tests for the full memory API surface: memory records, profile
memories and profile templates, plus the session/message extensions
(enable_session_auth, session multi-value filter, cursor pagination)."""

from unittest.mock import MagicMock, patch

import pytest

from agentarts.sdk.memory import (
    AsyncMemoryClient,
    CreateMemoryRequest,
    CreateProfileMemRequest,
    CreateProfileTemplateRequest,
    MemoryClient,
    MemoryInfo,
    MemorySearchResponse,
    MemorySession,
    MessageListResponse,
    ProfileMemInfo,
    ProfileMemSchema,
    ProfileMemValue,
    ProfileTemplateInfo,
    ProfileTemplateSchema,
    ProfileTemplateSummary,
    SessionCreateRequest,
    SessionInfo,
    TextMessage,
    ToolCallMessage,
    ToolResultMessage,
    UpdateMemoryRequest,
    UpdateProfileMemRequest,
    UpdateProfileTemplateRequest,
)
from agentarts.sdk.memory.inner.config import MessageRequest

# --------------------------------------------------------------------------- #
# Model serialization
# --------------------------------------------------------------------------- #


class TestSessionModels:
    def test_create_request_serializes_enable_session_auth(self):
        request = SessionCreateRequest(
            id="s-1", actor_id="a-1", enable_session_auth=True, scope={"actor_id": "a-1"}
        )
        data = request.to_dict()
        assert data["enable_session_auth"] is True
        assert data["scope"] == {"actor_id": "a-1"}

    def test_create_request_omits_enable_session_auth_when_unset(self):
        assert "enable_session_auth" not in SessionCreateRequest(id="s-1").to_dict()

    def test_session_info_deserializes_api_key_and_scope(self):
        info = SessionInfo.from_dict(
            {"id": "s-1", "api_key": "session-key", "scope": {"actor_id": "a-1"}}
        )
        assert info.api_key == "session-key"
        assert info.scope == {"actor_id": "a-1"}


class TestMessageModels:
    def test_text_message_carries_id_and_skip_extract(self):
        msg = TextMessage(role="user", content="hi", id="fixed-id", skip_extract=True)
        data = msg.to_dict()
        assert data["id"] == "fixed-id"
        assert data["skip_extract"] is True

    def test_text_message_omits_id_when_unset(self):
        assert "id" not in TextMessage(role="user", content="hi").to_dict()

    def test_tool_call_message_carries_message_id(self):
        msg = ToolCallMessage(id="call-1", name="search", arguments="{}", message_id="msg-1")
        data = msg.to_dict()
        assert data["id"] == "msg-1"
        assert data["parts"][0]["tool_call"]["id"] == "call-1"

    def test_tool_result_message_carries_message_id(self):
        msg = ToolResultMessage(tool_call_id="call-1", content="out", message_id="msg-2")
        data = msg.to_dict()
        assert data["id"] == "msg-2"

    def test_message_request_carries_id(self):
        part = MagicMock()
        part.to_dict.return_value = {"type": "text", "text": "hi"}
        request = MessageRequest(role="user", parts=[part], id="msg-3")
        assert request.to_dict()["id"] == "msg-3"

    def test_message_list_response_deserializes_cursor_fields(self):
        response = MessageListResponse.from_dict(
            {"items": [], "total": 3, "next_cursor": "token", "has_more": True}
        )
        assert response.next_cursor == "token"
        assert response.has_more is True


class TestMemoryModels:
    def test_create_memory_request_wire_format(self):
        request = CreateMemoryRequest(
            content="User prefers Java",
            strategy_type="semantic",
            strategy_id="456e-7890",
            actor_id="a-1",
            meta={"fact": "preference"},
        )
        data = request.to_dict()
        assert data["meta"] == {"fact": "preference"}
        assert data["content"] == "User prefers Java"
        assert "scope" not in data

    def test_create_memory_request_scope_round_trip(self):
        request = CreateMemoryRequest(
            content="c", strategy_type="s", strategy_id="id", scope={"actor_id": "a-1"}
        )
        assert request.to_dict()["scope"] == {"actor_id": "a-1"}

    @pytest.mark.parametrize(
        "kwargs",
        [
            {"content": "", "strategy_type": "s", "strategy_id": "id"},
            {"content": "x" * 16001, "strategy_type": "s", "strategy_id": "id"},
            {"content": "c", "strategy_type": "", "strategy_id": "id"},
            {"content": "c", "strategy_type": "s", "strategy_id": ""},
        ],
    )
    def test_create_memory_request_validation(self, kwargs):
        with pytest.raises(ValueError):
            CreateMemoryRequest(**kwargs)

    def test_update_memory_request(self):
        request = UpdateMemoryRequest(content="updated", meta={"r": "2"})
        assert request.to_dict() == {"content": "updated", "meta": {"r": "2"}}
        with pytest.raises(ValueError):
            UpdateMemoryRequest()

    def test_memory_info_deserializes_meta_and_scope(self):
        info = MemoryInfo.from_dict(
            {"id": "m-1", "meta": {"fact": "f"}, "scope": {"actor_id": "a-1"}}
        )
        assert info.meta == {"fact": "f"}
        assert info.scope == {"actor_id": "a-1"}

    def test_search_response_records_property(self):
        response = MemorySearchResponse.from_dict(
            {"results": [{"record": {"id": "m-1", "content": "c"}, "score": 0.9}], "total": 1}
        )
        records = response.records
        assert len(records) == 1
        assert records[0].id == "m-1"
        assert records[0].content == "c"


class TestProfileModels:
    def test_create_profile_mem_request_wire_format(self):
        request = CreateProfileMemRequest(
            template_id="t-1",
            scope="actor_id:a-1;session_id:s-1",
            schema=[ProfileMemValue(name="preferred_language", value="java")],
        )
        assert request.to_dict() == {
            "template_id": "t-1",
            "scope": "actor_id:a-1;session_id:s-1",
            "schema": [{"name": "preferred_language", "value": "java"}],
        }

    @pytest.mark.parametrize("scope", ["", "no-colon", "missing:value;bad", "a:1;b:2;c:3;:9"])
    def test_create_profile_mem_bad_scope(self, scope):
        with pytest.raises(ValueError):
            CreateProfileMemRequest(
                template_id="t", scope=scope, schema=[ProfileMemValue("n", "v")]
            )

    def test_create_profile_mem_validation(self):
        with pytest.raises(ValueError):
            CreateProfileMemRequest(template_id="", scope="a:1", schema=[ProfileMemValue("n", "v")])
        with pytest.raises(ValueError):
            CreateProfileMemRequest(template_id="t", scope="a:1", schema=[])
        with pytest.raises(ValueError):
            CreateProfileMemRequest(
                template_id="t", scope="a:1", schema=[{"name": "n", "value": "v"}]
            )

    def test_update_profile_mem_request(self):
        request = UpdateProfileMemRequest(schema=[ProfileMemValue("n", "v2")])
        assert request.to_dict() == {"schema": [{"name": "n", "value": "v2"}]}
        with pytest.raises(ValueError):
            UpdateProfileMemRequest(schema=[])

    def test_profile_mem_info_from_dict(self):
        info = ProfileMemInfo.from_dict(
            {
                "profile_id": "p-1",
                "scope": "actor_id:a-1",
                "schema": [
                    {
                        "name": "preferred_language",
                        "type": "enum",
                        "updatable": True,
                        "options": ["java", "go"],
                        "value": "java",
                    }
                ],
                "created_at": "2026-01-01T00:00:00Z",
            }
        )
        assert info.profile_id == "p-1"
        attr = info.schema[0]
        assert isinstance(attr, ProfileMemSchema)
        assert attr.type == "enum"
        assert attr.options == ["java", "go"]
        assert attr.value == "java"

    def test_create_profile_template_request_wire_format(self):
        request = CreateProfileTemplateRequest(
            name="user-profile",
            scope_keys=["actor_id", "session_id"],
            prompt="only stable facts",
            schema=[
                ProfileTemplateSchema(
                    name="preferred_language",
                    type="enum",
                    updatable=True,
                    options=["java", "go"],
                ),
            ],
            enabled=True,
        )
        data = request.to_dict()
        assert data["scope_keys"] == ["actor_id", "session_id"]
        assert data["enabled"] is True
        assert data["schema"][0]["options"] == ["java", "go"]
        assert "description" not in data

    def test_create_profile_template_validation(self):
        schema = [ProfileTemplateSchema("n", "text")]
        with pytest.raises(ValueError):
            CreateProfileTemplateRequest(name="", scope_keys=["a"], prompt="p", schema=schema)
        with pytest.raises(ValueError):
            CreateProfileTemplateRequest(name="n", scope_keys=["a", "a"], prompt="p", schema=schema)
        with pytest.raises(ValueError):
            CreateProfileTemplateRequest(name="n", scope_keys=[], prompt="p", schema=schema)
        with pytest.raises(ValueError):
            CreateProfileTemplateRequest(name="n", scope_keys=["a"], prompt="", schema=schema)
        with pytest.raises(ValueError):
            CreateProfileTemplateRequest(name="n", scope_keys=["a"], prompt="p", schema=[])

    def test_update_profile_template_only_set_fields(self):
        request = UpdateProfileTemplateRequest(enabled=False)
        assert request.to_dict() == {"enabled": False}

    def test_profile_template_info_from_dict(self):
        info = ProfileTemplateInfo.from_dict(
            {
                "template_id": "t-1",
                "scope_keys": ["actor_id"],
                "prompt": "p",
                "enabled": True,
                "schema": [{"name": "n", "type": "text"}],
            }
        )
        assert info.template_id == "t-1"
        assert info.enabled is True
        assert info.schema[0].name == "n"

    def test_profile_template_summary_from_dict(self):
        summary = ProfileTemplateSummary.from_dict({"template_id": "t-1", "enabled": True})
        assert summary.template_id == "t-1"
        assert summary.enabled is True


# --------------------------------------------------------------------------- #
# MemoryClient delegation
# --------------------------------------------------------------------------- #


def _client() -> MemoryClient:
    client = MemoryClient(region_name="cn-north-4", api_key="test-key")
    client._data_plane = MagicMock()
    client._control_plane = MagicMock()
    return client


class TestMemoryClientDelegation:
    def test_create_memory_session_passes_enable_session_auth(self):
        client = _client()
        client.create_memory_session(
            "space", "s-1", "a-1", None, {"t": 1}, {"actor_id": "a-1"}, True
        )
        request = client._data_plane.create_memory_session.call_args[0][1]
        assert isinstance(request, SessionCreateRequest)
        assert request.enable_session_auth is True
        assert request.scope == {"actor_id": "a-1"}

    def test_list_sessions_preserves_positional_pagination(self):
        with MemoryClient(region_name="cn-north-4", api_key="test-key") as client:
            with patch.object(
                client._data_plane.client, "_make_request", return_value={}
            ) as request:
                client.list_sessions("space", "a-1", 5, 10)

        assert request.call_args.kwargs["params"] == {"actor_id": "a-1", "limit": 5, "offset": 10}

    @pytest.mark.asyncio
    async def test_async_list_sessions_preserves_positional_pagination(self):
        async with AsyncMemoryClient(region_name="cn-north-4", api_key="test-key") as client:
            with patch.object(
                client._async_data_plane.client, "_make_request", return_value={}
            ) as request:
                await client.list_sessions("space", "a-1", 5, 10)

        assert request.call_args.kwargs["params"] == {"actor_id": "a-1", "limit": 5, "offset": 10}

    def test_list_sessions_passes_session_ids(self):
        client = _client()
        client.list_sessions("space", actor_id="a-1", session_ids=["s-1", "s-2"])
        client._data_plane.list_sessions.assert_called_once_with(
            "space", "a-1", 20, 0, session_ids=["s-1", "s-2"]
        )

    def test_list_messages_passes_cursor_params(self):
        client = _client()
        client.list_messages("space", "s-1", order="desc", sort_by="seq", cursor="tok")
        client._data_plane.list_messages.assert_called_once_with(
            "space", "s-1", 10, 0, order="desc", sort_by="seq", cursor="tok"
        )

    def test_create_memory_delegates(self):
        client = _client()
        request = CreateMemoryRequest(content="c", strategy_type="s", strategy_id="id")
        client.create_memory("space", request)
        client._data_plane.create_memory.assert_called_once_with("space", request)

    def test_update_memory_delegates(self):
        client = _client()
        request = UpdateMemoryRequest(content="c")
        client.update_memory("space", "m-1", request)
        client._data_plane.update_memory.assert_called_once_with("space", "m-1", request)

    def test_profile_mem_delegates(self):
        client = _client()
        create = CreateProfileMemRequest(
            template_id="t", scope="a:1", schema=[ProfileMemValue("n", "v")]
        )
        client.create_profile_mem("space", create)
        client._data_plane.create_profile_mem.assert_called_once_with("space", create)

        client.list_profile_mems("space", template_id="t", scope="a:1")
        client._data_plane.list_profile_mems.assert_called_once_with(
            "space", 20, 0, template_id="t", scope="a:1", start_time=None, end_time=None
        )

        client.get_profile_mem("space", "p-1")
        client._data_plane.get_profile_mem.assert_called_once_with("space", "p-1")

        update = UpdateProfileMemRequest(schema=[ProfileMemValue("n", "v2")])
        client.update_profile_mem("space", "p-1", update)
        client._data_plane.update_profile_mem.assert_called_once_with("space", "p-1", update)

        client.delete_profile_mem("space", "p-1")
        client._data_plane.delete_profile_mem.assert_called_once_with("space", "p-1")

    def test_profile_template_delegates_to_control_plane(self):
        client = _client()
        create = CreateProfileTemplateRequest(
            name="n",
            scope_keys=["actor_id"],
            prompt="p",
            schema=[ProfileTemplateSchema("a", "text")],
        )
        client.create_profile_template("space", create)
        client._control_plane.create_profile_template.assert_called_once_with("space", create)

        client.list_profile_templates("space", scope_keys=["actor_id"])
        client._control_plane.list_profile_templates.assert_called_once_with(
            "space", 20, 0, template_id=None, scope_keys=["actor_id"]
        )

        client.get_profile_template("space", "t-1")
        client._control_plane.get_profile_template.assert_called_once_with("space", "t-1")

        update = UpdateProfileTemplateRequest(enabled=False)
        client.update_profile_template("space", "t-1", update)
        client._control_plane.update_profile_template.assert_called_once_with(
            "space", "t-1", update
        )

        client.delete_profile_template("space", "t-1")
        client._control_plane.delete_profile_template.assert_called_once_with("space", "t-1")


# --------------------------------------------------------------------------- #
# AsyncMemoryClient delegation
# --------------------------------------------------------------------------- #


class TestAsyncMemoryClientDelegation:
    def test_new_methods_exist(self):
        client = AsyncMemoryClient(region_name="cn-north-4", api_key="test-key")
        for method in (
            "create_memory",
            "update_memory",
            "create_profile_mem",
            "list_profile_mems",
            "get_profile_mem",
            "update_profile_mem",
            "delete_profile_mem",
            "create_profile_template",
            "list_profile_templates",
            "get_profile_template",
            "update_profile_template",
            "delete_profile_template",
        ):
            assert hasattr(client, method), method


def test_memory_session_surface_unchanged():
    """MemorySession wrapper keeps its existing surface."""
    assert hasattr(MemorySession, "add_messages")
    assert hasattr(MemorySession, "search_memories")
