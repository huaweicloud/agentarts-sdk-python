"""Memory space operations (management plane) after migrating to the raw
control-plane channel.

The generated client is faked, so no network access occurs; the space responses
are built from the service's flat JSON with the real upstream binder. Assertions
cover the SpaceResult/SpaceListResult return values, the exact user-facing error
text, and the generated request fields (the payload the legacy client sent).
Data-plane memory operations are out of scope here.
"""

import logging
from types import SimpleNamespace

import pytest
from huaweicloudsdkagentarts.v1 import (
    AgentArtsClient,
    CoreSpaceSummary,
    CreateCoreSpaceApiKeyResponse,
    CreateCoreSpaceResponse,
    DeleteCoreSpaceResponse,
    ListCoreSpacesResponse,
    ShowCoreSpaceResponse,
    UpdateCoreSpaceResponse,
    model,
)
from huaweicloudsdkcore.exceptions.exceptions import ClientRequestException, SdkError

from agentarts.sdk.service.http_client import MemoryAPIException
from agentarts.toolkit.operations.memory import space as space_mod

REGION = "cn-southwest-2"

# The flat JSON the service returns for a space. Upstream 3.1.227 declares these
# fields on show/create/update responses themselves (no ``body`` wrapper).
SPACE_PAYLOAD = {
    "id": "sp-1",
    "name": "n",
    "status": "ACTIVE",
    "message_ttl_hours": 168,
    "memory_extract_enabled": False,
}


@pytest.fixture(scope="module")
def binder():
    """A real AgentArtsClient deserializer without credentials/network."""
    client = object.__new__(AgentArtsClient)
    client.model_package = model
    return client


class FakeApi:
    """Fakes only the network.

    ``payloads`` maps a method to ``(response class, JSON)``; the JSON is bound
    with the real upstream binder, exactly as the generated client does, so the
    operations receive generated response classes built from the wire format.
    """

    def __init__(self, responses=None, error=None, payloads=None, binder=None):
        self.calls = []
        self._responses = responses or {}
        self._payloads = payloads or {}
        self._binder = binder
        self._error = error

    def __getattr__(self, name):
        def _call(request):
            self.calls.append((name, request))
            if self._error is not None:
                raise self._error
            if name in self._payloads:
                response_cls, payload = self._payloads[name]
                return self._binder._deserialize(payload, response_cls)
            return self._responses.get(name)
        return _call

    def request_for(self, name):
        return next(req for meth, req in self.calls if meth == name)


@pytest.fixture
def install(monkeypatch):
    def _install(api):
        monkeypatch.setattr(
            "agentarts.sdk.service.ControlPlaneClient",
            lambda *a, **k: SimpleNamespace(sync_client=api),
        )
        return api
    return _install


def _key_responses(binder):
    return FakeApi(
        binder=binder,
        payloads={
            "create_core_space_api_key": (
                CreateCoreSpaceApiKeyResponse, {"id": "key-1", "api_key": "secret"}),
            "create_core_space": (CreateCoreSpaceResponse, SPACE_PAYLOAD),
        },
    )


@pytest.mark.parametrize("response_cls", [
    CreateCoreSpaceResponse, ShowCoreSpaceResponse, UpdateCoreSpaceResponse,
])
def test_space_responses_declare_space_fields_without_body(response_cls):
    # The operations read the space from the response object itself.
    assert "body" not in response_cls.openapi_types
    assert {"id", "name", "status", "message_ttl_hours"} <= set(response_cls.openapi_types)


def test_create_space_success(install, binder):
    api = install(_key_responses(binder))
    result = space_mod.create_space(name="n", region=REGION)

    assert result.success is True
    assert result.space_id == "sp-1"
    assert result.space["id"] == "sp-1"
    assert result.space["status"] == "ACTIVE"
    # plaintext key and its id are injected exactly as the legacy control plane did
    assert result.space["api_key"] == "secret"
    assert result.space["api_key_id"] == "key-1"

    body = api.request_for("create_core_space").body
    assert body.name == "n"
    assert body.message_ttl_hours == 168
    assert body.api_key_id == "key-1"
    assert body.network_access == {"public_access_enable": True}


def test_create_space_private_network(install, binder):
    api = install(_key_responses(binder))
    space_mod.create_space(
        name="n", public_access_enable=False,
        private_vpc_id="vpc-1", private_subnet_id="subnet-1", region=REGION)

    body = api.request_for("create_core_space").body
    assert body.network_access == {
        "public_access_enable": False,
        "private_access_config": {"enable": True, "vpc_id": "vpc-1", "subnet_id": "subnet-1"},
    }


