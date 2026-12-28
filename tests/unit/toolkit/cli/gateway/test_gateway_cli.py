"""Gateway CLI commands after migrating the management plane to the raw
control-plane channel.

The generated client is faked, so no network access occurs. Assertions cover the
exact user-facing text (success lines, ``Total ...`` counts, JSON body including
key order, service-error and transport-error wording) and the exit behaviour,
which must stay identical to the pre-migration CLI. The legacy high-level
``GatewayClient`` is not involved here and is left untouched.
"""

import importlib
import logging
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from huaweicloudsdkagentarts.v1 import (
    CoreGatewaySummary,
    CoreGatewayTarget,
    CoreGatewayTargetSummary,
    CreateCoreGatewayResponse,
    CreateCoreGatewayTargetResponse,
    DeleteCoreGatewayResponse,
    DeleteCoreGatewayTargetResponse,
    ListCoreGatewaysResponse,
    ListCoreGatewayTargetsResponse,
    ShowCoreGatewayResponse,
    ShowCoreGatewayTargetResponse,
    UpdateCoreGatewayResponse,
    UpdateCoreGatewayTargetResponse,
)
from huaweicloudsdkcore.exceptions.exceptions import (
    ConnectionException,
    SdkError,
    ServiceResponseException,
)
from typer.testing import CliRunner

gateway_module = importlib.import_module("agentarts.toolkit.cli.gateway.gateway")

GW = "gw-1"
TARGET = "t-1"
NOT_FOUND = ServiceResponseException(
    404, SdkError(error_code="AgentArts.02000100", error_msg="Resource not found.")
)
BAD_REQUEST = ServiceResponseException(
    400, SdkError(error_code="AgentArts.02000001", error_msg="Bad request")
)
TRANSPORT = ConnectionException("HTTPSConnection(host='127.0.0.1', port=9): refused")


class FakeApi:
    """Records generated-client calls; returns canned responses or raises."""

    def __init__(self, responses=None, error=None):
        self.calls = []
        self._responses = responses or {}
        self._error = error

    def __getattr__(self, name):
        def _call(request):
            self.calls.append((name, request))
            if self._error is not None:
                raise self._error
            return self._responses.get(name)
        return _call

    def request_for(self, name):
        return next(req for meth, req in self.calls if meth == name)


class FakeIAM:
    def __init__(self, error=None):
        self.calls = []
        self._error = error

    def create_agency_with_policy(self, **kwargs):
        self.calls.append(kwargs)
        if self._error is not None:
            raise self._error


@pytest.fixture
def harness(monkeypatch):
    messages = []
    monkeypatch.setattr(gateway_module, "echo_success", lambda m: messages.append(("success", m)))
    monkeypatch.setattr(gateway_module, "echo_error", lambda m: messages.append(("error", m)))
    monkeypatch.setattr(gateway_module, "echo_warning", lambda m: messages.append(("warning", m)))

    iam = FakeIAM()
    monkeypatch.setattr("agentarts.sdk.service.iam_client.IAMClient", lambda **k: iam)

    ssl_args = []

    def install(api):
        def factory(verify_ssl=True):
            ssl_args.append(verify_ssl)
            return SimpleNamespace(sync_client=api)
        monkeypatch.setattr(gateway_module, "_get_gateway_control", factory)
        return api

    return SimpleNamespace(
        messages=messages, install=install, runner=CliRunner(), iam=iam, ssl_args=ssl_args
    )


def run(harness, args, stdin=None):
    result = harness.runner.invoke(gateway_module.gateway, args, input=stdin)
    assert result.exit_code == 0, result.output
    return result


def texts(harness, kind):
    return [m for k, m in harness.messages if k == kind]


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #


def test_parse_json_valid():
    assert gateway_module._parse_json('{"key": "value"}') == {"key": "value"}


def test_parse_json_invalid():
    with pytest.raises(ValueError, match="Invalid JSON format"):
        gateway_module._parse_json('{"key": "value"')


