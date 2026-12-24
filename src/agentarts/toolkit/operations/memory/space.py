"""Space operations - CRUD for Memory Space (management plane).

All control-plane (AK/SK) space calls route through ``ControlPlaneClient`` (the
generated ``AgentArtsClient``): ``create_core_space_api_key`` + ``create_core_space``,
``show_core_space``, ``list_core_spaces``, ``update_core_space``, ``delete_core_space``.
Data-plane memory operations (API-Key auth) are NOT handled here and are left on
the existing ``MemoryClient`` data plane.

Generated space create/show/update responses (``CreateCoreSpaceResponse``,
``ShowCoreSpaceResponse``, ``UpdateCoreSpaceResponse``) declare the space fields
on the response itself since upstream 3.1.227, which dropped the earlier
``body`` wrapper, so the response object is what the legacy flat ``SpaceInfo``
parsing consumes. The request bodies declare every field the legacy client sent;
nested user JSON (network_access, customized strategies, tags) is assigned as-is
and the upstream serializer passes it through unchanged. No supplement classes
are required.
"""

import logging
from typing import Any

from huaweicloudsdkagentarts.v1 import (
    CreateCoreSpaceApiKeyRequest,
    CreateCoreSpaceRequest,
    CreateCoreSpaceRequestBody,
    DeleteCoreSpaceRequest,
    ListCoreSpacesRequest,
    ShowCoreSpaceRequest,
    UpdateCoreSpaceRequest,
    UpdateCoreSpaceRequestBody,
)
from huaweicloudsdkcore.exceptions.exceptions import SdkException, ServiceResponseException
from huaweicloudsdkcore.utils.http_utils import sanitize_for_serialization

from agentarts.sdk.memory import SpaceInfo
from agentarts.sdk.service.control_plane_client import log_failure
from agentarts.sdk.service.http_client import MemoryAPIException

from .models import SpaceListResult, SpaceResult

logger = logging.getLogger(__name__)


def _control(region: str | None, verify_ssl: bool | str):
    """Build the ``ControlPlaneClient`` (AK/SK credential chain) for space calls."""
    from agentarts.sdk.service import ControlPlaneClient

    return ControlPlaneClient(region, verify_ssl=verify_ssl)


def _invoke(control, operation: str, call):
    """Run a generated-client call, adapting errors to the legacy MemoryAPIException.

    The legacy ``MemoryHttpService`` raised ``MemoryAPIException`` whose ``str`` is
    ``[error_code] HTTP status: error_msg``; the operations surface that string as
    ``SpaceResult.error``. Wrapping the generated SDK exceptions the same way keeps
    the user-facing error text identical. Each failure is logged through
    ``log_failure`` with the generated method name before it is translated.
    """
    try:
        return call()
    except ServiceResponseException as e:
        log_failure(control, operation, e)
        raise MemoryAPIException(e.status_code, e.error_code, e.error_msg) from e
    except SdkException as e:
        log_failure(control, operation, e)
        raise MemoryAPIException(0, "NETWORK_ERROR", str(e)) from e


def _space_info_to_dict(space: SpaceInfo) -> dict[str, Any]:
    """Convert SpaceInfo object to dictionary for backward compatibility."""
    return {
        "id": space.id,
        "name": space.name,
        "description": space.description,
        "message_ttl_hours": space.message_ttl_hours,
        "status": space.status,
        "created_at": space.created_at,
        "updated_at": space.updated_at,
        "memory_extract_enabled": space.memory_extract_enabled,
        "memory_extract_idle_seconds": space.memory_extract_idle_seconds,
        "memory_extract_max_tokens": space.memory_extract_max_tokens,
        "memory_extract_max_messages": space.memory_extract_max_messages,
        "memory_strategies_builtin": space.memory_strategies_builtin,
        "memory_strategies_customized": space.memory_strategies_customized,
        "api_key": space.api_key,
        "api_key_id": space.api_key_id,
        "public_access": space.public_access,
        "private_access": space.private_access,
    }


def _response_to_space_info(response) -> SpaceInfo:
    """Map a generated space response (space fields declared on the response) to SpaceInfo."""
    return SpaceInfo.from_dict(sanitize_for_serialization(response) if response is not None else {})


