"""Unit tests for the management-plane client built on the generated AgentArts SDK.

Covers construction, region/endpoint resolution, timeout/retry/SSL propagation,
credential-error passthrough, log redaction and the per-request access summary.
No network calls are made.
"""

import logging
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from huaweicloudsdkagentarts.v1 import AgentArtsAsyncClient, AgentArtsClient
from huaweicloudsdkcore.exceptions.exceptions import (
    CallTimeoutException,
    ClientRequestException,
    ConnectionException,
    HostUnreachableException,
    RequestTimeoutException,
    RetryOutageException,
    SdkError,
    ServerResponseException,
    ServiceResponseException,
    SslHandShakeException,
)
from huaweicloudsdkcore.http.http_handler import HttpHandler

from agentarts.sdk.service import ControlPlaneClient
from agentarts.sdk.service import control_plane_client as cpc

REGION = "cn-southwest-2"
EXPECTED_ENDPOINT = "https://agentarts.cn-southwest-2.myhuaweicloud.com"
FAKE_AK = "unit-test-ak"
FAKE_SK = "unit-test-sk"


@pytest.fixture
def creds_env(monkeypatch):
    monkeypatch.setenv("HUAWEICLOUD_SDK_AK", FAKE_AK)
    monkeypatch.setenv("HUAWEICLOUD_SDK_SK", FAKE_SK)
    # Without a project id the upstream credential chain calls IAM during build().
    monkeypatch.setenv("HUAWEICLOUD_SDK_PROJECT_ID", "unit-test-project")
    monkeypatch.setenv("HUAWEICLOUD_SDK_REGION", REGION)
    monkeypatch.delenv("AGENTARTS_CONTROL_ENDPOINT", raising=False)


def test_region_and_endpoint(creds_env):
    cp = ControlPlaneClient(REGION)
    assert cp.region == REGION
    assert cp.endpoint == EXPECTED_ENDPOINT


def test_exposes_generated_clients(creds_env):
    cp = ControlPlaneClient(REGION)
    assert isinstance(cp.sync_client, AgentArtsClient)
    assert isinstance(cp.async_client, AgentArtsAsyncClient)


def test_region_resolved_from_env(creds_env):
    cp = ControlPlaneClient()
    assert cp.region == REGION
    assert cp.endpoint == EXPECTED_ENDPOINT


def test_endpoint_argument_wins(creds_env):
    cp = ControlPlaneClient(REGION, endpoint="https://example.internal")
    assert cp.endpoint == "https://example.internal"


def test_endpoint_env_override(creds_env, monkeypatch):
    monkeypatch.setenv("AGENTARTS_CONTROL_ENDPOINT", "https://env.internal")
    cp = ControlPlaneClient(REGION)
    assert cp.endpoint == "https://env.internal"


def test_timeout_and_retry_propagated(creds_env):
    cp = ControlPlaneClient(REGION, timeout=12.0, retry_times=3)
    assert cp.timeout == 12.0
    assert cp.retry_times == 3
    assert cp.sync_client._config.timeout == 12.0
    assert cp.sync_client._config.retry_times == 3


def test_retry_defaults_to_zero(creds_env):
    cp = ControlPlaneClient(REGION)
    assert cp.retry_times == 0
    assert cp.sync_client._config.retry_times == 0


def test_ssl_verified_by_default(creds_env):
    cp = ControlPlaneClient(REGION)
    assert cp.sync_client._config.ignore_ssl_verification is False


def test_ssl_can_be_disabled(creds_env):
    cp = ControlPlaneClient(REGION, verify_ssl=False)
    assert cp.sync_client._config.ignore_ssl_verification is True


def test_ssl_ca_bundle_path(creds_env, tmp_path):
    ca = tmp_path / "ca.pem"
    ca.write_text("dummy")
    cp = ControlPlaneClient(REGION, verify_ssl=str(ca))
    assert cp.sync_client._config.ssl_ca_cert == str(ca)


def test_injected_clients_bypass_credential_chain(monkeypatch):
    def boom():
        raise AssertionError("credential chain must not run when clients are injected")

    monkeypatch.setattr(cpc, "create_credential", boom)
    sync, async_ = object(), object()
    cp = ControlPlaneClient(REGION, sync_client=sync, async_client=async_)
    assert cp.sync_client is sync
    assert cp.async_client is async_