def test_parse_json_empty():
    assert gateway_module._parse_json("") is None


def test_parse_json_none():
    assert gateway_module._parse_json(None) is None


def test_format_output_json():
    assert gateway_module._format_output({"key": "value"}) == '{\n  "key": "value"\n}'


def test_format_output_non_json():
    class NonSerializable:
        def __str__(self):
            return "NonSerializable object"

    assert gateway_module._format_output(NonSerializable()) == "NonSerializable object"


def test_format_output_keeps_key_order_indent_and_unicode():
    data = {"z": 1, "a": "接入华为云", "nested": {"b": 2, "a": 1}}
    assert gateway_module._format_output(data) == (
        '{\n  "z": 1,\n  "a": "接入华为云",\n  "nested": {\n    "b": 2,\n    "a": 1\n  }\n}'
    )


def test_handle_error_with_error_fields(harness):
    result = SimpleNamespace(data={"error_code": "400", "error_msg": "Bad request"}, error=None)
    gateway_module._handle_error("test operation", result)
    assert harness.messages == [("error", "Error test operation (Code: 400): Bad request")]


def test_handle_error_without_error_fields(harness):
    result = SimpleNamespace(data={"message": "Unknown error"}, error="Connection failed")
    gateway_module._handle_error("test operation", result)
    assert harness.messages == [
        ("error", 'Error test operation: {\n  "message": "Unknown error"\n}')
    ]


def test_handle_error_falls_back_to_error_text(harness):
    result = SimpleNamespace(data=None, error="Request error: boom")
    gateway_module._handle_error("listing gateways", result)
    assert harness.messages == [("error", "Error listing gateways: Request error: boom")]


def test_get_gateway_control_returns_control_plane_client(monkeypatch):
    api = object()
    seen = {}

    class FakeControl:
        def __init__(self, *a, **k):
            seen.update(k)
            self.sync_client = api

    monkeypatch.setattr("agentarts.sdk.service.ControlPlaneClient", FakeControl)
    control = gateway_module._get_gateway_control(verify_ssl=True)
    assert isinstance(control, FakeControl)
    assert control.sync_client is api
    assert seen == {"verify_ssl": True}


def test_get_gateway_control_skip_ssl(monkeypatch):
    api = object()
    seen = {}

    class FakeControl:
        def __init__(self, *a, **k):
            seen.update(k)
            self.sync_client = api

    monkeypatch.setattr("agentarts.sdk.service.ControlPlaneClient", FakeControl)
    control = gateway_module._get_gateway_control(verify_ssl=False)
    assert control.sync_client is api
    assert seen == {"verify_ssl": False}


def test_call_success_serializes_generated_response():
    response = ShowCoreGatewayResponse(gateway_id=GW, name="n")
    result = gateway_module._call(lambda: response)
    assert result.success is True
    assert result.status_code == 200
    assert result.data == {"gateway_id": GW, "name": "n"}


def test_call_none_response():
    result = gateway_module._call(lambda: None)
    assert result.success is True
    assert result.data is None


def test_call_service_error_maps_code_and_msg():
    def boom():
        raise NOT_FOUND

    result = gateway_module._call(boom)
    assert result.success is False
    assert result.status_code == 404
    assert result.data == {"error_code": "AgentArts.02000100", "error_msg": "Resource not found."}
    assert result.error == "Resource not found."


def test_call_transport_error_keeps_request_error_wording():
    def boom():
        raise TRANSPORT

    result = gateway_module._call(boom)
    assert result.success is False
    assert result.status_code == 0
    assert result.data is None
    assert result.error == f"Request error: {TRANSPORT}"


def test_call_logs_service_error_with_operation_label(caplog):
    control = SimpleNamespace(endpoint="https://cp.internal", timeout=5.0, retry_times=1)

    def boom():
        raise NOT_FOUND

    with caplog.at_level(logging.ERROR, logger="agentarts.sdk.service.control_plane_client"):
        gateway_module._call(boom, control, "show_core_gateway")

    text = caplog.text
    assert "operation=show_core_gateway" in text
    assert "classification=service-side" in text
    assert "status=404" in text
    assert "Resource not found." not in text


