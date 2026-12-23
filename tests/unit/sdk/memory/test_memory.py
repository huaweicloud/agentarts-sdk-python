"""Tests for memory module"""

from unittest.mock import MagicMock, patch


def test_memory_client_import():
    """Test that MemoryClient can be imported"""
    from agentarts.sdk import MemoryClient

    assert MemoryClient is not None


def test_memory_client_creation():
    """Test MemoryClient creation"""
    from agentarts.sdk import MemoryClient

    client = MemoryClient(region_name="cn-north-4", api_key="test-api-key")

    assert client is not None


def test_memory_types_import():
    """Test that memory types can be imported"""
    from agentarts.sdk.memory import (
        MessageRequest,
        SessionCreateRequest,
        SpaceCreateRequest,
        SpaceUpdateRequest,
    )

    assert SpaceCreateRequest is not None
    assert SpaceUpdateRequest is not None
    assert SessionCreateRequest is not None
    assert MessageRequest is not None


class TestMemoryClientClose:
    """Tests for MemoryClient close functionality."""

    def test_memory_client_close_without_control_plane(self):
        """Test MemoryClient close when control plane is not initialized."""
        from agentarts.sdk import MemoryClient

        client = MemoryClient(region_name="cn-north-4", api_key="test-api-key")

        assert client._control_plane is None
        assert client._data_plane is not None

        client.close()

        assert client._control_plane is None

    def test_memory_client_close_with_control_plane(self):
        """Test MemoryClient close when control plane is initialized."""
        from agentarts.sdk import MemoryClient
        from agentarts.sdk.memory.inner.controlplane import _ControlPlane

        client = MemoryClient(region_name="cn-north-4", api_key="test-api-key")

        mock_control_plane = MagicMock(spec=_ControlPlane)
        client._control_plane = mock_control_plane

        client.close()

        mock_control_plane.close.assert_called_once()

    def test_memory_client_context_manager(self):
        """Test MemoryClient works as context manager."""
        from agentarts.sdk import MemoryClient

        with MemoryClient(region_name="cn-north-4", api_key="test-api-key") as client:
            assert client is not None

    def test_memory_client_context_manager_calls_close(self):
        """Test context manager calls close on exit."""
        from agentarts.sdk import MemoryClient

        client = MemoryClient(region_name="cn-north-4", api_key="test-api-key")

        with patch.object(client, "close") as mock_close:
            with client:
                pass
            mock_close.assert_called_once()


class TestDataPlaneClose:
    """Tests for _DataPlane close functionality."""

    def test_dataplane_close(self):
        """Test _DataPlane close method."""
        from agentarts.sdk.memory.inner.dataplane import _DataPlane

        dataplane = _DataPlane(region_name="cn-north-4", api_key="test-api-key")

        assert dataplane.client is not None

        dataplane.close()

    def test_dataplane_close_calls_client_close(self):
        """Test _DataPlane close calls underlying client close."""
        from agentarts.sdk.memory.inner.dataplane import _DataPlane

        dataplane = _DataPlane(region_name="cn-north-4", api_key="test-api-key")

        with patch.object(dataplane.client, "close") as mock_close:
            dataplane.close()
            mock_close.assert_called_once()


class TestControlPlaneClose:
    """Tests for _ControlPlane close functionality."""

    def test_controlplane_close(self):
        """Test _ControlPlane close method."""
        from agentarts.sdk.memory.inner.controlplane import _ControlPlane

        with patch("agentarts.sdk.service.memory_service.ControlPlaneAuthenticationStrategy.setup_credentials"):
            controlplane = _ControlPlane(region_name="cn-north-4")

            assert controlplane.client is not None

            controlplane.close()

    def test_controlplane_close_calls_client_close(self):
        """Test _ControlPlane close calls underlying client close."""
        from agentarts.sdk.memory.inner.controlplane import _ControlPlane

        with patch("agentarts.sdk.service.memory_service.ControlPlaneAuthenticationStrategy.setup_credentials"):
            controlplane = _ControlPlane(region_name="cn-north-4")

            with patch.object(controlplane.client, "close") as mock_close:
                controlplane.close()
                mock_close.assert_called_once()


