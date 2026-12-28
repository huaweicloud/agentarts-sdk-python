"""Model provider CLI commands after migrating the management plane to the raw
control-plane channel.

The generated client is faked, so no network access occurs. Assertions cover the
exact user-facing text (success lines, ``Total ...`` counts, JSON body including
key order, service-error and transport-error wording) and the exit behaviour,
which must stay identical to the pre-migration CLI. The legacy high-level
``CustomModelProviderClient`` is not involved here and is left untouched.
"""

import importlib
from types import SimpleNamespace

import pytest
from huaweicloudsdkagentarts.v1 import (
    BatchDisassociateModelProxiesResponse,
    CreateCustomModelProviderModelResponse,
    CreateCustomModelProviderModelResponseBody,
    CreateCustomModelProviderResponse,
    CreateCustomModelProviderResponseBody,
    CreateModelProxyResponse,
    DeleteCustomModelProviderModelResponse,
    DeleteCustomModelProviderResponse,
    ListCustomModelProviderModelsResponse,
    ListCustomModelProvidersResponse,
    ListModelManagementQuotasResponse,
    ModelManagementQuota,
    ShowCustomModelProviderModelResponse,
    ShowCustomModelProviderResponse,
    UpdateCustomModelProviderModelResponse,
    UpdateCustomModelProviderResponse,
    UpdateModelProxyResponse,
)
from huaweicloudsdkcore.exceptions.exceptions import (
    ConnectionException,
    SdkError,
    ServiceResponseException,
)
from typer.testing import CliRunner

model_provider_module = importlib.import_module(
    "agentarts.toolkit.cli.custom_model_provider.custom_model_provider"
)

MP = "mp-1"
MODEL = "md-1"
PROXY = "proxy-gw-1"
NOT_FOUND = ServiceResponseException(
    404, SdkError(error_code="AgentArts.02000100", error_msg="Resource not found.")
)
BAD_REQUEST = ServiceResponseException(
    400, SdkError(error_code="AgentArts.02000001", error_msg="Bad request")
)
TRANSPORT = ConnectionException("HTTPSConnection(host='127.0.0.1', port=9): refused")
CREDENTIAL_CONFIG = '{"provider_configuration": {}}'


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
    monkeypatch.setattr(
        model_provider_module, "echo_success", lambda m: messages.append(("success", m))
    )
    monkeypatch.setattr(
        model_provider_module, "echo_error", lambda m: messages.append(("error", m))
    )
    monkeypatch.setattr(
        model_provider_module, "echo_warning", lambda m: messages.append(("warning", m))
    )

    iam = FakeIAM()
    monkeypatch.setattr("agentarts.sdk.service.iam_client.IAMClient", lambda **k: iam)

    ssl_args = []

    def install(api):
        def factory(verify_ssl=True):
            ssl_args.append(verify_ssl)
            return SimpleNamespace(sync_client=api)
        monkeypatch.setattr(model_provider_module, "_get_model_provider_control", factory)
        return api

    return SimpleNamespace(
        messages=messages, install=install, runner=CliRunner(), iam=iam, ssl_args=ssl_args
    )


def run(harness, args, stdin=None):
    result = harness.runner.invoke(model_provider_module.custom_model_provider, args, input=stdin)
    assert result.exit_code == 0, result.output
    return result


def texts(harness, kind):
    return [m for k, m in harness.messages if k == kind]


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #


def test_parse_json_valid():
    assert model_provider_module._parse_json('{"key": "value"}') == {"key": "value"}


def test_parse_json_invalid():
    with pytest.raises(ValueError, match="Invalid JSON format"):
        model_provider_module._parse_json('{"key": "value"')


def test_parse_json_empty():
    assert model_provider_module._parse_json("") is None


def test_parse_json_none():
    assert model_provider_module._parse_json(None) is None


def test_format_output_json():
    assert model_provider_module._format_output({"key": "value"}) == '{\n  "key": "value"\n}'


def test_format_output_non_json():
    class NonSerializable:
        def __str__(self):
            return "NonSerializable object"

    assert model_provider_module._format_output(NonSerializable()) == "NonSerializable object"


def test_format_output_keeps_key_order_indent_and_unicode():
    data = {"z": 1, "a": "接入华为云", "nested": {"b": 2, "a": 1}}
    assert model_provider_module._format_output(data) == (
        '{\n  "z": 1,\n  "a": "接入华为云",\n  "nested": {\n    "b": 2,\n    "a": 1\n  }\n}'
    )


def test_validate_pagination_defaults():
    assert model_provider_module._validate_pagination(None, None) == (50, 0)


def test_validate_pagination_invalid_offset():
    with pytest.raises(ValueError, match="Offset must be greater than or equal to 0"):
        model_provider_module._validate_pagination(None, -1)
    with pytest.raises(ValueError, match="Offset must be less than or equal to 100000"):
        model_provider_module._validate_pagination(None, 100001)


def test_validate_pagination_invalid_limit():
    with pytest.raises(ValueError, match="Limit must be greater than 0"):
        model_provider_module._validate_pagination(0, 0)
    with pytest.raises(ValueError, match="Limit must be less than or equal to 100"):
        model_provider_module._validate_pagination(101, 0)


