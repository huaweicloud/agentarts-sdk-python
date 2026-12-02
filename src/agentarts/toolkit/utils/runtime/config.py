"""
AgentArts Configuration Models

This module defines configuration models for the AgentArts toolkit.
All models use Pydantic for validation and serialization.
"""

import platform as platform_module
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field, model_serializer


class NetworkProtocol(str, Enum):
    """Network protocol."""

    HTTP = "HTTP"
    MCP = "MCP"
    WEBSOCKET = "WEBSOCKET"


class UrlMatchType(str, Enum):
    """URL match type for invoke configuration."""

    ACCURATE_MATCH = "ACCURATE_MATCH"
    PREFIX_MATCH = "PREFIX_MATCH"


class ArchType(str, Enum):
    """Architecture type."""

    ARM64 = "arm64"
    X86_64 = "x86_64"


def detect_arch() -> ArchType:
    """
    Detect the current machine architecture.

    Returns:
        ArchType: Architecture type (arm64 or x86_64)
    """
    machine = platform_module.machine().lower()
    if machine in ("aarch64", "arm64"):
        return ArchType.ARM64
    if machine in ("x86_64", "amd64"):
        return ArchType.X86_64
    # Unknown architecture: default to arm64 — the AgentArts backend is
    # predominantly arm, so an unrecognised machine is more likely to target
    # arm than x86.
    return ArchType.ARM64


class AuthType(str, Enum):
    """Authentication type."""

    IAM = "IAM"
    API_KEY = "API_KEY"
    CUSTOM_JWT = "CUSTOM_JWT"


class BaseConfig(BaseModel):
    """Base configuration with region and environment."""

    name: str | None = Field(
        default=None,
        description="Name of the AgentArts runtime",
    )
    entrypoint: str | None = Field(
        default=None,
        description="Entrypoint of the AgentArts runtime",
    )
    dependency_file: str | None = Field(
        default=None,
        description="Path to dependency file (e.g., requirements.txt, pyproject.toml, pom.xml)",
    )
    region: str | None = Field(
        default=None,
        description="Huawei Cloud region",
    )
    platform: str = Field(
        default="linux/arm64",
        description="Platform of the AgentArts runtime",
    )
    language: str = Field(
        default="python3",
        description="Language of the AgentArts runtime",
    )
    container_runtime: str = Field(
        default="docker",
        description="Container runtime of the AgentArts runtime",
    )
    base_image: str = Field(
        default="python:3.10-slim",
        description="Base image of the AgentArts runtime",
    )

    model_config = {
        "use_enum_values": True,
        "extra": "allow",
    }


class SWRConfig(BaseModel):
    """Huawei Cloud SWR (SoftWare Repository) configuration."""

    organization_auto_create: bool = Field(
        default=False,
        description="Whether to automatically create the SWR organization if it doesn't exist",
    )
    organization: str | None = Field(
        default=None,
        description="SWR organization name",
    )
    repository_auto_create: bool = Field(
        default=False,
        description="Whether to automatically create the SWR repository if it doesn't exist",
    )
    repository: str | None = Field(
        default=None,
        description="SWR repository name",
    )

    model_config = {
        "extra": "allow",
    }


class FileTransferConfig(BaseModel):
    """File transfer configuration."""

    enabled: bool = Field(
        default=False,
        description="Whether to enable file upload/download functionality",
    )

    model_config = {
        "extra": "allow",
    }


class InvokeConfig(BaseModel):
    """Invoke configuration."""

    protocol: NetworkProtocol = Field(
        default=NetworkProtocol.HTTP,
        description="Server protocol for deployment, either HTTP, MCP or WEBSOCKET",
    )
    port: int = Field(
        default=8080,
        ge=1,
        le=65535,
        description="Port number of the server",
    )
    file_transfer_config: FileTransferConfig | None = Field(
        default=None,
        description="File transfer configuration for upload/download functionality",
    )
    url_match_type: UrlMatchType = Field(
        default=UrlMatchType.ACCURATE_MATCH,
        description="URL match type: ACCURATE_MATCH for absolute path matching, PREFIX_MATCH for prefix matching",
    )

    model_config = {
        "use_enum_values": True,
        "extra": "allow",
    }


