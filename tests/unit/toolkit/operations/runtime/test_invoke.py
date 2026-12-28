"""Unit tests for invoke.py module"""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from huaweicloudsdkagentarts.v1 import AgentArtsClient, model

from agentarts.sdk.utils.constant import _ensure_https
from agentarts.toolkit.operations.runtime.invoke import (
    InvokeMode,
    _check_file_transfer_enabled,
    _get_data_endpoint,
    _resolve_agent_info,
    _validate_and_normalize_custom_path,
    invoke_agent,
)


class TestInvokeMode:
    """Tests for InvokeMode enum."""

    def test_has_local_mode(self):
        """Has LOCAL mode."""
        assert InvokeMode.LOCAL.value == "local"

    def test_has_cloud_mode(self):
        """Has CLOUD mode."""
        assert InvokeMode.CLOUD.value == "cloud"


class TestEnsureHttps:
    """Tests for _ensure_https() function."""

    def test_adds_https_prefix(self):
        """Adds https:// prefix when missing."""
        result = _ensure_https("example.com")
        assert result == "https://example.com"

    def test_preserves_existing_https(self):
        """Preserves existing https:// prefix."""
        result = _ensure_https("https://example.com")
        assert result == "https://example.com"

    def test_preserves_existing_http(self):
        """Preserves existing http:// prefix."""
        result = _ensure_https("http://example.com")
        assert result == "http://example.com"

    def test_returns_empty_string_unchanged(self):
        """Returns empty string unchanged."""
        result = _ensure_https("")
        assert result == ""

    def test_returns_none_unchanged(self):
        """Returns None unchanged."""
        result = _ensure_https(None)
        assert result is None


class TestResolveAgentInfo:
    """Tests for _resolve_agent_info() function."""

    def test_returns_none_when_no_config(self, tmp_path, monkeypatch):
        """With no config, name/region are None but auth_type defaults to IAM
        so data-plane commands still sign with V11 (not an unsigned request)."""
        monkeypatch.chdir(tmp_path)

        name, region, _agent_id, auth_type = _resolve_agent_info(None, None)

        assert name is None
        assert region is None
        assert auth_type == "IAM"

    def test_defaults_to_iam_when_agent_has_no_identity_config(self, tmp_path, monkeypatch):
        """An agent in config but without identity_configuration defaults to
        IAM (V11 signing) rather than None (which would send an unsigned
        request that the data-plane gateway rejects with 401)."""
        config_content = """
default_agent: test-agent
agents:
  test-agent:
    base:
      name: test-agent
      region: cn-north-4
    runtime:
      agent_id: agent-123
"""
        (tmp_path / ".agentarts_config.yaml").write_text(config_content)
        monkeypatch.chdir(tmp_path)

        _name, _region, _agent_id, auth_type = _resolve_agent_info(None, None)

        assert auth_type == "IAM"

    def test_defaults_to_iam_when_agent_passed_but_not_in_config(self, tmp_path, monkeypatch):
        """A passed agent not listed in the config defaults to IAM."""
        monkeypatch.chdir(tmp_path)

        _name, _region, _agent_id, auth_type = _resolve_agent_info("some-agent", None)

        assert auth_type == "IAM"


    def test_resolves_from_config(self, tmp_path, monkeypatch):
        """Resolves agent info from config file."""
        config_content = """
default_agent: test-agent
agents:
  test-agent:
    base:
      name: test-agent
      region: cn-north-4
    runtime:
      agent_id: agent-123
      identity_configuration:
        authorizer_type: IAM
"""
        (tmp_path / ".agentarts_config.yaml").write_text(config_content)
        monkeypatch.chdir(tmp_path)

        name, region, agent_id, auth_type = _resolve_agent_info(None, None)

        assert name == "test-agent"
        assert region == "cn-north-4"
        assert agent_id == "agent-123"
        assert auth_type == "IAM"