def test_credential_error_is_not_swallowed(creds_env, monkeypatch):
    class CredentialFailure(Exception):
        pass

    def boom():
        raise CredentialFailure("no credentials")

    monkeypatch.setattr(cpc, "create_credential", boom)
    with pytest.raises(CredentialFailure):
        ControlPlaneClient(REGION)


def test_construction_log_omits_secrets(creds_env, caplog):
    with caplog.at_level(logging.INFO, logger=cpc.__name__):
        ControlPlaneClient(REGION, timeout=15.0, retry_times=2)

    text = caplog.text
    assert FAKE_AK not in text
    assert FAKE_SK not in text
    assert REGION in text
    assert EXPECTED_ENDPOINT in text
    assert "retry_times=2" in text


def test_unreachable_endpoint_raises_sdk_error(creds_env):
    """FE ch.9: an invalid endpoint surfaces as an upstream SDK error, not a swallowed one."""
    from huaweicloudsdkagentarts.v1 import ListCoreRuntimesRequest
    from huaweicloudsdkcore.exceptions.exceptions import SdkException

    cp = ControlPlaneClient(REGION, endpoint="https://127.0.0.1:1", timeout=1.0)
    with pytest.raises(SdkException):
        cp.sync_client.list_core_runtimes(ListCoreRuntimesRequest(limit=1))


# --- per-request access summary (L3) ---------------------------------------

REQUEST_URL = EXPECTED_ENDPOINT + "/v1/core/runtimes?limit=1&marker=secret-marker"
BODY_SECRET = "body-must-not-be-logged"
UPSTREAM_LOGGER = logging.getLogger("HuaweiCloud-SDK-AgentArtsClient")


class _FakeResponse:
    """Stand-in for the requests.Response handed to HttpHandler.process_response."""

    def __init__(
        self,
        *,
        url=REQUEST_URL,
        method="GET",
        status_code=200,
        headers=None,
        elapsed=timedelta(milliseconds=12.5),
        content=b'{"runtimes": []}',
    ):
        self.request = SimpleNamespace(method=method, url=url)
        self.status_code = status_code
        self.headers = {"X-Request-Id": "req-abc-123"} if headers is None else headers
        self.elapsed = elapsed
        self._content = content
        self.content_reads = 0

    @property
    def content(self):
        self.content_reads += 1
        return self._content


def _summaries(caplog):
    """Access-summary records only: the construction log shares this logger."""
    return [
        r
        for r in caplog.records
        if r.name == cpc.__name__ and r.getMessage().startswith("ControlPlane request:")
    ]


def test_access_summary_logs_method_path_status_and_request_id(caplog):
    resp = _FakeResponse()
    with caplog.at_level(logging.INFO, logger=cpc.__name__):
        cpc._log_response(response=resp, logger=UPSTREAM_LOGGER)

    records = _summaries(caplog)
    assert len(records) == 1
    assert records[0].levelno == logging.INFO
    message = records[0].getMessage()
    assert "method=GET" in message
    assert "path=/v1/core/runtimes" in message
    assert "status=200" in message
    assert "request_id=req-abc-123" in message
    assert "duration_ms=12.5" in message
    # The query string is dropped, so query values never reach the log.
    assert "limit=1" not in message
    assert "secret-marker" not in message
    assert resp.content_reads == 0


def test_access_summary_never_logs_credentials_or_body(caplog):
    resp = _FakeResponse(
        url=f"{EXPECTED_ENDPOINT}/v1/core/runtimes?ak={FAKE_AK}&sk={FAKE_SK}",
        headers={
            "X-Request-Id": "req-abc-123",
            "Authorization": f"SDK-HMAC-SHA256 Access={FAKE_AK}, Signature=secret-signature",
            "X-Auth-Token": "secret-token",
        },
        content=BODY_SECRET.encode(),
    )
    with caplog.at_level(logging.INFO, logger=cpc.__name__):
        cpc._log_response(response=resp, logger=UPSTREAM_LOGGER)

    text = caplog.text
    secrets = (FAKE_AK, FAKE_SK, "secret-signature", "secret-token", BODY_SECRET, "Authorization")
    for secret in secrets:
        assert secret not in text
    assert resp.content_reads == 0


@pytest.mark.parametrize("elapsed", [None, timedelta(0)], ids=["no-elapsed", "zero-elapsed"])
def test_access_summary_tolerates_missing_request_id_and_elapsed(caplog, elapsed):
    resp = _FakeResponse(headers={}, elapsed=elapsed)
    with caplog.at_level(logging.INFO, logger=cpc.__name__):
        cpc._log_response(response=resp, logger=UPSTREAM_LOGGER)

    records = _summaries(caplog)
    assert len(records) == 1
    message = records[0].getMessage()
    assert "request_id=" not in message
    assert "status=200" in message
    if elapsed is None:
        assert "duration_ms=" not in message
    else:
        assert "duration_ms=0.0" in message


