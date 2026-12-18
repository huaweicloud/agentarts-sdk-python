"""Agent Knowledge Base SDK - read APIs for Huawei Cloud AgentArts Knowledge Base.

Currently open endpoints: chunk list, chunk detail, semantic search.
Knowledge base / document / chunk write APIs will be added when the gateway opens them.

Recommended usage:
- KnowledgeBaseClient: Unified entry point (synchronous).
- AsyncKnowledgeBaseClient: Async version for non-blocking operations.

Example:
    from agentarts.sdk import KnowledgeBaseClient

    client = KnowledgeBaseClient(region_name="cn-southwest-2")
    result = client.search("kb-123", query="报销流程是什么", top_k=5)
    for hit in result.search_result_list:
        print(hit.score, hit.title, hit.chunk_text)
"""

from agentarts.sdk.service.knowledge_base_service import KnowledgeBaseAPIException

from .async_client import AsyncKnowledgeBaseClient
from .client import KnowledgeBaseClient
from .models import ChunkInfo, ChunkListResponse, KnowledgeSearchResponse, SearchHit

__all__ = [
    "AsyncKnowledgeBaseClient",
    "ChunkInfo",
    "ChunkListResponse",
    "KnowledgeBaseAPIException",
    "KnowledgeBaseClient",
    "KnowledgeSearchResponse",
    "SearchHit",
]