def test_call_logs_transport_error_with_operation_label(caplog):
    control = SimpleNamespace(endpoint="https://cp.internal", timeout=5.0, retry_times=1)

    def boom():
        raise TRANSPORT

    with caplog.at_level(logging.WARNING, logger="agentarts.sdk.service.control_plane_client"):
        gateway_module._call(boom, control, "list_core_gateways")

    text = caplog.text
    assert "operation=list_core_gateways" in text
    assert "classification=connection" in text
    assert "timeout=5.0" in text
    assert "retry_times=1" in text


# --------------------------------------------------------------------------- #
# gateway create
# --------------------------------------------------------------------------- #

CREATE_OK = {"create_core_gateway": CreateCoreGatewayResponse(gateway_id=GW, name="n")}
CREATE_JSON = '{\n  "gateway_id": "gw-1",\n  "name": "n"\n}'


def test_create_gateway_success(harness):
    api = harness.install(FakeApi(CREATE_OK))
    run(harness, ["create", "--name", "n", "--agency-name", "Agency"])
    assert harness.messages == [("success", "Gateway created successfully:"), ("success", CREATE_JSON)]
    assert api.calls[0][0] == "create_core_gateway"


def test_create_gateway_with_json_configs(harness):
    api = harness.install(FakeApi(CREATE_OK))
    run(harness, [
        "create", "--name", "n", "--agency-name", "Agency",
        "--protocol-configuration", '{"mcp": {"search_configuration": {}}}',
    ])
    body = api.request_for("create_core_gateway").body
    assert body.protocol_configuration == {"mcp": {"search_configuration": {}}}


def test_create_gateway_keeps_unknown_nested_user_keys(harness):
    api = harness.install(FakeApi(CREATE_OK))
    run(harness, [
        "create", "--name", "n", "--agency-name", "Agency",
        "--authorizer-configuration", '{"custom_jwt": {"jwks_uri": "https://x", "user_extra": 7}}',
    ])
    body = api.request_for("create_core_gateway").body
    assert body.authorizer_configuration == {
        "custom_jwt": {"jwks_uri": "https://x", "user_extra": 7}
    }


def test_create_gateway_defaults_and_agency_bootstrap(harness):
    api = harness.install(FakeApi(CREATE_OK))
    run(harness, ["create"])
    body = api.request_for("create_core_gateway").body
    assert body.name.startswith("gateway-")
    assert body.agency_name == "AgentArtsCoreGateway"
    assert body.log_delivery_configuration == {"enabled": False}
    assert body.outbound_network_configuration == {"network_mode": "public"}
    assert body.protocol_type == "mcp"
    assert body.authorizer_type == "iam"
    assert harness.iam.calls[0]["agency_name"] == "AgentArtsCoreGateway"
    assert harness.iam.calls[0]["policy_name"] == "AgentArtsCoreGatewayIdentityAgencyPolicy"


def test_create_gateway_agency_conflict_is_tolerated(harness, monkeypatch):
    harness.install(FakeApi(CREATE_OK))
    monkeypatch.setattr(
        "agentarts.sdk.service.iam_client.IAMClient",
        lambda **k: FakeIAM(RuntimeError("409 Conflict")),
    )
    run(harness, ["create", "--name", "n"])
    assert texts(harness, "success")[0] == "Gateway created successfully:"


def test_create_gateway_agency_error_with_409_in_request_id_fails(harness, monkeypatch):
    harness.install(FakeApi(CREATE_OK))
    monkeypatch.setattr(
        "agentarts.sdk.service.iam_client.IAMClient",
        lambda **k: FakeIAM(RuntimeError("request id req-409-x failed")),
    )
    run(harness, ["create", "--name", "n"])
    assert harness.messages == [(
        "error",
        "Failed to create agency with policy. Please provide a valid agency_name parameter. "
        "Error: request id req-409-x failed",
    )]