def test_split_csv():
    assert model_provider_module._split_csv("a,b,c") == ["a", "b", "c"]
    assert model_provider_module._split_csv("a") == ["a"]
    assert model_provider_module._split_csv("") is None
    assert model_provider_module._split_csv(None) is None


def test_handle_error_with_error_fields(harness):
    result = SimpleNamespace(data={"error_code": "400", "error_msg": "Bad request"}, error=None)
    model_provider_module._handle_error("test operation", result)
    assert harness.messages == [("error", "Error test operation (Code: 400): Bad request")]


def test_handle_error_without_error_fields(harness):
    result = SimpleNamespace(data={"message": "Unknown error"}, error="Connection failed")
    model_provider_module._handle_error("test operation", result)
    assert harness.messages == [
        ("error", 'Error test operation: {\n  "message": "Unknown error"\n}')
    ]


def test_handle_error_falls_back_to_error_text(harness):
    result = SimpleNamespace(data=None, error="Request error: boom")
    model_provider_module._handle_error("listing quotas", result)
    assert harness.messages == [("error", "Error listing quotas: Request error: boom")]


def test_get_model_provider_control_returns_control_plane_client(monkeypatch):
    api = object()
    seen = {}

    class FakeControl:
        def __init__(self, *a, **k):
            seen.update(k)
            self.sync_client = api

    monkeypatch.setattr("agentarts.sdk.service.ControlPlaneClient", FakeControl)
    control = model_provider_module._get_model_provider_control(verify_ssl=True)
    assert isinstance(control, FakeControl)
    assert control.sync_client is api
    assert seen == {"verify_ssl": True}


def test_get_model_provider_control_skip_ssl(monkeypatch):
    api = object()
    seen = {}

    class FakeControl:
        def __init__(self, *a, **k):
            seen.update(k)
            self.sync_client = api

    monkeypatch.setattr("agentarts.sdk.service.ControlPlaneClient", FakeControl)
    control = model_provider_module._get_model_provider_control(verify_ssl=False)
    assert control.sync_client is api
    assert seen == {"verify_ssl": False}


def test_call_success_serializes_generated_response():
    response = ShowCustomModelProviderResponse(name="p", id=MP)
    result = model_provider_module._call(lambda: response)
    assert result.success is True
    assert result.status_code == 200
    assert result.data == {"name": "p", "id": MP}


def test_call_none_response():
    result = model_provider_module._call(lambda: None)
    assert result.success is True
    assert result.data is None


def test_call_service_error_maps_code_and_msg():
    def boom():
        raise NOT_FOUND

    result = model_provider_module._call(boom)
    assert result.success is False
    assert result.status_code == 404
    assert result.data == {"error_code": "AgentArts.02000100", "error_msg": "Resource not found."}
    assert result.error == "Resource not found."


def test_call_transport_error_keeps_request_error_wording():
    def boom():
        raise TRANSPORT

    result = model_provider_module._call(boom)
    assert result.success is False
    assert result.status_code == 0
    assert result.data is None
    assert result.error == f"Request error: {TRANSPORT}"


# --------------------------------------------------------------------------- #
# Model provider commands
# --------------------------------------------------------------------------- #

PROVIDER_JSON = '{\n  "name": "p",\n  "base_url": "https://x/v1",\n  "id": "mp-1"\n}'
PROVIDER_LIST_JSON = '[\n  {\n    "name": "p",\n    "id": "mp-1"\n  }\n]'
PROVIDER_FIELDS = (
    "At least one parameter must be provided for update. Available fields: "
    "name, base_url, credential_configuration, network_configuration, description, tags"
)
CREATE_PROVIDER_ARGS = ["create-provider", "p", "https://x/v1", "--credential-configuration", CREDENTIAL_CONFIG]


def _provider_response(cls):
    return cls(name="p", base_url="https://x/v1", id=MP)


def test_create_provider_success(harness):
    api = harness.install(FakeApi({
        "create_custom_model_provider": _provider_response(CreateCustomModelProviderResponse)
    }))
    run(harness, CREATE_PROVIDER_ARGS)
    assert harness.messages == [
        ("success", "Model provider created successfully:"), ("success", PROVIDER_JSON),
    ]
    request = api.request_for("create_custom_model_provider")
    assert request.body.name == "p"
    assert request.body.base_url == "https://x/v1"
    assert request.body.credential_configuration == {"provider_configuration": {}}


def test_create_provider_default_network_configuration(harness):
    api = harness.install(FakeApi({
        "create_custom_model_provider": _provider_response(CreateCustomModelProviderResponse)
    }))
    run(harness, CREATE_PROVIDER_ARGS)
    assert api.request_for("create_custom_model_provider").body.network_configuration == {
        "network_mode": "public"
    }


def test_create_provider_keeps_unknown_nested_user_keys(harness):
    api = harness.install(FakeApi({
        "create_custom_model_provider": _provider_response(CreateCustomModelProviderResponse)
    }))
    run(harness, [
        "create-provider", "p", "https://x/v1",
        "--credential-configuration", '{"provider_configuration": {"user_extra": 7}}',
        "--network-configuration", '{"network_mode": "private", "user_extra": true}',
    ])
    body = api.request_for("create_custom_model_provider").body
    assert body.credential_configuration == {"provider_configuration": {"user_extra": 7}}
    assert body.network_configuration == {"network_mode": "private", "user_extra": True}


