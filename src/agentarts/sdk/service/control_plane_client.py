"""Management-plane client backed by the generated Huawei Cloud AgentArts SDK.

The generated clients are exposed as-is so that control-plane APIs added upstream
become callable by bumping the ``huaweicloudsdkagentarts`` version alone, without
declaring wrapper methods here.
"""

from __future__ import annotations

import logging
from importlib import metadata
from urllib.parse import urlsplit

from huaweicloudsdkagentarts.v1 import AgentArtsAsyncClient, AgentArtsClient
from huaweicloudsdkcore.exceptions.exceptions import (
    ConnectionException,
    RequestTimeoutException,
    ServiceResponseException,
    SslHandShakeException,
)
from huaweicloudsdkcore.http.http_config import HttpConfig
from huaweicloudsdkcore.http.http_handler import HttpHandler
from huaweicloudsdkcore.region.region import Region

from agentarts.sdk.utils.constant import get_control_plane_endpoint, get_region
from agentarts.sdk.utils.metadata import create_credential
from agentarts.sdk.utils.user_agent import build_user_agent

logger = logging.getLogger(__name__)


def _ssl_mode(verify_ssl: bool | str) -> str:
    if isinstance(verify_ssl, str):
        return "ca"
    return "verify" if verify_ssl else "insecure"


def _sdk_version() -> str:
    try:
        return metadata.version("huaweicloudsdkagentarts")
    except metadata.PackageNotFoundError:
        return "unknown"


def _log_response(**kwargs) -> None:
    """Log one INFO summary per control-plane response (method/path/status/id/duration).

    Registered on the upstream ``HttpHandler``, which invokes it with ``response``
    (a ``requests.Response``) and ``logger``. Only the path is logged, never the
    query string, which may carry sensitive values; headers other than
    ``X-Request-Id``, bodies and credentials are not read at all. Connection and
    retry failures are already logged at ERROR by the upstream exception handler.
    """
    response = kwargs.get("response")
    if response is None:
        return

    request = getattr(response, "request", None)
    method = getattr(request, "method", None) or "-"
    url = getattr(request, "url", None) or getattr(response, "url", "") or ""
    path = urlsplit(url).path or "-"
    status = getattr(response, "status_code", "-")
    headers = getattr(response, "headers", None) or {}
    request_id = headers.get("X-Request-Id")
    total_seconds = getattr(getattr(response, "elapsed", None), "total_seconds", None)

    fields = [f"method={method}", f"path={path}", f"status={status}"]
    if request_id:
        fields.append(f"request_id={request_id}")
    if callable(total_seconds):
        fields.append(f"duration_ms={total_seconds() * 1000:.1f}")
    logger.info("ControlPlane request: %s", " ".join(fields))


def classify_failure(failure: BaseException) -> str:
    """Classify a management-plane failure for the L2 failure log.

    The upstream hierarchy nests the classes that matter, so the checks run from
    the narrowest to the broadest:

    * ``RequestTimeoutException`` (``CallTimeoutException`` /
      ``RetryOutageException``) - a timeout is never a connection failure.
    * ``SslHandShakeException`` - a ``ConnectionException`` subclass.
    * ``ConnectionException`` - ``HostUnreachableException`` and peers.
    * ``ServiceResponseException`` - the service answered with an error status.

    Args:
        failure: Exception raised by a management-plane call.

    Returns:
        One of ``"timeout"``, ``"ssl"``, ``"connection"``, ``"service-side"`` or
        ``"unknown"``.
    """
    if isinstance(failure, RequestTimeoutException):
        return "timeout"
    if isinstance(failure, SslHandShakeException):
        return "ssl"
    if isinstance(failure, ConnectionException):
        return "connection"
    if isinstance(failure, ServiceResponseException):
        return "service-side"
    return "unknown"