class TestInvokeAgent:
    """Tests for invoke_agent() function."""

    def test_returns_false_for_invalid_json(self, tmp_path, monkeypatch):
        """Returns False for invalid JSON payload."""
        monkeypatch.chdir(tmp_path)

        result = invoke_agent(payload="not valid json")

        assert result is False

    @patch("agentarts.toolkit.operations.runtime.invoke.LocalRuntimeClient")
    def test_local_mode_invokes_local_client(self, mock_client, tmp_path, monkeypatch):
        """Local mode invokes LocalRuntimeClient."""
        mock_client_instance = MagicMock()
        mock_client.return_value = mock_client_instance
        mock_client_instance.invoke_agent.return_value = {"status": "ok"}

        config_content = """
default_agent: test-agent
agents:
  test-agent:
    base:
      name: test-agent
      region: cn-north-4
"""
        (tmp_path / ".agentarts_config.yaml").write_text(config_content)
        monkeypatch.chdir(tmp_path)

        result = invoke_agent(
            payload='{"message": "hello"}',
            mode=InvokeMode.LOCAL,
        )

        assert result is True
        mock_client_instance.invoke_agent.assert_called()

    def test_uses_bearer_token_from_env(self, tmp_path, monkeypatch):
        """Uses BEARER_TOKEN from environment variable."""
        monkeypatch.setenv("BEARER_TOKEN", "env-token")

        config_content = """
default_agent: test-agent
agents:
  test-agent:
    base:
      name: test-agent
      region: cn-north-4
    runtime:
      identity_configuration:
        authorizer_type: CUSTOM_JWT
"""
        (tmp_path / ".agentarts_config.yaml").write_text(config_content)
        monkeypatch.chdir(tmp_path)

        with patch("agentarts.toolkit.operations.runtime.invoke.RuntimeClient") as mock_runtime:
            mock_instance = MagicMock()
            mock_runtime.return_value = mock_instance
            mock_instance.invoke_agent.return_value = {"status": "ok"}

            with patch("agentarts.toolkit.operations.runtime.invoke._get_data_endpoint") as mock_endpoint:
                mock_endpoint.return_value = "https://example.com"

                invoke_agent(
                    payload='{"message": "hello"}',
                    mode=InvokeMode.CLOUD,
                )

                call_args = mock_instance.invoke_agent.call_args
                assert call_args.kwargs["bearer_token"] == "env-token"

    def test_cli_bearer_token_overrides_env(self, tmp_path, monkeypatch):
        """CLI bearer_token overrides environment variable."""
        monkeypatch.setenv("BEARER_TOKEN", "env-token")

        config_content = """
default_agent: test-agent
agents:
  test-agent:
    base:
      name: test-agent
      region: cn-north-4
    runtime:
      identity_configuration:
        authorizer_type: CUSTOM_JWT
"""
        (tmp_path / ".agentarts_config.yaml").write_text(config_content)
        monkeypatch.chdir(tmp_path)

        with patch("agentarts.toolkit.operations.runtime.invoke.RuntimeClient") as mock_runtime:
            mock_instance = MagicMock()
            mock_runtime.return_value = mock_instance
            mock_instance.invoke_agent.return_value = {"status": "ok"}

            with patch("agentarts.toolkit.operations.runtime.invoke._get_data_endpoint") as mock_endpoint:
                mock_endpoint.return_value = "https://example.com"

                invoke_agent(
                    payload='{"message": "hello"}',
                    mode=InvokeMode.CLOUD,
                    bearer_token="cli-token",
                )

                call_args = mock_instance.invoke_agent.call_args
                assert call_args.kwargs["bearer_token"] == "cli-token"