def test_create_provider_invalid_json(harness):
    harness.install(FakeApi())
    run(harness, ["create-provider", "p", "https://x/v1", "--credential-configuration", "{bad"])
    assert harness.messages == [("error", "Invalid JSON format")]


def test_create_provider_service_error(harness):
    harness.install(FakeApi(error=BAD_REQUEST))
    run(harness, CREATE_PROVIDER_ARGS)
    assert harness.messages == [
        ("error", "Error creating model provider (Code: AgentArts.02000001): Bad request")
    ]


def test_create_provider_transport_error(harness):
    harness.install(FakeApi(error=TRANSPORT))
    run(harness, CREATE_PROVIDER_ARGS)
    assert harness.messages == [
        ("error", f"Error creating model provider: Request error: {TRANSPORT}")
    ]


def test_create_provider_unexpected_error(harness):
    harness.install(FakeApi(error=RuntimeError("boom")))
    run(harness, CREATE_PROVIDER_ARGS)
    assert harness.messages == [("error", "Unexpected error: boom")]


def test_update_provider_success(harness):
    api = harness.install(FakeApi({
        "update_custom_model_provider": _provider_response(UpdateCustomModelProviderResponse)
    }))
    run(harness, ["update-provider", MP, "--description", "Updated description"])
    assert harness.messages == [
        ("success", "Model provider updated successfully:"), ("success", PROVIDER_JSON),
    ]
    request = api.request_for("update_custom_model_provider")
    assert request.custom_model_provider_id == MP
    assert request.body.description == "Updated description"


def test_update_provider_no_params(harness):
    api = harness.install(FakeApi())
    run(harness, ["update-provider", MP])
    assert harness.messages == [("error", PROVIDER_FIELDS)]
    assert api.calls == []


def test_update_provider_invalid_json(harness):
    harness.install(FakeApi())
    run(harness, ["update-provider", MP, "--tags", "{bad"])
    assert harness.messages == [("error", "Invalid JSON format")]


def test_update_provider_service_error(harness):
    harness.install(FakeApi(error=BAD_REQUEST))
    run(harness, ["update-provider", MP, "--description", "Updated"])
    assert harness.messages == [
        ("error", "Error updating model provider (Code: AgentArts.02000001): Bad request")
    ]


def test_update_provider_transport_error(harness):
    harness.install(FakeApi(error=TRANSPORT))
    run(harness, ["update-provider", MP, "--description", "Updated"])
    assert harness.messages == [
        ("error", f"Error updating model provider: Request error: {TRANSPORT}")
    ]


def test_update_provider_unexpected_error(harness):
    harness.install(FakeApi(error=RuntimeError("boom")))
    run(harness, ["update-provider", MP, "--description", "Updated"])
    assert harness.messages == [("error", "Unexpected error: boom")]


def test_delete_provider_cancelled(harness):
    api = harness.install(FakeApi({"delete_custom_model_provider": DeleteCustomModelProviderResponse()}))
    run(harness, ["delete-provider", MP], stdin="n\n")
    assert harness.messages == [
        ("warning", f"Are you sure you want to delete model provider {MP}? This action cannot be undone."),
        ("success", "Deletion cancelled"),
    ]
    assert api.calls == []


def test_delete_provider_confirmed(harness):
    api = harness.install(FakeApi({"delete_custom_model_provider": DeleteCustomModelProviderResponse()}))
    run(harness, ["delete-provider", MP], stdin="y\n")
    assert texts(harness, "success") == ["Model provider deleted successfully"]
    assert api.request_for("delete_custom_model_provider").custom_model_provider_id == MP


def test_delete_provider_not_found(harness):
    harness.install(FakeApi(error=NOT_FOUND))
    run(harness, ["delete-provider", MP], stdin="y\n")
    assert texts(harness, "error") == [
        "Error deleting model provider (Code: AgentArts.02000100): Resource not found."
    ]


def test_delete_provider_transport_error(harness):
    harness.install(FakeApi(error=TRANSPORT))
    run(harness, ["delete-provider", MP], stdin="y\n")
    assert texts(harness, "error") == [
        f"Error deleting model provider: Request error: {TRANSPORT}"
    ]


def test_delete_provider_unexpected_error(harness):
    harness.install(FakeApi(error=RuntimeError("boom")))
    run(harness, ["delete-provider", MP], stdin="y\n")
    assert texts(harness, "error") == ["Unexpected error: boom"]


def test_get_provider_success(harness):
    api = harness.install(FakeApi({
        "show_custom_model_provider": _provider_response(ShowCustomModelProviderResponse)
    }))
    run(harness, ["get-provider", MP])
    assert harness.messages == [
        ("success", "Model provider details:"), ("success", PROVIDER_JSON),
    ]
    assert api.request_for("show_custom_model_provider").custom_model_provider_id == MP