class VpcConfig(BaseModel):
    """VPC configuration."""

    vpc_id: str | None = Field(
        default=None,
        description="VPC ID",
    )
    subnet_id: str | None = Field(
        default=None,
        description="Subnet ID",
    )
    security_group_id: list[str] | None = Field(
        default_factory=list,
        description="Security group IDs",
    )

    model_config = {
        "extra": "allow",
    }

    def to_dict(self) -> dict[str, Any]:
        """Convert configuration to dictionary."""
        data = self.model_dump(mode="json", exclude_none=True)
        return {k: v for k, v in data.items() if v not in ([], {})}


class SfsTurboConfig(BaseModel):
    """SFS Turbo storage configuration."""

    sfs_turbo_id: str | None = Field(
        default=None,
        pattern=r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$",
        description="SFS Turbo ID (UUID format, required when storage_config is set)",
    )
    sfs_path: str | None = Field(
        default=None,
        description="SFS Turbo shared path inside the file system",
    )
    mount_path: str | None = Field(
        default=None,
        description="Container mount path (required when storage_config is set)",
    )
    read_only: bool | None = Field(
        default=None,
        description="Whether to mount the share read-only",
    )

    model_config = {
        "extra": "allow",
    }

    def to_dict(self) -> dict[str, Any]:
        """Convert configuration to dictionary."""
        data = self.model_dump(mode="json", exclude_none=True)
        return {k: v for k, v in data.items() if v not in ([], {})}


class SessionStorageConfig(BaseModel):
    """Session storage configuration."""

    mount_path: str | None = Field(
        default=None,
        description="Session storage mount path in the container",
    )

    model_config = {
        "extra": "allow",
    }

    def to_dict(self) -> dict[str, Any]:
        """Convert configuration to dictionary."""
        data = self.model_dump(mode="json", exclude_none=True)
        return {k: v for k, v in data.items() if v not in ([], {})}


class StorageConfig(BaseModel):
    """Storage configuration for the runtime."""

    sfs_turbo: SfsTurboConfig | None = Field(
        default_factory=SfsTurboConfig,
        description="SFS Turbo storage configuration",
    )
    session_storage: SessionStorageConfig | None = Field(
        default_factory=SessionStorageConfig,
        description="Session storage configuration",
    )

    model_config = {
        "extra": "allow",
    }

    def to_dict(self) -> dict[str, Any]:
        """Convert configuration to dictionary.

        The API expects ``sfs_turbo`` as an **array** of config objects
        (not a single object). This method wraps the single config object
        in a list. Returns ``{}`` when nothing is configured.
        """
        result: dict[str, Any] = {}
        st = self.sfs_turbo
        if st is not None and st.sfs_turbo_id:
            item = st.to_dict()
            if item:
                result["sfs_turbo"] = [item]
        if self.session_storage is not None:
            ss = self.session_storage.to_dict()
            if ss:
                result["session_storage"] = ss
        return result


class LifecycleConfig(BaseModel):
    """Lifecycle limits for runtime sessions."""

    idle_session_timeout_sec: int | None = Field(
        default=None,
        ge=60,
        le=604800,
        description="Idle session timeout in seconds (60-604800)",
    )
    max_alive_time_sec: int | None = Field(
        default=None,
        ge=60,
        le=604800,
        description="Maximum session lifetime in seconds (60-604800)",
    )

    model_config = {
        "extra": "allow",
    }

    def to_dict(self) -> dict[str, Any]:
        """Convert configuration to an API-ready dictionary."""
        return self.model_dump(mode="json", exclude_none=True)