def test_create_gateway_agency_failure_message(harness, monkeypatch):
    harness.install(FakeApi(CREATE_OK))
    monkeypatch.setattr(
        "agentarts.sdk.service.iam_client.IAMClient",
        lambda **k: FakeIAM(RuntimeError("403 Forbidden")),
    )
    run(harness, ["create", "--name", "n"])
    assert harness.messages == [(
        "error",
        "Failed to create agency with policy. Please provide a valid agency_name parameter. "
        "Error: 403 Forbidden",
    )]


def test_create_gateway_invalid_json(harness):
    harness.install(FakeApi(CREATE_OK))
    run(harness, ["create", "--name", "n", "--protocol-configuration", "{bad"])
    assert harness.messages == [("error", "Invalid JSON format")]


def test_create_gateway_service_error(harness):
    harness.install(FakeApi(error=BAD_REQUEST))
    run(harness, ["create", "--name", "n", "--agency-name", "A"])
    assert harness.messages == [
        ("error", "Error creating gateway (Code: AgentArts.02000001): Bad request")
    ]


def test_create_gateway_transport_error(harness):
    harness.install(FakeApi(error=TRANSPORT))
    run(harness, ["create", "--name", "n", "--agency-name", "A"])
    assert harness.messages == [("error", f"Error creating gateway: Request error: {TRANSPORT}")]


def test_create_gateway_unexpected_error(harness):
    harness.install(FakeApi(error=RuntimeError("boom")))
    run(harness, ["create", "--name", "n", "--agency-name", "A"])
    assert harness.messages == [("error", "Unexpected error: boom")]


def test_create_gateway_skip_ssl_verification(harness):
    harness.install(FakeApi(CREATE_OK))
    run(harness, ["create", "--name", "n", "--agency-name", "A", "--skip-ssl-verification"])
    assert harness.ssl_args == [False]


# --------------------------------------------------------------------------- #
# gateway update
# --------------------------------------------------------------------------- #

UPDATE_OK = {"update_core_gateway": UpdateCoreGatewayResponse(gateway_id=GW, name="n")}
UPDATE_FIELDS = (
    "At least one parameter must be provided for update. Available fields: "
    "description, protocol_configuration, log_delivery_configuration, tags"
)


def test_update_gateway_success(harness):
    api = harness.install(FakeApi(UPDATE_OK))
    run(harness, ["update", GW, "--description", "Updated"])
    assert harness.messages == [("success", "Gateway updated successfully:"), ("success", CREATE_JSON)]
    request = api.request_for("update_core_gateway")
    assert request.gateway_id == GW
    assert request.body.description == "Updated"


def test_update_gateway_no_params(harness):
    api = harness.install(FakeApi(UPDATE_OK))
    run(harness, ["update", GW])
    assert harness.messages == [("error", UPDATE_FIELDS)]
    assert api.calls == []


def test_update_gateway_invalid_json(harness):
    harness.install(FakeApi(UPDATE_OK))
    run(harness, ["update", GW, "--protocol-configuration", "{bad"])
    assert harness.messages == [("error", "Invalid JSON format")]


def test_update_gateway_service_error(harness):
    harness.install(FakeApi(error=NOT_FOUND))
    run(harness, ["update", GW, "--description", "d"])
    assert harness.messages == [
        ("error", "Error updating gateway (Code: AgentArts.02000100): Resource not found.")
    ]


def test_update_gateway_transport_error(harness):
    harness.install(FakeApi(error=TRANSPORT))
    run(harness, ["update", GW, "--description", "d"])
    assert harness.messages == [("error", f"Error updating gateway: Request error: {TRANSPORT}")]


def test_update_gateway_unexpected_error(harness):
    harness.install(FakeApi(error=RuntimeError("boom")))
    run(harness, ["update", GW, "--description", "d"])
    assert harness.messages == [("error", "Unexpected error: boom")]


# --------------------------------------------------------------------------- #
# gateway delete / get
# --------------------------------------------------------------------------- #