class TestValidateAndNormalizeCustomPath:
    """Tests for _validate_and_normalize_custom_path() function."""

    def test_returns_none_for_none_input(self):
        assert _validate_and_normalize_custom_path(None) is None

    def test_returns_none_for_empty_string(self):
        assert _validate_and_normalize_custom_path("") is None

    def test_returns_none_for_whitespace_only(self):
        assert _validate_and_normalize_custom_path("   ") is None

    def test_strips_leading_slash(self):
        result = _validate_and_normalize_custom_path("/stream")
        assert result == "stream"

    def test_strips_trailing_slash(self):
        result = _validate_and_normalize_custom_path("stream/")
        assert result == "stream"

    def test_strips_both_slashes(self):
        result = _validate_and_normalize_custom_path("/stream/")
        assert result == "stream"

    def test_validates_simple_custom_path(self):
        result = _validate_and_normalize_custom_path("stream")
        assert result == "stream"

    def test_validates_nested_path(self):
        result = _validate_and_normalize_custom_path("api/v2/stream")
        assert result == "api/v2/stream"

    def test_validates_with_hyphens(self):
        result = _validate_and_normalize_custom_path("custom-endpoint")
        assert result == "custom-endpoint"

    def test_validates_with_underscores(self):
        result = _validate_and_normalize_custom_path("custom_endpoint")
        assert result == "custom_endpoint"

    def test_validates_with_dots(self):
        result = _validate_and_normalize_custom_path("api.v2.endpoint")
        assert result == "api.v2.endpoint"

    def test_validates_complex_custom_path(self):
        result = _validate_and_normalize_custom_path("api/v2/custom-endpoint_stream.json")
        assert result == "api/v2/custom-endpoint_stream.json"

    def test_rejects_special_characters(self):
        with pytest.raises(ValueError, match="Invalid custom path"):
            _validate_and_normalize_custom_path("stream!test")

    def test_rejects_at_symbol(self):
        with pytest.raises(ValueError, match="Invalid custom path"):
            _validate_and_normalize_custom_path("stream@test")

    def test_rejects_hash_symbol(self):
        with pytest.raises(ValueError, match="Invalid custom path"):
            _validate_and_normalize_custom_path("stream#test")

    def test_rejects_dollar_symbol(self):
        with pytest.raises(ValueError, match="Invalid custom path"):
            _validate_and_normalize_custom_path("stream$test")

    def test_rejects_percent_symbol(self):
        with pytest.raises(ValueError, match="Invalid custom path"):
            _validate_and_normalize_custom_path("stream%test")

    def test_rejects_ampersand_symbol(self):
        with pytest.raises(ValueError, match="Invalid custom path"):
            _validate_and_normalize_custom_path("stream&test")

    def test_rejects_star_symbol(self):
        with pytest.raises(ValueError, match="Invalid custom path"):
            _validate_and_normalize_custom_path("stream*test")

    def test_rejects_parentheses(self):
        with pytest.raises(ValueError, match="Invalid custom path"):
            _validate_and_normalize_custom_path("stream(test)")

    def test_rejects_spaces(self):
        with pytest.raises(ValueError, match="Invalid custom path"):
            _validate_and_normalize_custom_path("stream test")

    def test_rejects_path_traversal(self):
        with pytest.raises(ValueError, match="Path traversal"):
            _validate_and_normalize_custom_path("../etc/passwd")

    def test_rejects_path_traversal_in_middle(self):
        with pytest.raises(ValueError, match="Path traversal"):
            _validate_and_normalize_custom_path("api/../secret")

    def test_rejects_path_traversal_complex(self):
        with pytest.raises(ValueError, match="Path traversal"):
            _validate_and_normalize_custom_path("api/..../endpoint")