def test_get_provider_not_found(harness):
    harness.install(FakeApi(error=NOT_FOUND))
    run(harness, ["get-provider", MP])
    assert harness.messages == [
        ("error", "Error getting model provider (Code: AgentArts.02000100): Resource not found.")
    ]


def test_get_provider_transport_error(harness):
    harness.install(FakeApi(error=TRANSPORT))
    run(harness, ["get-provider", MP])
    assert harness.messages == [
        ("error", f"Error getting model provider: Request error: {TRANSPORT}")
    ]


def test_get_provider_unexpected_error(harness):
    harness.install(FakeApi(error=RuntimeError("boom")))
    run(harness, ["get-provider", MP])
    assert harness.messages == [("error", "Unexpected error: boom")]


def test_list_providers_success(harness):
    api = harness.install(FakeApi({
        "list_custom_model_providers": ListCustomModelProvidersResponse(
            total=1, model_providers=[CreateCustomModelProviderResponseBody(name="p", id=MP)]
        )
    }))
    run(harness, ["list-providers"])
    assert harness.messages == [
        ("success", "Total model providers: 1"),
        ("success", "Model providers:"),
        ("success", PROVIDER_LIST_JSON),
    ]
    assert api.calls[0][0] == "list_custom_model_providers"


def test_list_providers_empty(harness):
    harness.install(FakeApi({
        "list_custom_model_providers": ListCustomModelProvidersResponse(total=0, model_providers=[])
    }))
    run(harness, ["list-providers"])
    assert harness.messages == [
        ("success", "Total model providers: 0"), ("success", "Model providers:"), ("success", "[]"),
    ]


def test_list_providers_with_filters(harness):
    api = harness.install(FakeApi({
        "list_custom_model_providers": ListCustomModelProvidersResponse(
            total=1, model_providers=[CreateCustomModelProviderResponseBody(name="p", id=MP)]
        )
    }))
    run(harness, [
        "list-providers", "--name", "test", "--model-provider-id", MP,
        "--limit", "10", "--offset", "0", "--tag-key-exists", "key1,key2",
        "--tag-key-matches", "k", "--tag-value-matches", "v", "--tag-match-policy", "ANY",
    ])
    request = api.request_for("list_custom_model_providers")
    assert request.name == "test"
    # the legacy query parameter was ``id``, not ``model_provider_id``
    assert request.id == MP
    assert request.limit == 10
    assert request.offset == 0
    assert request.tag_key_exists == ["key1", "key2"]
    assert request.tag_key_matches == ["k"]
    assert request.tag_value_matches == ["v"]
    assert request.tag_match_policy == "ANY"


def test_list_providers_pagination_defaults(harness):
    api = harness.install(FakeApi({"list_custom_model_providers": ListCustomModelProvidersResponse()}))
    run(harness, ["list-providers"])
    request = api.request_for("list_custom_model_providers")
    assert request.limit == 50
    assert request.offset == 0


@pytest.mark.parametrize(
    ("args", "message"),
    [
        (["--offset", "-1"], "Offset must be greater than or equal to 0"),
        (["--offset", "100001"], "Offset must be less than or equal to 100000"),
        (["--limit", "0"], "Limit must be greater than 0"),
        (["--limit", "101"], "Limit must be less than or equal to 100"),
    ],
)
def test_list_providers_validation_has_no_unexpected_prefix(harness, args, message):
    api = harness.install(FakeApi())
    run(harness, ["list-providers", *args])
    assert harness.messages == [("error", message)]
    assert api.calls == []


def test_list_providers_service_error(harness):
    harness.install(FakeApi(error=BAD_REQUEST))
    run(harness, ["list-providers"])
    assert harness.messages == [
        ("error", "Error listing model providers (Code: AgentArts.02000001): Bad request")
    ]


def test_list_providers_transport_error(harness):
    harness.install(FakeApi(error=TRANSPORT))
    run(harness, ["list-providers"])
    assert harness.messages == [
        ("error", f"Error listing model providers: Request error: {TRANSPORT}")
    ]


def test_list_providers_unexpected_error(harness):
    harness.install(FakeApi(error=RuntimeError("boom")))
    run(harness, ["list-providers"])
    assert harness.messages == [("error", "Unexpected error: boom")]


def test_list_providers_skip_ssl_verification(harness):
    harness.install(FakeApi({"list_custom_model_providers": ListCustomModelProvidersResponse()}))
    run(harness, ["list-providers", "--skip-ssl-verification"])
    assert harness.ssl_args == [False]


# --------------------------------------------------------------------------- #
# Model service commands
# --------------------------------------------------------------------------- #

MODEL_JSON = (
    '{\n  "model": "m",\n  "model_service_name": "ms",\n  "type": [\n    "completions"\n  ],'
    '\n  "protocol": "openai",\n  "id": "md-1"\n}'
)
MODEL_LIST_JSON = '[\n  {\n    "model": "m",\n    "id": "md-1"\n  }\n]'
MODEL_FIELDS = (
    "At least one parameter must be provided for update. Available fields: "
    "model, model_service_name, type_, protocol, description"
)
CREATE_MODEL_ARGS = [
    "create-model", MP, "--model", "m", "--model-service-name", "ms",
    "--type", "completions,embeddings", "--protocol", "openai", "--description", "Test model",
]