class TestMemoryHttpServiceClose:
    """Tests for MemoryHttpService close functionality."""

    def test_memory_http_service_close(self):
        """Test MemoryHttpService close method."""
        from agentarts.sdk.service.memory_service import MemoryHttpService

        service = MemoryHttpService(
            region_name="cn-north-4",
            endpoint_type="data",
            api_key="test-api-key"
        )

        assert service.session is not None

        service.close()

    def test_memory_http_service_close_calls_session_close(self):
        """Test MemoryHttpService close calls session close."""
        from agentarts.sdk.service.memory_service import MemoryHttpService

        service = MemoryHttpService(
            region_name="cn-north-4",
            endpoint_type="data",
            api_key="test-api-key"
        )

        with patch.object(service.session, "close") as mock_close:
            service.close()
            mock_close.assert_called_once()

    def test_memory_http_service_close_control_plane(self):
        """Test MemoryHttpService close for control plane."""
        from agentarts.sdk.service.memory_service import MemoryHttpService

        with patch("agentarts.sdk.service.memory_service.ControlPlaneAuthenticationStrategy.setup_credentials"):
            service = MemoryHttpService(
                region_name="cn-north-4",
                endpoint_type="control"
            )

            assert service.session is not None

            service.close()

    def test_memory_http_service_close_safe_when_no_session(self):
        """Test MemoryHttpService close is safe when session is None."""
        from agentarts.sdk.service.memory_service import MemoryHttpService

        service = MemoryHttpService(
            region_name="cn-north-4",
            endpoint_type="data",
            api_key="test-api-key"
        )

        service.session = None

        service.close()


class TestCloseMethodChaining:
    """Tests for close method chaining from MemoryClient to session."""

    def test_close_method_chain(self):
        """Test that close calls propagate from client to session."""
        from agentarts.sdk import MemoryClient
        from agentarts.sdk.memory.inner.controlplane import _ControlPlane

        client = MemoryClient(region_name="cn-north-4", api_key="test-api-key")

        mock_control_plane = MagicMock(spec=_ControlPlane)
        client._control_plane = mock_control_plane

        with patch.object(client._data_plane.client.session, "close") as mock_session_close:
            client.close()

            mock_control_plane.close.assert_called_once()

            mock_session_close.assert_called_once()


class TestMemorySession:
    """Tests for MemorySession (sync)."""

    def test_session_auto_create_passes_request_object(self):
        """Regression: __init__ must pass a SessionCreateRequest object to the data
        plane, not a pre-converted dict (the data plane calls .to_dict() internally)."""
        from agentarts.sdk.memory import MemorySession, SessionCreateRequest, SessionInfo

        with patch(
            "agentarts.sdk.memory.session._DataPlane.create_memory_session",
            return_value=SessionInfo(id="new-session-123", space_id="space-123", actor_id="user-1"),
        ) as mock_create:
            session = MemorySession(
                space_id="space-123",
                actor_id="user-1",
                api_key="test-key",
            )

        assert session.session_id == "new-session-123"
        mock_create.assert_called_once()
        call_args = mock_create.call_args.args
        assert call_args[0] == "space-123"
        assert isinstance(call_args[1], SessionCreateRequest)
        assert call_args[1].actor_id == "user-1"

    def test_session_get_message_arg_order(self):
        """Regression: get_message must forward args as (message_id, space_id,
        session_id) to match the data plane signature."""
        from agentarts.sdk.memory import MemorySession, MessageInfo

        session = MemorySession(
            space_id="space-123",
            actor_id="user-1",
            session_id="session-456",
            api_key="test-key",
        )

        mock_data_plane = MagicMock()
        mock_data_plane.get_message.return_value = MessageInfo(id="msg-1", session_id="session-456", seq=1)
        session._data_plane = mock_data_plane

        session.get_message("msg-1")

        mock_data_plane.get_message.assert_called_once_with("msg-1", "space-123", "session-456")


class TestTextMessageSerialization:
    """Tests for TextMessage request serialization."""

    def test_empty_ids_are_omitted(self):
        """Empty-string actor_id/assistant_id are omitted from the request dict
        instead of being sent present-but-empty, which the backend rejects
        (size must be between 1 and 64)."""
        from agentarts.sdk.memory import TextMessage

        message = TextMessage(
            role="user",
            content="hello",
            actor_id="",
            assistant_id="",
        )

        result = message.to_dict()

        assert result["role"] == "user"
        assert result["parts"] == [{"type": "text", "text": "hello"}]
        assert "actor_id" not in result
        assert "assistant_id" not in result

    def test_non_empty_ids_are_included(self):
        """Non-empty actor_id/assistant_id are included in the request dict."""
        from agentarts.sdk.memory import TextMessage

        message = TextMessage(
            role="assistant",
            content="hi",
            actor_id="user-1",
            assistant_id="assistant-2",
        )

        result = message.to_dict()

        assert result["actor_id"] == "user-1"
        assert result["assistant_id"] == "assistant-2"

    def test_none_ids_are_omitted(self):
        """None actor_id/assistant_id keep being omitted (unchanged behavior)."""
        from agentarts.sdk.memory import TextMessage

        message = TextMessage(role="system", content="hi")

        result = message.to_dict()

        assert "actor_id" not in result
        assert "assistant_id" not in result


