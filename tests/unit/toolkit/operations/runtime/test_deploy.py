"""Unit tests for deploy.py after migrating create_agentarts_runtime to the raw
control-plane channel (generated create_core_runtime / update_core_runtime; the
request-side supplement carries url_match_type on create).

The generated client's network methods are faked; the real upstream binder and
serializer are used so request bodies and response binding are exercised faithfully.
The generated create/update responses declare no access_endpoint: the deploy
summary reads the top-level access_endpoint of a show_core_runtime call made right
after the create/update, and omits the line when that call fails or returns
nothing. Assertions cover the create/update decision, the fields sent, the
returned dict and the exact user-facing messages, which must stay unchanged.
"""

from types import SimpleNamespace
from unittest.mock import patch

import pytest
from huaweicloudsdkagentarts.v1 import AgentArtsClient, model
from huaweicloudsdkcore.utils.http_utils import sanitize_for_serialization
from rich.panel import Panel

from agentarts.toolkit.operations.runtime import deploy as deploy_mod
from agentarts.toolkit.operations.runtime.deploy import (
    DeployMode,
    create_agentarts_runtime,
    deploy_project,
)
from agentarts.toolkit.utils.runtime.config import (
    AgentArtsConfig,
    AgentArtsRuntimeConfig,
    LifecycleConfig,
    SessionStorageConfig,
    SfsTurboConfig,
    StorageConfig,
)

REGION = "cn-north-4"
IMAGE = "swr.cn-north-4.myhuaweicloud.com/org/repo:latest"
ACCESS = "https://agent-123.agentarts.cn-north-4.myhuaweicloud.com"

# The create/update response. The nested access_endpoint is what the service
# has been observed to send; the generated response models do not declare it.
RESP_PAYLOAD = {
    "id": "agent-123",
    "name": "test-agent",
    "latest_version": "v1",
    "status": "READY",
    "version_detail": {
        "version": "v1",
        "invoke_config": {
            "port": 8080,
            "protocol": "HTTP",
            "file_transfer_config": {"enabled": False},
            "url_match_type": "ACCURATE_MATCH",
            "access_endpoint": "https://nested.agentarts.cn-north-4.myhuaweicloud.com",
        },
    },
}

# The show response: access_endpoint is the top-level field declared by the
# generated ShowCoreRuntimeResponse.
SHOW_PAYLOAD = {
    "id": "agent-123",
    "name": "test-agent",
    "latest_version": "v1",
    "status": "READY",
    "access_endpoint": ACCESS,
    "version_detail": {"version": "v1", "invoke_config": {"port": 8080, "protocol": "HTTP"}},
}


@pytest.fixture(scope="module")
def binder():
    client = object.__new__(AgentArtsClient)
    client.model_package = model
    return client


class FakeApi:
    """Fakes only the network; delegates binding to the real upstream client.

    ``create_core_runtime`` / ``update_core_runtime`` / ``show_core_runtime``
    mirror the generated methods (http_info from the upstream classmethods,
    response bound under ``http_info["response_type"]``). ``timeline`` records
    the generated methods in call order.
    """

    def __init__(self, binder, items=None, resp=None, call_exc=None, list_exc=None, *,
                 show=None, show_exc=None):
        self._b = binder
        self._items = items if items is not None else []
        self._resp = resp if resp is not None else RESP_PAYLOAD
        self._show = show if show is not None else SHOW_PAYLOAD
        self._call_exc = call_exc
        self._show_exc = show_exc
        self._list_exc = list_exc
        self.list_calls = []
        self.api_calls = []
        self.show_calls = []
        self.timeline = []

    def _deserialize(self, data, klass):
        return self._b._deserialize(data, klass)

    def list_core_runtimes(self, request):
        self.timeline.append("list_core_runtimes")
        self.list_calls.append(request)
        if self._list_exc is not None:
            raise self._list_exc
        return self._b._deserialize(
            {"items": self._items, "total": len(self._items)}, "ListCoreRuntimesResponse"
        )

    def _respond(self, http_info, payload, exc):
        if exc is not None:
            raise exc
        return self._b._deserialize(payload, http_info["response_type"])

    def create_core_runtime(self, request):
        self.timeline.append("create_core_runtime")
        http_info = AgentArtsClient._create_core_runtime_http_info(request)
        self.api_calls.append(http_info)
        return self._respond(http_info, self._resp, self._call_exc)

    def update_core_runtime(self, request):
        self.timeline.append("update_core_runtime")
        http_info = AgentArtsClient._update_core_runtime_http_info(request)
        self.api_calls.append(http_info)
        return self._respond(http_info, self._resp, self._call_exc)

    def show_core_runtime(self, request):
        self.timeline.append("show_core_runtime")
        http_info = AgentArtsClient._show_core_runtime_http_info(request)
        self.show_calls.append(http_info)
        return self._respond(http_info, self._show, self._show_exc)