def create_space(
        name: str,
        message_ttl_hours: int = 168,
        description: str | None = None,
        memory_extract_idle_seconds: int | None = None,
        memory_extract_max_tokens: int | None = None,
        memory_extract_max_messages: int | None = None,
        memory_strategies_builtin: list[str] | None = None,
        memory_strategies_customized: list[dict[str, Any]] | None = None,
        tags: list[dict[str, str]] | None = None,
        public_access_enable: bool = True,
        private_vpc_id: str | None = None,
        private_subnet_id: str | None = None,
        region: str | None = None,
        skip_ssl_verification: bool = False,
        **kwargs,
) -> SpaceResult:
    """Create a Memory Space.

    Uses AK/SK authentication via environment variables:
    - HUAWEICLOUD_SDK_AK: Access Key
    - HUAWEICLOUD_SDK_SK: Secret Key

    Args:
        name: Space name, required (1-128 characters)
        message_ttl_hours: Message TTL in hours (default: 168, range: 1-8760)
        description: Space description (optional)
        memory_extract_idle_seconds: Memory extraction idle time in seconds (optional)
        memory_extract_max_tokens: Memory extraction max tokens (optional)
        memory_extract_max_messages: Memory extraction max messages (optional)
        memory_strategies_builtin: Built-in memory strategies (optional list)
        memory_strategies_customized: Custom memory strategies (optional list of dicts)
        tags: Tags for the space (optional list of key-value dicts)
        public_access_enable: Enable public access (default: True)
        private_vpc_id: Private VPC ID (requires private_subnet_id)
        private_subnet_id: Private subnet ID (requires private_vpc_id)
        region: Region name (optional, defaults to cn-north-4)
        skip_ssl_verification: Skip SSL certificate verification (default: False)
        **kwargs: Additional parameters (ignored, for backward compatibility)

    Returns:
        SpaceResult with space_id and space details
    """
    try:
        verify_ssl = not skip_ssl_verification
        control = _control(region, verify_ssl)
        api = control.sync_client

        # The legacy control plane mints an API Key first, then binds it to the
        # space via api_key_id; the plaintext key is returned only once.
        key_resp = _invoke(
            control,
            "create_core_space_api_key",
            lambda: api.create_core_space_api_key(CreateCoreSpaceApiKeyRequest()),
        )
        api_key_id = key_resp.id
        api_key = key_resp.api_key

        network_access: dict[str, Any] = {"public_access_enable": public_access_enable}
        if private_vpc_id is not None and private_subnet_id is not None:
            network_access["private_access_config"] = {
                "enable": True,
                "vpc_id": private_vpc_id,
                "subnet_id": private_subnet_id,
            }

        body = CreateCoreSpaceRequestBody(
            name=name,
            message_ttl_hours=message_ttl_hours,
            description=description,
            memory_extract_idle_seconds=memory_extract_idle_seconds,
            memory_extract_max_tokens=memory_extract_max_tokens,
            memory_extract_max_messages=memory_extract_max_messages,
            memory_strategies_builtin=memory_strategies_builtin,
            memory_strategies_customized=memory_strategies_customized,
            tags=tags,
            network_access=network_access,
            api_key_id=api_key_id,
        )
        request = CreateCoreSpaceRequest(body=body)
        response = _invoke(control, "create_core_space", lambda: api.create_core_space(request))

        space = _response_to_space_info(response)
        # Preserve the legacy injection of the plaintext key and its id.
        space.api_key = api_key
        space.api_key_id = api_key_id

        space_id = space.id
        space_dict = _space_info_to_dict(space)

        logger.info(f"Space created successfully: {space_id}")
        return SpaceResult(
            success=True,
            space_id=space_id,
            space=space_dict,
        )
    except Exception as e:
        logger.exception(f"Failed to create space: {e}")
        return SpaceResult(
            success=False,
            error=str(e),
        )


def get_space(
        space_id: str,
        region: str | None = None,
        skip_ssl_verification: bool = False,
) -> SpaceResult:
    """Get Space details.

    Args:
        space_id: Space ID
        region: Region name (optional, defaults to cn-north-4)
        skip_ssl_verification: Skip SSL certificate verification (default: False)

    Returns:
        SpaceResult with space details
    """
    try:
        verify_ssl = not skip_ssl_verification
        control = _control(region, verify_ssl)
        api = control.sync_client
        response = _invoke(
            control,
            "show_core_space",
            lambda: api.show_core_space(ShowCoreSpaceRequest(space_id=space_id)),
        )
        space_dict = _space_info_to_dict(_response_to_space_info(response))

        logger.info(f"Retrieved space: {space_id}")
        return SpaceResult(
            success=True,
            space_id=space_id,
            space=space_dict,
        )
    except Exception as e:
        logger.exception(f"Failed to get space {space_id}: {e}")
        return SpaceResult(
            success=False,
            space_id=space_id,
            error=str(e),
        )


