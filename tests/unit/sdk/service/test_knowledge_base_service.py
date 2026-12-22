"""Tests for KnowledgeBaseHttpService (mocked HTTP layer)."""

import json
from unittest.mock import MagicMock

import pytest

from agentarts.sdk.service.knowledge_base_service import (
    KnowledgeBaseAPIException,
    KnowledgeBaseHttpService,
)


@pytest.fixture
def service(monkeypatch):
    monkeypatch.setenv("HUAWEICLOUD_SDK_AK", "test-ak")
    monkeypatch.setenv("HUAWEICLOUD_SDK_SK", "test-sk")
    svc = KnowledgeBaseHttpService(region_name="cn-southwest-2", sign_mode="sdk")
    yield svc
    svc.close()


def _response(status_code=200, body=None, content_type="application/json"):
    resp = MagicMock()
    resp.status_code = status_code
    resp.headers = {"content-type": content_type}
    resp.json.return_value = body if body is not None else {}
    resp.text = json.dumps(body or {})
    return resp


class TestKnowledgeBaseHttpService:
    def test_endpoint(self, service):
        assert service.endpoint == "https://knowledge-base.cn-southwest-2.huaweicloud-agentarts.com"

    def test_custom_endpoint(self, monkeypatch):
        monkeypatch.setenv("HUAWEICLOUD_SDK_AK", "test-ak")
        monkeypatch.setenv("HUAWEICLOUD_SDK_SK", "test-sk")
        svc = KnowledgeBaseHttpService(
            region_name="cn-southwest-2", endpoint="https://custom.example.com/"
        )
        assert svc.endpoint == "https://custom.example.com"
        svc.close()

    def test_list_chunks_url_and_params(self, service):
        service.session.request = MagicMock(return_value=_response(body={"total": 0, "items": []}))
        result = service.list_chunks("kb1", doc_id="d1", limit=50)
        assert result == {"total": 0, "items": []}
        kwargs = service.session.request.call_args.kwargs
        assert kwargs["method"] == "GET"
        assert kwargs["url"].endswith("/v1/core/knowledge-bases/kb1/chunks")
        assert kwargs["params"] == {"offset": 0, "limit": 50, "doc_id": "d1"}
        assert "Authorization" in kwargs["headers"]

    def test_get_chunk_url(self, service):
        service.session.request = MagicMock(return_value=_response(body={"id": "c1"}))
        service.get_chunk("kb1", "c1")
        kwargs = service.session.request.call_args.kwargs
        assert kwargs["url"].endswith("/v1/core/knowledge-bases/kb1/chunks/c1")

    def test_search_posts_signed_json_body(self, service):
        service.session.request = MagicMock(
            return_value=_response(body={"total": 0, "search_result_list": []})
        )
        service.search("kb1", {"query": "q", "top_k": 5})
        kwargs = service.session.request.call_args.kwargs
        assert kwargs["method"] == "POST"
        assert kwargs["url"].endswith("/v1/core/knowledge-bases/kb1/search")
        assert json.loads(kwargs["data"]) == {"query": "q", "top_k": 5}

    def test_error_mapping(self, service):
        service.session.request = MagicMock(
            return_value=_response(
                status_code=404,
                body={"error_code": "AgentArts.05000601", "error_msg": "knowledge base not found"},
            )
        )
        with pytest.raises(KnowledgeBaseAPIException) as exc_info:
            service.get_chunk("kb1", "missing")
        assert exc_info.value.status_code == 404
        assert exc_info.value.error_code == "AgentArts.05000601"
        assert not exc_info.value.retryable

    def test_throttling_retryable(self, service):
        service.session.request = MagicMock(
            return_value=_response(
                status_code=429, body={"error_code": "AgentArts.05000429", "error_msg": "throttled"}
            )
        )
        with pytest.raises(KnowledgeBaseAPIException) as exc_info:
            service.search("kb1", {"query": "q"})
        assert exc_info.value.retryable

    def test_network_error(self, service):
        service.session.request = MagicMock(side_effect=ConnectionError("boom"))
        with pytest.raises(KnowledgeBaseAPIException) as exc_info:
            service.get_chunk("kb1", "c1")
        assert exc_info.value.is_network_error
        assert exc_info.value.retryable
        assert isinstance(exc_info.value.__cause__, ConnectionError)

    def test_204_returns_empty(self, service):
        service.session.request = MagicMock(return_value=_response(status_code=204))
        assert service._make_request("DELETE", "/v1/core/knowledge-bases/kb1") == {}