@pytest.fixture
def harness(monkeypatch, binder):
    messages = []
    monkeypatch.setattr(deploy_mod, "echo_success", lambda m: messages.append(("success", m)))
    monkeypatch.setattr(deploy_mod, "echo_error", lambda m: messages.append(("error", m)))
    monkeypatch.setattr(deploy_mod, "console", SimpleNamespace(print=lambda *a, **k: None))

    def install(api):
        monkeypatch.setattr(
            "agentarts.sdk.service.ControlPlaneClient",
            lambda *a, **k: SimpleNamespace(sync_client=api),
        )
        return api

    return SimpleNamespace(messages=messages, install=install, binder=binder)


def sent_body(api):
    return sanitize_for_serialization(api.api_calls[0]["body"])


class TestDeployMode:
    """Tests for DeployMode enum."""

    def test_has_local_mode(self):
        assert DeployMode.LOCAL.value == "local"

    def test_has_cloud_mode(self):
        assert DeployMode.CLOUD.value == "cloud"


class TestCreateAgentartsRuntime:
    """Tests for create_agentarts_runtime() (create branch, no existing runtime)."""

    def test_creates_runtime_with_default_description(self, harness):
        api = harness.install(FakeApi(harness.binder))
        result = create_agentarts_runtime("test-agent", IMAGE, REGION)
        assert result is not None
        assert result["id"] == "agent-123"
        assert api.api_calls[0]["method"] == "POST"

    def test_description_includes_toolkit_info(self, harness):
        api = harness.install(FakeApi(harness.binder))
        create_agentarts_runtime("test-agent", IMAGE, REGION)
        assert "AgentArts SDK Toolkit" in sent_body(api)["description"]

    def test_uses_custom_description(self, harness):
        api = harness.install(FakeApi(harness.binder))
        create_agentarts_runtime("test-agent", IMAGE, REGION, description="My custom description")
        assert sent_body(api)["description"] == "My custom description"

    def test_storage_config_absent_passes_none(self, harness):
        api = harness.install(FakeApi(harness.binder))
        create_agentarts_runtime("test-agent", IMAGE, REGION)
        assert api.api_calls[0]["body"].storage_config is None

    def test_lifecycle_config_absent_passes_none(self, harness):
        api = harness.install(FakeApi(harness.binder))
        create_agentarts_runtime("test-agent", IMAGE, REGION)
        assert api.api_calls[0]["body"].lifecycle_config is None

    def test_lifecycle_config_forwarded(self, harness):
        api = harness.install(FakeApi(harness.binder))
        agent_config = AgentArtsConfig(runtime=AgentArtsRuntimeConfig(
            lifecycle_config=LifecycleConfig(idle_session_timeout_sec=600, max_alive_time_sec=86400)))
        create_agentarts_runtime("test-agent", IMAGE, REGION, agent_config=agent_config)
        assert sent_body(api)["lifecycle_config"] == {
            "idle_session_timeout_sec": 600, "max_alive_time_sec": 86400}

    def test_storage_config_null_placeholder_does_not_break_deploy(self, harness):
        api = harness.install(FakeApi(harness.binder))
        agent_config = AgentArtsConfig(runtime=AgentArtsRuntimeConfig(
            storage_config=StorageConfig(sfs_turbo=SfsTurboConfig())))
        result = create_agentarts_runtime("test-agent", IMAGE, REGION, agent_config=agent_config)
        assert result is not None
        assert api.api_calls[0]["body"].storage_config is None

    def test_storage_config_partial_without_id_not_blocked(self, harness):
        api = harness.install(FakeApi(harness.binder))
        agent_config = AgentArtsConfig(runtime=AgentArtsRuntimeConfig(
            storage_config=StorageConfig(sfs_turbo=SfsTurboConfig(sfs_path="/share/sub", mount_path="/data"))))
        result = create_agentarts_runtime("test-agent", IMAGE, REGION, agent_config=agent_config)
        assert result is not None
        assert api.api_calls[0]["body"].storage_config is None

    def test_storage_config_forwarded(self, harness):
        api = harness.install(FakeApi(harness.binder))
        agent_config = AgentArtsConfig(runtime=AgentArtsRuntimeConfig(
            storage_config=StorageConfig(sfs_turbo=SfsTurboConfig(
                sfs_turbo_id="12345678-1234-1234-1234-123456789012",
                sfs_path="/share/sub", mount_path="/data", read_only=True))))
        create_agentarts_runtime("test-agent", IMAGE, REGION, agent_config=agent_config)
        assert sent_body(api)["storage_config"] == {"sfs_turbo": [{
            "sfs_turbo_id": "12345678-1234-1234-1234-123456789012",
            "sfs_path": "/share/sub", "mount_path": "/data", "read_only": True}]}

    def test_storage_config_session_storage_only_forwarded(self, harness):
        api = harness.install(FakeApi(harness.binder))
        agent_config = AgentArtsConfig(runtime=AgentArtsRuntimeConfig(
            storage_config=StorageConfig(session_storage=SessionStorageConfig(mount_path="/home/user/sessions"))))
        create_agentarts_runtime("test-agent", IMAGE, REGION, agent_config=agent_config)
        assert sent_body(api)["storage_config"] == {"session_storage": {"mount_path": "/home/user/sessions"}}

    def test_storage_config_both_fields_forwarded(self, harness):
        api = harness.install(FakeApi(harness.binder))
        agent_config = AgentArtsConfig(runtime=AgentArtsRuntimeConfig(
            storage_config=StorageConfig(
                sfs_turbo=SfsTurboConfig(sfs_turbo_id="12345678-1234-1234-1234-123456789012", mount_path="/data"),
                session_storage=SessionStorageConfig(mount_path="/home/user/sessions"))))
        create_agentarts_runtime("test-agent", IMAGE, REGION, agent_config=agent_config)
        assert sent_body(api)["storage_config"] == {
            "sfs_turbo": [{"sfs_turbo_id": "12345678-1234-1234-1234-123456789012", "mount_path": "/data"}],
            "session_storage": {"mount_path": "/home/user/sessions"}}

    def test_storage_config_requires_mount_path_when_id_set(self, harness):
        api = harness.install(FakeApi(harness.binder))
        agent_config = AgentArtsConfig(runtime=AgentArtsRuntimeConfig(
            storage_config=StorageConfig(sfs_turbo=SfsTurboConfig(
                sfs_turbo_id="12345678-1234-1234-1234-123456789012", sfs_path="/share/sub"))))
        result = create_agentarts_runtime("test-agent", IMAGE, REGION, agent_config=agent_config)
        assert result is None
        assert api.api_calls == []
        assert any("mount_path is required" in m for _, m in harness.messages)