def test_delete_gateway_cancelled(harness):
    api = harness.install(FakeApi({"delete_core_gateway": DeleteCoreGatewayResponse()}))
    run(harness, ["delete", GW], stdin="n\n")
    assert harness.messages == [
        ("warning", f"Are you sure you want to delete gateway {GW}? This action cannot be undone."),
        ("success", "Deletion cancelled"),
    ]
    assert api.calls == []


def test_delete_gateway_confirmed(harness):
    api = harness.install(FakeApi({"delete_core_gateway": DeleteCoreGatewayResponse()}))
    run(harness, ["delete", GW], stdin="y\n")
    assert texts(harness, "success") == ["Gateway deleted successfully"]
    assert api.request_for("delete_core_gateway").gateway_id == GW


def test_delete_gateway_not_found(harness):
    harness.install(FakeApi(error=NOT_FOUND))
    run(harness, ["delete", GW], stdin="y\n")
    assert texts(harness, "error") == [
        "Error deleting gateway (Code: AgentArts.02000100): Resource not found."
    ]


def test_delete_gateway_transport_error(harness):
    harness.install(FakeApi(error=TRANSPORT))
    run(harness, ["delete", GW], stdin="y\n")
    assert texts(harness, "error") == [f"Error deleting gateway: Request error: {TRANSPORT}"]


def test_delete_gateway_unexpected_error(harness):
    harness.install(FakeApi(error=RuntimeError("boom")))
    run(harness, ["delete", GW], stdin="y\n")
    assert texts(harness, "error") == ["Unexpected error: boom"]


def test_get_gateway_success(harness):
    api = harness.install(FakeApi({"show_core_gateway": ShowCoreGatewayResponse(gateway_id=GW, name="n")}))
    run(harness, ["get", GW])
    assert harness.messages == [("success", "Gateway details:"), ("success", CREATE_JSON)]
    assert api.request_for("show_core_gateway").gateway_id == GW


def test_get_gateway_not_found(harness):
    harness.install(FakeApi(error=NOT_FOUND))
    run(harness, ["get", GW])
    assert harness.messages == [
        ("error", "Error getting gateway (Code: AgentArts.02000100): Resource not found.")
    ]


def test_get_gateway_transport_error(harness):
    harness.install(FakeApi(error=TRANSPORT))
    run(harness, ["get", GW])
    assert harness.messages == [("error", f"Error getting gateway: Request error: {TRANSPORT}")]


def test_get_gateway_unexpected_error(harness):
    harness.install(FakeApi(error=RuntimeError("boom")))
    run(harness, ["get", GW])
    assert harness.messages == [("error", "Unexpected error: boom")]


# --------------------------------------------------------------------------- #
# gateway list
# --------------------------------------------------------------------------- #

LIST_JSON = (
    '[\n  {\n    "gateway_id": "gw-1",\n    "name": "n1"\n  },'
    '\n  {\n    "gateway_id": "gw-2",\n    "name": "n2"\n  }\n]'
)


def _list_response():
    return ListCoreGatewaysResponse(
        total=2,
        gateways=[
            CoreGatewaySummary(gateway_id="gw-1", name="n1"),
            CoreGatewaySummary(gateway_id="gw-2", name="n2"),
        ],
    )


def test_list_gateways_success(harness):
    api = harness.install(FakeApi({"list_core_gateways": _list_response()}))
    run(harness, ["list"])
    assert harness.messages == [
        ("success", "Total gateways: 2"),
        ("success", "Gateways:"),
        ("success", LIST_JSON),
    ]
    assert api.calls[0][0] == "list_core_gateways"


def test_list_gateways_empty(harness):
    harness.install(FakeApi({"list_core_gateways": ListCoreGatewaysResponse(total=0, gateways=[])}))
    run(harness, ["list"])
    assert harness.messages == [
        ("success", "Total gateways: 0"), ("success", "Gateways:"), ("success", "[]"),
    ]