def list_spaces(
        limit: int = 20,
        offset: int = 0,
        region: str | None = None,
        skip_ssl_verification: bool = False,
) -> SpaceListResult:
    """List Spaces.

    Args:
        limit: Maximum number of spaces to return (default: 20)
        offset: Offset for pagination (default: 0)
        region: Region name (optional, defaults to cn-north-4)
        skip_ssl_verification: Skip SSL certificate verification (default: False)

    Returns:
        SpaceListResult with list of spaces
    """
    try:
        verify_ssl = not skip_ssl_verification
        control = _control(region, verify_ssl)
        api = control.sync_client
        response = _invoke(
            control,
            "list_core_spaces",
            lambda: api.list_core_spaces(ListCoreSpacesRequest(limit=limit, offset=offset)),
        )

        spaces = [
            _space_info_to_dict(SpaceInfo.from_dict(sanitize_for_serialization(item)))
            for item in (response.spaces or [])
        ]
        total = response.total if response.total is not None else 0

        logger.info(f"Listed {len(spaces)} spaces")
        return SpaceListResult(
            success=True,
            spaces=spaces,
            total=total,
        )
    except Exception as e:
        logger.exception(f"Failed to list spaces: {e}")
        return SpaceListResult(
            success=False,
            error=str(e),
        )


def update_space(
        space_id: str,
        name: str | None = None,
        description: str | None = None,
        message_ttl_hours: int | None = None,
        enable_memory_extract: bool | None = None,
        memory_extract_idle_seconds: int | None = None,
        memory_extract_max_tokens: int | None = None,
        memory_extract_max_messages: int | None = None,
        memory_strategies_builtin: list[str] | None = None,
        tags: list[dict[str, str]] | None = None,
        region: str | None = None,
        skip_ssl_verification: bool = False,
        **kwargs,
) -> SpaceResult:
    """Update a Space.

    Args:
        space_id: Space ID
        name: New space name (optional)
        description: New space description (optional)
        message_ttl_hours: New message TTL in hours (optional)
        enable_memory_extract: Enable/disable memory extraction (optional)
        memory_extract_idle_seconds: Memory extraction idle time in seconds (optional)
        memory_extract_max_tokens: Memory extraction max tokens (optional)
        memory_extract_max_messages: Memory extraction max messages (optional)
        memory_strategies_builtin: Built-in memory strategies (optional list)
        tags: Tags for the space (optional list of key-value dicts)
        region: Region name (optional, defaults to cn-north-4)
        skip_ssl_verification: Skip SSL certificate verification (default: False)
        **kwargs: Additional update parameters (ignored, for backward compatibility)

    Returns:
        SpaceResult with updated space details
    """
    try:
        verify_ssl = not skip_ssl_verification
        control = _control(region, verify_ssl)
        api = control.sync_client

        body = UpdateCoreSpaceRequestBody(
            name=name,
            description=description,
            message_ttl_hours=message_ttl_hours,
            memory_extract_enabled=enable_memory_extract,
            memory_extract_idle_seconds=memory_extract_idle_seconds,
            memory_extract_max_tokens=memory_extract_max_tokens,
            memory_extract_max_messages=memory_extract_max_messages,
            memory_strategies_builtin=memory_strategies_builtin,
            tags=tags,
        )
        request = UpdateCoreSpaceRequest(space_id=space_id, body=body)
        response = _invoke(control, "update_core_space", lambda: api.update_core_space(request))
        space_dict = _space_info_to_dict(_response_to_space_info(response))

        logger.info(f"Space updated successfully: {space_id}")
        return SpaceResult(
            success=True,
            space_id=space_id,
            space=space_dict,
        )
    except Exception as e:
        logger.exception(f"Failed to update space {space_id}: {e}")
        return SpaceResult(
            success=False,
            space_id=space_id,
            error=str(e),
        )


def delete_space(
        space_id: str,
        region: str | None = None,
        skip_ssl_verification: bool = False,
) -> SpaceResult:
    """Delete a Space.

    Args:
        space_id: Space ID
        region: Region name (optional, defaults to cn-north-4)
        skip_ssl_verification: Skip SSL certificate verification (default: False)

    Returns:
        SpaceResult indicating success or failure
    """
    try:
        verify_ssl = not skip_ssl_verification
        control = _control(region, verify_ssl)
        api = control.sync_client
        _invoke(
            control,
            "delete_core_space",
            lambda: api.delete_core_space(DeleteCoreSpaceRequest(space_id=space_id)),
        )

        logger.info(f"Space deleted successfully: {space_id}")
        return SpaceResult(
            success=True,
            space_id=space_id,
        )
    except Exception as e:
        logger.exception(f"Failed to delete space {space_id}: {e}")
        return SpaceResult(
            success=False,
            space_id=space_id,
            error=str(e),
        )
