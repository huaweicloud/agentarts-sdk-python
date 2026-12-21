"""Tests for knowledge_base module."""

from unittest.mock import MagicMock

import pytest


def test_knowledge_base_client_import():
    """Test that KnowledgeBaseClient can be imported from agentarts.sdk."""
    from agentarts.sdk import KnowledgeBaseClient

    assert KnowledgeBaseClient is not None


def test_async_knowledge_base_client_import():
    """Test that AsyncKnowledgeBaseClient can be imported from agentarts.sdk."""
    from agentarts.sdk import AsyncKnowledgeBaseClient

    assert AsyncKnowledgeBaseClient is not None


def test_knowledge_base_types_import():
    """Test that knowledge base data classes can be imported."""
    from agentarts.sdk.knowledge_base import (
        ChunkInfo,
        ChunkListResponse,
        KnowledgeBaseAPIException,
        KnowledgeSearchResponse,
        SearchHit,
    )

    assert ChunkInfo is not None
    assert ChunkListResponse is not None
    assert KnowledgeSearchResponse is not None
    assert SearchHit is not None
    assert KnowledgeBaseAPIException is not None


def test_client_creation_is_lazy():
    """Client creation must not require credentials (service is lazy)."""
    from agentarts.sdk import KnowledgeBaseClient

    client = KnowledgeBaseClient(region_name="cn-southwest-2")
    assert client._service is None
    client.close()
    assert client._service is None


class TestKnowledgeBaseClient:
    """Client method tests with mocked HTTP service."""

    def _client_with_mock_service(self):
        from agentarts.sdk import KnowledgeBaseClient

        client = KnowledgeBaseClient(region_name="cn-southwest-2")
        mock_service = MagicMock()
        client._service = mock_service
        return client, mock_service

    def test_list_chunks_conversion_and_defaults(self):
        client, service = self._client_with_mock_service()
        service.list_chunks.return_value = {
            "total": 1,
            "items": [{"id": "c1", "title": "t", "doc_id": "d1", "chunk_text": "x"}],
        }
        result = client.list_chunks("kb1")
        service.list_chunks.assert_called_once_with(
            "kb1",
            doc_id=None,
            chunk_text=None,
            chunk_title=None,
            chunk_id=None,
            offset=0,
            limit=10,
        )
        assert result.total == 1
        assert result.items[0].id == "c1"
        assert result.items[0].doc_id == "d1"

    def test_list_chunks_filters(self):
        client, service = self._client_with_mock_service()
        service.list_chunks.return_value = {"total": 0, "items": []}
        client.list_chunks("kb1", doc_id="d1", chunk_text="kw", offset=20, limit=100)
        kwargs = service.list_chunks.call_args.kwargs
        assert kwargs["doc_id"] == "d1"
        assert kwargs["chunk_text"] == "kw"
        assert kwargs["offset"] == 20
        assert kwargs["limit"] == 100

    def test_get_chunk(self):
        client, service = self._client_with_mock_service()
        service.get_chunk.return_value = {"id": "c1", "title": "第一章", "chunk_text": "内容"}
        chunk = client.get_chunk("kb1", "c1")
        service.get_chunk.assert_called_once_with("kb1", "c1")
        assert chunk.id == "c1"
        assert chunk.title == "第一章"

    def test_search_body_omits_none(self):
        client, service = self._client_with_mock_service()
        service.search.return_value = {"total": 0, "search_result_list": []}
        client.search("kb1", query="q")
        service.search.assert_called_once_with("kb1", {"query": "q"})

    def test_search_full_params_and_conversion(self):
        client, service = self._client_with_mock_service()
        service.search.return_value = {
            "total": 1,
            "search_result_list": [
                {
                    "doc_id": "d1",
                    "chunk_id": "c1",
                    "title": "t",
                    "chunk_text": "x",
                    "score": 0.95,
                    "tags": ["a"],
                }
            ],
        }
        result = client.search("kb1", query="q", top_k=5, min_score=0.5, rerank=True)
        service.search.assert_called_once_with(
            "kb1", {"query": "q", "top_k": 5, "min_score": 0.5, "rerank": True}
        )
        assert result.total == 1
        hit = result.search_result_list[0]
        assert hit.score == 0.95
        assert hit.tags == ["a"]

    def test_context_manager_closes(self):
        from agentarts.sdk import KnowledgeBaseClient

        with KnowledgeBaseClient(region_name="cn-southwest-2") as client:
            client._service = MagicMock()
            service = client._service
        service.close.assert_called_once()


