"""HTTP client service for Huawei Memory API interactions.

This module provides a service class for interacting with Huawei Cloud's Memory API
using requests and HTTP authentication.
"""

import json
import logging
import os
from abc import ABC, abstractmethod
from typing import Any

import requests

from agentarts.sdk.utils.constant import get_memory_endpoint, get_region
from agentarts.sdk.utils.signer import SDKSigner
from agentarts.sdk.utils.user_agent import build_user_agent

from .http_client import APIException, MemoryAPIException

logger = logging.getLogger(__name__)


class AuthenticationStrategy(ABC):
    """Abstract authentication strategy interface."""

    @abstractmethod
    def setup_credentials(self, region_name: str):
        """Setup authentication credentials."""

    @abstractmethod
    def setup_session_hooks(self, session: requests.Session):
        """Setup session hooks."""

    @abstractmethod
    def get_headers(self) -> dict[str, str]:
        """Get request headers."""

    @abstractmethod
    def get_endpoint_type(self) -> str:
        """Get endpoint type."""

    def sign_request(
        self,
        method: str,
        url: str,
        headers: dict[str, str],
        body: bytes | None = None,
        params: dict[str, Any] | None = None,
    ) -> dict[str, str]:
        """
        Sign the HTTP request. Override in subclasses that need signing.

        Args:
            method: HTTP method
            url: Full URL
            headers: Request headers (will be modified in place)
            body: Request body as bytes
            params: Query parameters as dict

        Returns:
            Updated headers dict with signature
        """
        return headers


class DataPlaneAuthenticationStrategy(AuthenticationStrategy):
    """Data plane authentication strategy."""

    def __init__(self, api_key: str | None = None):
        self.credentials = None
        self._api_key = api_key

    def setup_credentials(self, region_name: str):
        """Data plane does not require AK/SK credentials."""
        self.credentials = None
        logger.info(
            "Data plane endpoint: credentials will be handled via HUAWEICLOUD_SDK_MEMORY_API_KEY in headers"
        )

    def setup_session_hooks(self, session: requests.Session):
        """Data plane does not require special session hooks."""
        session.hooks = {}

    def get_headers(self) -> dict[str, str]:
        """Get headers with API_KEY authentication."""
        headers = {
            "Content-Type": "application/json",
        }

        api_key = self._api_key or os.getenv("HUAWEICLOUD_SDK_MEMORY_API_KEY")
        if not api_key:
            msg = (
                "API Key is required for data plane operations. "
                "Either pass api_key parameter or set HUAWEICLOUD_SDK_MEMORY_API_KEY environment variable."
            )
            raise ValueError(msg)
        headers["Authorization"] = f"Bearer {api_key}"

        if hasattr(self, "client_request_id"):
            headers["X-Client-Request-ID"] = self.client_request_id

        return headers

    def get_endpoint_type(self) -> str:
        return "data"


class ControlPlaneAuthenticationStrategy(AuthenticationStrategy):
    """Control plane authentication strategy with AK/SK signing using SDK-HMAC-SHA256."""

    def __init__(self):
        self.credentials = None
        self._region_name = None
        self._signer = None

    def setup_credentials(self, region_name: str):
        """Setup AK/SK credentials and signer."""
        self._region_name = region_name
        try:
            from agentarts.sdk.utils.metadata import create_credential

            self.credentials = create_credential()
            self._signer = SDKSigner(credentials=self.credentials)
            logger.info(f"Successfully loaded AK/SK credentials for region {region_name}")
        except ImportError as e:
            msg = (
                f"Huawei Cloud SDK is required for control plane signing. "
                f"Install it with: pip install huaweicloudsdkcore>=3.1.0. "
                f"Error: {e}"
            )
            raise ValueError(msg)
        except Exception as e:
            msg = (
                f"Failed to load AK/SK credentials for control plane. "
                f"Please set HUAWEICLOUD_SDK_AK and HUAWEICLOUD_SDK_SK environment variables. "
                f"Error: {e}"
            )
            raise ValueError(msg)

    def setup_session_hooks(self, session: requests.Session):
        """Setup control plane authentication hooks."""

    def get_headers(self) -> dict[str, str]:
        """Get base headers for control plane requests."""
        headers = {
            "Content-Type": "application/json",
        }

        if hasattr(self, "client_request_id"):
            headers["X-Client-Request-ID"] = self.client_request_id

        return headers

    def get_endpoint_type(self) -> str:
        return "control"

    def sign_request(
        self,
        method: str,
        url: str,
        headers: dict[str, str],
        body: bytes | None = None,
        params: dict[str, Any] | None = None,
    ) -> dict[str, str]:
        """
        Sign the HTTP request using SDK-HMAC-SHA256 algorithm.

        This method uses SDKSigner utility for request signing.

        Args:
            method: HTTP method
            url: Full URL
            headers: Request headers
            body: Request body as bytes
            params: Query parameters as dict

        Returns:
            Updated headers dict with signature
        """
        if not self._signer:
            return headers

        body_str = body.decode("utf-8") if body else None

        params_list = None
        if params:
            params_list = [(k, v) for k, v in params.items()]

        return self._signer.sign(
            method=method,
            url=url,
            headers=headers,
            body=body_str,
            query_params=params_list,
        )