def test_list_gateways_defaults_and_filters(harness):
    api = harness.install(FakeApi({"list_core_gateways": _list_response()}))
    run(harness, [
        "list", "--name", "test", "--status", "active", "--gateway-id", GW,
        "--limit", "10", "--offset", "0",
        "--tag-key-exists", "key1,key2", "--tag-key-matches", "k", "--tag-value-matches", "v",
        "--tag-match-policy", "ALL",
    ])
    request = api.request_for("list_core_gateways")
    assert request.name == "test"
    assert request.status == "active"
    assert request.gateway_id == GW
    assert request.limit == 10
    assert request.offset == 0
    assert request.tag_key_exists == ["key1", "key2"]
    assert request.tag_key_matches == ["k"]
    assert request.tag_value_matches == ["v"]
    assert request.tag_match_policy == "ALL"


def test_list_gateways_pagination_defaults(harness):
    api = harness.install(FakeApi({"list_core_gateways": _list_response()}))
    run(harness, ["list"])
    request = api.request_for("list_core_gateways")
    assert request.limit == 50
    assert request.offset == 0


def test_list_gateways_datetime_and_unicode_rendering(harness):
    stamp = datetime(2026, 12, 9, 10, 25, 23, 196272, tzinfo=timezone(timedelta(hours=8)))
    response = ListCoreGatewaysResponse(
        total=1,
        gateways=[CoreGatewaySummary(gateway_id=GW, name="网关", created_at=stamp)],
    )
    harness.install(FakeApi({"list_core_gateways": response}))
    run(harness, ["list"])
    assert texts(harness, "success")[2] == (
        '[\n  {\n    "gateway_id": "gw-1",\n    "name": "网关",'
        '\n    "created_at": "2026-12-09T10:25:23.196272+08:00"\n  }\n]'
    )


@pytest.mark.parametrize(
    ("args", "message"),
    [
        (["--offset", "-1"], "Offset must be greater than or equal to 0"),
        (["--offset", "100001"], "Offset must be less than or equal to 100000"),
        (["--limit", "0"], "Limit must be greater than 0"),
        (["--limit", "101"], "Limit must be less than or equal to 100"),
    ],
)
def test_list_gateways_validation_uses_unexpected_error_prefix(harness, args, message):
    api = harness.install(FakeApi({"list_core_gateways": _list_response()}))
    run(harness, ["list", *args])
    assert harness.messages == [("error", f"Unexpected error: {message}")]
    assert api.calls == []


def test_list_gateways_service_error(harness):
    harness.install(FakeApi(error=BAD_REQUEST))
    run(harness, ["list"])
    assert harness.messages == [
        ("error", "Error listing gateways (Code: AgentArts.02000001): Bad request")
    ]


def test_list_gateways_transport_error(harness):
    harness.install(FakeApi(error=TRANSPORT))
    run(harness, ["list"])
    assert harness.messages == [("error", f"Error listing gateways: Request error: {TRANSPORT}")]


def test_list_gateways_unexpected_error(harness):
    harness.install(FakeApi(error=RuntimeError("boom")))
    run(harness, ["list"])
    assert harness.messages == [("error", "Unexpected error: boom")]


# --------------------------------------------------------------------------- #
# gateway targets
# --------------------------------------------------------------------------- #

TARGET_JSON = '{\n  "target": {\n    "target_id": "t-1",\n    "name": "t"\n  }\n}'
TARGET_LIST_JSON = '[\n  {\n    "target_id": "t-1",\n    "name": "t"\n  }\n]'
TARGET_FIELDS = (
    "At least one parameter must be provided for update. Available fields: "
    "name, description, target_configuration, credential_provider_configuration"
)
TARGET_CONFIG = '{"type": "http"}'


def _target_response(cls):
    return cls(target=CoreGatewayTarget(target_id=TARGET, name="t"))