def log_failure(control: ControlPlaneClient, operation: str, failure: BaseException) -> None:
    """Log the L2 diagnosis for a failed management-plane call.

    ``operation`` is the generated method name in snake_case (e.g.
    ``list_core_gateways``). Network-level failures (timeout/ssl/connection/
    unknown) log a WARN diagnosis followed by an ERROR recording the final
    failure, both carrying the effective timeout and retry budget. Service-side
    failures log a single ERROR with the HTTP status and request id.

    The error message text, request/response bodies, the encoded authorization
    message and any credential are never logged; service-side records carry the
    status and request id only, matching the Java toolkit.
    """
    classification = classify_failure(failure)
    endpoint = getattr(control, "endpoint", None)
    exception = type(failure).__name__

    if classification == "service-side":
        logger.error(
            "ControlPlane call failed: operation=%s endpoint=%s classification=%s "
            "status=%s request_id=%s exception=%s",
            operation,
            endpoint,
            classification,
            getattr(failure, "status_code", None),
            getattr(failure, "request_id", None),
            exception,
        )
        return

    fields = (
        operation,
        endpoint,
        classification,
        getattr(control, "timeout", None),
        getattr(control, "retry_times", None),
        exception,
        failure,
    )
    logger.warning(
        "ControlPlane network failure: operation=%s endpoint=%s classification=%s "
        "timeout=%s retry_times=%s exception=%s message=%s",
        *fields,
    )
    logger.error(
        "ControlPlane call failed: operation=%s endpoint=%s classification=%s "
        "timeout=%s retry_times=%s exception=%s message=%s",
        *fields,
    )


class ControlPlaneClient:
    """Holder of the generated AgentArts control-plane clients.

    Args:
        region: Huawei Cloud region, e.g. ``cn-southwest-2``. Auto-detected when omitted.
        verify_ssl: ``True`` to verify, ``False`` to skip, or a CA bundle path.
        timeout: Request timeout in seconds.
        retry_times: Retry count applied by the upstream SDK.
        endpoint: Override the control-plane endpoint. Defaults to
            ``AGENTARTS_CONTROL_ENDPOINT`` or the region-derived URL.
        sync_client: Pre-built client to inject instead of constructing one.
        async_client: Pre-built async client to inject instead of constructing one.

    Example:
        >>> from huaweicloudsdkagentarts.v1 import ListCoreRuntimesRequest
        >>> cp = ControlPlaneClient("cn-southwest-2")
        >>> resp = cp.sync_client.list_core_runtimes(ListCoreRuntimesRequest())
    """

    def __init__(
        self,
        region: str | None = None,
        *,
        verify_ssl: bool | str = True,
        timeout: float = 30.0,
        retry_times: int = 0,
        endpoint: str | None = None,
        sync_client: AgentArtsClient | None = None,
        async_client: AgentArtsAsyncClient | None = None,
    ) -> None:
        self.region = region or get_region()
        self.endpoint = endpoint or get_control_plane_endpoint(self.region)
        self.timeout = timeout
        self.retry_times = retry_times

        if sync_client is not None and async_client is not None:
            self.sync_client = sync_client
            self.async_client = async_client
            self._log_ready(_ssl_mode(verify_ssl), "injected")
            return

        http_config = HttpConfig.get_default_config()
        http_config.timeout = timeout
        http_config.retry_times = retry_times
        http_config.user_agent = build_user_agent()
        if isinstance(verify_ssl, str):
            http_config.ssl_ca_cert = verify_ssl
        else:
            http_config.ignore_ssl_verification = not verify_ssl

        sdk_region = Region(id=self.region, endpoint=self.endpoint)
        credentials = create_credential()
        # Same builder hook for sync and async: both funnel responses through
        # HttpHandler.process_response, so one handler covers both channels.
        http_handler = HttpHandler().add_response_handler(_log_response)

        self.sync_client = sync_client or (
            AgentArtsClient.new_builder()
            .with_region(sdk_region)
            .with_http_config(http_config)
            .with_credentials(credentials)
            .with_http_handler(http_handler)
            .build()
        )
        self.async_client = async_client or (
            AgentArtsAsyncClient.new_builder()
            .with_region(sdk_region)
            .with_http_config(http_config)
            .with_credentials(credentials)
            .with_http_handler(http_handler)
            .build()
        )
        self._log_ready(_ssl_mode(verify_ssl), type(credentials).__name__)

    def _log_ready(self, ssl_mode: str, credential_source: str) -> None:
        # Credential source is a type name only; AK/SK must never reach the log.
        logger.info(
            "ControlPlaneClient ready: region=%s endpoint=%s timeout=%s "
            "retry_times=%s ssl=%s credential=%s agentarts_sdk=%s",
            self.region,
            self.endpoint,
            self.timeout,
            self.retry_times,
            ssl_mode,
            credential_source,
            _sdk_version(),
        )
