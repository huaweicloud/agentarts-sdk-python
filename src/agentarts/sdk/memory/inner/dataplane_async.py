"""
Agent Memory SDK - Async Data Plane

Async data plane: handles messages, memories and other operations.

All request parameters and response handling logic identical to _DataPlane.
"""

import logging
from dataclasses import dataclass
from typing import Any

from agentarts.sdk.service.memory_service_async import AsyncMemoryHttpService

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

    role: str
    content: str


class _AsyncDataPlane:
    """
    Async Data Plane API - All parameters identical to _DataPlane.
    """

    def __init__(
        self,
        region_name: str | None = None,
        api_key: str | None = None,
        verify_ssl: bool | str = True,
    ):
        """
        Initialize async data plane - identical to sync version.

        Args:
            region_name: Huawei Cloud region name, auto-detected from environment if not provided
            api_key: API Key for data plane authentication (optional, falls back to environment variable)
            verify_ssl: SSL verification setting (default: True).
        """
        self.client = AsyncMemoryHttpService(
            region_name=region_name,
            endpoint_type="data",
            api_key=api_key,
            verify_ssl=verify_ssl,
        )
        logger.info("AsyncDataPlane initialized")

    async def create_memory_session(
        self, space_id: str, request: SessionCreateRequest
    ) -> SessionInfo:
        """
        Create Memory Session - identical to sync version.

        Args:
            space_id: Space ID
            request: Session configuration

        Returns:
            Session info, including id field
        """
        logger.info(f"Creating memory session in space: {space_id}")

        result = await self.client.create_session(space_id, request.to_dict())

        logger.info(f"Memory session created: {result.get('id')}")
        return SessionInfo.from_dict(result)

    async def list_sessions(
        self,
        space_id: str,
        actor_id: str | None = None,
        limit: int = 20,
        offset: int = 0,
        session_ids: list[str] | None = None,
    ) -> SessionListResponse:
        """List sessions in a space - identical to sync version."""
        if not space_id:
            msg = "space_id is required for data plane operations"
            raise ValueError(msg)

        logger.info(f"Listing sessions in space: {space_id}")
        result = await self.client.list_sessions(
            space_id, actor_id=actor_id, session_ids=session_ids, limit=limit, offset=offset
        )
        logger.info(f"Sessions retrieved: {len(result.get('items', []))} sessions")
        return SessionListResponse.from_dict(result)

    async def delete_session(self, space_id: str, session_id: str) -> None:
        """
        Delete a session (soft delete) - identical to sync version.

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

        await self.client.delete_session(space_id, session_id)
        logger.info(f"Session deleted: {session_id} in space: {space_id}")

    async def get_session(self, space_id: str, session_id: str) -> SessionInfo:
        """Get session details - identical to sync version."""
        if not space_id:
            msg = "space_id is required for data plane operations"
            raise ValueError(msg)
        if not session_id:
            msg = "session_id is required for get_session"
            raise ValueError(msg)

        result = await self.client.get_session(space_id, session_id)
        logger.info(f"Session retrieved: {session_id} in space: {space_id}")
        return SessionInfo.from_dict(result)

    async def add_messages(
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
        Add messages - identical to sync version.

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

        result = await self.client.add_messages(space_id, session_id, request_data)
        logger.info(f"Messages added to session: {session_id}")
        return MessageBatchResponse.from_dict(result)

    async def get_last_k_messages(
        self, session_id: str, k: int, space_id: str
    ) -> list[MessageInfo]:
        """
        Get last K messages - identical to sync version.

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

        result = await self.client.list_messages(space_id, session_id, limit=1, offset=0)
        total = result.get("total", 0)

        offset = max(0, total - k)

        result = await self.client.list_messages(space_id, session_id, limit=k, offset=offset)
        return [MessageInfo.from_dict(msg) for msg in result.get("items", [])]

    async def get_message(self, message_id: str, space_id: str, session_id: str) -> MessageInfo:
        """
        Get single message - identical to sync version.

        Args:
            message_id: Message ID
            space_id: Space ID
            session_id: Session ID

        Returns:
            Message details
        """
        logger.info(f"Getting message: {message_id}")
        result = await self.client.get_message(space_id, session_id, message_id)
        return MessageInfo.from_dict(result)

    async def list_messages(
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
        List messages - identical to sync version.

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
        result = await self.client.list_messages(
            space_id, session_id, limit=limit, offset=offset, filters=filters or None
        )
        return MessageListResponse.from_dict(result)

    async def search_memories(
        self, space_id: str, filters: MemorySearchFilter | None = None
    ) -> MemorySearchResponse:
        """
        Search memories - identical to sync version.

        Args:
            space_id: Space ID
            filters: Filter conditions (optional)

        Returns:
            Search results
        """
        logger.info(f"Searching memories in space: {space_id}")

        filters_dict = filters.to_dict() if filters else {}
        result = await self.client.search_memories(space_id, filters_dict)
        return MemorySearchResponse.from_dict(result)

    async def list_memories(
        self,
        space_id: str,
        limit: int = 10,
        offset: int = 0,
        filters: MemoryListFilter | None = None,
    ) -> MemoryListResponse:
        """
        List memory records - identical to sync version.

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
        result = await self.client.list_memories(
            space_id, limit=limit, offset=offset, filters=filters_dict
        )
        return MemoryListResponse.from_dict(result)

    async def get_memory(self, space_id: str, memory_id: str) -> MemoryInfo:
        """
        Get memory record - identical to sync version.

        Args:
            space_id: Space ID
            memory_id: Memory ID

        Returns:
            MemoryInfo: Record details
        """
        logger.info(f"Getting memory: {memory_id}")
        result = await self.client.get_memory(space_id, memory_id)
        return MemoryInfo.from_dict(result)

    async def delete_memory(self, space_id: str, memory_id: str) -> None:
        """
        Delete memory record - identical to sync version.

        Args:
            space_id: Space ID
            memory_id: Memory ID
        """
        logger.info(f"Deleting memory: {memory_id}")
        await self.client.delete_memory(space_id, memory_id)

    async def create_memory(self, space_id: str, request: CreateMemoryRequest) -> MemoryInfo:
        """Create a memory record directly - identical to sync version."""
        if not space_id:
            msg = "space_id is required for data plane operations"
            raise ValueError(msg)

        logger.info(f"Creating memory in space: {space_id}")
        result = await self.client.create_memory(space_id, request.to_dict())
        logger.info(f"Memory created: {result.get('id')}")
        return MemoryInfo.from_dict(result)

    async def update_memory(
        self, space_id: str, memory_id: str, request: UpdateMemoryRequest
    ) -> MemoryInfo:
        """Update a memory record - identical to sync version."""
        if not space_id:
            msg = "space_id is required for data plane operations"
            raise ValueError(msg)
        if not memory_id:
            msg = "memory_id is required for update operation"
            raise ValueError(msg)

        logger.info(f"Updating memory: {memory_id}")
        result = await self.client.update_memory(space_id, memory_id, request.to_dict())
        logger.info(f"Memory updated: {memory_id}")
        return MemoryInfo.from_dict(result)

    # ---------------- Profile memories (data plane) ---------------- #

    async def create_profile_mem(
        self, space_id: str, request: CreateProfileMemRequest
    ) -> ProfileMemInfo:
        """Create a profile memory from a template - identical to sync version."""
        if not space_id:
            msg = "space_id is required for data plane operations"
            raise ValueError(msg)

        logger.info(f"Creating profile mem in space: {space_id}")
        result = await self.client.create_profile_mem(space_id, request.to_dict())
        logger.info(f"Profile mem created: {result.get('profile_id')}")
        return ProfileMemInfo.from_dict(result)

    async def list_profile_mems(
        self,
        space_id: str,
        limit: int = 20,
        offset: int = 0,
        template_id: str | None = None,
        scope: str | None = None,
        start_time: int | None = None,
        end_time: int | None = None,
    ) -> ProfileMemListResponse:
        """List profile memories in a space - identical to sync version."""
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
        result = await self.client.list_profile_mems(
            space_id, limit=limit, offset=offset, filters=filters
        )
        logger.info(f"Profile mems retrieved: {len(result.get('items', []))} items")
        return ProfileMemListResponse.from_dict(result)

    async def get_profile_mem(self, space_id: str, profile_id: str) -> ProfileMemInfo:
        """Get a profile memory by ID - identical to sync version."""
        if not space_id:
            msg = "space_id is required for data plane operations"
            raise ValueError(msg)
        if not profile_id:
            msg = "profile_id is required for get operation"
            raise ValueError(msg)

        logger.info(f"Getting profile mem: {profile_id}")
        result = await self.client.get_profile_mem(space_id, profile_id)
        return ProfileMemInfo.from_dict(result)

    async def update_profile_mem(
        self, space_id: str, profile_id: str, request: UpdateProfileMemRequest
    ) -> ProfileMemInfo:
        """Update profile memory attribute values - identical to sync version."""
        if not space_id:
            msg = "space_id is required for data plane operations"
            raise ValueError(msg)
        if not profile_id:
            msg = "profile_id is required for update operation"
            raise ValueError(msg)

        logger.info(f"Updating profile mem: {profile_id}")
        result = await self.client.update_profile_mem(space_id, profile_id, request.to_dict())
        logger.info(f"Profile mem updated: {profile_id}")
        return ProfileMemInfo.from_dict(result)

    async def delete_profile_mem(self, space_id: str, profile_id: str) -> None:
        """Delete a profile memory - identical to sync version."""
        if not space_id:
            msg = "space_id is required for data plane operations"
            raise ValueError(msg)
        if not profile_id:
            msg = "profile_id is required for delete operation"
            raise ValueError(msg)

        logger.info(f"Deleting profile mem: {profile_id}")
        await self.client.delete_profile_mem(space_id, profile_id)
        logger.info(f"Profile mem deleted: {profile_id}")

    async def close(self) -> None:
        """Close the async data plane and release resources."""
        if hasattr(self, "client") and self.client is not None:
            await self.client.close()
            logger.info("AsyncDataPlane closed")