def test_create_target_success(harness):
    api = harness.install(FakeApi({
        "create_core_gateway_target": _target_response(CreateCoreGatewayTargetResponse)
    }))
    run(harness, ["create-target", GW, "--target-configuration", TARGET_CONFIG])
    assert harness.messages == [("success", "Target created successfully:"), ("success", TARGET_JSON)]
    request = api.request_for("create_core_gateway_target")
    assert request.gateway_id == GW
    assert request.body.target_configuration == {"type": "http"}


def test_create_target_defaults(harness):
    api = harness.install(FakeApi({
        "create_core_gateway_target": _target_response(CreateCoreGatewayTargetResponse)
    }))
    run(harness, ["create-target", GW, "--target-configuration", TARGET_CONFIG])
    body = api.request_for("create_core_gateway_target").body
    assert body.name.startswith("target-")
    assert body.credential_provider_configuration == {"credential_provider_type": "none"}


def test_create_target_invalid_json(harness):
    harness.install(FakeApi())
    run(harness, ["create-target", GW, "--target-configuration", "{bad"])
    assert harness.messages == [("error", "Invalid JSON format")]


def test_create_target_service_error(harness):
    harness.install(FakeApi(error=BAD_REQUEST))
    run(harness, ["create-target", GW, "--target-configuration", TARGET_CONFIG])
    assert harness.messages == [
        ("error", "Error creating target (Code: AgentArts.02000001): Bad request")
    ]


def test_create_target_transport_error(harness):
    harness.install(FakeApi(error=TRANSPORT))
    run(harness, ["create-target", GW, "--target-configuration", TARGET_CONFIG])
    assert harness.messages == [("error", f"Error creating target: Request error: {TRANSPORT}")]


def test_create_target_unexpected_error(harness):
    harness.install(FakeApi(error=RuntimeError("boom")))
    run(harness, ["create-target", GW, "--target-configuration", TARGET_CONFIG])
    assert harness.messages == [("error", "Unexpected error: boom")]


def test_update_target_success(harness):
    api = harness.install(FakeApi({
        "update_core_gateway_target": _target_response(UpdateCoreGatewayTargetResponse)
    }))
    run(harness, ["update-target", GW, TARGET, "--name", "updated-target"])
    assert harness.messages == [("success", "Target updated successfully:"), ("success", TARGET_JSON)]
    request = api.request_for("update_core_gateway_target")
    assert (request.gateway_id, request.target_id) == (GW, TARGET)
    assert request.body.name == "updated-target"


def test_update_target_no_params(harness):
    api = harness.install(FakeApi())
    run(harness, ["update-target", GW, TARGET])
    assert harness.messages == [("error", TARGET_FIELDS)]
    assert api.calls == []


def test_update_target_invalid_json(harness):
    harness.install(FakeApi())
    run(harness, ["update-target", GW, TARGET, "--target-configuration", "{bad"])
    assert harness.messages == [("error", "Invalid JSON format")]


def test_update_target_service_error(harness):
    harness.install(FakeApi(error=NOT_FOUND))
    run(harness, ["update-target", GW, TARGET, "--name", "x"])
    assert harness.messages == [
        ("error", "Error updating target (Code: AgentArts.02000100): Resource not found.")
    ]


def test_update_target_unexpected_error(harness):
    harness.install(FakeApi(error=RuntimeError("boom")))
    run(harness, ["update-target", GW, TARGET, "--name", "x"])
    assert harness.messages == [("error", "Unexpected error: boom")]


def test_delete_target_cancelled(harness):
    api = harness.install(FakeApi({"delete_core_gateway_target": DeleteCoreGatewayTargetResponse()}))
    run(harness, ["delete-target", GW, TARGET], stdin="n\n")
    assert harness.messages == [
        ("warning", f"Are you sure you want to delete target {TARGET} from gateway {GW}? This action cannot be undone."),
        ("success", "Deletion cancelled"),
    ]
    assert api.calls == []


def test_delete_target_confirmed(harness):
    api = harness.install(FakeApi({"delete_core_gateway_target": DeleteCoreGatewayTargetResponse()}))
    run(harness, ["delete-target", GW, TARGET], stdin="y\n")
    assert texts(harness, "success") == ["Target deleted successfully"]
    request = api.request_for("delete_core_gateway_target")
    assert (request.gateway_id, request.target_id) == (GW, TARGET)