class TestV11SignMode:
    """V11 derived signing branch (beta APIG)."""

    def test_v11_signing_branch(self, monkeypatch):
        from unittest.mock import patch

        monkeypatch.setenv("HUAWEICLOUD_SDK_AK", "test-ak")
        monkeypatch.setenv("HUAWEICLOUD_SDK_SK", "test-sk")
        with patch("huaweicloudsdkcore.signer.signer.DerivationAKSKSigner") as signer_cls:
            signer = MagicMock()
            signed = MagicMock()
            signed.header_params = {"Authorization": "V11-HMAC-SHA256 Credential=ak/scope"}
            signed.uri = "/v1/core/knowledge-bases/kb1/chunks?limit=10&offset=0"
            signer.sign.return_value = signed
            signer_cls.return_value = signer

            svc = KnowledgeBaseHttpService(region_name="cn-southwest-301", sign_mode="v11")
            svc.session.request = MagicMock(return_value=_response(body={"total": 1, "items": []}))
            svc.list_chunks("kb1")

            signer_cls.assert_called_once_with(svc.credentials)
            args = signer.sign.call_args.args
            req = args[0]
            assert args[1] == "apic"
            assert args[2] == "cn-southwest-301"
            assert ("offset", 0) in req.query_params
            assert ("limit", 10) in req.query_params
            kwargs = svc.session.request.call_args.kwargs
            assert kwargs["params"] is None
            assert kwargs["url"] == (
                "https://knowledge-base.cn-southwest-301.huaweicloud-agentarts.com" + signed.uri
            )
            assert kwargs["headers"]["Authorization"].startswith("V11-HMAC-SHA256")
            svc.close()

    def test_env_default_kb_sign_mode(self, monkeypatch):
        from unittest.mock import patch

        monkeypatch.setenv("HUAWEICLOUD_SDK_AK", "test-ak")
        monkeypatch.setenv("HUAWEICLOUD_SDK_SK", "test-sk")
        monkeypatch.setenv("KB_SIGN_MODE", "v11")
        with patch("huaweicloudsdkcore.signer.signer.DerivationAKSKSigner"):
            svc = KnowledgeBaseHttpService(region_name="cn-southwest-301")
            assert svc._sign_mode == "v11"
            svc.close()

    def test_invalid_sign_mode_rejected(self, monkeypatch):
        monkeypatch.setenv("HUAWEICLOUD_SDK_AK", "test-ak")
        monkeypatch.setenv("HUAWEICLOUD_SDK_SK", "test-sk")
        with pytest.raises(ValueError, match="Unsupported sign_mode"):
            KnowledgeBaseHttpService(region_name="cn-southwest-301", sign_mode="bogus")

    def test_explicit_sdk_mode_unchanged(self, service):
        from unittest.mock import patch

        assert service._sign_mode == "sdk"
        assert service._v11_signer is None
        service.session.request = MagicMock(return_value=_response(body={"id": "c1"}))
        with patch.object(
            service._auth_strategy, "sign_request", wraps=service._auth_strategy.sign_request
        ) as strategy_sign:
            service.get_chunk("kb1", "c1")
            strategy_sign.assert_called_once()


