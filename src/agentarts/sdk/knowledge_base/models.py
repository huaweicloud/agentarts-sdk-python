"""Knowledge Base SDK data class definitions.

Field definitions follow the knowledge-base-backend OpenAPI contract.
"""

from dataclasses import dataclass, field
from typing import Any


@dataclass
class ChunkInfo:
    """Document chunk detailed information (for return values)."""

    id: str
    title: str | None = None
    doc_id: str | None = None
    doc_name: str | None = None
    chunk_text: str | None = None
    created_at: str | None = None
    updated_at: str | None = None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ChunkInfo":
        """Create ChunkInfo from OpenAPI response dictionary."""
        return cls(
            id=data.get("id") or "",
            title=data.get("title"),
            doc_id=data.get("doc_id"),
            doc_name=data.get("doc_name"),
            chunk_text=data.get("chunk_text"),
            created_at=data.get("created_at"),
            updated_at=data.get("updated_at"),
        )


@dataclass
class ChunkListResponse:
    """Chunk list response."""

    items: list[ChunkInfo] = field(default_factory=list)
    total: int = 0

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ChunkListResponse":
        """Create ChunkListResponse from OpenAPI response dictionary."""
        return cls(
            items=[ChunkInfo.from_dict(item) for item in data.get("items", [])],
            total=data.get("total", 0),
        )


@dataclass
class SearchHit:
    """Knowledge base search hit (contract: CoreKnowledgeBaseChatReferenceInfo)."""

    doc_id: str | None = None
    chunk_id: str | None = None
    title: str | None = None
    chunk_text: str | None = None
    update_date_time: str | None = None
    doc_type: str | None = None
    file_path: str | None = None
    category: str | None = None
    tags: list[str] | None = None
    score: float | None = None
    subtitle: str | None = None
    repo_id: str | None = None
    image_ids: list[str] | None = None
    image_paths: list[str] | None = None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "SearchHit":
        """Create SearchHit from OpenAPI response dictionary."""
        return cls(
            doc_id=data.get("doc_id"),
            chunk_id=data.get("chunk_id"),
            title=data.get("title"),
            chunk_text=data.get("chunk_text"),
            update_date_time=data.get("update_date_time"),
            doc_type=data.get("doc_type"),
            file_path=data.get("file_path"),
            category=data.get("category"),
            tags=data.get("tags"),
            score=data.get("score"),
            subtitle=data.get("subtitle"),
            repo_id=data.get("repo_id"),
            image_ids=data.get("image_ids"),
            image_paths=data.get("image_paths"),
        )


@dataclass
class KnowledgeSearchResponse:
    """Knowledge base search response."""

    search_result_list: list[SearchHit] = field(default_factory=list)
    total: int = 0

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "KnowledgeSearchResponse":
        """Create KnowledgeSearchResponse from OpenAPI response dictionary."""
        return cls(
            search_result_list=[
                SearchHit.from_dict(item) for item in data.get("search_result_list", [])
            ],
            total=data.get("total", 0),
        )