class MemoryHttpService:
    """HTTP client for Huawei Memory API operations with AK/SK authentication.

    Compatible with HttpClient interface from memory/inner/httpclient.py
    """

    def __init__(
        self,
        region_name: str | None = None,
        endpoint: str | None = None,
        endpoint_type: str = "control",
        timeout: int = 30,
        api_key: str | None = None,
        verify_ssl: bool | str = True,
        enable_signing: bool | None = None,
    ):
        """Initialize Memory HTTP service with region and authentication strategy.

        Args:
            region_name: Huawei Cloud region name, auto-detected from environment if not provided
            endpoint: Custom endpoint URL (for development/testing)
            endpoint_type: "control" for control plane, "data" for data plane
            timeout: Request timeout in seconds
            api_key: API Key for data plane authentication (optional, falls back to environment variable)
            verify_ssl: SSL verification setting.
                - True: Verify SSL certificates using system CA bundle (default)
                - False: Skip SSL verification (not recommended for production)
                - str: Path to custom CA certificate file
            enable_signing: Whether to enable request signing. If None, automatically enabled
                           for control plane and disabled for data plane. Set to True/False
                           to explicitly control signing behavior.

        Raises:
            ValueError: If required credentials are not available
        """
        self.region_name = region_name or get_region()
        self._endpoint = endpoint
        self.timeout = timeout
        self.verify_ssl = verify_ssl
        self._api_key = api_key
        self._endpoint_type = endpoint_type

        if enable_signing is None:
            self._enable_signing = endpoint_type == "control"
        else:
            self._enable_signing = enable_signing

        self.session = requests.Session()
        original_ua = self.session.headers.get("User-Agent", "")
        self.session.headers["User-Agent"] = build_user_agent(original_ua)

        self._auth_strategy = self._create_authentication_strategy(endpoint_type)

        if self._enable_signing:
            self._auth_strategy.setup_credentials(self.region_name)
        self.credentials = self._auth_strategy.credentials

        self._auth_strategy.setup_session_hooks(self.session)

        if hasattr(self, "client_request_id"):
            self._auth_strategy.client_request_id = self.client_request_id

    def _create_authentication_strategy(self, endpoint_type: str) -> AuthenticationStrategy:
        """Create authentication strategy instance."""
        if endpoint_type == "data":
            return DataPlaneAuthenticationStrategy(api_key=self._api_key)
        return ControlPlaneAuthenticationStrategy()

    def _get_headers(self) -> dict[str, str]:
        """Get default headers for API requests."""
        return self._auth_strategy.get_headers()

    def _get_base_url(self, space_id: str | None = None) -> str:
        """Get base URL based on authentication strategy."""
        return get_memory_endpoint(
            self._auth_strategy.get_endpoint_type(), self.region_name, space_id
        )

    def _make_request(
        self,
        method: str,
        path: str,
        params: dict[str, Any] | None = None,
        data: str | dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        space_id: str | None = None,
    ) -> Any:
        """Make an HTTP request to the Memory API.

        Args:
            method: HTTP method
            path: API path
            params: Query parameters
            data: Request body
            headers: Custom headers
            space_id: Space ID for data plane requests

        Returns:
            API response data

        Raises:
            MemoryAPIException: If API request fails
        """
        base_url = self._get_base_url(space_id)
        url = f"{base_url}{path}"

        final_headers = self._get_headers()
        if headers:
            final_headers.update(headers)

        body_bytes = None
        json_data = None
        text_data = None
        if data is not None:
            if isinstance(data, dict):
                import json

                json_data = data
                body_bytes = json.dumps(data).encode("utf-8")
            else:
                text_data = data
                body_bytes = data.encode("utf-8") if isinstance(data, str) else data

        if self._enable_signing:
            final_headers = self._auth_strategy.sign_request(
                method=method,
                url=url,
                headers=final_headers,
                body=body_bytes,
                params=params,
            )

        try:
            response = self.session.request(
                method=method,
                url=url,
                params=params,
                json=json_data,
                data=text_data,
                headers=final_headers,
                verify=self.verify_ssl,
                timeout=self.timeout,
            )

            if response.status_code in {200, 201}:
                # Some endpoints (e.g. delete profile template) answer 200 with
                # an empty body — treat that as an empty result, not a parse error.
                if not response.text or not response.text.strip():
                    return {}
                if response.headers.get("content-type", "").startswith("application/json"):
                    try:
                        return response.json()
                    except ValueError as e:  # 覆盖 requests.exceptions.JSONDecodeError
                        # 2xx 但响应体非合法 JSON：解析错误，区别于网络错误
                        raise MemoryAPIException(
                            status_code=response.status_code,
                            error_code="PARSE_ERROR",
                            error_msg=f"Failed to parse JSON response: {e}",
                        ) from e
                return {"response": response.text}
            if response.status_code == 204:
                return {}
            try:
                error_data = response.json()
                error_code = error_data.get("error_code", "UNKNOWN_ERROR")
                error_msg = error_data.get("error_msg", str(error_data))
            except (ValueError, AttributeError):
                error_code = "UNKNOWN_ERROR"
                error_msg = response.text or f"HTTP {response.status_code}"

            raise MemoryAPIException(
                status_code=response.status_code, error_code=error_code, error_msg=error_msg
            )

        except Exception as e:
            if isinstance(e, MemoryAPIException):
                raise
            logger.warning(f"Network request failed: {e}")
            raise MemoryAPIException(
                status_code=0,  # 0 = 无 HTTP 响应（对齐 BaseHTTPClient 先例）
                error_code="NETWORK_ERROR",
                error_msg=str(e),
            ) from e  # 保留原始异常链，用户可访问 e.__cause__

    def create_space(self, data: dict[str, Any]) -> dict[str, Any]:
        """Create a new memory space.

        Args:
            data: Space creation data

        Returns:
            Created space information
        """
        return self._make_request(method="POST", path="/v1/core/spaces", data=data)

    def create_api_key(self) -> dict[str, Any]:
        """Create a new API Key.

        Returns:
            API Key information containing id and api_key
        """
        return self._make_request(method="POST", path="/v1/core/space-keys")

    def get_space(self, space_id: str) -> dict[str, Any]:
        """Get space information by ID.

        Args:
            space_id: Space ID

        Returns:
            Space information
        """
        return self._make_request(method="GET", path=f"/v1/core/spaces/{space_id}")

    def update_space(self, space_id: str, data: dict[str, Any]) -> dict[str, Any]:
        """Update space information.

        Args:
            space_id: Space ID
            data: Update data

        Returns:
            Updated space information
        """
        return self._make_request(method="PUT", path=f"/v1/core/spaces/{space_id}", data=data)

    def delete_space(self, space_id: str) -> dict[str, Any]:
        """Delete a space.

        Args:
            space_id: Space ID
        """
        return self._make_request(method="DELETE", path=f"/v1/core/spaces/{space_id}")

    def list_spaces(self, limit: int = 20, offset: int = 0) -> dict[str, Any]:
        """List all spaces.

        Args:
            limit: Number of spaces to return
            offset: Offset for pagination

        Returns:
            List of spaces
        """
        params = {"limit": limit, "offset": offset}
        return self._make_request(method="GET", path="/v1/core/spaces", params=params)

    def create_session(self, space_id: str, data: dict[str, Any]) -> dict[str, Any]:
        """Create a new memory session.

        Args:
            space_id: Space ID
            data: Session creation data

        Returns:
            Created session information
        """
        return self._make_request(
            method="POST", path=f"/v1/core/spaces/{space_id}/sessions", data=data, space_id=space_id
        )

    def list_sessions(
        self,
        space_id: str,
        actor_id: str | None = None,
        session_ids: list[str] | None = None,
        limit: int | None = None,
        offset: int | None = None,
    ) -> dict[str, Any]:
        """List sessions in a space.

        Args:
            space_id: Space ID
            actor_id: Filter by Actor ID (optional)
            session_ids: Filter by session IDs (optional, comma-joined multi-value,
                at most 100 server-side)
            limit: Page size (1-20, default 20)
            offset: Pagination offset (default 0)

        Returns:
            dict containing items, total, limit, offset
        """
        params: dict[str, Any] = {}
        if actor_id is not None:
            params["actor_id"] = actor_id
        if session_ids:
            params["session_id"] = ",".join(session_ids)
        if limit is not None:
            params["limit"] = limit
        if offset is not None:
            params["offset"] = offset

        return self._make_request(
            method="GET",
            path=f"/v1/core/spaces/{space_id}/sessions",
            params=params,
            space_id=space_id,
        )

    def get_session(self, space_id: str, session_id: str) -> dict[str, Any]:
        """Get session information.

        Args:
            space_id: Space ID
            session_id: Session ID

        Returns:
            Session information
        """
        return self._make_request(
            method="GET",
            path=f"/v1/core/spaces/{space_id}/sessions/{session_id}",
            space_id=space_id,
        )

    def delete_session(self, space_id: str, session_id: str) -> None:
        """Delete a session (soft delete).

        Args:
            space_id: Space ID
            session_id: Session ID
        """
        self._make_request(
            method="DELETE",
            path=f"/v1/core/spaces/{space_id}/sessions/{session_id}",
            space_id=space_id,
        )

    def add_messages(self, space_id: str, session_id: str, data: dict[str, Any]) -> dict[str, Any]:
        """Add messages to a session.

        Args:
            space_id: Space ID
            session_id: Session ID
            data: Messages data

        Returns:
            Messages addition result
        """
        return self._make_request(
            method="POST",
            path=f"/v1/core/spaces/{space_id}/sessions/{session_id}/messages",
            data=data,
            space_id=space_id,
        )

    def list_messages(
        self,
        space_id: str,
        session_id: str | None = None,
        limit: int = 10,
        offset: int = 0,
        filters: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """List messages in a space or session.

        Args:
            space_id: Space ID
            session_id: Session ID (optional, to filter messages in a specific session)
            limit: Number of messages to return (default: 10)
            offset: Offset for pagination (default: 0)
            filters: Filter conditions for messages

        Returns:
            List of messages with pagination info
        """
        params = {}
        if isinstance(limit, int) and limit > 0:
            params["limit"] = limit
        if isinstance(offset, int) and offset >= 0:
            params["offset"] = offset
        if filters:
            for key, value in filters.items():
                if value is not None:
                    params[key] = value

        path = f"/v1/core/spaces/{space_id}/sessions/{session_id}/messages"

        return self._make_request(method="GET", path=path, params=params, space_id=space_id)

    def search_memories(self, space_id: str, data: dict[str, Any]) -> dict[str, Any]:
        """Search memories in a space.

        Args:
            space_id: Space ID
            data: Search data

        Returns:
            Search results
        """
        return self._make_request(
            method="POST",
            path=f"/v1/core/spaces/{space_id}/memories/search",
            data=data,
            space_id=space_id,
        )

    def get_memory(self, space_id: str, memory_id: str) -> dict[str, Any]:
        """Get a specific memory item.

        Args:
            space_id: Space ID
            memory_id: Memory ID

        Returns:
            Memory item information
        """
        return self._make_request(
            method="GET", path=f"/v1/core/spaces/{space_id}/memories/{memory_id}", space_id=space_id
        )

    def create_memory(self, space_id: str, data: dict[str, Any]) -> dict[str, Any]:
        """Create a new memory item.

        Args:
            space_id: Space ID
            data: Memory creation data

        Returns:
            Created memory item information
        """
        return self._make_request(
            method="POST", path=f"/v1/core/spaces/{space_id}/memories", data=data, space_id=space_id
        )

    def update_memory(self, space_id: str, memory_id: str, data: dict[str, Any]) -> dict[str, Any]:
        """Update a memory item.

        Args:
            space_id: Space ID
            memory_id: Memory ID
            data: Update data

        Returns:
            Updated memory item information
        """
        return self._make_request(
            method="PUT",
            path=f"/v1/core/spaces/{space_id}/memories/{memory_id}",
            data=data,
            space_id=space_id,
        )

    def delete_memory(self, space_id: str, memory_id: str) -> dict[str, Any]:
        """Delete a memory item.

        Args:
            space_id: Space ID
            memory_id: Memory ID
        """
        return self._make_request(
            method="DELETE",
            path=f"/v1/core/spaces/{space_id}/memories/{memory_id}",
            space_id=space_id,
        )

    def get_message(self, space_id: str, session_id: str, message_id: str) -> dict[str, Any]:
        """Get a specific message.

        Args:
            space_id: Space ID
            session_id: Session ID
            message_id: Message ID

        Returns:
            Message item information
        """
        return self._make_request(
            method="GET",
            path=f"/v1/core/spaces/{space_id}/sessions/{session_id}/messages/{message_id}",
            space_id=space_id,
        )

    def list_memories(
        self,
        space_id: str,
        limit: int | None = None,
        offset: int | None = None,
        filters: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """List all memories in a space.

        Args:
            space_id: Space ID
            limit: Number of items per page (1-20)
            offset: Offset for pagination
            filters: Filter conditions

        Returns:
            List of memories
        """
        params: dict[str, Any] = {}
        if limit is not None:
            params["limit"] = limit
        if offset is not None:
            params["offset"] = offset

        if filters:
            filter_mappings = {
                "strategy_type": "strategy_type",
                "strategy_id": "strategy_id",
                "actor_id": "actor_id",
                "assistant_id": "assistant_id",
                "session_id": "session_id",
                "memory_type": "memory_type",
                "start_time": "start_time",
                "end_time": "end_time",
                "sort_by": "sort_by",
                "sort_order": "sort_order",
            }

            for filter_key, param_key in filter_mappings.items():
                if filter_key in filters and filters[filter_key] is not None:
                    params[param_key] = filters[filter_key]

            if "scope" in filters and filters["scope"] is not None:
                scope_val = filters["scope"]
                if isinstance(scope_val, dict):
                    params["scope"] = json.dumps(
                        scope_val, ensure_ascii=False, separators=(",", ":")
                    )
                elif isinstance(scope_val, str):
                    params["scope"] = scope_val
                else:
                    msg = f"scope filter must be a dict or JSON string, got {type(scope_val).__name__}"
                    raise TypeError(msg)

        return self._make_request(
            method="GET",
            path=f"/v1/core/spaces/{space_id}/memories",
            params=params,
            space_id=space_id,
        )

    # ---------------- Profile memories (data plane) ---------------- #

    def create_profile_mem(self, space_id: str, data: dict[str, Any]) -> dict[str, Any]:
        """Create a profile memory from a template.

        Args:
            space_id: Space ID
            data: Creation data (template_id, scope, schema)

        Returns:
            Created profile memory information
        """
        return self._make_request(
            method="POST", path=f"/v1/core/spaces/{space_id}/profiles", data=data, space_id=space_id
        )

    def list_profile_mems(
        self,
        space_id: str,
        limit: int | None = None,
        offset: int | None = None,
        filters: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """List profile memories in a space.

        Args:
            space_id: Space ID
            limit: Page size (1-100, default 20)
            offset: Pagination offset (default 0)
            filters: Optional template_id / scope / start_time / end_time filters

        Returns:
            dict containing items, size, total
        """
        params: dict[str, Any] = {}
        if limit is not None:
            params["limit"] = limit
        if offset is not None:
            params["offset"] = offset
        if filters:
            for key in ("template_id", "scope", "start_time", "end_time"):
                if filters.get(key) is not None:
                    params[key] = filters[key]

        return self._make_request(
            method="GET",
            path=f"/v1/core/spaces/{space_id}/profiles",
            params=params,
            space_id=space_id,
        )

    def get_profile_mem(self, space_id: str, profile_id: str) -> dict[str, Any]:
        """Get a profile memory by ID.

        Args:
            space_id: Space ID
            profile_id: Profile memory ID

        Returns:
            Profile memory information
        """
        return self._make_request(
            method="GET",
            path=f"/v1/core/spaces/{space_id}/profiles/{profile_id}",
            space_id=space_id,
        )

    def update_profile_mem(
        self, space_id: str, profile_id: str, data: dict[str, Any]
    ) -> dict[str, Any]:
        """Update profile memory attribute values.

        Args:
            space_id: Space ID
            profile_id: Profile memory ID
            data: Update data (schema)

        Returns:
            Updated profile memory information
        """
        return self._make_request(
            method="PUT",
            path=f"/v1/core/spaces/{space_id}/profiles/{profile_id}",
            data=data,
            space_id=space_id,
        )

    def delete_profile_mem(self, space_id: str, profile_id: str) -> None:
        """Delete a profile memory.

        Args:
            space_id: Space ID
            profile_id: Profile memory ID
        """
        self._make_request(
            method="DELETE",
            path=f"/v1/core/spaces/{space_id}/profiles/{profile_id}",
            space_id=space_id,
        )

    # ---------------- Profile templates (control plane) ---------------- #

    def create_profile_template(self, space_id: str, data: dict[str, Any]) -> dict[str, Any]:
        """Create a profile template.

        Args:
            space_id: Space ID
            data: Creation data (name, scope_keys, prompt, schema, ...)

        Returns:
            Created template information
        """
        return self._make_request(
            method="POST", path=f"/v1/core/spaces/{space_id}/profile-templates", data=data
        )

    def list_profile_templates(
        self,
        space_id: str,
        limit: int | None = None,
        offset: int | None = None,
        filters: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """List profile templates in a space (summaries without prompt/schema).

        Args:
            space_id: Space ID
            limit: Page size (1-20, default 20)
            offset: Pagination offset (default 0)
            filters: Optional template_id / scope_keys (comma-joined) filters

        Returns:
            dict containing items, size, total
        """
        params: dict[str, Any] = {}
        if limit is not None:
            params["limit"] = limit
        if offset is not None:
            params["offset"] = offset
        if filters:
            if filters.get("template_id") is not None:
                params["template_id"] = filters["template_id"]
            scope_keys = filters.get("scope_keys")
            if scope_keys:
                if isinstance(scope_keys, (list, tuple)):
                    params["scope_keys"] = ",".join(scope_keys)
                else:
                    params["scope_keys"] = scope_keys

        return self._make_request(
            method="GET", path=f"/v1/core/spaces/{space_id}/profile-templates", params=params
        )

    def get_profile_template(self, space_id: str, template_id: str) -> dict[str, Any]:
        """Get a profile template with full detail.

        Args:
            space_id: Space ID
            template_id: Template ID

        Returns:
            Template information
        """
        return self._make_request(
            method="GET", path=f"/v1/core/spaces/{space_id}/profile-templates/{template_id}"
        )

    def update_profile_template(
        self, space_id: str, template_id: str, data: dict[str, Any]
    ) -> dict[str, Any]:
        """Update a profile template.

        Args:
            space_id: Space ID
            template_id: Template ID
            data: Update data

        Returns:
            Updated template information
        """
        return self._make_request(
            method="PUT",
            path=f"/v1/core/spaces/{space_id}/profile-templates/{template_id}",
            data=data,
        )

    def delete_profile_template(self, space_id: str, template_id: str) -> None:
        """Delete a profile template (must be disabled first).

        Args:
            space_id: Space ID
            template_id: Template ID
        """
        self._make_request(
            method="DELETE", path=f"/v1/core/spaces/{space_id}/profile-templates/{template_id}"
        )

    @property
    def endpoint(self) -> str:
        """Get current endpoint."""
        if self._endpoint:
            return self._endpoint.rstrip("/")
        return get_memory_endpoint(
            self._auth_strategy.get_endpoint_type(), self.region_name
        ).rstrip("/")

    @property
    def region(self) -> str:
        """Get region."""
        return self.region_name

    @property
    def endpoint_type(self) -> str:
        """Get endpoint type."""
        return self._endpoint_type

    @property
    def enable_signing(self) -> bool:
        """Get whether signing is enabled."""
        return self._enable_signing

    def close(self) -> None:
        """Close the HTTP session and release resources.

        This method should be called when the service is no longer needed
        to properly release the underlying requests.Session resources.
        """
        if hasattr(self, "session") and self.session is not None:
            self.session.close()
            logger.info("MemoryHttpService session closed")