def test_access_summary_handles_response_without_request_metadata(caplog):
    with caplog.at_level(logging.INFO, logger=cpc.__name__):
        cpc._log_response(response=SimpleNamespace(status_code=503), logger=UPSTREAM_LOGGER)

    records = _summaries(caplog)
    assert len(records) == 1
    message = records[0].getMessage()
    assert "method=-" in message
    assert "path=-" in message
    assert "status=503" in message


def test_access_summary_ignores_missing_response(caplog):
    with caplog.at_level(logging.INFO, logger=cpc.__name__):
        cpc._log_response(logger=UPSTREAM_LOGGER)

    assert _summaries(caplog) == []


def _chained_builder():
    builder = MagicMock()
    for name in ("with_region", "with_http_config", "with_credentials", "with_http_handler"):
        getattr(builder, name).return_value = builder
    return builder


def test_handler_registered_on_both_builders(creds_env, monkeypatch):
    sync_builder, async_builder = _chained_builder(), _chained_builder()
    sync_client, async_client = object(), object()
    sync_builder.build.return_value = sync_client
    async_builder.build.return_value = async_client
    monkeypatch.setattr(cpc, "AgentArtsClient", SimpleNamespace(new_builder=lambda: sync_builder))
    monkeypatch.setattr(
        cpc, "AgentArtsAsyncClient", SimpleNamespace(new_builder=lambda: async_builder)
    )

    cp = ControlPlaneClient(REGION)

    # The builder results are handed back untouched.
    assert cp.sync_client is sync_client
    assert cp.async_client is async_client
    for builder in (sync_builder, async_builder):
        builder.with_http_handler.assert_called_once()
        handler = builder.with_http_handler.call_args.args[0]
        assert isinstance(handler, HttpHandler)
        assert cpc._log_response in handler._response_handlers


def test_generated_clients_carry_the_handler(creds_env):
    cp = ControlPlaneClient(REGION)
    assert isinstance(cp.sync_client, AgentArtsClient)
    assert isinstance(cp.async_client, AgentArtsAsyncClient)
    for client in (cp.sync_client, cp.async_client):
        assert cpc._log_response in client._http_handler._response_handlers


def test_installed_handler_logs_through_upstream_chain(creds_env, caplog):
    cp = ControlPlaneClient(REGION)
    resp = _FakeResponse()
    with caplog.at_level(logging.INFO, logger=cpc.__name__):
        cp.sync_client._http_handler.process_response(
            response=resp, logger=cp.sync_client._logger
        )
        cp.async_client._http_handler.process_response(
            response=resp, logger=cp.async_client._logger
        )

    records = _summaries(caplog)
    assert len(records) == 2
    assert all("path=/v1/core/runtimes" in r.getMessage() for r in records)


def test_injected_clients_keep_their_own_handler(monkeypatch):
    def boom():
        raise AssertionError("credential chain must not run when clients are injected")

    monkeypatch.setattr(cpc, "create_credential", boom)
    sync, async_ = MagicMock(), MagicMock()
    cp = ControlPlaneClient(REGION, sync_client=sync, async_client=async_)

    assert cp.sync_client is sync
    assert cp.async_client is async_
    sync.with_http_handler.assert_not_called()
    async_.with_http_handler.assert_not_called()


# --- failure classification and L2 failure log -----------------------------

SERVICE_MESSAGE = "secret-service-error-text"
ENCODED_AUTH = "secret-encoded-authorization-message"


def _control(**overrides):
    """Stand-in exposing the public ``ControlPlaneClient`` attributes read."""
    fields = {"endpoint": EXPECTED_ENDPOINT, "timeout": 15.0, "retry_times": 2}
    fields.update(overrides)
    return SimpleNamespace(**fields)


def _sdk_error(status, request_id="req-9"):
    return SdkError(
        error_code="AgentArts.02000100",
        error_msg=SERVICE_MESSAGE,
        request_id=request_id,
        encoded_auth_msg=ENCODED_AUTH,
    )