def _model_response(cls):
    return cls(
        model="m", model_service_name="ms", type=["completions"], protocol="openai", id=MODEL
    )


def test_create_model_success(harness):
    api = harness.install(FakeApi({
        "create_custom_model_provider_model": _model_response(CreateCustomModelProviderModelResponse)
    }))
    run(harness, CREATE_MODEL_ARGS)
    assert harness.messages == [("success", "Model created successfully:"), ("success", MODEL_JSON)]
    request = api.request_for("create_custom_model_provider_model")
    assert request.custom_model_provider_id == MP
    assert request.body.model == "m"
    assert request.body.model_service_name == "ms"
    assert request.body.type == ["completions", "embeddings"]
    assert request.body.protocol == "openai"
    assert request.body.description == "Test model"


def test_create_model_service_error(harness):
    harness.install(FakeApi(error=BAD_REQUEST))
    run(harness, ["create-model", MP, "--model", "m"])
    assert harness.messages == [
        ("error", "Error creating model (Code: AgentArts.02000001): Bad request")
    ]


def test_create_model_transport_error(harness):
    harness.install(FakeApi(error=TRANSPORT))
    run(harness, ["create-model", MP, "--model", "m"])
    assert harness.messages == [("error", f"Error creating model: Request error: {TRANSPORT}")]


def test_create_model_value_error(harness):
    harness.install(FakeApi(error=ValueError("bad parameter")))
    run(harness, ["create-model", MP, "--model", "m"])
    assert harness.messages == [("error", "bad parameter")]


def test_create_model_unexpected_error(harness):
    harness.install(FakeApi(error=RuntimeError("boom")))
    run(harness, ["create-model", MP, "--model", "m"])
    assert harness.messages == [("error", "Unexpected error: boom")]


def test_update_model_success(harness):
    api = harness.install(FakeApi({
        "update_custom_model_provider_model": _model_response(UpdateCustomModelProviderModelResponse)
    }))
    run(harness, [
        "update-model", MP, MODEL, "--description", "Updated description",
        "--type", "completions,embeddings",
    ])
    assert harness.messages == [("success", "Model updated successfully:"), ("success", MODEL_JSON)]
    request = api.request_for("update_custom_model_provider_model")
    assert (request.custom_model_provider_id, request.model_id) == (MP, MODEL)
    assert request.body.description == "Updated description"
    assert request.body.type == ["completions", "embeddings"]


def test_update_model_no_params(harness):
    api = harness.install(FakeApi())
    run(harness, ["update-model", MP, MODEL])
    assert harness.messages == [("error", MODEL_FIELDS)]
    assert api.calls == []


def test_update_model_service_error(harness):
    harness.install(FakeApi(error=BAD_REQUEST))
    run(harness, ["update-model", MP, MODEL, "--description", "Updated description"])
    assert harness.messages == [
        ("error", "Error updating model (Code: AgentArts.02000001): Bad request")
    ]


def test_update_model_transport_error(harness):
    harness.install(FakeApi(error=TRANSPORT))
    run(harness, ["update-model", MP, MODEL, "--description", "d"])
    assert harness.messages == [("error", f"Error updating model: Request error: {TRANSPORT}")]


def test_update_model_value_error(harness):
    harness.install(FakeApi(error=ValueError("bad parameter")))
    run(harness, ["update-model", MP, MODEL, "--description", "Updated description"])
    assert harness.messages == [("error", "bad parameter")]


def test_update_model_unexpected_error(harness):
    harness.install(FakeApi(error=RuntimeError("boom")))
    run(harness, ["update-model", MP, MODEL, "--description", "Updated description"])
    assert harness.messages == [("error", "Unexpected error: boom")]


def test_delete_model_cancelled(harness):
    api = harness.install(FakeApi({
        "delete_custom_model_provider_model": DeleteCustomModelProviderModelResponse()
    }))
    run(harness, ["delete-model", MP, MODEL], stdin="n\n")
    assert harness.messages == [
        ("warning", f"Are you sure you want to delete model {MODEL} from model provider {MP}? This action cannot be undone."),
        ("success", "Deletion cancelled"),
    ]
    assert api.calls == []


def test_delete_model_confirmed(harness):
    api = harness.install(FakeApi({
        "delete_custom_model_provider_model": DeleteCustomModelProviderModelResponse()
    }))
    run(harness, ["delete-model", MP, MODEL], stdin="y\n")
    assert texts(harness, "success") == ["Model deleted successfully"]
    request = api.request_for("delete_custom_model_provider_model")
    assert (request.custom_model_provider_id, request.model_id) == (MP, MODEL)


def test_delete_model_not_found(harness):
    harness.install(FakeApi(error=NOT_FOUND))
    run(harness, ["delete-model", MP, MODEL], stdin="y\n")
    assert texts(harness, "error") == [
        "Error deleting model (Code: AgentArts.02000100): Resource not found."
    ]


def test_delete_model_unexpected_error(harness):
    harness.install(FakeApi(error=RuntimeError("boom")))
    run(harness, ["delete-model", MP, MODEL], stdin="y\n")
    assert texts(harness, "error") == ["Unexpected error: boom"]


