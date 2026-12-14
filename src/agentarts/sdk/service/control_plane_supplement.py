"""INTERNAL module — temporary supplement subclasses for the generated control-plane models.

This module is NOT part of the public API (it is not exported from
``agentarts.sdk.service``). Callers never construct these classes: the SDK's
operations (CLI, deploy/invoke, memory/gateway commands) apply the adaptation
internally before handing requests to ``ControlPlaneClient``. Do not reference
this module from user guides or user code.

Mechanism (the ONLY approved one): where an upstream generated class cannot carry
a field the CLI needs, subclass it and override BOTH ``openapi_types`` and
``attribute_map``. The upstream serializer
(``huaweicloudsdkcore.utils.http_utils.sanitize_for_serialization``) and the
upstream binder (``huaweicloudsdkcore.client.Client._deserialize`` /
``_extract_kwargs``) iterate those two dicts, so the added field is serialized on
requests and bound on responses. No upstream class is rewritten, forked or
monkeypatched, ``model_package`` is untouched, and the config dict is never
pre-filtered before binding.

Every class here is a stop-gap: upstream has not released/fixed the field yet, it
exists only so this change can go to test (转测), all traffic still goes through
``ControlPlaneClient`` (the generated ``AgentArtsClient``), and the class MUST be
deleted once upstream catches up.

Response-side use: build ``http_info`` with the upstream classmethod
(``AgentArtsClient._show_core_runtime_http_info`` etc.), replace ONLY
``http_info["response_type"]`` with the supplement class, then call
``client._call_api(**http_info)``. ``Client.deserialize`` passes a class object
straight to ``_deserialize`` (the ``model_package`` name lookup only happens for
``str``), so no patching of ``model_package`` is needed. Nested supplement types
are referenced as class objects (not strings) in ``openapi_types`` for the same
reason.
"""

from __future__ import annotations

from huaweicloudsdkagentarts.v1 import (
    CoreRunInvokeConfig,
    CoreRunInvokeConfigResp,
    CoreRunRuntimeVersion,
    CreateCoreRuntimeResponse,
    ShowCoreRuntimeResponse,
    UpdateCoreRuntimeResponse,
)

__all__ = [
    "CreateCoreRuntimeInvokeConfigSupplement",
    "CoreRunInvokeConfigRespSupplement",
    "CoreRunRuntimeVersionSupplement",
    "ShowCoreRuntimeResponseSupplement",
    "CreateCoreRuntimeResponseSupplement",
    "UpdateCoreRuntimeResponseSupplement",
]


# --- request side -------------------------------------------------------------


class CreateCoreRuntimeInvokeConfigSupplement(CoreRunInvokeConfig):
    """Create-side ``invoke_config``.

    3.1.226 retyped ``CreateCoreRuntimeRequestBody.invoke_config`` to
    ``CoreRunInvokeConfig`` (``port`` / ``protocol`` / ``file_transfer_config``)
    and deleted the old ``CreateCoreRuntimeRequestBodyInvokeConfig``.
    ``url_match_type`` is still missing upstream, so a typed create would
    silently drop it; it is the only field this subclass adds.

    Temporary: upstream has not released this field; added so the change can go
    to test (转测); still goes through ControlPlaneClient; DELETE once upstream
    catches up.
    """

    openapi_types = {**CoreRunInvokeConfig.openapi_types, "url_match_type": "str"}
    attribute_map = {**CoreRunInvokeConfig.attribute_map, "url_match_type": "url_match_type"}

    def __init__(self, url_match_type=None, **kwargs):
        super().__init__(**kwargs)
        self._url_match_type = None
        if url_match_type is not None:
            self.url_match_type = url_match_type

    @property
    def url_match_type(self):
        return self._url_match_type

    @url_match_type.setter
    def url_match_type(self, url_match_type):
        self._url_match_type = url_match_type