@pytest.mark.parametrize(
    ("failure", "expected"),
    [
        (RequestTimeoutException("timeout"), "timeout"),
        (CallTimeoutException("deadline exceeded"), "timeout"),
        (RetryOutageException("retries exhausted"), "timeout"),
        (SslHandShakeException("handshake failed"), "ssl"),
        (HostUnreachableException("host unreachable"), "connection"),
        (ConnectionException("connection refused"), "connection"),
        (ServiceResponseException(404, _sdk_error(404)), "service-side"),
        (ClientRequestException(400, _sdk_error(400)), "service-side"),
        (ServerResponseException(503, _sdk_error(503)), "service-side"),
        (RuntimeError("boom"), "unknown"),
        (ValueError("bad value"), "unknown"),
    ],
)
def test_classify_failure(failure, expected):
    assert cpc.classify_failure(failure) == expected


def test_classify_timeout_is_not_misclassified_as_connection():
    # A timeout is an SdkException but not a ConnectionException; the narrow
    # class must win over the broad one.
    failure = CallTimeoutException("deadline exceeded")
    assert not isinstance(failure, ConnectionException)
    assert cpc.classify_failure(failure) == "timeout"


def test_classify_ssl_wins_over_connection():
    # SslHandShakeException subclasses ConnectionException; the SSL branch
    # must be checked first.
    assert isinstance(SslHandShakeException("handshake failed"), ConnectionException)
    assert cpc.classify_failure(SslHandShakeException("handshake failed")) == "ssl"


def _failure_records(caplog):
    return [r for r in caplog.records if r.name == cpc.__name__]


def test_log_failure_service_side_logs_status_and_request_id(caplog):
    control = _control()
    failure = ClientRequestException(404, _sdk_error(404, request_id="req-abc-123"))

    with caplog.at_level(logging.DEBUG, logger=cpc.__name__):
        cpc.log_failure(control, "list_core_gateways", failure)

    records = _failure_records(caplog)
    assert len(records) == 1
    assert records[0].levelno == logging.ERROR
    message = records[0].getMessage()
    assert "operation=list_core_gateways" in message
    assert f"endpoint={EXPECTED_ENDPOINT}" in message
    assert "classification=service-side" in message
    assert "status=404" in message
    assert "request_id=req-abc-123" in message
    assert "exception=ClientRequestException" in message


def test_log_failure_service_side_never_logs_message_or_credentials(caplog):
    control = _control()
    failure = ServerResponseException(503, _sdk_error(503))

    with caplog.at_level(logging.DEBUG, logger=cpc.__name__):
        cpc.log_failure(control, "create_custom_model_provider_model", failure)

    text = caplog.text
    assert SERVICE_MESSAGE not in text
    assert ENCODED_AUTH not in text
    assert FAKE_AK not in text
    assert FAKE_SK not in text


def test_log_failure_network_side_warns_then_errors(caplog):
    control = _control(endpoint="https://example.internal", timeout=12.0, retry_times=3)
    failure = HostUnreachableException("connect ECONNREFUSED 192.0.2.1:443")

    with caplog.at_level(logging.DEBUG, logger=cpc.__name__):
        cpc.log_failure(control, "create_core_runtime", failure)

    records = _failure_records(caplog)
    assert [r.levelno for r in records] == [logging.WARNING, logging.ERROR]
    assert records[0].getMessage().startswith("ControlPlane network failure:")
    assert records[1].getMessage().startswith("ControlPlane call failed:")
    for record in records:
        message = record.getMessage()
        assert "operation=create_core_runtime" in message
        assert "endpoint=https://example.internal" in message
        assert "classification=connection" in message
        assert "timeout=12.0" in message
        assert "retry_times=3" in message
        assert "exception=HostUnreachableException" in message
        assert "connect ECONNREFUSED 192.0.2.1:443" in message


@pytest.mark.parametrize(
    ("failure", "classification"),
    [
        (CallTimeoutException("deadline exceeded"), "timeout"),
        (SslHandShakeException("handshake failed"), "ssl"),
        (RuntimeError("boom"), "unknown"),
    ],
)
def test_log_failure_network_level_classifications(caplog, failure, classification):
    control = _control()

    with caplog.at_level(logging.DEBUG, logger=cpc.__name__):
        cpc.log_failure(control, "show_core_runtime", failure)

    records = _failure_records(caplog)
    assert [r.levelno for r in records] == [logging.WARNING, logging.ERROR]
    assert all(f"classification={classification}" in r.getMessage() for r in records)
    assert all("timeout=15.0" in r.getMessage() for r in records)
    assert all("retry_times=2" in r.getMessage() for r in records)