def test_get_model_success(harness):
    api = harness.install(FakeApi({
        "show_custom_model_provider_model": _model_response(ShowCustomModelProviderModelResponse)
    }))
    run(harness, ["get-model", MP, MODEL, "--skip-ssl-verification"])
    assert harness.messages == [("success", "Model details:"), ("success", MODEL_JSON)]
    request = api.request_for("show_custom_model_provider_model")
    assert (request.custom_model_provider_id, request.model_id) == (MP, MODEL)
    assert harness.ssl_args == [False]


def test_get_model_not_found(harness):
    harness.install(FakeApi(error=NOT_FOUND))
    run(harness, ["get-model", MP, MODEL])
    assert harness.messages == [
        ("error", "Error getting model (Code: AgentArts.02000100): Resource not found.")
    ]


def test_get_model_transport_error(harness):
    harness.install(FakeApi(error=TRANSPORT))
    run(harness, ["get-model", MP, MODEL])
    assert harness.messages == [("error", f"Error getting model: Request error: {TRANSPORT}")]


def test_get_model_unexpected_error(harness):
    harness.install(FakeApi(error=RuntimeError("boom")))
    run(harness, ["get-model", MP, MODEL])
    assert harness.messages == [("error", "Unexpected error: boom")]


def test_list_models_success(harness):
    api = harness.install(FakeApi({
        "list_custom_model_provider_models": ListCustomModelProviderModelsResponse(
            total=1, models=[CreateCustomModelProviderModelResponseBody(model="m", id=MODEL)]
        )
    }))
    run(harness, ["list-models", MP])
    assert harness.messages == [
        ("success", "Total models: 1"), ("success", "Models:"), ("success", MODEL_LIST_JSON),
    ]
    request = api.request_for("list_custom_model_provider_models")
    assert request.custom_model_provider_id == MP
    assert request.limit == 50
    assert request.offset == 0


def test_list_models_empty(harness):
    harness.install(FakeApi({
        "list_custom_model_provider_models": ListCustomModelProviderModelsResponse(total=0, models=[])
    }))
    run(harness, ["list-models", MP])
    assert harness.messages == [
        ("success", "Total models: 0"), ("success", "Models:"), ("success", "[]"),
    ]


def test_list_models_filters_use_id_query_field(harness):
    api = harness.install(FakeApi({
        "list_custom_model_provider_models": ListCustomModelProviderModelsResponse()
    }))
    run(harness, ["list-models", MP, "--model-service-name", "ms", "--model-id", MODEL,
                  "--limit", "10", "--offset", "5"])
    request = api.request_for("list_custom_model_provider_models")
    assert request.model_service_name == "ms"
    # the legacy query parameter was ``id``, not ``model_id``
    assert request.id == MODEL
    assert request.limit == 10
    assert request.offset == 5


def test_list_models_invalid_offset(harness):
    api = harness.install(FakeApi())
    run(harness, ["list-models", MP, "--offset", "-1"])
    assert harness.messages == [("error", "Offset must be greater than or equal to 0")]
    assert api.calls == []


def test_list_models_service_error(harness):
    harness.install(FakeApi(error=BAD_REQUEST))
    run(harness, ["list-models", MP])
    assert harness.messages == [
        ("error", "Error listing models (Code: AgentArts.02000001): Bad request")
    ]


def test_list_models_transport_error(harness):
    harness.install(FakeApi(error=TRANSPORT))
    run(harness, ["list-models", MP])
    assert harness.messages == [("error", f"Error listing models: Request error: {TRANSPORT}")]


def test_list_models_unexpected_error(harness):
    harness.install(FakeApi(error=RuntimeError("boom")))
    run(harness, ["list-models", MP])
    assert harness.messages == [("error", "Unexpected error: boom")]


# --------------------------------------------------------------------------- #
# Model proxy commands
# --------------------------------------------------------------------------- #

PROXY_JSON = '{\n  "gateway_id": "proxy-gw-1",\n  "name": "proxy"\n}'
PROXY_UPDATE_JSON = '{\n  "gateway_id": "proxy-gw-1"\n}'
DISASSOCIATE_JSON = '{\n  "success_details": [],\n  "failed_details": []\n}'
UNBINDINGS = '[{"custom_model_provider_id": "mp-1", "gateway_id": "proxy-gw-1"}]'
CREATE_PROXY_ARGS = ["create-proxy", "--custom-model-provider-id", MP, "--agency-name", "TestAgency"]


def test_create_proxy_success(harness):
    api = harness.install(FakeApi({
        "create_model_proxy": CreateModelProxyResponse(gateway_id=PROXY, name="proxy")
    }))
    run(harness, [
        "create-proxy", "--custom-model-provider-id", MP, "--name", "proxy",
        "--description", "Test proxy", "--inbound-authorizer-type", "iam",
        "--agency-name", "TestAgency",
    ])
    assert harness.messages == [
        ("success", "Model proxy created successfully:"), ("success", PROXY_JSON),
    ]
    body = api.request_for("create_model_proxy").body
    assert body.custom_model_provider_id == MP
    assert body.name == "proxy"
    assert body.description == "Test proxy"
    assert body.inbound_authorizer_type == "iam"
    assert body.agency_name == "TestAgency"
    assert harness.iam.calls == []


