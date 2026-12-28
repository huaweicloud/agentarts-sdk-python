"""Async Knowledge Base Client - non-blocking version of KnowledgeBaseClient.

All request parameters and signing logic are identical to the sync client.
"""

import asyncio
import logging
from types import TracebackType

from agentarts.sdk.service.knowledge_base_service_async import AsyncKnowledgeBaseHttpService
from agentarts.sdk.utils.constant import get_region

from .models import ChunkInfo, ChunkListResponse, KnowledgeSearchResponse

logger = logging.getLogger(__name__)


class AsyncKnowledgeBaseClient:
    """Async Knowledge Base Client.

    Examples:
        >>> from agentarts.sdk import AsyncKnowledgeBaseClient
        >>> async with AsyncKnowledgeBaseClient(region_name="cn-southwest-2") as client:
        ...     result = await client.search("kb-123", query="报销流程是什么", top_k=5)
    """

    def __init__(
        self,
        region_name: str | None = None,
        endpoint: str | None = None,
        timeout: int = 30,
        verify_ssl: bool | str = True,
        sign_mode: str | None = None,
        derived_service: str = "apic",
    ):
        """Initialize async Knowledge Base Client.

        Args:
            region_name: Huawei Cloud region name, auto-detected from environment if not provided
            endpoint: Custom endpoint URL (for development/testing)
            timeout: Request timeout in seconds
            verify_ssl: SSL verification setting (True/False/CA bundle path)
            sign_mode: "v11" (default, required by the Knowledge Base APIG)
                or "sdk" (explicit opt-out); falls back to KB_SIGN_MODE
                environment variable
            derived_service: V11 credential scope service name (default "apic")

        Environment Variables:
            HUAWEICLOUD_SDK_AK: Access Key, required on first API call
            HUAWEICLOUD_SDK_SK: Secret Key, required on first API call
        """
        self.region_name = region_name or get_region()
        self._endpoint = endpoint
        self._timeout = timeout
        self._verify_ssl = verify_ssl
        self._sign_mode = sign_mode
        self._derived_service = derived_service
        self._service: AsyncKnowledgeBaseHttpService | None = None
        self._service_init_lock = asyncio.Lock()

    async def _ensure_service(self) -> AsyncKnowledgeBaseHttpService:
        """Ensure the async HTTP service is initialized (lazy loading)."""
        async with self._service_init_lock:
            if self._service is None:
                self._service = AsyncKnowledgeBaseHttpService(
                    region_name=self.region_name,
                    endpoint=self._endpoint,
                    timeout=self._timeout,
                    verify_ssl=self._verify_ssl,
                    sign_mode=self._sign_mode,
                    derived_service=self._derived_service,
                )
        return self._service

    async def list_chunks(
        self,
        knowledge_base_id: str,
        doc_id: str | None = None,
        chunk_text: str | None = None,
        chunk_title: str | None = None,
        chunk_id: str | None = None,
        offset: int = 0,
        limit: int = 10,
    ) -> ChunkListResponse:
        """List document chunks of a knowledge base (async). See KnowledgeBaseClient.list_chunks."""
        service = await self._ensure_service()
        result = await service.list_chunks(
            knowledge_base_id,
            doc_id=doc_id,
            chunk_text=chunk_text,
            chunk_title=chunk_title,
            chunk_id=chunk_id,
            offset=offset,
            limit=limit,
        )
        return ChunkListResponse.from_dict(result)

    async def get_chunk(self, knowledge_base_id: str, chunk_id: str) -> ChunkInfo:
        """Get single chunk details (async). See KnowledgeBaseClient.get_chunk."""
        service = await self._ensure_service()
        result = await service.get_chunk(knowledge_base_id, chunk_id)
        return ChunkInfo.from_dict(result)

    async def search(
        self,
        knowledge_base_id: str,
        query: str,
        top_k: int | None = None,
        min_score: float | None = None,
        rerank: bool | None = None,
    ) -> KnowledgeSearchResponse:
        """Semantic search over a knowledge base (async). See KnowledgeBaseClient.search."""
        data: dict = {"query": query}
        if top_k is not None:
            data["top_k"] = top_k
        if min_score is not None:
            data["min_score"] = min_score
        if rerank is not None:
            data["rerank"] = rerank
        service = await self._ensure_service()
        result = await service.search(knowledge_base_id, data)
        return KnowledgeSearchResponse.from_dict(result)

    async def aclose(self) -> None:
        """Close the underlying async HTTP client (if initialized)."""
        if self._service is not None:
            await self._service.aclose()
            self._service = None

    async def __aenter__(self) -> "AsyncKnowledgeBaseClient":
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        await self.aclose()