class TestInvokeAgentCustomPath:
    """Tests for invoke_agent() with custom_path parameter."""

    def test_custom_path_passed_to_local_client(self, tmp_path, monkeypatch):
        config_content = """
default_agent: test-agent
agents:
  test-agent:
    base:
      name: test-agent
"""
        (tmp_path / ".agentarts_config.yaml").write_text(config_content)
        monkeypatch.chdir(tmp_path)

        with patch("agentarts.toolkit.operations.runtime.invoke.LocalRuntimeClient") as mock_client:
            mock_instance = MagicMock()
            mock_client.return_value = mock_instance
            mock_instance.invoke_agent.return_value = {"status": "ok"}

            invoke_agent(
                payload='{"message": "hello"}',
                mode=InvokeMode.LOCAL,
                custom_path="stream",
            )

            call_args = mock_instance.invoke_agent.call_args
            assert call_args.kwargs["custom_path"] == "stream"

    def test_invalid_custom_path_raises_error(self, tmp_path, monkeypatch):
        config_content = """
default_agent: test-agent
agents:
  test-agent:
    base:
      name: test-agent
"""
        (tmp_path / ".agentarts_config.yaml").write_text(config_content)
        monkeypatch.chdir(tmp_path)

        with pytest.raises(ValueError, match="Invalid custom path"):
            invoke_agent(
                payload='{"message": "hello"}',
                mode=InvokeMode.LOCAL,
                custom_path="invalid!path",
            )

    def test_custom_path_passed_to_cloud_client(self, tmp_path, monkeypatch):
        config_content = """
default_agent: test-agent
agents:
  test-agent:
    base:
      name: test-agent
      region: cn-north-4
    runtime:
      identity_configuration:
        authorizer_type: CUSTOM_JWT
"""
        (tmp_path / ".agentarts_config.yaml").write_text(config_content)
        monkeypatch.chdir(tmp_path)
        monkeypatch.setenv("BEARER_TOKEN", "test-token")

        with patch("agentarts.toolkit.operations.runtime.invoke.RuntimeClient") as mock_runtime:
            mock_instance = MagicMock()
            mock_runtime.return_value = mock_instance
            mock_instance.invoke_agent.return_value = {"status": "ok"}

            with patch("agentarts.toolkit.operations.runtime.invoke._get_data_endpoint") as mock_endpoint:
                mock_endpoint.return_value = "https://example.com"

                invoke_agent(
                    payload='{"message": "hello"}',
                    mode=InvokeMode.CLOUD,
                    custom_path="api/v2/stream",
                )

                call_args = mock_instance.invoke_agent.call_args
                assert call_args.kwargs["custom_path"] == "api/v2/stream"


# --- management-plane helpers migrated to the raw control-plane channel --------

REGION = "cn-north-4"
NAME = "demo-agent"
ACCESS = "https://rt-1.agentarts.cn-north-4.myhuaweicloud.com"


def show_payload(enabled=True, access_endpoint=ACCESS, nested_access_endpoint=None):
    """Show response as the service sends it: ``access_endpoint`` is the top-level
    field declared by the generated ``ShowCoreRuntimeResponse``;
    ``nested_access_endpoint`` only exists to prove the nested value is ignored."""
    invoke = {"port": 8080, "protocol": "HTTP", "url_match_type": "ACCURATE_MATCH"}
    if enabled is not None:
        invoke["file_transfer_config"] = {"enabled": enabled}
    if nested_access_endpoint is not None:
        invoke["access_endpoint"] = nested_access_endpoint
    payload = {"id": "rt-1", "name": NAME, "latest_version": "v1",
               "version_detail": {"version": "v1", "invoke_config": invoke}}
    if access_endpoint is not None:
        payload["access_endpoint"] = access_endpoint
    return payload


@pytest.fixture(scope="module")
def cp_binder():
    client = object.__new__(AgentArtsClient)
    client.model_package = model
    return client