class TestMemorySearchFilter:
    """Tests for MemorySearchFilter search options."""

    def test_only_actived_defaults_to_false(self):
        """By default search returns all matched memories."""
        from agentarts.sdk.memory import MemorySearchFilter

        filters = MemorySearchFilter(query="test query")

        assert filters.only_actived is False
        assert filters.to_dict()["only_actived"] is False

    def test_only_actived_true_is_included_in_request(self):
        """When True, only active memories should be requested."""
        from agentarts.sdk.memory import MemorySearchFilter

        filters = MemorySearchFilter(query="test query", only_actived=True)

        assert filters.to_dict()["only_actived"] is True

    def test_search_memories_forwards_only_actived_to_http_service(self):
        """Data plane forwards only_actived to the search API body."""
        from agentarts.sdk.memory import MemorySearchFilter
        from agentarts.sdk.memory.inner.dataplane import _DataPlane

        data_plane = _DataPlane(region_name="cn-north-4", api_key="test-api-key")

        with patch.object(
            data_plane.client,
            "search_memories",
            return_value={"records": [], "total": 0},
        ) as mock_search:
            data_plane.search_memories(
                "space-123",
                MemorySearchFilter(query="test query", only_actived=True),
            )

        assert mock_search.call_args.args[1]["only_actived"] is True

    def test_rerank_defaults_to_true(self):
        """Reranking is enabled by default."""
        from agentarts.sdk.memory import MemorySearchFilter

        filters = MemorySearchFilter(query="test query")

        assert filters.rerank is True
        assert filters.to_dict()["rerank"] is True

    def test_rerank_false_is_included_in_request(self):
        """When False, reranking should be disabled in the request."""
        from agentarts.sdk.memory import MemorySearchFilter

        filters = MemorySearchFilter(query="test query", rerank=False)

        assert filters.to_dict()["rerank"] is False

    def test_search_memories_forwards_rerank_to_http_service(self):
        """Data plane forwards rerank to the search API body."""
        from agentarts.sdk.memory import MemorySearchFilter
        from agentarts.sdk.memory.inner.dataplane import _DataPlane

        data_plane = _DataPlane(region_name="cn-north-4", api_key="test-api-key")

        with patch.object(
            data_plane.client,
            "search_memories",
            return_value={"records": [], "total": 0},
        ) as mock_search:
            data_plane.search_memories(
                "space-123",
                MemorySearchFilter(query="test query", rerank=False),
            )

        assert mock_search.call_args.args[1]["rerank"] is False


