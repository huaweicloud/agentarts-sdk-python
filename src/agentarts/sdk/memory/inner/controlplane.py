"""
Agent Memory SDK - Control Plane

Control plane: manages Space resource creation, query, update, deletion and policy management.
"""

import logging

from agentarts.sdk.service.memory_service import MemoryHttpService

from .config import (
    ApiKeyInfo,
    CreateProfileTemplateRequest,
    ProfileTemplateInfo,
    ProfileTemplateListResponse,
    SpaceCreateRequest,
    SpaceInfo,
    SpaceListResponse,
    SpaceUpdateRequest,
    UpdateProfileTemplateRequest,
)

logger = logging.getLogger(__name__)


class _ControlPlane:
    """
    Control Plane API - Space resource management.

    Usage:
        >>> # Generally used through MemoryClient, do not instantiate ControlPlane directly
        >>> # This class is used internally by MemoryClient
    """

    def __init__(
        self,
        region_name: str | None = None,
        verify_ssl: bool | str = True,
    ):
        """
        Initialize control plane.

        Args:
            region_name: Huawei Cloud region name, auto-detected from environment if not provided
            verify_ssl: SSL verification setting.
                - True: Verify SSL certificates using system CA bundle (default)
                - False: Skip SSL verification (not recommended for production)
                - str: Path to custom CA certificate file
        """
        self.client = MemoryHttpService(
            region_name=region_name,
            endpoint_type="control",
            verify_ssl=verify_ssl,
        )
        logger.info("ControlPlane initialized")

    def _create_api_key(self) -> ApiKeyInfo:
        """
        Create API Key.

        Returns:
            API Key information, containing id and api_key fields

        Raises:
            Exception: If API Key creation fails
        """
        logger.info("Creating API Key")

        result = self.client.create_api_key()
        logger.info(f"API Key created successfully. ID: {result.get('id')}")
        return ApiKeyInfo.from_dict(result)

    def create_space(self, request: SpaceCreateRequest) -> SpaceInfo:
        """
        Create Space.

        Args:
            request: Space creation request, containing required fields:
                - name: Space name
                - message_ttl_hours: Message TTL (hours)

        Returns:
            Created Space information, containing id and auto-generated api_key fields

        Example:
            >>> # Basic creation (public access enabled by default)
            >>> request = SpaceCreateRequest(
            ...     name="my-space",
            ...     message_ttl_hours=168
            ... )
            >>> space = cp.create_space(request)
            >>> print(space['id'])

            >>> # Create Space with private network access
            >>> request = SpaceCreateRequest(
            ...     name="private-space",
            ...     message_ttl_hours=168,
            ...     private_vpc_id="vpc-123",
            ...     private_subnet_id="subnet-456"
            ... )
            >>> space = cp.create_space(request)

            >>> # Disable public access
            >>> request = SpaceCreateRequest(
            ...     name="no-public-space",
            ...     message_ttl_hours=168,
            ...     public_access_enable=False
            ... )
        """
        api_key_info = self._create_api_key()
        api_key_id = api_key_info.id
        api_key = api_key_info.api_key

        logger.info(f"Creating space: {request.name}")

        api_request_dict = request.to_dict()
        api_request_dict["api_key_id"] = api_key_id

        result = self.client.create_space(api_request_dict)

        result["api_key"] = api_key
        result["api_key_id"] = api_key_id
        logger.info(f"Space created: {result.get('id')}")
        return SpaceInfo.from_dict(result)

    def get_space(self, space_id: str) -> SpaceInfo:
        """
        Get Space details.

        Args:
            space_id: Space ID

        Returns:
            Space detailed information
        """
        logger.info(f"Getting space: {space_id}")
        result = self.client.get_space(space_id)
        return SpaceInfo.from_dict(result)

    def list_spaces(self, limit: int = 20, offset: int = 0) -> SpaceListResponse:
        """
        List Spaces.

        Args:
            limit: Number per page (1-100)
            offset: Offset

        Returns:
            Dictionary containing items and total

        Example:
            >>> result = cp.list_spaces()
            >>> for space in result['items']:
            ...     print(space['id'], space.get('status'))
        """
        logger.info(f"Listing spaces (limit={limit}, offset={offset})")
        result = self.client.list_spaces(limit, offset)
        return SpaceListResponse.from_dict(result)

    def update_space(self, space_id: str, request: SpaceUpdateRequest) -> SpaceInfo:
        """
        Update Space configuration.

        Args:
            space_id: Space ID
            request: Space update request

        Returns:
            Updated Space information

        Example:
            >>> request = SpaceUpdateRequest(
            ...     message_ttl_hours=336,
            ...     enable_memory_extract=True
            ... )
            >>> space = cp.update_space("space-123", request)
        """
        logger.info(f"Updating space: {space_id}")
        result = self.client.update_space(space_id, request.to_dict())
        logger.info(f"Space updated: {space_id}")
        return SpaceInfo.from_dict(result)

    def delete_space(self, space_id: str) -> None:
        """
        Delete Space.

        Args:
            space_id: Space ID
        """
        logger.info(f"Deleting space: {space_id}")

        self.client.delete_space(space_id)

        logger.info(f"Space deleted: {space_id}")

    # ---------------- Profile templates (control plane) ---------------- #

    def create_profile_template(
        self, space_id: str, request: CreateProfileTemplateRequest
    ) -> ProfileTemplateInfo:
        """
        Create a profile template.

        Args:
            space_id: Space ID
            request: Creation request (name, scope_keys, prompt, schema, ...)

        Returns:
            Created template information
        """
        logger.info(f"Creating profile template in space: {space_id}")
        result = self.client.create_profile_template(space_id, request.to_dict())
        logger.info(f"Profile template created: {result.get('template_id')}")
        return ProfileTemplateInfo.from_dict(result)

    def list_profile_templates(
        self,
        space_id: str,
        limit: int = 20,
        offset: int = 0,
        template_id: str | None = None,
        scope_keys: list[str] | None = None,
    ) -> ProfileTemplateListResponse:
        """
        List profile templates in a space (summaries without prompt/schema).

        Args:
            space_id: Space ID
            limit: Page size (1-20, default 20)
            offset: Pagination offset (default 0)
            template_id: Filter by template ID (optional)
            scope_keys: Filter by dimension names (optional, all must match)

        Returns:
            ProfileTemplateListResponse: Paginated template summaries
        """
        logger.info(f"Listing profile templates in space: {space_id}")
        filters = {
            "template_id": template_id,
            "scope_keys": scope_keys,
        }
        result = self.client.list_profile_templates(
            space_id, limit=limit, offset=offset, filters=filters
        )
        logger.info(f"Profile templates retrieved: {len(result.get('items', []))} items")
        return ProfileTemplateListResponse.from_dict(result)

    def get_profile_template(self, space_id: str, template_id: str) -> ProfileTemplateInfo:
        """
        Get a profile template with full detail.

        Args:
            space_id: Space ID
            template_id: Template ID

        Returns:
            ProfileTemplateInfo: Template details
        """
        logger.info(f"Getting profile template: {template_id}")
        result = self.client.get_profile_template(space_id, template_id)
        return ProfileTemplateInfo.from_dict(result)

    def update_profile_template(
        self, space_id: str, template_id: str, request: UpdateProfileTemplateRequest
    ) -> ProfileTemplateInfo:
        """
        Update a profile template.

        Args:
            space_id: Space ID
            template_id: Template ID
            request: Update request (only set fields are updated)

        Returns:
            ProfileTemplateInfo: Updated template details
        """
        logger.info(f"Updating profile template: {template_id}")
        result = self.client.update_profile_template(space_id, template_id, request.to_dict())
        logger.info(f"Profile template updated: {template_id}")
        return ProfileTemplateInfo.from_dict(result)

    def delete_profile_template(self, space_id: str, template_id: str) -> None:
        """
        Delete a profile template.

        The template must be disabled first — update it with enabled=False
        before deleting.

        Args:
            space_id: Space ID
            template_id: Template ID
        """
        logger.info(f"Deleting profile template: {template_id}")
        self.client.delete_profile_template(space_id, template_id)
        logger.info(f"Profile template deleted: {template_id}")

    def close(self) -> None:
        """Close the control plane and release resources.

        This method closes the underlying HTTP client session.
        """
        if hasattr(self, "client") and self.client is not None:
            self.client.close()
            logger.info("ControlPlane closed")
