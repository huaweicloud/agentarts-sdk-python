"""INTERNAL module — temporary supplement subclasses for the generated control-plane models.

This module is NOT part of the public API (it is not exported from
``agentarts.sdk.service``). Callers never construct these classes: the SDK's
operations (the CLI deploy command) apply the adaptation
internally before handing requests to ``ControlPlaneClient``. Do not reference
this module from user guides or user code.

Mechanism (the ONLY approved one): where an upstream generated class cannot carry
a field the CLI needs, subclass it and override BOTH ``openapi_types`` and
``attribute_map``. The upstream serializer
(``huaweicloudsdkcore.utils.http_utils.sanitize_for_serialization``) and the
upstream binder (``huaweicloudsdkcore.client.Client._deserialize`` /
``_extract_kwargs``) iterate those two dicts, so the added field is serialized on
requests and bound from config dicts. No upstream class is rewritten, forked or
monkeypatched, ``model_package`` is untouched, and the config dict is never
pre-filtered before binding.

Every class here is a stop-gap: upstream has not released/fixed the field yet, it
exists only so this change can go to test (转测), all traffic still goes through
``ControlPlaneClient`` (the generated ``AgentArtsClient``), and the class MUST be
deleted once upstream catches up.
"""

from __future__ import annotations

from huaweicloudsdkagentarts.v1 import CoreRunInvokeConfig

__all__ = [
    "CreateCoreRuntimeInvokeConfigSupplement",
]


# --- request side -------------------------------------------------------------


class CreateCoreRuntimeInvokeConfigSupplement(CoreRunInvokeConfig):
    """Create-side ``invoke_config``.

    Since 3.1.226 ``CreateCoreRuntimeRequestBody.invoke_config`` is typed as
    ``CoreRunInvokeConfig`` (``port`` / ``protocol`` / ``file_transfer_config``)
    and the old ``CreateCoreRuntimeRequestBodyInvokeConfig`` is gone.
    ``url_match_type`` is still missing upstream in 3.1.227, so a typed create
    would silently drop it; it is the only field this subclass adds.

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