class NetworkConfig(BaseModel):
    """Network endpoint configuration."""

    network_mode: str = Field(
        default="PUBLIC",
        description="Network mode, e.g., 'VPC' or 'PUBLIC'",
    )
    vpc_config: VpcConfig | None = Field(
        default_factory=VpcConfig,
        description="VPC configuration details",
    )

    model_config = {
        "extra": "allow",
    }

    @model_serializer(mode="wrap")
    def _serialize_without_empty_vpc_config(self, handler: Any) -> dict[str, Any]:
        """Drop an unconfigured vpc_config from every serialization.

        The default public config carries a placeholder vpc_config whose
        vpc_id/subnet_id are unset; sending it makes the control plane reject
        agent creation. Only a VPC endpoint that names both ids keeps the
        block, and empty lists/objects inside it are dropped too.
        """
        data = handler(self)
        vpc = data.pop("vpc_config", None)
        if vpc is not None:
            vpc = {k: v for k, v in vpc.items() if v not in (None, [], {})}
            if vpc.get("vpc_id") and vpc.get("subnet_id"):
                data["vpc_config"] = vpc
        return dict(data)

    def to_dict(self) -> dict[str, Any]:
        """Convert configuration to dictionary."""
        data = self.model_dump(mode="json", exclude_none=True)
        return {k: v for k, v in data.items() if v not in ([], {})}


class APIKeyPair(BaseModel):
    """API key pair configuration."""

    api_key: str | None = Field(
        default=None,
        description="API key",
    )
    api_key_name: str | None = Field(
        default=None,
        description="API key name",
    )

    model_config = {
        "extra": "allow",
    }

    def to_dict(self) -> dict[str, Any]:
        """Convert configuration to dictionary."""
        data = self.model_dump(mode="json", exclude_none=True)
        return {k: v for k, v in data.items() if v not in ([], {})}


class APIKeyAuthConfig(BaseModel):
    """API key authentication configuration."""

    api_keys: list[APIKeyPair] | None = Field(
        default_factory=list,
        description="API keys for authentication",
    )

    model_config = {
        "extra": "allow",
    }


class CustomJWTAuthConfig(BaseModel):
    """Custom JWT authentication configuration."""

    discovery_url: str | None = Field(
        default=None,
        description="Discovery URL for JWT authentication",
    )
    allowed_audience: list[str] | None = Field(
        default_factory=list,
        description="Allowed audiences for JWT authentication",
    )
    allowed_clients: list[str] | None = Field(
        default_factory=list,
        description="Allowed clients for JWT authentication",
    )
    allowed_scopes: list[str] | None = Field(
        default_factory=list,
        description="Allowed scopes for JWT authentication",
    )

    model_config = {
        "extra": "allow",
    }

    def is_empty(self) -> bool:
        """Check if all fields are empty (default values)."""
        return (
            self.discovery_url is None
            and not self.allowed_audience
            and not self.allowed_clients
            and not self.allowed_scopes
        )

    def to_dict(self) -> dict[str, Any]:
        """Convert configuration to dictionary, excluding empty values."""
        if self.is_empty():
            return {}
        data = self.model_dump(mode="json", exclude_none=True)
        return {k: v for k, v in data.items() if v not in ([], {})}


class AuthConfig(BaseModel):
    """Authentication configuration."""

    custom_jwt: CustomJWTAuthConfig | None = Field(
        default_factory=CustomJWTAuthConfig,
        description="Custom JWT authentication configuration",
    )
    key_auth: APIKeyAuthConfig | None = Field(
        default_factory=APIKeyAuthConfig,
        description="API key authentication configuration",
    )

    model_config = {
        "extra": "allow",
    }

    def is_empty(self) -> bool:
        """Check if all fields are empty."""
        custom_jwt_empty = self.custom_jwt is None or self.custom_jwt.is_empty()
        key_auth_empty = self.key_auth is None or not (self.key_auth.api_keys or [])
        return custom_jwt_empty and key_auth_empty

    def to_dict(self) -> dict[str, Any]:
        """Convert configuration to dictionary, excluding empty values."""
        result = {}
        if self.custom_jwt and not self.custom_jwt.is_empty():
            jwt_dict = self.custom_jwt.to_dict()
            if jwt_dict:
                result["custom_jwt"] = jwt_dict
        if self.key_auth and self.key_auth.api_keys:
            keys = [k.to_dict() for k in self.key_auth.api_keys if k.to_dict()]
            if keys:
                result["key_auth"] = {"api_keys": keys}
        return result