def test_create_proxy_defaults_and_agency_bootstrap(harness):
    api = harness.install(FakeApi({
        "create_model_proxy": CreateModelProxyResponse(gateway_id=PROXY, name="proxy")
    }))
    run(harness, ["create-proxy", "--custom-model-provider-id", MP])
    body = api.request_for("create_model_proxy").body
    assert body.name.startswith("model-proxy-")
    assert body.agency_name == "AgentArtsCoreGateway"
    assert body.inbound_authorizer_type == "iam"
    assert harness.iam.calls[0]["agency_name"] == "AgentArtsCoreGateway"
    assert harness.iam.calls[0]["policy_name"] == "AgentArtsCoreGatewayIdentityAgencyPolicy"


def test_create_proxy_agency_conflict_is_tolerated(harness, monkeypatch):
    harness.install(FakeApi({"create_model_proxy": CreateModelProxyResponse(gateway_id=PROXY)}))
    monkeypatch.setattr(
        "agentarts.sdk.service.iam_client.IAMClient",
        lambda **k: FakeIAM(RuntimeError("409 Conflict")),
    )
    run(harness, ["create-proxy", "--custom-model-provider-id", MP])
    assert texts(harness, "success")[0] == "Model proxy created successfully:"


def test_create_proxy_agency_failure_message(harness, monkeypatch):
    harness.install(FakeApi())
    monkeypatch.setattr(
        "agentarts.sdk.service.iam_client.IAMClient",
        lambda **k: FakeIAM(RuntimeError("403 Forbidden")),
    )
    run(harness, ["create-proxy", "--custom-model-provider-id", MP])
    assert harness.messages == [(
        "error",
        "Failed to create agency with policy. Please provide a valid agency_name parameter. "
        "Error: 403 Forbidden",
    )]


def test_create_proxy_invalid_json(harness):
    harness.install(FakeApi())
    run(harness, [
        "create-proxy", "--custom-model-provider-id", MP,
        "--inbound-authorizer-configuration", "{bad",
    ])
    assert harness.messages == [("error", "Invalid JSON format")]


def test_create_proxy_service_error(harness):
    harness.install(FakeApi(error=BAD_REQUEST))
    run(harness, CREATE_PROXY_ARGS)
    assert harness.messages == [
        ("error", "Error creating model proxy (Code: AgentArts.02000001): Bad request")
    ]


def test_create_proxy_transport_error(harness):
    harness.install(FakeApi(error=TRANSPORT))
    run(harness, CREATE_PROXY_ARGS)
    assert harness.messages == [
        ("error", f"Error creating model proxy: Request error: {TRANSPORT}")
    ]


def test_create_proxy_unexpected_error(harness):
    harness.install(FakeApi(error=RuntimeError("boom")))
    run(harness, CREATE_PROXY_ARGS)
    assert harness.messages == [("error", "Unexpected error: boom")]


def test_update_proxy_success(harness):
    api = harness.install(FakeApi({"update_model_proxy": UpdateModelProxyResponse(gateway_id=PROXY)}))
    run(harness, ["update-proxy", PROXY, "--tags", '[{"key": "Environment", "value": "test"}]'])
    assert harness.messages == [
        ("success", "Model proxy updated successfully:"), ("success", PROXY_UPDATE_JSON),
    ]
    request = api.request_for("update_model_proxy")
    assert request.gateway_id == PROXY
    assert request.body.tags == [{"key": "Environment", "value": "test"}]


def test_update_proxy_no_tags(harness):
    api = harness.install(FakeApi())
    run(harness, ["update-proxy", PROXY])
    assert harness.messages == [(
        "error", "At least one parameter must be provided for update. Available fields: tags"
    )]
    assert api.calls == []


def test_update_proxy_invalid_json(harness):
    harness.install(FakeApi())
    run(harness, ["update-proxy", PROXY, "--tags", "{bad"])
    assert harness.messages == [("error", "Invalid JSON format")]


def test_update_proxy_service_error(harness):
    harness.install(FakeApi(error=BAD_REQUEST))
    run(harness, ["update-proxy", PROXY, "--tags", '[{"key": "k", "value": "v"}]'])
    assert harness.messages == [
        ("error", "Error updating model proxy (Code: AgentArts.02000001): Bad request")
    ]


def test_update_proxy_transport_error(harness):
    harness.install(FakeApi(error=TRANSPORT))
    run(harness, ["update-proxy", PROXY, "--tags", '[{"key": "k", "value": "v"}]'])
    assert harness.messages == [
        ("error", f"Error updating model proxy: Request error: {TRANSPORT}")
    ]


def test_update_proxy_unexpected_error(harness):
    harness.install(FakeApi(error=RuntimeError("boom")))
    run(harness, ["update-proxy", PROXY, "--tags", '[{"key": "k", "value": "v"}]'])
    assert harness.messages == [("error", "Unexpected error: boom")]