class FakeControlApi:
    """Fakes only the network; binding uses the real upstream deserializer."""

    def __init__(self, binder, items=None, show=None, show_exc=None, list_exc=None):
        self._b = binder
        self._items = items if items is not None else [{"id": "rt-1", "name": NAME}]
        self._show = show if show is not None else show_payload()
        self._show_exc = show_exc
        self._list_exc = list_exc
        self.list_calls = []
        self.show_calls = []

    def _deserialize(self, data, klass):
        return self._b._deserialize(data, klass)

    def list_core_runtimes(self, request):
        self.list_calls.append(request)
        if self._list_exc is not None:
            raise self._list_exc
        return self._b._deserialize({"items": self._items, "total": len(self._items)},
                                    "ListCoreRuntimesResponse")

    def show_core_runtime(self, request):
        # Same binding as the generated method: response_type is the model name.
        self.show_calls.append(request)
        if self._show_exc is not None:
            raise self._show_exc
        return self._b._deserialize(self._show, "ShowCoreRuntimeResponse")


@pytest.fixture
def cp_install(monkeypatch, cp_binder):
    def install(api):
        monkeypatch.setattr("agentarts.sdk.service.ControlPlaneClient",
                            lambda *a, **k: SimpleNamespace(sync_client=api))
        return api
    return install


class TestCheckFileTransferEnabled:
    def test_enabled_by_name_passes(self, cp_install, cp_binder):
        api = cp_install(FakeControlApi(cp_binder, show=show_payload(enabled=True)))
        assert _check_file_transfer_enabled(NAME, REGION) is None
        # The plain generated show call: no swapped response type, latest version.
        shown = api.show_calls[0]
        assert type(shown).__name__ == "ShowCoreRuntimeRequest"
        assert shown.runtime_id == "rt-1"
        assert shown.version is None

    def test_enabled_by_id_passes(self, cp_install, cp_binder):
        api = cp_install(FakeControlApi(cp_binder, show=show_payload(enabled=True)))
        assert _check_file_transfer_enabled(NAME, REGION, agent_id="rt-1") is None
        assert api.list_calls == []  # by-id skips the name lookup
        assert api.show_calls[0].runtime_id == "rt-1"

    def test_disabled_raises_exact_message(self, cp_install, cp_binder):
        cp_install(FakeControlApi(cp_binder, show=show_payload(enabled=False)))
        with pytest.raises(ValueError) as ei:
            _check_file_transfer_enabled(NAME, REGION)
        assert str(ei.value) == (
            f"File transfer is not enabled for agent '{NAME}'. "
            "To enable file transfer, please:\n"
            "  1. Set file_transfer_config.enabled=true in .agentarts_config.yaml\n"
            "  2. Create a new agent with 'agentarts deploy'"
        )

    def test_missing_file_transfer_block_raises(self, cp_install, cp_binder):
        cp_install(FakeControlApi(cp_binder, show=show_payload(enabled=None)))
        with pytest.raises(ValueError, match="File transfer is not enabled"):
            _check_file_transfer_enabled(NAME, REGION)

    def test_not_found_by_name_raises(self, cp_install, cp_binder):
        cp_install(FakeControlApi(cp_binder, items=[]))
        with pytest.raises(ValueError, match=f"Agent '{NAME}' not found"):
            _check_file_transfer_enabled(NAME, REGION)

    def test_partial_name_match_is_not_found(self, cp_install, cp_binder):
        cp_install(FakeControlApi(cp_binder, items=[{"id": "rt-x", "name": NAME + "-canary"}]))
        with pytest.raises(ValueError, match=f"Agent '{NAME}' not found"):
            _check_file_transfer_enabled(NAME, REGION)

    def test_show_http_error_propagates(self, cp_install, cp_binder):
        cp_install(FakeControlApi(cp_binder, show_exc=RuntimeError("show boom")))
        with pytest.raises(RuntimeError, match="show boom"):
            _check_file_transfer_enabled(NAME, REGION, agent_id="rt-1")

    def test_list_http_error_propagates(self, cp_install, cp_binder):
        cp_install(FakeControlApi(cp_binder, list_exc=RuntimeError("list boom")))
        with pytest.raises(RuntimeError, match="list boom"):
            _check_file_transfer_enabled(NAME, REGION)