class TestCreateUpdateDecision:
    """The upsert decision and the supplement fields on the wire."""

    def test_existing_runtime_triggers_update(self, harness):
        api = harness.install(FakeApi(harness.binder, items=[{"id": "rt-9", "name": "test-agent"}]))
        result = create_agentarts_runtime("test-agent", IMAGE, REGION)
        assert result is not None
        call = api.api_calls[0]
        assert call["method"] == "PUT"
        assert call["resource_path"] == "/v1/core/runtimes/{runtime_id}"
        assert call["path_params"] == {"runtime_id": "rt-9"}
        # The plain generated update call: no swapped response type.
        assert call["response_type"] == "UpdateCoreRuntimeResponse"

    def test_no_match_triggers_create(self, harness):
        api = harness.install(FakeApi(harness.binder, items=[]))
        create_agentarts_runtime("test-agent", IMAGE, REGION)
        call = api.api_calls[0]
        assert call["method"] == "POST"
        assert call["resource_path"] == "/v1/core/runtimes"
        assert call["response_type"] == "CreateCoreRuntimeResponse"

    def test_exact_name_filter_ignores_partial_match(self, harness):
        api = harness.install(FakeApi(harness.binder, items=[{"id": "rt-x", "name": "test-agent-canary"}]))
        create_agentarts_runtime("test-agent", IMAGE, REGION)
        assert api.api_calls[0]["method"] == "POST"
        assert api.list_calls[0].name == "test-agent"
        assert api.list_calls[0].match_type == "EXACT"

    def test_create_invoke_config_carries_supplement_fields(self, harness):
        api = harness.install(FakeApi(harness.binder))
        create_agentarts_runtime("test-agent", IMAGE, REGION)
        invoke = sent_body(api)["invoke_config"]
        assert invoke == {"protocol": "HTTP", "port": 8080,
                          "file_transfer_config": {"enabled": False},
                          "url_match_type": "ACCURATE_MATCH"}

    def test_update_invoke_config_sends_only_upstream_fields(self, harness):
        # Aligned with the upstream update definition: port/protocol only.
        api = harness.install(FakeApi(harness.binder, items=[{"id": "rt-9", "name": "test-agent"}]))
        create_agentarts_runtime("test-agent", IMAGE, REGION)
        invoke = sent_body(api)["invoke_config"]
        assert invoke == {"port": 8080, "protocol": "HTTP"}

    def test_update_body_omits_create_only_fields(self, harness):
        # network_config/agent_gateway_id/arch exist on the create body only upstream.
        from agentarts.toolkit.utils.runtime.config import NetworkConfig
        api = harness.install(FakeApi(harness.binder, items=[{"id": "rt-9", "name": "test-agent"}]))
        agent_config = AgentArtsConfig(runtime=AgentArtsRuntimeConfig(
            network_config=NetworkConfig(network_mode="PUBLIC"), agent_gateway_id="gw-1"))
        create_agentarts_runtime("test-agent", IMAGE, REGION, agent_config=agent_config)
        body = sent_body(api)
        assert "network_config" not in body
        assert "agent_gateway_id" not in body
        assert "arch" not in body

    def test_identity_placeholder_emits_iam_only(self, harness):
        api = harness.install(FakeApi(harness.binder))
        agent_config = AgentArtsConfig(runtime=AgentArtsRuntimeConfig())
        create_agentarts_runtime("test-agent", IMAGE, REGION, agent_config=agent_config)
        assert sent_body(api)["identity_configuration"] == {"authorizer_type": "IAM"}

    def test_returned_dict_access_endpoint_comes_from_show_after_create(self, harness):
        # The generated create response binds no access_endpoint; the deploy
        # summary value is the top-level field of the show call made right after.
        api = harness.install(FakeApi(harness.binder))
        result = create_agentarts_runtime("test-agent", IMAGE, REGION)
        assert result["access_endpoint"] == ACCESS
        assert api.timeline == ["list_core_runtimes", "create_core_runtime", "show_core_runtime"]
        assert api.show_calls[0]["method"] == "GET"
        assert api.show_calls[0]["resource_path"] == "/v1/core/runtimes/{runtime_id}"
        assert api.show_calls[0]["path_params"] == {"runtime_id": "agent-123"}

    def test_show_after_update_uses_the_existing_runtime_id(self, harness):
        api = harness.install(FakeApi(harness.binder, items=[{"id": "rt-9", "name": "test-agent"}]))
        result = create_agentarts_runtime("test-agent", IMAGE, REGION)
        assert result["access_endpoint"] == ACCESS
        assert api.timeline == ["list_core_runtimes", "update_core_runtime", "show_core_runtime"]
        assert api.show_calls[0]["path_params"] == {"runtime_id": "rt-9"}

    def test_nested_access_endpoint_is_not_used(self, harness):
        # RESP_PAYLOAD carries only the nested version_detail.invoke_config
        # value: it is not bound by the generated response and not a fallback.
        api = harness.install(FakeApi(harness.binder, show={**SHOW_PAYLOAD, "access_endpoint": None}))
        result = create_agentarts_runtime("test-agent", IMAGE, REGION)
        assert result is not None
        assert "access_endpoint" not in result
        assert "access_endpoint" not in result["version_detail"]["invoke_config"]

    @pytest.mark.parametrize("show", [
        {},
        {"id": "agent-123", "access_endpoint": ""},
        {"id": "agent-123", "version_detail": {"version": "v1", "invoke_config": {
            "access_endpoint": "https://nested.agentarts.cn-north-4.myhuaweicloud.com"}}},
    ])
    def test_show_without_access_endpoint_omits_it(self, harness, show):
        api = harness.install(FakeApi(harness.binder, show=show))
        result = create_agentarts_runtime("test-agent", IMAGE, REGION)
        assert result is not None
        assert result["id"] == "agent-123"
        assert "access_endpoint" not in result

    def test_show_failure_does_not_fail_the_deploy(self, harness):
        api = harness.install(FakeApi(harness.binder, show_exc=RuntimeError("show boom")))
        result = create_agentarts_runtime("test-agent", IMAGE, REGION)
        assert result is not None
        assert result["id"] == "agent-123"
        assert "access_endpoint" not in result
        assert not any(kind == "error" for kind, _ in harness.messages)

    def test_success_message_exact(self, harness):
        harness.install(FakeApi(harness.binder))
        create_agentarts_runtime("test-agent", IMAGE, REGION)
        assert ("success",
                "Runtime 'test-agent(v1)'created/updated successfully with [dim]ID: agent-123[/dim]"
                ) in harness.messages


