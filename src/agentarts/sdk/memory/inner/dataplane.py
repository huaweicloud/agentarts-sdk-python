"""
Agent Memory SDK - Data Plane

Data plane: handles messages, memories and other operations.

Based on Huawei Cloud backend API definitions:
- create_memory_session: Create Session
- add_messages: Add messages
- get_last_k_messages: Get last K messages
- get_message: Get single message
- list_messages: List messages
- search_memories: Search memories
- list_memories: List memory records
- get_memory: Get memory record
- delete_memory: Delete memory record
"""

import logging
from dataclasses import dataclass
from typing import Any

from agentarts.sdk.service.memory_service import MemoryHttpService

from .config import (
    CreateMemoryRequest,
    CreateProfileMemRequest,
    MemoryInfo,
    MemoryListFilter,
    MemoryListResponse,
    MemorySearchFilter,
    MemorySearchResponse,
    MessageBatchResponse,
    MessageInfo,
    MessageListResponse,
    ProfileMemInfo,
    ProfileMemListResponse,
    SessionCreateRequest,
    SessionInfo,
    SessionListResponse,
    UpdateMemoryRequest,
    UpdateProfileMemRequest,
    build_add_messages_payload,
)

logger = logging.getLogger(__name__)


@dataclass
class Message:
    """Message data class."""

    role: str  # "user" or "assistant"
    content: str


