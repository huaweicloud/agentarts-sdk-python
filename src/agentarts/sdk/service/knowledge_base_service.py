"""HTTP client service for Huawei Cloud Knowledge Base API interactions.

This module provides a service class for interacting with the Knowledge Base
control plane API (AgentArts) using requests and AK/SK (IAM) authentication.

Currently open endpoints:
    - GET  /v1/core/knowledge-bases/{knowledge_base_id}/chunks
    - GET  /v1/core/knowledge-bases/{knowledge_base_id}/chunks/{chunk_id}
    - POST /v1/core/knowledge-bases/{knowledge_base_id}/search
"""

import logging
import os
from typing import Any

import requests

from agentarts.sdk.utils.constant import get_knowledge_base_endpoint, get_region
from agentarts.sdk.utils.user_agent import build_user_agent

from .http_client import APIException
from .memory_service import ControlPlaneAuthenticationStrategy

logger = logging.getLogger(__name__)


class KnowledgeBaseAPIException(APIException):
    """Custom exception for Knowledge Base API errors.

    Classification convention (aligned with MemoryAPIException):
    - Network error: status_code=0, error_code="NETWORK_ERROR" (no server response).
    - Parse error: actual HTTP status code, error_code="PARSE_ERROR"
      (2xx but response body is not valid JSON).
    - Server error: actual HTTP status code with error_code/error_msg from body.
    """

    @property
    def is_network_error(self) -> bool:
        """True when the request never received a server response."""
        return self.status_code == 0 and self.error_code == "NETWORK_ERROR"

    @property
    def retryable(self) -> bool:
        """Whether retry is recommended: network errors, 429 throttling, 5xx."""
        return self.is_network_error or self.status_code in (429, 500, 502, 503, 504)