class TestCreateAgentartsRuntimeFailure:
    """Failure branches keep the exact error prefix and return None."""

    def test_list_failure_returns_none(self, harness):
        harness.install(FakeApi(harness.binder, list_exc=RuntimeError("boom")))
        result = create_agentarts_runtime("test-agent", IMAGE, REGION)
        assert result is None
        assert ("error", "Failed to create runtime: boom") in harness.messages

    def test_call_failure_returns_none(self, harness):
        harness.install(FakeApi(harness.binder, call_exc=RuntimeError("kaboom")))
        result = create_agentarts_runtime("test-agent", IMAGE, REGION)
        assert result is None
        assert ("error", "Failed to create runtime: kaboom") in harness.messages


class TestDeployProject:
    """Tests for deploy_project() function."""

    @patch("agentarts.toolkit.operations.runtime.deploy.check_docker_available")
    @patch("agentarts.toolkit.operations.runtime.deploy.check_dockerfile_exists")
    def test_returns_false_when_no_config(self, mock_docker, mock_dockerfile, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        result = deploy_project()
        assert result is False

    @patch("agentarts.toolkit.operations.runtime.deploy.check_docker_available")
    def test_returns_false_when_docker_not_available(self, mock_docker, tmp_path, monkeypatch):
        mock_docker.return_value = False
        config_content = """
default_agent: test-agent
agents:
  test-agent:
    base:
      name: test-agent
      entrypoint: agent:app
      region: cn-north-4
    swr_config:
      organization: test-org
      repository: test-repo
"""
        (tmp_path / ".agentarts_config.yaml").write_text(config_content)
        monkeypatch.chdir(tmp_path)
        result = deploy_project()
        assert result is False

    @patch("agentarts.toolkit.operations.runtime.deploy.check_docker_available")
    @patch("agentarts.toolkit.operations.runtime.deploy.check_dockerfile_exists")
    @patch("agentarts.toolkit.operations.runtime.deploy.build_docker_image")
    @patch("agentarts.toolkit.operations.runtime.deploy.run_container")
    def test_local_mode_runs_container(self, mock_build, mock_run, mock_docker, mock_dockerfile, tmp_path, monkeypatch):
        mock_build.return_value = True
        mock_run.return_value = True
        mock_docker.return_value = True
        mock_dockerfile.return_value = True
        config_content = """
default_agent: test-agent
agents:
  test-agent:
    base:
      name: test-agent
      entrypoint: agent:app
      region: cn-north-4
    swr_config:
      organization: test-org
      repository: test-repo
    runtime:
      invoke_config:
        port: 8080
"""
        (tmp_path / ".agentarts_config.yaml").write_text(config_content)
        (tmp_path / "Dockerfile").write_text("FROM python:3.10-slim")
        monkeypatch.chdir(tmp_path)
        result = deploy_project(mode=DeployMode.LOCAL)
        assert result is True


class TestDeployProjectSummary:
    """The summary panel reads the access endpoint from the follow-up show call."""

    CONFIG = """
default_agent: test-agent
agents:
  test-agent:
    base:
      name: test-agent
      entrypoint: agent:app
      region: cn-north-4
    swr_config:
      organization: test-org
      repository: test-repo
    runtime:
      artifact_source:
        url: swr.cn-north-4.myhuaweicloud.com/org/repo:latest
"""

    def cloud_deploy(self, tmp_path, monkeypatch, harness, api):
        """Run a ``--skip-build`` cloud deploy against ``api``; return the summary."""
        (tmp_path / ".agentarts_config.yaml").write_text(self.CONFIG)
        monkeypatch.chdir(tmp_path)
        harness.install(api)
        panels = []
        monkeypatch.setattr(
            deploy_mod, "console",
            SimpleNamespace(print=lambda *a, **k: panels.extend(p for p in a if isinstance(p, Panel))),
        )
        assert deploy_project(mode=DeployMode.CLOUD, skip_build=True) is True
        return panels[-1].renderable

    def test_summary_shows_access_endpoint_from_show_after_create(self, tmp_path, monkeypatch, harness):
        api = FakeApi(harness.binder)
        summary = self.cloud_deploy(tmp_path, monkeypatch, harness, api)
        assert api.timeline == ["list_core_runtimes", "create_core_runtime", "show_core_runtime"]
        assert "Access Endpoint:[/cyan] [white]" + ACCESS in summary

    def test_summary_omits_access_endpoint_when_show_fails(self, tmp_path, monkeypatch, harness):
        api = FakeApi(harness.binder, show_exc=RuntimeError("show boom"))
        summary = self.cloud_deploy(tmp_path, monkeypatch, harness, api)
        assert "Access Endpoint" not in summary
        assert "Runtime ID:[/cyan] [white]agent-123" in summary

    def test_summary_omits_access_endpoint_when_show_returns_none(self, tmp_path, monkeypatch, harness):
        api = FakeApi(harness.binder, show={"id": "agent-123", "access_endpoint": None})
        summary = self.cloud_deploy(tmp_path, monkeypatch, harness, api)
        assert "Access Endpoint" not in summary