class InboundIdentityConfig(BaseModel):
    """Inbound identity configuration."""

    authorizer_type: AuthType = Field(
        default=AuthType.IAM,
        description="Authentication type",
    )
    authorizer_configuration: AuthConfig | None = Field(
        default=None,
        description="Authorizer configuration",
    )

    model_config = {
        "use_enum_values": True,
        "extra": "allow",
    }

    def to_dict(self) -> dict[str, Any]:
        """Convert configuration to dictionary."""
        result = {"authorizer_type": self.authorizer_type}
        if self.authorizer_configuration and not self.authorizer_configuration.is_empty():
            auth_dict = self.authorizer_configuration.to_dict()
            if auth_dict:
                result["authorizer_configuration"] = auth_dict
        return result


class ArtifactSourceConfig(BaseModel):
    """Artifact source configuration."""

    url: str | None = Field(
        default=None,
        description="URL of the artifact source",
    )
    swr_instance_id: str | None = Field(
        default=None,
        pattern=r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$",
        description="SWR instance ID (UUID format, optional)",
    )
    commands: list[str] | None = Field(
        default_factory=list,
        description="Commands to run when the artifact is deployed",
    )

    model_config = {
        "extra": "allow",
    }

    def to_dict(self) -> dict[str, Any]:
        """Convert configuration to dictionary."""
        return self.model_dump(mode="json", exclude_none=True)


class KeyValuePair(BaseModel):
    """Key-value pair configuration."""

    key: str = Field(
        description="Key",
    )
    value: str | None = Field(
        default=None,
        description="Value",
    )

    model_config = {
        "extra": "allow",
    }


class TracingConfig(BaseModel):
    """Tracing configuration for observability."""

    enabled: bool = Field(
        default=False,
        description="Whether tracing is enabled",
    )

    model_config = {
        "extra": "allow",
    }


class MetricsConfig(BaseModel):
    """Metrics configuration for observability."""

    enabled: bool = Field(
        default=False,
        description="Whether metrics collection is enabled",
    )

    model_config = {
        "extra": "allow",
    }


class LoggingConfig(BaseModel):
    """Logging configuration for observability."""

    enabled: bool = Field(
        default=False,
        description="Whether logging is enabled",
    )

    model_config = {
        "extra": "allow",
    }


class ObservabilityConfig(BaseModel):
    """Observability configuration."""

    tracing: TracingConfig = Field(
        default_factory=TracingConfig,
        description="Tracing configuration",
    )
    metrics: MetricsConfig = Field(
        default_factory=MetricsConfig,
        description="Metrics configuration",
    )
    logs: LoggingConfig = Field(
        default_factory=LoggingConfig,
        description="Logging configuration",
    )

    model_config = {
        "extra": "allow",
    }

    def to_dict(self) -> dict[str, Any]:
        """Convert configuration to dictionary."""
        return self.model_dump(mode="json", exclude_none=True)