class KnowledgeBaseHttpService:
    """HTTP client for Knowledge Base control plane operations with AK/SK authentication.

    All Knowledge Base APIs are control plane APIs authenticated via IAM
    (AK/SK signing, SDK-HMAC-SHA256). Credentials are loaded from
    HUAWEICLOUD_SDK_AK / HUAWEICLOUD_SDK_SK environment variables.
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
        """Initialize Knowledge Base HTTP service.

        Args:
            region_name: Huawei Cloud region name, auto-detected from environment if not provided
            endpoint: Custom endpoint URL (for development/testing)
            timeout: Request timeout in seconds
            verify_ssl: SSL verification setting.
                - True: Verify SSL certificates using system CA bundle (default)
                - False: Skip SSL verification (not recommended for production)
                - str: Path to custom CA certificate file

            sign_mode: Signing mode, "v11" (V11-HMAC-SHA256 derived signing,
                default; required by the Knowledge Base APIG) or "sdk"
                (SDK-HMAC-SHA256, explicit opt-out for gateways that accept it).
                Falls back to KB_SIGN_MODE environment variable, then "v11".
            derived_service: Service name in the V11 credential scope (default "apic")
        Raises:
            ValueError: If required AK/SK credentials are not available
        """
        self.region_name = region_name or get_region()
        self._endpoint = endpoint
        self.timeout = timeout
        self.verify_ssl = verify_ssl

        self.session = requests.Session()
        original_ua = self.session.headers.get("User-Agent", "")
        self.session.headers["User-Agent"] = build_user_agent(original_ua)

        self._auth_strategy = ControlPlaneAuthenticationStrategy()
        self._auth_strategy.setup_credentials(self.region_name)
        self.credentials = self._auth_strategy.credentials

        self._sign_mode = sign_mode or os.getenv("KB_SIGN_MODE", "v11")
        if self._sign_mode not in ("sdk", "v11"):
            raise ValueError(f"Unsupported sign_mode: {self._sign_mode} (expected 'sdk' or 'v11')")
        self._derived_service = derived_service
        self._v11_signer: Any = None
        if self._sign_mode == "v11":
            from huaweicloudsdkcore.signer.signer import DerivationAKSKSigner

            self._v11_signer = DerivationAKSKSigner(self.credentials)
        self._auth_strategy.setup_session_hooks(self.session)

    def _get_headers(self) -> dict[str, str]:
        """Get default headers for API requests."""
        return self._auth_strategy.get_headers()

    def _get_base_url(self) -> str:
        """Get control plane base URL."""
        if self._endpoint:
            return self._endpoint.rstrip("/")
        return get_knowledge_base_endpoint(self.region_name)

    def _make_request(
        self,
        method: str,
        path: str,
        params: dict[str, Any] | None = None,
        data: dict[str, Any] | None = None,
    ) -> Any:
        """Make a signed HTTP request to the Knowledge Base API.

        Args:
            method: HTTP method
            path: API path
            params: Query parameters
            data: Request body (JSON)

        Returns:
            API response data

        Raises:
            KnowledgeBaseAPIException: If API request fails
        """
        import json

        url = f"{self._get_base_url()}{path}"
        final_headers = self._get_headers()

        body_bytes = None
        if data is not None:
            body_bytes = json.dumps(data).encode("utf-8")

        if self._sign_mode == "v11":
            # V11-HMAC-SHA256 derived signing for beta APIG (control plane,
            # canonical query included). Do NOT use utils/signer_v11.py here:
            # that data-plane variant signs an empty canonical query.
            from urllib.parse import parse_qsl, urlparse

            from huaweicloudsdkcore.sdk_request import SdkRequest

            u = urlparse(url)
            qp = list(parse_qsl(u.query)) + (list(params.items()) if params else [])
            req = SdkRequest(
                method=method,
                host=u.netloc,
                resource_path=u.path,
                query_params=qp,
                header_params=dict(final_headers),
                body=body_bytes,
            )
            signed = self._v11_signer.sign(req, self._derived_service, self.region_name)
            final_headers = dict(signed.header_params)
            # Canonical query is already part of signed.uri; avoid duplication.
            url = f"{u.scheme}://{u.netloc}{signed.uri}"
            params = None
        else:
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
                data=body_bytes,
                headers=final_headers,
                verify=self.verify_ssl,
                timeout=self.timeout,
            )

            if response.status_code in {200, 201}:
                if response.headers.get("content-type", "").startswith("application/json"):
                    try:
                        return response.json()
                    except ValueError as e:
                        raise KnowledgeBaseAPIException(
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

            raise KnowledgeBaseAPIException(
                status_code=response.status_code,
                error_code=error_code,
                error_msg=error_msg,
            )

        except Exception as e:
            if isinstance(e, KnowledgeBaseAPIException):
                raise
            logger.warning(f"Network request failed: {e}")
            raise KnowledgeBaseAPIException(
                status_code=0,
                error_code="NETWORK_ERROR",
                error_msg=str(e),
            ) from e

    def list_chunks(
        self,
        knowledge_base_id: str,
        doc_id: str | None = None,
        chunk_text: str | None = None,
        chunk_title: str | None = None,
        chunk_id: str | None = None,
        offset: int = 0,
        limit: int = 10,
    ) -> dict[str, Any]:
        """List document chunks of a knowledge base (GET /chunks)."""
        params: dict[str, Any] = {"offset": offset, "limit": limit}
        if doc_id is not None:
            params["doc_id"] = doc_id
        if chunk_text is not None:
            params["chunk_text"] = chunk_text
        if chunk_title is not None:
            params["chunk_title"] = chunk_title
        if chunk_id is not None:
            params["chunk_id"] = chunk_id
        result: dict[str, Any] = self._make_request(
            "GET", f"/v1/core/knowledge-bases/{knowledge_base_id}/chunks", params=params
        )
        return result

    def get_chunk(self, knowledge_base_id: str, chunk_id: str) -> dict[str, Any]:
        """Get chunk details (GET /chunks/{chunk_id})."""
        result: dict[str, Any] = self._make_request(
            "GET", f"/v1/core/knowledge-bases/{knowledge_base_id}/chunks/{chunk_id}"
        )
        return result

    def search(self, knowledge_base_id: str, data: dict[str, Any]) -> dict[str, Any]:
        """Search a knowledge base (POST /search)."""
        result: dict[str, Any] = self._make_request(
            "POST", f"/v1/core/knowledge-bases/{knowledge_base_id}/search", data=data
        )
        return result

    @property
    def endpoint(self) -> str:
        """Current base endpoint URL."""
        return self._get_base_url()

    @property
    def region(self) -> str:
        """Current region name."""
        return self.region_name

    def close(self) -> None:
        """Close the underlying HTTP session."""
        self.session.close()
