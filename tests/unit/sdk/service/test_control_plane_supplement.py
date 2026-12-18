"""Proofs for the temporary control-plane supplement classes.

Uses the REAL upstream serializer (``sanitize_for_serialization`` + simplejson,
exactly what ``Client._parse_body`` emits) and the REAL upstream binder
(``Client._deserialize``). Each gap field is asserted present on the supplement and
absent on the plain generated class (negative control). No network.
"""

import pytest
import simplejson as json
from huaweicloudsdkagentarts.v1 import (
    AgentArtsClient,
    CoreRunAgentRuntimeBasic,
    CoreRunFileTransferConfig,
    CoreRunInvokeConfig,
    CoreRunInvokeConfigResp,
    CreateCoreRuntimeRequestBody,
    CreateCoreRuntimeResponse,
    ShowCoreRuntimeRequest,
    ShowCoreRuntimeResponse,
    UpdateCoreRuntimeResponse,
    model,
)
from huaweicloudsdkcore.utils.http_utils import sanitize_for_serialization

from agentarts.sdk.service.control_plane_supplement import (
    CoreRunInvokeConfigRespSupplement,
    CreateCoreRuntimeInvokeConfigSupplement,
    CreateCoreRuntimeResponseSupplement,
    ShowCoreRuntimeResponseSupplement,
    UpdateCoreRuntimeResponseSupplement,
)


def wire(obj):
    """The exact JSON body the upstream client would send for a model."""
    return json.dumps(sanitize_for_serialization(obj), use_decimal=True)


@pytest.fixture(scope="module")
def binder():
    """A real AgentArtsClient deserializer without credentials/network."""
    client = object.__new__(AgentArtsClient)
    client.model_package = model
    return client


INVOKE_DICT = {
    "protocol": "HTTP",
    "port": 8080,
    "file_transfer_config": {"enabled": False},
    "url_match_type": "ACCURATE_MATCH",
}


# --- request side -------------------------------------------------------------


def test_create_invoke_supplement_serializes_all_four_fields():
    sup = CreateCoreRuntimeInvokeConfigSupplement(
        url_match_type="ACCURATE_MATCH", port=8080, protocol="HTTP",
        file_transfer_config=CoreRunFileTransferConfig(enabled=False),
    )
    out = sanitize_for_serialization(sup)
    assert out == {
        "url_match_type": "ACCURATE_MATCH", "port": 8080, "protocol": "HTTP",
        "file_transfer_config": {"enabled": False},
    }


def test_create_invoke_plain_class_omits_gap_fields():
    # Negative control: the generated create class (CoreRunInvokeConfig since
    # 3.1.226, unchanged in 3.1.227) declares only port/protocol/file_transfer_config.
    plain = CoreRunInvokeConfig(port=8080, protocol="HTTP")
    plain.url_match_type = "ACCURATE_MATCH"  # even a force-set attribute must not serialize
    out = sanitize_for_serialization(plain)
    assert out == {"port": 8080, "protocol": "HTTP"}
    assert "url_match_type" not in out
    assert "file_transfer_config" not in out


def test_bind_invoke_dict_to_supplement_preserves_fields(binder):
    created = binder._deserialize(INVOKE_DICT, CreateCoreRuntimeInvokeConfigSupplement)
    assert sanitize_for_serialization(created) == {
        "url_match_type": "ACCURATE_MATCH", "port": 8080, "protocol": "HTTP",
        "file_transfer_config": {"enabled": False},
    }

def test_construct_body_with_bound_invoke_supplement_keeps_fields(binder):
    # Binding sub-configs separately and constructing the body with the bound
    # instance preserves the supplement fields (the body's declared nested type
    # lacks url_match_type, which would drop it if the whole dict were bound).
    invoke = binder._deserialize(INVOKE_DICT, CreateCoreRuntimeInvokeConfigSupplement)
    body = CreateCoreRuntimeRequestBody(name="demo-agent", invoke_config=invoke)
    out = sanitize_for_serialization(body)
    assert out["invoke_config"] == {
        "url_match_type": "ACCURATE_MATCH", "port": 8080, "protocol": "HTTP",
        "file_transfer_config": {"enabled": False},
    }


def test_binding_whole_body_dict_to_plain_class_drops_supplement_fields(binder):
    # Documents WHY deploy binds invoke_config separately: the plain create body
    # re-binds invoke_config to the deficient generated type, which drops at least
    # one field the supplement preserves (3.1.225 drops port/protocol/
    # file_transfer_config; 3.1.226 and 3.1.227 drop url_match_type).
    body = binder._deserialize({"name": "demo-agent", "invoke_config": INVOKE_DICT},
                               CreateCoreRuntimeRequestBody)
    plain = sanitize_for_serialization(body)["invoke_config"]
    full = sanitize_for_serialization(
        binder._deserialize(INVOKE_DICT, CreateCoreRuntimeInvokeConfigSupplement))
    assert set(plain) < set(full)


def test_binding_does_not_mutate_source_dict(binder):
    source = dict(INVOKE_DICT)
    snapshot = json.dumps(source, sort_keys=True)
    binder._deserialize(source, CreateCoreRuntimeInvokeConfigSupplement)
    assert json.dumps(source, sort_keys=True) == snapshot


# --- response side ------------------------------------------------------------


SHOW_PAYLOAD = {
    "id": "rt-1", "name": "demo-agent", "latest_version": "v3", "status": "READY",
    "workload_identity_urn": "urn:csms:cn-southwest-2:0123:secret:demo",
    "version_detail": {
        "version": "v3",
        "invoke_config": {
            "port": 8080, "protocol": "HTTP",
            "file_transfer_config": {"enabled": True},
            "url_match_type": "ACCURATE_MATCH",
            "access_endpoint": "https://rt-1.agentarts.cn-southwest-2.myhuaweicloud.com",
        },
    },
}


