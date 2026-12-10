"""Temporary supplement subclasses for the generated AgentArts control-plane models.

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
    CoreRunInvokeConfigResp,
    CoreRunRuntimeVersion,
    CreateCoreRuntimeRequestBodyInvokeConfig,
    CreateCoreRuntimeResponse,
    ShowCoreRuntimeResponse,
    UpdateCoreRunInvokeConfig,
    UpdateCoreRuntimeRequestBody,
    UpdateCoreRuntimeResponse,
)

__all__ = [
    "CreateCoreRuntimeInvokeConfigSupplement",
    "UpdateCoreRunInvokeConfigSupplement",
    "UpdateCoreRuntimeRequestBodySupplement",
    "CoreRunInvokeConfigRespSupplement",
    "CoreRunRuntimeVersionSupplement",
    "ShowCoreRuntimeResponseSupplement",
    "CreateCoreRuntimeResponseSupplement",
    "UpdateCoreRuntimeResponseSupplement",
]


# --- request side -------------------------------------------------------------


class CreateCoreRuntimeInvokeConfigSupplement(CreateCoreRuntimeRequestBodyInvokeConfig):
    """Create-side ``invoke_config``.

    Upstream gap (3.1.225): ``CreateCoreRuntimeRequestBodyInvokeConfig`` only
    declares ``url_match_type``; ``port`` / ``protocol`` / ``file_transfer_config``
    are missing, so a typed create would silently drop them. (Note: this is the
    inverse of the Java gap — Python's create class has url_match_type but lacks
    the other three.)

    Temporary: upstream has not released these fields; added so the change can go
    to test (转测); still goes through ControlPlaneClient; DELETE once upstream
    catches up.
    """

    openapi_types = {
        **CreateCoreRuntimeRequestBodyInvokeConfig.openapi_types,
        "port": "int",
        "protocol": "str",
        "file_transfer_config": "CoreRunFileTransferConfig",
    }
    attribute_map = {
        **CreateCoreRuntimeRequestBodyInvokeConfig.attribute_map,
        "port": "port",
        "protocol": "protocol",
        "file_transfer_config": "file_transfer_config",
    }

    def __init__(self, port=None, protocol=None, file_transfer_config=None, **kwargs):
        super().__init__(**kwargs)
        self._port = None
        self._protocol = None
        self._file_transfer_config = None
        if port is not None:
            self.port = port
        if protocol is not None:
            self.protocol = protocol
        if file_transfer_config is not None:
            self.file_transfer_config = file_transfer_config

    @property
    def port(self):
        return self._port

    @port.setter
    def port(self, port):
        self._port = port

    @property
    def protocol(self):
        return self._protocol

    @protocol.setter
    def protocol(self, protocol):
        self._protocol = protocol

    @property
    def file_transfer_config(self):
        return self._file_transfer_config

    @file_transfer_config.setter
    def file_transfer_config(self, file_transfer_config):
        self._file_transfer_config = file_transfer_config


class UpdateCoreRunInvokeConfigSupplement(UpdateCoreRunInvokeConfig):
    """Update-side ``invoke_config``.

    Upstream gap (3.1.225): ``UpdateCoreRunInvokeConfig`` declares only ``port`` /
    ``protocol``; ``file_transfer_config`` and ``url_match_type`` are missing.

    Temporary: upstream has not released these fields; added so the change can go
    to test (转测); still goes through ControlPlaneClient; DELETE once upstream
    catches up.
    """

    openapi_types = {
        **UpdateCoreRunInvokeConfig.openapi_types,
        "file_transfer_config": "CoreRunFileTransferConfig",
        "url_match_type": "str",
    }
    attribute_map = {
        **UpdateCoreRunInvokeConfig.attribute_map,
        "file_transfer_config": "file_transfer_config",
        "url_match_type": "url_match_type",
    }

    def __init__(self, file_transfer_config=None, url_match_type=None, **kwargs):
        super().__init__(**kwargs)
        self._file_transfer_config = None
        self._url_match_type = None
        if file_transfer_config is not None:
            self.file_transfer_config = file_transfer_config
        if url_match_type is not None:
            self.url_match_type = url_match_type

    @property
    def file_transfer_config(self):
        return self._file_transfer_config

    @file_transfer_config.setter
    def file_transfer_config(self, file_transfer_config):
        self._file_transfer_config = file_transfer_config

    @property
    def url_match_type(self):
        return self._url_match_type

    @url_match_type.setter
    def url_match_type(self, url_match_type):
        self._url_match_type = url_match_type


class UpdateCoreRuntimeRequestBodySupplement(UpdateCoreRuntimeRequestBody):
    """Update request body.

    Upstream gap (3.1.225): ``UpdateCoreRuntimeRequestBody`` lacks
    ``network_config`` and ``agent_gateway_id`` (the create body has them). It also
    lacks ``arch``, which the previous client forwarded on update via ``**extra``;
    it is preserved here so the migrated update sends every field it sent.

    Temporary: upstream has not released these fields; added so the change can go
    to test (转测); still goes through ControlPlaneClient; DELETE once upstream
    catches up.
    """

    openapi_types = {
        **UpdateCoreRuntimeRequestBody.openapi_types,
        "network_config": "CoreRunOutboundNetwork",
        "agent_gateway_id": "str",
        "arch": "str",
    }
    attribute_map = {
        **UpdateCoreRuntimeRequestBody.attribute_map,
        "network_config": "network_config",
        "agent_gateway_id": "agent_gateway_id",
        "arch": "arch",
    }

    def __init__(self, network_config=None, agent_gateway_id=None, arch=None, **kwargs):
        super().__init__(**kwargs)
        self._network_config = None
        self._agent_gateway_id = None
        self._arch = None
        if network_config is not None:
            self.network_config = network_config
        if agent_gateway_id is not None:
            self.agent_gateway_id = agent_gateway_id
        if arch is not None:
            self.arch = arch

    @property
    def network_config(self):
        return self._network_config

    @network_config.setter
    def network_config(self, network_config):
        self._network_config = network_config

    @property
    def agent_gateway_id(self):
        return self._agent_gateway_id

    @agent_gateway_id.setter
    def agent_gateway_id(self, agent_gateway_id):
        self._agent_gateway_id = agent_gateway_id

    @property
    def arch(self):
        return self._arch

    @arch.setter
    def arch(self, arch):
        self._arch = arch


# --- response side ------------------------------------------------------------


class CoreRunInvokeConfigRespSupplement(CoreRunInvokeConfigResp):
    """``version_detail.invoke_config`` on show/create/update responses.

    Upstream gap (3.1.225): ``CoreRunInvokeConfigResp`` lacks ``access_endpoint``,
    which the CLI reads for data-plane endpoint auto-discovery and the deploy
    summary panel.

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
    swapped ``response_type`` for ``_show_core_runtime_http_info``.

    Temporary: upstream has not released this field; added so the change can go to
    test (转测); still goes through ControlPlaneClient; DELETE once upstream catches
    up.
    """

    openapi_types = {
        **ShowCoreRuntimeResponse.openapi_types,
        "version_detail": CoreRunRuntimeVersionSupplement,
    }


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