class TestAccessPlaneScope:
    """Tests for access-plane scope capabilities (Session & Memory)."""

    def test_session_create_request_scope_serialization(self):
        from agentarts.sdk.memory import SessionCreateRequest

        req_without_scope = SessionCreateRequest(actor_id="user-1")
        assert "scope" not in req_without_scope.to_dict()

        req_with_scope = SessionCreateRequest(
            actor_id="user-1",
            scope={"project_id": "p1", "actor_id": "user-1"},
        )
        assert req_with_scope.to_dict()["scope"] == {"project_id": "p1", "actor_id": "user-1"}

    def test_session_info_and_list_response_parse_scope(self):
        from agentarts.sdk.memory import SessionInfo, SessionListResponse

        info = SessionInfo.from_dict(
            {
                "id": "s-1",
                "space_id": "space-1",
                "actor_id": "user-1",
                "scope": {"project_id": "p1"},
            }
        )
        assert info.scope == {"project_id": "p1"}

        info_no_scope = SessionInfo.from_dict({"id": "s-2", "space_id": "space-1"})
        assert info_no_scope.scope is None

        list_resp = SessionListResponse.from_dict(
            {
                "items": [
                    {"id": "s-1", "space_id": "space-1", "scope": {"project_id": "p1"}},
                    {"id": "s-2", "space_id": "space-1"},
                ],
                "total": 2,
                "limit": 20,
                "offset": 0,
            }
        )
        assert list_resp.items[0].scope == {"project_id": "p1"}
        assert list_resp.items[1].scope is None

    def test_client_create_memory_session_with_scope(self):
        from agentarts.sdk import MemoryClient

        client = MemoryClient(region_name="cn-north-4", api_key="test-api-key")
        with patch.object(
            client._data_plane.client,
            "create_session",
            return_value={
                "id": "s-123",
                "space_id": "space-123",
                "actor_id": "user-1",
                "scope": {"project_id": "p1"},
            },
        ) as mock_create:
            session_info = client.create_memory_session(
                space_id="space-123",
                actor_id="user-1",
                scope={"project_id": "p1"},
            )

        mock_create.assert_called_once_with(
            "space-123",
            {"actor_id": "user-1", "scope": {"project_id": "p1"}},
        )
        assert session_info.id == "s-123"
        assert session_info.scope == {"project_id": "p1"}

    def test_memory_session_with_scope(self):
        from agentarts.sdk.memory import MemorySession, SessionInfo

        with patch(
            "agentarts.sdk.memory.session._DataPlane.create_memory_session",
            return_value=SessionInfo(
                id="s-scoped",
                space_id="space-123",
                actor_id="user-1",
                scope={"project_id": "p1"},
            ),
        ) as mock_create_session:
            session = MemorySession.of(
                space_id="space-123",
                actor_id="user-1",
                api_key="test-key",
                scope={"project_id": "p1"},
            )

        assert session.scope == {"project_id": "p1"}
        req = mock_create_session.call_args.args[1]
        assert req.scope == {"project_id": "p1"}

    def test_search_memories_with_scope_and_wildcard(self):
        from agentarts.sdk import MemoryClient
        from agentarts.sdk.memory import MemorySearchFilter

        no_scope_filter = MemorySearchFilter(query="SSO")
        assert "scope" not in no_scope_filter.to_dict()

        wildcard_filter = MemorySearchFilter(
            query="SSO",
            scope={"project_id": "p1", "actor_id": "*"},
        )
        assert wildcard_filter.to_dict()["scope"] == {"project_id": "p1", "actor_id": "*"}

        client = MemoryClient(region_name="cn-north-4", api_key="test-api-key")
        with patch.object(
            client._data_plane.client,
            "search_memories",
            return_value={
                "records": [
                    {
                        "record": {
                            "id": "mem-1",
                            "content": "SSO enabled",
                            "scope": {"project_id": "p1", "actor_id": "u1"},
                        },
                        "score": 0.91,
                    }
                ],
                "total": 1,
            },
        ) as mock_search:
            resp = client.search_memories("space-123", filters=wildcard_filter)

        assert mock_search.call_args.args[1]["scope"] == {"project_id": "p1", "actor_id": "*"}
        assert resp.results[0]["record"]["scope"] == {"project_id": "p1", "actor_id": "u1"}

    def test_list_memories_encodes_scope_as_json_query_param(self):
        import pytest
        import requests

        from agentarts.sdk import MemoryClient
        from agentarts.sdk.memory import MemoryListFilter
        from agentarts.sdk.service.memory_service import MemoryHttpService

        client = MemoryClient(region_name="cn-north-4", api_key="test-api-key")
        with patch.object(
            client._data_plane.client,
            "_make_request",
            return_value={
                "items": [
                    {
                        "id": "mem-1",
                        "space_id": "space-123",
                        "strategy_id": "str-1",
                        "content": "Scoped item",
                        "scope": {"project_id": "p-12345"},
                    }
                ],
                "total": 1,
                "limit": 10,
                "offset": 0,
            },
        ) as mock_req:
            resp = client.list_memories(
                space_id="space-123",
                limit=10,
                offset=0,
                filters=MemoryListFilter(
                    scope={"project_id": "p-12345"},
                ),
            )

        called_params = mock_req.call_args.kwargs["params"]
        assert called_params["scope"] == '{"project_id":"p-12345"}'
        assert resp.items[0].scope == {"project_id": "p-12345"}

        # Verify requests URL-encodes the compact JSON string as expected by backend
        prep = requests.Request(
            "GET",
            "https://example.com/v1/core/spaces/space-123/memories",
            params={"scope": called_params["scope"]},
        ).prepare()
        assert "scope=%7B%22project_id%22%3A%22p-12345%22%7D" in prep.url

        # Pre-serialized JSON string passthrough and invalid type handling
        service = MemoryHttpService(
            region_name="cn-north-4",
            endpoint_type="data",
            api_key="test-api-key",
        )
        with patch.object(service, "_make_request", return_value={"items": [], "total": 0}) as m:
            service.list_memories("space-123", filters={"scope": '{"project_id":"p1"}'})
            assert m.call_args.kwargs["params"]["scope"] == '{"project_id":"p1"}'

        with pytest.raises(TypeError, match="scope filter must be a dict or JSON string"):
            service.list_memories("space-123", filters={"scope": ["invalid"]})