class AgentArtsRuntimeConfig(BaseModel):
    """Runtime configuration for AgentArts."""

    agent_id: str | None = Field(
        default=None,
        description="Agent ID",
    )
    agent_gateway_id: str | None = Field(
        default=None,
        description="Agent gateway ID",
    )
    arch: ArchType = Field(
        default=ArchType.ARM64,
        description="Architecture type: arm64 or x86_64. Defaults to arm64 "
        "(the AgentArts backend is predominantly arm).",
    )
    execution_agency_name: str | None = Field(
        default=None,
        description="Execution agency name",
    )
    enable_restricted_credentials : bool = Field(
        default=False,
        description="Credential anti-theft switch. When True, runtime credentials are "
                    "bound to the current VPC and rejected outside it. Only supported "
                    "in private(VPC) network mode.Defaults to False.",
    )
    identity_configuration: InboundIdentityConfig | None = Field(
        default_factory=InboundIdentityConfig,
        description="Identity configuration",
    )
    network_config: NetworkConfig | None = Field(
        default_factory=NetworkConfig,
        description="Network configuration",
    )
    invoke_config: InvokeConfig | None = Field(
        default_factory=InvokeConfig,
        description="Invoke configuration",
    )
    observability: ObservabilityConfig | None = Field(
        default_factory=ObservabilityConfig,
        description="Observability configuration",
    )
    artifact_source: ArtifactSourceConfig | None = Field(
        default_factory=ArtifactSourceConfig,
        description="Artifact source configuration",
    )
    storage_config: StorageConfig | None = Field(
        default_factory=StorageConfig,
        description="Storage configuration",
    )
    lifecycle_config: LifecycleConfig | None = Field(
        default_factory=LifecycleConfig,
        description="Runtime lifecycle configuration",
    )
    environment_variables: list[KeyValuePair] | None = Field(
        default_factory=list,
        description="Environment variables configuration",
    )
    tags: list[KeyValuePair] | None = Field(
        default_factory=list,
        description="Tags configuration",
    )

    model_config = {
        "extra": "allow",
    }