class CoreRunInvokeConfigRespSupplement(CoreRunInvokeConfigResp):
    """``version_detail.invoke_config`` on show/create/update responses.

    Upstream gap (3.1.226): ``CoreRunInvokeConfigResp`` now declares
    ``url_match_type`` but still lacks ``access_endpoint``, which the CLI reads
    for data-plane endpoint auto-discovery and the deploy summary panel.

    Temporary: upstream has not released this field; added so the change can go to
    test (转测); still goes through ControlPlaneClient; DELETE once upstream catches
    up.
    """

    openapi_types = {**CoreRunInvokeConfigResp.openapi_types, "access_endpoint": "str"}
    attribute_map = {**CoreRunInvokeConfigResp.attribute_map, "access_endpoint": "access_endpoint"}

    def __init__(self, access_endpoint=None, **kwargs):
        super().__init__(**kwargs)
        self._access_endpoint = None
        if access_endpoint is not None:
            self.access_endpoint = access_endpoint

    @property
    def access_endpoint(self):
        return self._access_endpoint

    @access_endpoint.setter
    def access_endpoint(self, access_endpoint):
        self._access_endpoint = access_endpoint


class CoreRunRuntimeVersionSupplement(CoreRunRuntimeVersion):
    """Retarget ``invoke_config`` to the supplement that carries access_endpoint.

    Upstream gap (3.1.225): ``CoreRunRuntimeVersion.invoke_config`` is typed as the
    plain ``CoreRunInvokeConfigResp`` (no access_endpoint). The nested type is
    referenced as a CLASS OBJECT so ``_deserialize`` binds it without a
    ``model_package`` name lookup.

    Temporary: upstream has not released this field; added so the change can go to
    test (转测); still goes through ControlPlaneClient; DELETE once upstream catches
    up.
    """

    openapi_types = {
        **CoreRunRuntimeVersion.openapi_types,
        "invoke_config": CoreRunInvokeConfigRespSupplement,
    }


class ShowCoreRuntimeResponseSupplement(ShowCoreRuntimeResponse):
    """Show response whose ``version_detail.invoke_config`` carries access_endpoint.

    Upstream gap (3.1.225): see CoreRunInvokeConfigRespSupplement. Used as the
    swapped ``response_type`` for ``_show_core_runtime_http_info``. 3.1.226 added
    a top-level ``access_endpoint`` but still not the nested one, so the nested
    field stays and this class also declares the top-level field as the fallback
    read in ``_access_endpoint_of`` for environments pinned to 3.1.225.

    Temporary: upstream has not released this field; added so the change can go to
    test (转测); still goes through ControlPlaneClient; DELETE once upstream catches
    up.
    """

    openapi_types = {
        **ShowCoreRuntimeResponse.openapi_types,
        "version_detail": CoreRunRuntimeVersionSupplement,
        "access_endpoint": "str",
    }
    attribute_map = {
        **ShowCoreRuntimeResponse.attribute_map,
        "access_endpoint": "access_endpoint",
    }

    def __init__(self, access_endpoint=None, **kwargs):
        super().__init__(**kwargs)
        self._access_endpoint = None
        if access_endpoint is not None:
            self.access_endpoint = access_endpoint

    @property
    def access_endpoint(self):
        return self._access_endpoint

    @access_endpoint.setter
    def access_endpoint(self, access_endpoint):
        self._access_endpoint = access_endpoint


class CreateCoreRuntimeResponseSupplement(CreateCoreRuntimeResponse):
    """Create response whose ``version_detail.invoke_config`` carries access_endpoint.

    Upstream gap (3.1.225): see CoreRunInvokeConfigRespSupplement. The deploy
    summary reads access_endpoint from the create response, so it is preserved.

    Temporary: upstream has not released this field; added so the change can go to
    test (转测); still goes through ControlPlaneClient; DELETE once upstream catches
    up.
    """

    openapi_types = {
        **CreateCoreRuntimeResponse.openapi_types,
        "version_detail": CoreRunRuntimeVersionSupplement,
    }


class UpdateCoreRuntimeResponseSupplement(UpdateCoreRuntimeResponse):
    """Update response whose ``version_detail.invoke_config`` carries access_endpoint.

    Upstream gap (3.1.225): see CoreRunInvokeConfigRespSupplement. The deploy
    summary reads access_endpoint from the update response, so it is preserved.

    Temporary: upstream has not released this field; added so the change can go to
    test (转测); still goes through ControlPlaneClient; DELETE once upstream catches
    up.
    """

    openapi_types = {
        **UpdateCoreRuntimeResponse.openapi_types,
        "version_detail": CoreRunRuntimeVersionSupplement,
    }