@pytest.mark.parametrize("supplement_cls", [
    ShowCoreRuntimeResponseSupplement,
    CreateCoreRuntimeResponseSupplement,
    UpdateCoreRuntimeResponseSupplement,
])
def test_response_supplement_binds_access_endpoint(binder, supplement_cls):
    resp = binder._deserialize(SHOW_PAYLOAD, supplement_cls)
    invoke = resp.version_detail.invoke_config
    assert isinstance(invoke, CoreRunInvokeConfigRespSupplement)
    assert invoke.access_endpoint == "https://rt-1.agentarts.cn-southwest-2.myhuaweicloud.com"
    assert invoke.file_transfer_config.enabled is True
    assert "access_endpoint" in invoke.to_dict()


def test_generated_show_response_binds_top_level_access_endpoint(binder):
    # The top-level access_endpoint is declared by the generated show response
    # itself (since 3.1.226), so no supplement field is needed for it; the
    # supplement swapped in at runtime only retargets the nested version_detail.
    payload = {"id": "rt-1", "access_endpoint": "https://top.example.com",
               "version_detail": {"version": "v1", "invoke_config": {"port": 8080}}}
    assert ShowCoreRuntimeResponse.openapi_types["access_endpoint"] == "str"
    assert binder._deserialize(payload, ShowCoreRuntimeResponse).access_endpoint == "https://top.example.com"
    assert binder._deserialize(payload, ShowCoreRuntimeResponseSupplement).access_endpoint == \
        "https://top.example.com"


def test_plain_response_class_does_not_bind_access_endpoint(binder):
    resp = binder._deserialize(SHOW_PAYLOAD, ShowCoreRuntimeResponse)
    invoke = resp.version_detail.invoke_config
    assert not hasattr(invoke, "access_endpoint")
    assert "access_endpoint" not in invoke.to_dict()
    assert "access_endpoint" not in CoreRunInvokeConfigResp.openapi_types


@pytest.mark.parametrize("cls", [
    CoreRunAgentRuntimeBasic,
    ShowCoreRuntimeResponse,
    CreateCoreRuntimeResponse,
    UpdateCoreRuntimeResponse,
])
def test_workload_identity_urn_is_str_no_supplement_needed(binder, cls):
    # Every runtime list/create/update model (3.1.227) declares
    # workload_identity_urn as str (unlike Java's UUID), so a URN string binds
    # fine on the plain generated class — no supplement required.
    assert cls.openapi_types["workload_identity_urn"] == "str"
    resp = binder._deserialize(SHOW_PAYLOAD, cls)
    assert resp.workload_identity_urn == "urn:csms:cn-southwest-2:0123:secret:demo"


# --- identity placeholder (no supplement needed in Python) --------------------


def test_discovery_url_none_dropped_by_typed_binding(binder):
    placeholder = {
        "authorizer_type": "IAM",
        "authorizer_configuration": {
            "custom_jwt": {"discovery_url": None, "allowed_audience": [],
                           "allowed_clients": [], "allowed_scopes": []},
            "key_auth": {"api_keys": []},
        },
    }
    ident = binder._deserialize(placeholder, "CoreRunIdentityCreateReqBody")
    out = sanitize_for_serialization(ident)
    # The explicit None never reaches the wire: the serializer skips None attrs.
    assert "discovery_url" not in json.dumps(out)


def test_init_template_identity_placeholder_emits_iam_only():
    from agentarts.toolkit.utils.runtime.config import InboundIdentityConfig
    ic = InboundIdentityConfig(authorizer_type="IAM", authorizer_configuration={
        "custom_jwt": {"discovery_url": None, "allowed_audience": [],
                       "allowed_clients": [], "allowed_scopes": []},
        "key_auth": {"api_keys": []}})
    # The config layer already excludes the empty placeholder block.
    assert ic.to_dict() == {"authorizer_type": "IAM"}


def test_configured_identity_discovery_url_preserved(binder):
    configured = {
        "authorizer_type": "CUSTOM_JWT",
        "authorizer_configuration": {
            "custom_jwt": {"discovery_url": "https://idp.example.com/.well-known/openid-configuration",
                           "allowed_audience": ["aud-1"]},
        },
    }
    ident = binder._deserialize(configured, "CoreRunIdentityCreateReqBody")
    out = sanitize_for_serialization(ident)
    assert out["authorizer_configuration"]["custom_jwt"]["discovery_url"] == \
        "https://idp.example.com/.well-known/openid-configuration"


def test_network_placeholder_vpc_config_dropped_by_config_layer():
    from agentarts.toolkit.utils.runtime.config import NetworkConfig
    # The vpc_config placeholder fix lives in the config model serializer; no
    # supplement is needed for it.
    assert NetworkConfig(network_mode="PUBLIC").to_dict() == {"network_mode": "PUBLIC"}


# --- response_type swap mechanism ---------------------------------------------


def test_show_http_info_classmethod_and_response_type_swap():
    request = ShowCoreRuntimeRequest(runtime_id="rt-1")
    http_info = AgentArtsClient._show_core_runtime_http_info(request)
    assert http_info["response_type"] == "ShowCoreRuntimeResponse"
    assert http_info["method"] == "GET"
    assert http_info["path_params"] == {"runtime_id": "rt-1"}
    before = {k: v for k, v in http_info.items() if k != "response_type"}
    http_info["response_type"] = ShowCoreRuntimeResponseSupplement
    assert http_info["response_type"] is ShowCoreRuntimeResponseSupplement
    assert {k: v for k, v in http_info.items() if k != "response_type"} == before