def test_delete_target_not_found(harness):
    harness.install(FakeApi(error=NOT_FOUND))
    run(harness, ["delete-target", GW, TARGET], stdin="y\n")
    assert texts(harness, "error") == [
        "Error deleting target (Code: AgentArts.02000100): Resource not found."
    ]


def test_delete_target_unexpected_error(harness):
    harness.install(FakeApi(error=RuntimeError("boom")))
    run(harness, ["delete-target", GW, TARGET], stdin="y\n")
    assert texts(harness, "error") == ["Unexpected error: boom"]


def test_get_target_success(harness):
    api = harness.install(FakeApi({
        "show_core_gateway_target": _target_response(ShowCoreGatewayTargetResponse)
    }))
    run(harness, ["get-target", GW, TARGET])
    assert harness.messages == [("success", "Target details:"), ("success", TARGET_JSON)]
    request = api.request_for("show_core_gateway_target")
    assert (request.gateway_id, request.target_id) == (GW, TARGET)


def test_get_target_not_found(harness):
    harness.install(FakeApi(error=NOT_FOUND))
    run(harness, ["get-target", GW, TARGET])
    assert harness.messages == [
        ("error", "Error getting target (Code: AgentArts.02000100): Resource not found.")
    ]


def test_get_target_unexpected_error(harness):
    harness.install(FakeApi(error=RuntimeError("boom")))
    run(harness, ["get-target", GW, TARGET])
    assert harness.messages == [("error", "Unexpected error: boom")]


def test_list_targets_success(harness):
    api = harness.install(FakeApi({
        "list_core_gateway_targets": ListCoreGatewayTargetsResponse(
            total=1, targets=[CoreGatewayTargetSummary(target_id=TARGET, name="t")]
        )
    }))
    run(harness, ["list-targets", GW])
    assert harness.messages == [
        ("success", "Total targets: 1"), ("success", "Targets:"), ("success", TARGET_LIST_JSON),
    ]
    request = api.request_for("list_core_gateway_targets")
    assert request.gateway_id == GW
    assert request.limit == 50
    assert request.offset == 0


def test_list_targets_empty(harness):
    harness.install(FakeApi({
        "list_core_gateway_targets": ListCoreGatewayTargetsResponse(total=0, targets=[])
    }))
    run(harness, ["list-targets", GW])
    assert harness.messages == [
        ("success", "Total targets: 0"), ("success", "Targets:"), ("success", "[]"),
    ]


@pytest.mark.parametrize(
    ("args", "message"),
    [
        (["--offset", "-1"], "Offset must be greater than or equal to 0"),
        (["--offset", "100001"], "Offset must be less than or equal to 100000"),
        (["--limit", "0"], "Limit must be greater than 0"),
        (["--limit", "101"], "Limit must be less than or equal to 100"),
    ],
)
def test_list_targets_validation(harness, args, message):
    api = harness.install(FakeApi())
    run(harness, ["list-targets", GW, *args])
    assert harness.messages == [("error", f"Unexpected error: {message}")]
    assert api.calls == []


def test_list_targets_service_error(harness):
    harness.install(FakeApi(error=NOT_FOUND))
    run(harness, ["list-targets", GW])
    assert harness.messages == [
        ("error", "Error listing targets (Code: AgentArts.02000100): Resource not found.")
    ]


def test_list_targets_transport_error(harness):
    harness.install(FakeApi(error=TRANSPORT))
    run(harness, ["list-targets", GW])
    assert harness.messages == [("error", f"Error listing targets: Request error: {TRANSPORT}")]


def test_list_targets_unexpected_error(harness):
    harness.install(FakeApi(error=RuntimeError("boom")))
    run(harness, ["list-targets", GW])
    assert harness.messages == [("error", "Unexpected error: boom")]
