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
    svc = KnowledgeBaseHttpService(region_name="cn-southwest-2")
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
        assert service.endpoint == "https://agentarts.cn-southwest-2.myhuaweicloud.com"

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