class AgentArtsConfig(BaseModel):
    """
    Main configuration for AgentArts toolkit.

    This is the top-level configuration that aggregates all sub-configurations.
    """

    base: BaseConfig = Field(
        default_factory=BaseConfig,
        description="Base configuration",
    )
    swr_config: SWRConfig = Field(
        default_factory=SWRConfig,
        description="SWR configuration",
    )
    runtime: AgentArtsRuntimeConfig = Field(
        default_factory=AgentArtsRuntimeConfig,
        description="Runtime configuration",
    )

    model_config = {
        "extra": "allow",
    }

    @classmethod
    def from_yaml(cls, path: str) -> "AgentArtsConfig":
        """Load configuration from YAML file."""
        import yaml

        with open(path, encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
        return cls.model_validate(data)

    def to_yaml(self, path: str) -> None:
        """Save configuration to YAML file with ordered fields."""
        import yaml

        def order_dict(d: dict[str, Any], key_order: list[str]) -> dict[str, Any]:
            """Reorder dictionary keys with specified order."""
            ordered = {}
            for key in key_order:
                if key in d:
                    ordered[key] = d[key]
            for key in d:
                if key not in ordered:
                    ordered[key] = d[key]
            return ordered

        data = self.model_dump(mode="json")

        ordered_data = order_dict(data, ["default_agent", "agents"])

        if "agents" in ordered_data:
            ordered_agents = {}
            for agent_name, agent_config in ordered_data["agents"].items():
                ordered_agents[agent_name] = order_dict(
                    agent_config, ["base", "swr_config", "runtime"]
                )
                if "base" in ordered_agents[agent_name]:
                    ordered_agents[agent_name]["base"] = order_dict(
                        ordered_agents[agent_name]["base"],
                        ["name", "entrypoint", "dependency_file", "region", "platform", "language", "base_image"]
                    )
                if "runtime" in ordered_agents[agent_name]:
                    ordered_agents[agent_name]["runtime"] = order_dict(
                        ordered_agents[agent_name]["runtime"],
                        ["arch", "agent_gateway_id", "agent_id", "execution_agency_name", "enable_restricted_credentials", "invoke_config", "network_config", "identity_configuration", "observability", "artifact_source", "storage_config", "lifecycle_config", "environment_variables", "tags"]
                    )
            ordered_data["agents"] = ordered_agents

        with open(path, "w", encoding="utf-8") as f:
            yaml.dump(ordered_data, f, default_flow_style=False, allow_unicode=True, sort_keys=False)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "AgentArtsConfig":
        """Create configuration from dictionary."""
        return cls.model_validate(data)

    def to_dict(self) -> dict[str, Any]:
        """Convert configuration to dictionary."""
        return self.model_dump(mode="json")


class AgentArtsConfigList(BaseModel):
    """
    Configuration list for multiple AgentArts runtimes.

    This is used to manage multiple agent configurations in a single file.
    """

    default_agent: str | None = Field(
        default=None,
        description="Default AgentArts runtime name for toolkit operations",
    )
    agents: dict[str, AgentArtsConfig] = Field(
        default_factory=dict,
        description="Dictionary of AgentArts runtime configurations",
    )

    model_config = {
        "extra": "allow",
    }

    @classmethod
    def from_yaml(cls, path: str) -> "AgentArtsConfigList":
        """Load configuration from YAML file."""
        import yaml

        with open(path, encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
        return cls.model_validate(data)

    def to_yaml(self, path: str) -> None:
        """Save configuration to YAML file with ordered fields."""
        import yaml

        def order_dict(d: dict[str, Any], key_order: list[str]) -> dict[str, Any]:
            """Reorder dictionary keys with specified order."""
            ordered = {}
            for key in key_order:
                if key in d:
                    ordered[key] = d[key]
            for key in d:
                if key not in ordered:
                    ordered[key] = d[key]
            return ordered

        data = self.model_dump(mode="json")

        ordered_data = order_dict(data, ["default_agent", "agents"])

        if "agents" in ordered_data:
            ordered_agents = {}
            for agent_name, agent_config in ordered_data["agents"].items():
                ordered_agents[agent_name] = order_dict(
                    agent_config, ["base", "swr_config", "runtime"]
                )
                if "base" in ordered_agents[agent_name]:
                    ordered_agents[agent_name]["base"] = order_dict(
                        ordered_agents[agent_name]["base"],
                        ["name", "entrypoint", "dependency_file", "region", "platform", "language", "base_image"]
                    )
                if "runtime" in ordered_agents[agent_name]:
                    ordered_agents[agent_name]["runtime"] = order_dict(
                        ordered_agents[agent_name]["runtime"],
                        ["arch", "agent_gateway_id", "agent_id", "execution_agency_name", "enable_restricted_credentials", "invoke_config", "network_config", "identity_configuration", "observability", "artifact_source", "storage_config", "lifecycle_config", "environment_variables", "tags"]
                    )
            ordered_data["agents"] = ordered_agents

        with open(path, "w", encoding="utf-8") as f:
            yaml.dump(ordered_data, f, default_flow_style=False, allow_unicode=True, sort_keys=False)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "AgentArtsConfigList":
        """Create configuration from dictionary."""
        return cls.model_validate(data)

    def to_dict(self) -> dict[str, Any]:
        """Convert configuration to dictionary."""
        return self.model_dump(mode="json")

    def get_agent(self, name: str | None = None) -> AgentArtsConfig | None:
        """
        Get agent configuration by name.

        Args:
            name: Agent name. If None, returns the default agent.

        Returns:
            AgentArtsConfig if found, None otherwise.
        """
        if name is None:
            name = self.default_agent
        if name is None:
            return None
        return self.agents.get(name)

    def add_agent(self, name: str, config: AgentArtsConfig) -> None:
        """
        Add an agent configuration.

        Args:
            name: Agent name.
            config: Agent configuration.
        """
        self.agents[name] = config
        if self.default_agent is None:
            self.default_agent = name

    def remove_agent(self, name: str) -> bool:
        """
        Remove an agent configuration.

        Args:
            name: Agent name.

        Returns:
            True if removed, False if not found.
        """
        if name in self.agents:
            del self.agents[name]
            if self.default_agent == name:
                self.default_agent = next(iter(self.agents), None)
            return True
        return False

    def list_agents(self) -> list[str]:
        """
        List all agent names.

        Returns:
            List of agent names.
        """
        return list(self.agents.keys())