def test_disassociate_proxies_success(harness):
    api = harness.install(FakeApi({
        "batch_disassociate_model_proxies": BatchDisassociateModelProxiesResponse(
            success_details=[], failed_details=[]
        )
    }))
    run(harness, ["disassociate-proxies", "--unbindings", UNBINDINGS])
    assert harness.messages == [
        ("success", "Model proxies disassociated successfully:"), ("success", DISASSOCIATE_JSON),
    ]
    body = api.request_for("batch_disassociate_model_proxies").body
    assert body.unbindings == [{"custom_model_provider_id": MP, "gateway_id": PROXY}]


def test_disassociate_proxies_keeps_unknown_user_keys(harness):
    api = harness.install(FakeApi({
        "batch_disassociate_model_proxies": BatchDisassociateModelProxiesResponse()
    }))
    run(harness, [
        "disassociate-proxies", "--unbindings",
        '[{"custom_model_provider_id": "mp-1", "gateway_id": "proxy-gw-1", "user_extra": 1}]',
    ])
    body = api.request_for("batch_disassociate_model_proxies").body
    assert body.unbindings == [
        {"custom_model_provider_id": MP, "gateway_id": PROXY, "user_extra": 1}
    ]


def test_disassociate_proxies_invalid_json(harness):
    harness.install(FakeApi())
    run(harness, ["disassociate-proxies", "--unbindings", "{bad"])
    assert harness.messages == [("error", "Invalid JSON format")]


def test_disassociate_proxies_service_error(harness):
    harness.install(FakeApi(error=BAD_REQUEST))
    run(harness, ["disassociate-proxies", "--unbindings", UNBINDINGS])
    assert harness.messages == [
        ("error", "Error disassociating model proxies (Code: AgentArts.02000001): Bad request")
    ]


def test_disassociate_proxies_transport_error(harness):
    harness.install(FakeApi(error=TRANSPORT))
    run(harness, ["disassociate-proxies", "--unbindings", UNBINDINGS])
    assert harness.messages == [
        ("error", f"Error disassociating model proxies: Request error: {TRANSPORT}")
    ]


def test_disassociate_proxies_unexpected_error(harness):
    harness.install(FakeApi(error=RuntimeError("boom")))
    run(harness, ["disassociate-proxies", "--unbindings", UNBINDINGS])
    assert harness.messages == [("error", "Unexpected error: boom")]


# --------------------------------------------------------------------------- #
# Quota commands
# --------------------------------------------------------------------------- #

QUOTA_LIST_JSON = (
    '[\n  {\n    "min": 1,\n    "max": 100,\n    "quota": 10,\n    "used": 1,'
    '\n    "type": "model_providers_count"\n  }\n]'
)


def _quotas_response():
    return ListModelManagementQuotasResponse(
        total=1,
        quotas=[ModelManagementQuota(min=1, max=100, quota=10, used=1, type="model_providers_count")],
    )


def test_list_quotas_success(harness):
    api = harness.install(FakeApi({"list_model_management_quotas": _quotas_response()}))
    run(harness, ["list-quotas", "--custom-model-provider-id", MP, "--limit", "10", "--offset", "0"])
    assert harness.messages == [
        ("success", "Total quotas: 1"), ("success", "Quotas:"), ("success", QUOTA_LIST_JSON),
    ]
    request = api.request_for("list_model_management_quotas")
    assert request.custom_model_provider_id == MP
    assert request.limit == 10
    assert request.offset == 0


def test_list_quotas_empty(harness):
    harness.install(FakeApi({
        "list_model_management_quotas": ListModelManagementQuotasResponse(total=0, quotas=[])
    }))
    run(harness, ["list-quotas"])
    assert harness.messages == [
        ("success", "Total quotas: 0"), ("success", "Quotas:"), ("success", "[]"),
    ]


def test_list_quotas_pagination_defaults(harness):
    api = harness.install(FakeApi({"list_model_management_quotas": _quotas_response()}))
    run(harness, ["list-quotas"])
    request = api.request_for("list_model_management_quotas")
    assert request.limit == 50
    assert request.offset == 0
    assert request.custom_model_provider_id is None


@pytest.mark.parametrize(
    ("args", "message"),
    [
        (["--limit", "0"], "Limit must be greater than 0"),
        (["--limit", "101"], "Limit must be less than or equal to 100"),
        (["--offset", "-1"], "Offset must be greater than or equal to 0"),
        (["--offset", "100001"], "Offset must be less than or equal to 100000"),
    ],
)
def test_list_quotas_validation(harness, args, message):
    api = harness.install(FakeApi())
    run(harness, ["list-quotas", *args])
    assert harness.messages == [("error", message)]
    assert api.calls == []


def test_list_quotas_service_error(harness):
    harness.install(FakeApi(error=BAD_REQUEST))
    run(harness, ["list-quotas"])
    assert harness.messages == [
        ("error", "Error listing quotas (Code: AgentArts.02000001): Bad request")
    ]


def test_list_quotas_transport_error(harness):
    harness.install(FakeApi(error=TRANSPORT))
    run(harness, ["list-quotas"])
    assert harness.messages == [("error", f"Error listing quotas: Request error: {TRANSPORT}")]


def test_list_quotas_unexpected_error(harness):
    harness.install(FakeApi(error=RuntimeError("boom")))
    run(harness, ["list-quotas"])
    assert harness.messages == [("error", "Unexpected error: boom")]