class _DataPlane:
    """
    Data Plane API - Based on Huawei Cloud backend API implementation.
    """

    def __init__(
        self,
        region_name: str | None = None,
        api_key: str | None = None,
        verify_ssl: bool | str = True,
    ):
        """
        Initialize data plane.

        Args:
            region_name: Huawei Cloud region name, auto-detected from environment if not provided
            api_key: API Key for data plane authentication (optional, falls back to environment variable)
            verify_ssl: SSL verification setting (default: True). Can be:
                - True: Verify SSL certificates using system CA bundle
                - False: Skip SSL verification (not recommended for production)
                - str: Path to custom CA certificate file
        """
        self.client = MemoryHttpService(
            region_name=region_name,
            endpoint_type="data",
            api_key=api_key,
            verify_ssl=verify_ssl,
        )
        logger.info("DataPlane initialized")

    def create_memory_session(self, space_id: str, request: SessionCreateRequest) -> SessionInfo:
        """
        Create Memory Session.

        Args:
            space_id: Space ID
            request: Session configuration (optional), can include actor_id, assistant_id, meta, etc.

        Returns:
            Session info, including id field
        """
        logger.info(f"Creating memory session in space: {space_id}")

        result = self.client.create_session(space_id, request.to_dict())

        logger.info(f"Memory session created: {result.get('id')}")
        return SessionInfo.from_dict(result)

    def list_sessions(
        self,
        space_id: str,
        actor_id: str | None = None,
        limit: int = 20,
        offset: int = 0,
        session_ids: list[str] | None = None,
    ) -> SessionListResponse:
        """
        List sessions in a space.

        Args:
            space_id: Space ID
            actor_id: Filter by Actor ID (optional)
            limit: Page size (1-20, default 20)
            offset: Pagination offset (default 0)
            session_ids: Filter by session IDs (optional, multi-value)

        Returns:
            SessionListResponse: Paginated session list
        """
        if not space_id:
            msg = "space_id is required for data plane operations"
            raise ValueError(msg)

        logger.info(f"Listing sessions in space: {space_id}")
        result = self.client.list_sessions(
            space_id, actor_id=actor_id, session_ids=session_ids, limit=limit, offset=offset
        )
        logger.info(f"Sessions retrieved: {len(result.get('items', []))} sessions")
        return SessionListResponse.from_dict(result)

    def delete_session(self, space_id: str, session_id: str) -> None:
        """
        Delete a session (soft delete).

        Args:
            space_id: Space ID
            session_id: Session ID to delete
        """
        if not space_id:
            msg = "space_id is required for data plane operations"
            raise ValueError(msg)

        if not session_id:
            msg = "session_id is required for delete operation"
            raise ValueError(msg)

        self.client.delete_session(space_id, session_id)
        logger.info(f"Session deleted: {session_id} in space: {space_id}")

    def get_session(self, space_id: str, session_id: str) -> SessionInfo:
        """
        Get session details.

        Args:
            space_id: Space ID
            session_id: Session ID

        Returns:
            SessionInfo: Session details
        """
        if not space_id:
            msg = "space_id is required for data plane operations"
            raise ValueError(msg)
        if not session_id:
            msg = "session_id is required for get_session"
            raise ValueError(msg)

        result = self.client.get_session(space_id, session_id)
        logger.info(f"Session retrieved: {session_id} in space: {space_id}")
        return SessionInfo.from_dict(result)

    def add_messages(
        self,
        space_id: str,
        session_id: str,
        messages: list[dict[str, Any]],
        timestamp: int | None = None,
        idempotency_key: str | None = None,
        is_force_extract: bool = False,
        custom_extract_prompt: str | None = None,
    ) -> MessageBatchResponse:
        """
        Add messages.

        Args:
            space_id: Space ID (required)
            session_id: Session ID
            messages: Message list (already in OpenAPI format dictionary)
            timestamp: Client API call time (milliseconds timestamp, optional)
            idempotency_key: Idempotency key for batch operations (prevents retry duplicates)
            is_force_extract: Whether to force trigger memory extraction
            custom_extract_prompt: Optional prompt (up to 5000 characters) for forced extraction.

        Returns:
            MessageBatchResponse: List of successfully added messages
        """
        if not space_id:
            msg = "space_id is required for data plane operations"
            raise ValueError(msg)

        logger.info(f"Adding {len(messages)} messages to session: {session_id}")

        request_data = build_add_messages_payload(
            messages,
            timestamp=timestamp,
            idempotency_key=idempotency_key,
            is_force_extract=is_force_extract,
            custom_extract_prompt=custom_extract_prompt,
        )

        result = self.client.add_messages(space_id, session_id, request_data)
        logger.info(f"Messages added to session: {session_id}")
        return MessageBatchResponse.from_dict(result)

    def get_last_k_messages(self, session_id: str, k: int, space_id: str) -> list[MessageInfo]:
        """
        Get last K messages.

        Args:
            session_id: Session ID
            k: Number of messages to retrieve
            space_id: Space ID (required)

        Returns:
            List[MessageInfo]: Message list
        """
        if not space_id:
            msg = "space_id is required"
            raise ValueError(msg)

        logger.info(f"Getting last {k} messages from session: {session_id}")

        result = self.client.list_messages(space_id, session_id, limit=1, offset=0)
        total = result.get("total", 0)

        offset = max(0, total - k)

        result = self.client.list_messages(space_id, session_id, limit=k, offset=offset)
        return [MessageInfo.from_dict(msg) for msg in result.get("items", [])]

    def get_message(self, message_id: str, space_id: str, session_id: str) -> MessageInfo:
        """
        Get single message.

        Args:
            message_id: Message ID
            space_id: Space ID
            session_id: Session ID

        Returns:
            Message details
        """
        logger.info(f"Getting message: {message_id}")
        return MessageInfo.from_dict(self.client.get_message(space_id, session_id, message_id))

    def list_messages(
        self,
        space_id: str,
        session_id: str | None = None,
        limit: int = 10,
        offset: int = 0,
        order: str | None = None,
        sort_by: str | None = None,
        cursor: str | None = None,
    ) -> MessageListResponse:
        """
        List messages.

        Args:
            space_id: Space ID
            session_id: Session ID (optional, for getting messages from a specific session)
            limit: Number per page, default 10
            offset: Offset, default 0
            order: Sort direction, "asc" or "desc" (optional)
            sort_by: Sort field, "seq" or "message_time" (optional)
            cursor: Opaque pagination token from a previous page's next_cursor (optional)

        Returns:
            MessageListResponse: Message list response, including items, total and
                cursor pagination fields (next_cursor / has_more)
        """
        logger.info(f"Listing messages in space: {space_id}, session: {session_id}")
        filters = {}
        if order is not None:
            filters["order"] = order
        if sort_by is not None:
            filters["sort_by"] = sort_by
        if cursor is not None:
            filters["cursor"] = cursor
        result = self.client.list_messages(
            space_id, session_id, limit=limit, offset=offset, filters=filters or None
        )
        return MessageListResponse.from_dict(result)

    def search_memories(self, space_id: str, filters: MemorySearchFilter = None) -> dict[str, Any]:
        """
        Search memories.

        Args:
            space_id: Space ID
            filters: Filter conditions (optional)

        Returns:
            Search results
        """
        logger.info(f"Searching memories in space: {space_id}")

        filters_dict = filters.to_dict() if filters else {}
        result = self.client.search_memories(space_id, filters_dict)
        return MemorySearchResponse.from_dict(result)

    def list_memories(
        self, space_id: str, limit: int = 10, offset: int = 0, filters: MemoryListFilter = None
    ) -> MemoryListResponse:
        """
        List memory records.

        Args:
            space_id: Space ID
            limit: Number per page, default 10
            offset: Offset, default 0
            filters: Filter conditions

        Returns:
            MemoryListResponse: Memory record list response, including items and total
        """
        logger.info(f"Listing memories in space: {space_id}")
        filters_dict = filters.to_dict() if filters else {}
        result = self.client.list_memories(
            space_id, limit=limit, offset=offset, filters=filters_dict
        )
        return MemoryListResponse.from_dict(result)

    def get_memory(self, space_id: str, memory_id: str) -> MemoryInfo:
        """
        Get memory record.

        Args:
            space_id: Space ID
            memory_id: Memory ID

        Returns:
            MemoryInfo: Record details
        """
        logger.info(f"Getting memory: {memory_id}")
        result = self.client.get_memory(space_id, memory_id)
        return MemoryInfo.from_dict(result)

    def delete_memory(self, space_id: str, memory_id: str) -> None:
        """
        Delete memory record.

        Args:
            space_id: Space ID
            memory_id: Memory ID
        """
        logger.info(f"Deleting memory: {memory_id}")
        self.client.delete_memory(space_id, memory_id)

    def create_memory(self, space_id: str, request: CreateMemoryRequest) -> MemoryInfo:
        """
        Create a memory record directly.

        Args:
            space_id: Space ID
            request: Creation request (content, strategy_type, strategy_id, ...)

        Returns:
            MemoryInfo: Created memory record
        """
        if not space_id:
            msg = "space_id is required for data plane operations"
            raise ValueError(msg)

        logger.info(f"Creating memory in space: {space_id}")
        result = self.client.create_memory(space_id, request.to_dict())
        logger.info(f"Memory created: {result.get('id')}")
        return MemoryInfo.from_dict(result)

    def update_memory(
        self, space_id: str, memory_id: str, request: UpdateMemoryRequest
    ) -> MemoryInfo:
        """
        Update a memory record (content and/or meta).

        Args:
            space_id: Space ID
            memory_id: Memory ID
            request: Update request (content, meta; at least one set)

        Returns:
            MemoryInfo: Updated memory record
        """
        if not space_id:
            msg = "space_id is required for data plane operations"
            raise ValueError(msg)
        if not memory_id:
            msg = "memory_id is required for update operation"
            raise ValueError(msg)

        logger.info(f"Updating memory: {memory_id}")
        result = self.client.update_memory(space_id, memory_id, request.to_dict())
        logger.info(f"Memory updated: {memory_id}")
        return MemoryInfo.from_dict(result)

    # ---------------- Profile memories (data plane) ---------------- #

    def create_profile_mem(self, space_id: str, request: CreateProfileMemRequest) -> ProfileMemInfo:
        """
        Create a profile memory from a template.

        Args:
            space_id: Space ID
            request: Creation request (template_id, scope locator, schema values)

        Returns:
            ProfileMemInfo: Created profile memory
        """
        if not space_id:
            msg = "space_id is required for data plane operations"
            raise ValueError(msg)

        logger.info(f"Creating profile mem in space: {space_id}")
        result = self.client.create_profile_mem(space_id, request.to_dict())
        logger.info(f"Profile mem created: {result.get('profile_id')}")
        return ProfileMemInfo.from_dict(result)

    def list_profile_mems(
        self,
        space_id: str,
        limit: int = 20,
        offset: int = 0,
        template_id: str | None = None,
        scope: str | None = None,
        start_time: int | None = None,
        end_time: int | None = None,
    ) -> ProfileMemListResponse:
        """
        List profile memories in a space.

        Args:
            space_id: Space ID
            limit: Page size (1-100, default 20)
            offset: Pagination offset (default 0)
            template_id: Filter by template ID (optional)
            scope: Filter by scope locator, key-order-insensitive (optional)
            start_time: Filter by creation time start, milliseconds (optional)
            end_time: Filter by creation time end, milliseconds (optional)

        Returns:
            ProfileMemListResponse: Paginated profile memory list
        """
        if not space_id:
            msg = "space_id is required for data plane operations"
            raise ValueError(msg)

        logger.info(f"Listing profile mems in space: {space_id}")
        filters = {
            "template_id": template_id,
            "scope": scope,
            "start_time": start_time,
            "end_time": end_time,
        }
        result = self.client.list_profile_mems(
            space_id, limit=limit, offset=offset, filters=filters
        )
        logger.info(f"Profile mems retrieved: {len(result.get('items', []))} items")
        return ProfileMemListResponse.from_dict(result)

    def get_profile_mem(self, space_id: str, profile_id: str) -> ProfileMemInfo:
        """
        Get a profile memory by ID.

        Args:
            space_id: Space ID
            profile_id: Profile memory ID

        Returns:
            ProfileMemInfo: Profile memory details
        """
        if not space_id:
            msg = "space_id is required for data plane operations"
            raise ValueError(msg)
        if not profile_id:
            msg = "profile_id is required for get operation"
            raise ValueError(msg)

        logger.info(f"Getting profile mem: {profile_id}")
        result = self.client.get_profile_mem(space_id, profile_id)
        return ProfileMemInfo.from_dict(result)

    def update_profile_mem(
        self, space_id: str, profile_id: str, request: UpdateProfileMemRequest
    ) -> ProfileMemInfo:
        """
        Update profile memory attribute values.

        Args:
            space_id: Space ID
            profile_id: Profile memory ID
            request: Update request (schema values)

        Returns:
            ProfileMemInfo: Updated profile memory
        """
        if not space_id:
            msg = "space_id is required for data plane operations"
            raise ValueError(msg)
        if not profile_id:
            msg = "profile_id is required for update operation"
            raise ValueError(msg)

        logger.info(f"Updating profile mem: {profile_id}")
        result = self.client.update_profile_mem(space_id, profile_id, request.to_dict())
        logger.info(f"Profile mem updated: {profile_id}")
        return ProfileMemInfo.from_dict(result)

    def delete_profile_mem(self, space_id: str, profile_id: str) -> None:
        """
        Delete a profile memory.

        Args:
            space_id: Space ID
            profile_id: Profile memory ID
        """
        if not space_id:
            msg = "space_id is required for data plane operations"
            raise ValueError(msg)
        if not profile_id:
            msg = "profile_id is required for delete operation"
            raise ValueError(msg)

        logger.info(f"Deleting profile mem: {profile_id}")
        self.client.delete_profile_mem(space_id, profile_id)
        logger.info(f"Profile mem deleted: {profile_id}")

    def close(self) -> None:
        """Close the data plane and release resources.

        This method closes the underlying HTTP client session.
        """
        if hasattr(self, "client") and self.client is not None:
            self.client.close()
            logger.info("DataPlane closed")