class TestGetDataEndpoint:
    def test_env_override_skips_control_plane(self, cp_install, cp_binder, monkeypatch):
        monkeypatch.setenv("AGENTARTS_RUNTIME_DATA_ENDPOINT", "example.com")
        api = cp_install(FakeControlApi(cp_binder))
        assert _get_data_endpoint(NAME, REGION) == "https://example.com"
        assert api.show_calls == []
        assert api.list_calls == []

    def test_by_name_returns_top_level_access_endpoint(self, cp_install, cp_binder, monkeypatch):
        monkeypatch.delenv("AGENTARTS_RUNTIME_DATA_ENDPOINT", raising=False)
        cp_install(FakeControlApi(cp_binder))
        assert _get_data_endpoint(NAME, REGION) == ACCESS

    def test_by_id_returns_top_level_access_endpoint(self, cp_install, cp_binder, monkeypatch):
        monkeypatch.delenv("AGENTARTS_RUNTIME_DATA_ENDPOINT", raising=False)
        api = cp_install(FakeControlApi(cp_binder))
        assert _get_data_endpoint(NAME, REGION, agent_id="rt-1") == ACCESS
        assert api.list_calls == []
        assert api.show_calls[0].runtime_id == "rt-1"

    def test_no_match_returns_empty(self, cp_install, cp_binder, monkeypatch):
        monkeypatch.delenv("AGENTARTS_RUNTIME_DATA_ENDPOINT", raising=False)
        cp_install(FakeControlApi(cp_binder, items=[]))
        # Original behaviour: empty string (not None) when nothing found.
        assert _get_data_endpoint(NAME, REGION) == ""

    def test_missing_access_endpoint_returns_empty(self, cp_install, cp_binder, monkeypatch):
        monkeypatch.delenv("AGENTARTS_RUNTIME_DATA_ENDPOINT", raising=False)
        cp_install(FakeControlApi(cp_binder, show=show_payload(access_endpoint=None)))
        assert _get_data_endpoint(NAME, REGION) == ""

    def test_access_endpoint_https_normalized(self, cp_install, cp_binder, monkeypatch):
        monkeypatch.delenv("AGENTARTS_RUNTIME_DATA_ENDPOINT", raising=False)
        cp_install(FakeControlApi(cp_binder, show=show_payload(access_endpoint="rt-1.example.com")))
        assert _get_data_endpoint(NAME, REGION) == "https://rt-1.example.com"

    def test_nested_access_endpoint_is_not_used(self, cp_install, cp_binder, monkeypatch):
        # The nested version_detail.invoke_config.access_endpoint fallback was
        # dropped: only the top-level field of the generated show response counts.
        monkeypatch.delenv("AGENTARTS_RUNTIME_DATA_ENDPOINT", raising=False)
        cp_install(FakeControlApi(
            cp_binder, show=show_payload(access_endpoint=None, nested_access_endpoint=ACCESS)))
        assert _get_data_endpoint(NAME, REGION) == ""

    def test_top_level_access_endpoint_wins_over_nested(self, cp_install, cp_binder, monkeypatch):
        monkeypatch.delenv("AGENTARTS_RUNTIME_DATA_ENDPOINT", raising=False)
        cp_install(FakeControlApi(cp_binder, show=show_payload(
            access_endpoint="https://top-level.example.com", nested_access_endpoint=ACCESS)))
        assert _get_data_endpoint(NAME, REGION) == "https://top-level.example.com"

    def test_show_http_error_propagates(self, cp_install, cp_binder, monkeypatch):
        monkeypatch.delenv("AGENTARTS_RUNTIME_DATA_ENDPOINT", raising=False)
        cp_install(FakeControlApi(cp_binder, show_exc=RuntimeError("show boom")))
        with pytest.raises(RuntimeError, match="show boom"):
            _get_data_endpoint(NAME, REGION, agent_id="rt-1")