class TestKnowledgeBaseEndpoint:
    """KB-specific endpoint derivation (knowledge-base.{region}.huaweicloud-agentarts.com)."""

    def test_env_override(self, monkeypatch):
        monkeypatch.setenv("HUAWEICLOUD_SDK_AK", "test-ak")
        monkeypatch.setenv("HUAWEICLOUD_SDK_SK", "test-sk")
        monkeypatch.setenv("AGENTARTS_KNOWLEDGE_BASE_ENDPOINT", "https://kb.custom.example.com")
        svc = KnowledgeBaseHttpService(region_name="cn-southwest-2")
        assert svc.endpoint == "https://kb.custom.example.com"
        svc.close()

    def test_control_endpoint_env_does_not_affect_kb(self, monkeypatch):
        from agentarts.sdk.utils.constant import get_knowledge_base_endpoint

        monkeypatch.setenv(
            "AGENTARTS_CONTROL_ENDPOINT", "https://agentarts.cn-southwest-2.myhuaweicloud.com"
        )
        monkeypatch.delenv("AGENTARTS_KNOWLEDGE_BASE_ENDPOINT", raising=False)
        assert get_knowledge_base_endpoint("cn-southwest-2") == (
            "https://knowledge-base.cn-southwest-2.huaweicloud-agentarts.com"
        )


class TestDefaultSignMode:
    """KB APIG only accepts V11; default must be v11 (sdk is explicit opt-out)."""

    def test_default_is_v11(self, monkeypatch):
        monkeypatch.setenv("HUAWEICLOUD_SDK_AK", "test-ak")
        monkeypatch.setenv("HUAWEICLOUD_SDK_SK", "test-sk")
        monkeypatch.delenv("KB_SIGN_MODE", raising=False)
        svc = KnowledgeBaseHttpService(region_name="cn-southwest-2")
        assert svc._sign_mode == "v11"
        assert svc._v11_signer is not None
        svc.close()

    def test_env_can_opt_out_to_sdk(self, monkeypatch):
        monkeypatch.setenv("HUAWEICLOUD_SDK_AK", "test-ak")
        monkeypatch.setenv("HUAWEICLOUD_SDK_SK", "test-sk")
        monkeypatch.setenv("KB_SIGN_MODE", "sdk")
        svc = KnowledgeBaseHttpService(region_name="cn-southwest-2")
        assert svc._sign_mode == "sdk"
        assert svc._v11_signer is None
        svc.close()


class TestAsyncKnowledgeBaseServiceSignMode:
    """Async service initialization (covers sign_mode resolution in async path)."""

    @pytest.mark.asyncio
    async def test_async_default_is_v11(self, monkeypatch):
        from agentarts.sdk.service.knowledge_base_service_async import AsyncKnowledgeBaseHttpService

        monkeypatch.setenv("HUAWEICLOUD_SDK_AK", "test-ak")
        monkeypatch.setenv("HUAWEICLOUD_SDK_SK", "test-sk")
        monkeypatch.delenv("KB_SIGN_MODE", raising=False)
        svc = AsyncKnowledgeBaseHttpService(region_name="cn-southwest-2")
        assert svc._sign_mode == "v11"
        assert svc._v11_signer is not None
        assert svc.endpoint == "https://knowledge-base.cn-southwest-2.huaweicloud-agentarts.com"
        await svc.aclose()

    @pytest.mark.asyncio
    async def test_async_explicit_sdk_opt_out(self, monkeypatch):
        from agentarts.sdk.service.knowledge_base_service_async import AsyncKnowledgeBaseHttpService

        monkeypatch.setenv("HUAWEICLOUD_SDK_AK", "test-ak")
        monkeypatch.setenv("HUAWEICLOUD_SDK_SK", "test-sk")
        svc = AsyncKnowledgeBaseHttpService(region_name="cn-southwest-2", sign_mode="sdk")
        assert svc._sign_mode == "sdk"
        assert svc._v11_signer is None
        await svc.aclose()

    @pytest.mark.asyncio
    async def test_async_env_fallback(self, monkeypatch):
        from agentarts.sdk.service.knowledge_base_service_async import AsyncKnowledgeBaseHttpService

        monkeypatch.setenv("HUAWEICLOUD_SDK_AK", "test-ak")
        monkeypatch.setenv("HUAWEICLOUD_SDK_SK", "test-sk")
        monkeypatch.setenv("KB_SIGN_MODE", "sdk")
        svc = AsyncKnowledgeBaseHttpService(region_name="cn-southwest-2")
        assert svc._sign_mode == "sdk"
        await svc.aclose()
