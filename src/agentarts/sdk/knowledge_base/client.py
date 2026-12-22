"""Knowledge Base Client - main entry class (synchronous).

Provides the currently open Knowledge Base read APIs:
    - list_chunks: Paginated chunk list with optional filters
    - get_chunk: Single chunk details
    - search: Semantic search over a knowledge base

Authentication: control plane AK/SK (IAM) via HUAWEICLOUD_SDK_AK /
HUAWEICLOUD_SDK_SK environment variables. The HTTP service is lazily
initialized on first API call.
"""

import logging
import threading
from types import TracebackType

from agentarts.sdk.service.knowledge_base_service import KnowledgeBaseHttpService
from agentarts.sdk.utils.constant import get_region

from .models import ChunkInfo, ChunkListResponse, KnowledgeSearchResponse

logger = logging.getLogger(__name__)


class KnowledgeBaseClient:
    """Knowledge Base Client - main entry class.

    Examples:
        >>> from agentarts.sdk import KnowledgeBaseClient
        >>> client = KnowledgeBaseClient(region_name="cn-southwest-2")
        >>> result = client.search("kb-123", query="报销流程是什么", top_k=5)
        >>> for hit in result.search_result_list:
        ...     print(f"[{hit.score:.2f}] {hit.title}: {hit.chunk_text[:50]}")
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
        """Initialize Knowledge Base Client.

        Args:
            region_name: Huawei Cloud region name, auto-detected from environment if not provided
            endpoint: Custom endpoint URL (for development/testing)
            timeout: Request timeout in seconds
            verify_ssl: SSL verification setting.
                - True: Verify SSL certificates using system CA bundle (default)
                - False: Skip SSL verification (not recommended for production)
                - str: Path to custom CA certificate file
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
        self._service: KnowledgeBaseHttpService | None = None
        self._service_init_lock = threading.Lock()

    def _ensure_service(self) -> KnowledgeBaseHttpService:
        """Ensure the HTTP service is initialized (thread-safe lazy loading)."""
        with self._service_init_lock:
            if self._service is None:
                self._service = KnowledgeBaseHttpService(
                    region_name=self.region_name,
                    endpoint=self._endpoint,
                    timeout=self._timeout,
                    verify_ssl=self._verify_ssl,
                    sign_mode=self._sign_mode,
                    derived_service=self._derived_service,
                )
        return self._service

    def list_chunks(
        self,
        knowledge_base_id: str,
        doc_id: str | None = None,
        chunk_text: str | None = None,
        chunk_title: str | None = None,
        chunk_id: str | None = None,
        offset: int = 0,
        limit: int = 10,
    ) -> ChunkListResponse:
        """List document chunks of a knowledge base.

        Args:
            knowledge_base_id: Knowledge base ID, required
            doc_id: Filter by document ID (exact match)
            chunk_text: Filter by chunk text keyword (contiguous match)
            chunk_title: Filter by chunk title keyword (contiguous match)
            chunk_id: Filter by chunk ID (exact match)
            offset: Pagination offset, default 0, range 0-10000
            limit: Page size, default 10, range 1-1000

        Returns:
            ChunkListResponse: items (list[ChunkInfo]) and total

        Examples:
            >>> result = client.list_chunks("kb-123", doc_id="doc-456", limit=100)
            >>> for chunk in result.items:
            ...     print(chunk.id, chunk.title)
        """
        result = self._ensure_service().list_chunks(
            knowledge_base_id,
            doc_id=doc_id,
            chunk_text=chunk_text,
            chunk_title=chunk_title,
            chunk_id=chunk_id,
            offset=offset,
            limit=limit,
        )
        return ChunkListResponse.from_dict(result)

    def get_chunk(self, knowledge_base_id: str, chunk_id: str) -> ChunkInfo:
        """Get single chunk details.

        Args:
            knowledge_base_id: Knowledge base ID, required
            chunk_id: Chunk ID, required

        Returns:
            ChunkInfo: Chunk details (id, title, doc_id, doc_name, chunk_text, timestamps)
        """
        result = self._ensure_service().get_chunk(knowledge_base_id, chunk_id)
        return ChunkInfo.from_dict(result)

    def search(
        self,
        knowledge_base_id: str,
        query: str,
        top_k: int | None = None,
        min_score: float | None = None,
        rerank: bool | None = None,
    ) -> KnowledgeSearchResponse:
        """Semantic search over a knowledge base.

        Args:
            knowledge_base_id: Knowledge base ID, required
            query: Search text (user question), required, length 1-2048
            top_k: Return top K most similar results, range 1-1000
            min_score: Minimum similarity threshold (0-1), applied after top_k truncation
            rerank: Enable reranking for better relevance (adds latency), default False

        Returns:
            KnowledgeSearchResponse: search_result_list (list[SearchHit]) and total

        Examples:
            >>> result = client.search("kb-123", query="报销流程是什么", top_k=5, min_score=0.5)
            >>> for hit in result.search_result_list:
            ...     print(hit.score, hit.title, hit.chunk_text)
        """
        data: dict = {"query": query}
        if top_k is not None:
            data["top_k"] = top_k
        if min_score is not None:
            data["min_score"] = min_score
        if rerank is not None:
            data["rerank"] = rerank
        result = self._ensure_service().search(knowledge_base_id, data)
        return KnowledgeSearchResponse.from_dict(result)

    def close(self) -> None:
        """Close the underlying HTTP session (if initialized)."""
        if self._service is not None:
            self._service.close()
            self._service = None

    def __enter__(self) -> "KnowledgeBaseClient":
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        self.close()