def test_create_space_failure(install):
    install(FakeApi(error=ClientRequestException(400, SdkError(error_code="AGENTARTS.0001", error_msg="bad request"))))
    result = space_mod.create_space(name="n", region=REGION)

    assert result.success is False
    assert result.space_id is None
    assert result.error == "[AGENTARTS.0001] HTTP 400: bad request"


def test_get_space_success(install, binder):
    api = install(FakeApi(
        binder=binder,
        payloads={"show_core_space": (ShowCoreSpaceResponse, SPACE_PAYLOAD)},
    ))
    result = space_mod.get_space(space_id="sp-1", region=REGION)

    assert result.success is True
    assert result.space_id == "sp-1"
    assert result.space["id"] == "sp-1"
    assert api.request_for("show_core_space").space_id == "sp-1"


def test_get_space_not_found(install):
    install(FakeApi(error=ClientRequestException(404, SdkError(error_code="AGENTARTS.0404", error_msg="space not found"))))
    result = space_mod.get_space(space_id="missing", region=REGION)

    assert result.success is False
    assert result.space_id == "missing"
    assert result.error == "[AGENTARTS.0404] HTTP 404: space not found"


def test_list_spaces_success(install):
    api = install(FakeApi({"list_core_spaces": ListCoreSpacesResponse(
        spaces=[CoreSpaceSummary(id="sp-1", name="n", status="ACTIVE", message_ttl_hours=168)], total=1)}))
    result = space_mod.list_spaces(limit=10, offset=0, region=REGION)

    assert result.success is True
    assert result.total == 1
    assert result.spaces[0]["id"] == "sp-1"
    request = api.request_for("list_core_spaces")
    assert request.limit == 10
    assert request.offset == 0


def test_list_spaces_failure(install):
    install(FakeApi(error=ClientRequestException(403, SdkError(error_code="DENY", error_msg="forbidden"))))
    result = space_mod.list_spaces(region=REGION)

    assert result.success is False
    assert result.error == "[DENY] HTTP 403: forbidden"


def test_update_space_success(install, binder):
    api = install(FakeApi(
        binder=binder,
        payloads={"update_core_space": (UpdateCoreSpaceResponse, {**SPACE_PAYLOAD, "message_ttl_hours": 336})},
    ))
    result = space_mod.update_space(
        space_id="sp-1", message_ttl_hours=336, enable_memory_extract=True, region=REGION)

    assert result.success is True
    assert result.space_id == "sp-1"
    assert result.space["message_ttl_hours"] == 336
    request = api.request_for("update_core_space")
    assert request.space_id == "sp-1"
    assert request.body.message_ttl_hours == 336
    # the operation's enable_memory_extract maps to the generated memory_extract_enabled
    assert request.body.memory_extract_enabled is True


def test_update_space_failure(install):
    install(FakeApi(error=ClientRequestException(404, SdkError(error_code="NF", error_msg="no space"))))
    result = space_mod.update_space(space_id="missing", description="x", region=REGION)

    assert result.success is False
    assert result.space_id == "missing"
    assert result.error == "[NF] HTTP 404: no space"


def test_delete_space_success(install):
    api = install(FakeApi({"delete_core_space": DeleteCoreSpaceResponse()}))
    result = space_mod.delete_space(space_id="sp-1", region=REGION)

    assert result.success is True
    assert result.space_id == "sp-1"
    assert api.request_for("delete_core_space").space_id == "sp-1"


def test_delete_space_failure(install):
    install(FakeApi(error=ClientRequestException(404, SdkError(error_code="NF", error_msg="no space"))))
    result = space_mod.delete_space(space_id="missing", region=REGION)

    assert result.success is False
    assert result.space_id == "missing"
    assert result.error == "[NF] HTTP 404: no space"


def test_invoke_logs_failure_with_operation_label(caplog):
    control = SimpleNamespace(endpoint="https://cp.internal", timeout=30.0, retry_times=0)
    api = FakeApi(error=ClientRequestException(404, SdkError(error_code="NF", error_msg="no space")))

    with (
        caplog.at_level(logging.ERROR, logger="agentarts.sdk.service.control_plane_client"),
        pytest.raises(MemoryAPIException),
    ):
        space_mod._invoke(control, "show_core_space", lambda: api.show_core_space(None))

    text = caplog.text
    assert "operation=show_core_space" in text
    assert "classification=service-side" in text
    assert "status=404" in text
    assert "no space" not in text