class TestModels:
    """Data class from_dict tests."""

    def test_chunk_list_response_empty(self):
        from agentarts.sdk.knowledge_base import ChunkListResponse

        result = ChunkListResponse.from_dict({})
        assert result.items == []
        assert result.total == 0

    def test_search_hit_all_fields(self):
        from agentarts.sdk.knowledge_base import SearchHit

        data = {
            "doc_id": "d",
            "chunk_id": "c",
            "title": "t",
            "chunk_text": "x",
            "update_date_time": "2026-01-15T08:30:00Z",
            "doc_type": "doc",
            "file_path": "p",
            "category": "cat",
            "tags": ["t1"],
            "score": 1.5,
            "subtitle": "sub",
            "repo_id": "kb",
            "image_ids": ["i1"],
            "image_paths": ["ip1"],
        }
        hit = SearchHit.from_dict(data)
        assert hit.repo_id == "kb"
        assert hit.image_paths == ["ip1"]
        assert hit.score == 1.5


class TestAsyncKnowledgeBaseClient:
    """Async client tests with mocked service."""

    @pytest.mark.asyncio
    async def test_search(self):
        from unittest.mock import AsyncMock

        from agentarts.sdk import AsyncKnowledgeBaseClient

        client = AsyncKnowledgeBaseClient(region_name="cn-southwest-2")
        mock_service = MagicMock()
        mock_service.search = AsyncMock(
            return_value={"total": 1, "search_result_list": [{"chunk_id": "c1", "score": 0.9}]}
        )
        mock_service.aclose = AsyncMock()
        client._service = mock_service
        result = await client.search("kb1", query="q", top_k=3)
        mock_service.search.assert_awaited_once_with("kb1", {"query": "q", "top_k": 3})
        assert result.search_result_list[0].chunk_id == "c1"
        await client.aclose()

    @pytest.mark.asyncio
    async def test_async_context_manager(self):
        from unittest.mock import AsyncMock

        from agentarts.sdk import AsyncKnowledgeBaseClient

        async with AsyncKnowledgeBaseClient(region_name="cn-southwest-2") as client:
            client._service = MagicMock()
            client._service.aclose = AsyncMock()
            service = client._service
        service.aclose.assert_awaited_once()


class TestSignModePassthrough:
    """Client must pass sign_mode/derived_service to the HTTP service."""

    def test_sync_client_passthrough(self):
        from unittest.mock import patch

        from agentarts.sdk import KnowledgeBaseClient

        with patch("agentarts.sdk.knowledge_base.client.KnowledgeBaseHttpService") as cls:
            client = KnowledgeBaseClient(region_name="cn-southwest-301", sign_mode="v11")
            client._ensure_service()
            kwargs = cls.call_args.kwargs
            assert kwargs["sign_mode"] == "v11"
            assert kwargs["derived_service"] == "apic"

    def test_sync_client_default(self):
        from unittest.mock import patch

        from agentarts.sdk import KnowledgeBaseClient

        with patch("agentarts.sdk.knowledge_base.client.KnowledgeBaseHttpService") as cls:
            client = KnowledgeBaseClient(region_name="cn-southwest-2")
            client._ensure_service()
            kwargs = cls.call_args.kwargs
            assert kwargs["sign_mode"] is None
            assert kwargs["derived_service"] == "apic"
