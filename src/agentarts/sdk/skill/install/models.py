from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from typing import TYPE_CHECKING, Any

from pydantic import Field

from agentarts.sdk.skill.models import SkillBaseModel, SkillMetaData

if TYPE_CHECKING:
    from agentarts.sdk.skill.install.install_policy import Deadline


class InstallState(str, Enum):
    """Lifecycle state of an SDK-controlled install run."""

    PENDING = "PENDING"
    RUNNING = "RUNNING"
    CANCELLING = "CANCELLING"
    DONE = "DONE"
    FAIL = "FAIL"
    CANCELLED = "CANCELLED"
    UNKNOWN = "UNKNOWN"


class InstallCancelReason(str, Enum):
    USER = "USER"
    TIMEOUT = "TIMEOUT"


class InstallStage(str, Enum):
    """Stages confirmed by the SDK-controlled installation workflow."""

    DOWNLOAD = "DOWNLOAD"
    VERIFY = "VERIFY"
    EXTRACT = "EXTRACT"
    COMMIT = "COMMIT"


class InstallProgress(SkillBaseModel):
    """Immutable-by-copy snapshot of one SDK-controlled install run."""

    state: InstallState
    stage: InstallStage | None = None
    completed_stages: list[InstallStage] = Field(default_factory=list)
    downloaded_bytes: int = Field(default=0, ge=0)
    total_bytes: int | None = Field(default=None, ge=0)
    percent: float | None = Field(default=None, ge=0, le=100)
    reason: InstallCancelReason | None = None
    updated_at: datetime | None = None
    directory_path: str | None = None
    error: str | None = None


class ActionResult(SkillBaseModel):
    """Normalized result of one remote installation action."""

    state: InstallState
    payload: dict[str, Any] = Field(default_factory=dict)
    error: str | None = None


class DownloadStatus(SkillBaseModel):
    """Validated downloader status returned through InstallGateway."""

    state: InstallState
    downloaded_bytes: int = Field(default=0, ge=0)
    total_bytes: int | None = Field(default=None, ge=0)
    percent: float | None = Field(default=None, ge=0, le=100)
    updated_at: datetime | None = None
    directory_path: str | None = None
    error: str | None = None
    artifact_exists: bool = False
    process_matches: bool | None = None
    cancel_requested: bool = False


class CommitReceipt(SkillBaseModel):
    """Commit identity and metadata confirmed by the remote attempt."""

    install_id: str = Field(min_length=1)
    skill_id: str = Field(min_length=1)
    directory_path: str = Field(min_length=1)
    committed_at: datetime | None = None
    meta: dict[str, Any] = Field(default_factory=dict)
    frontmatter: str = ""


@dataclass(frozen=True)
class InstallContext:
    """Typed inputs shared by the install workflow and its policies."""

    session_id: str
    install_id: str
    workspace_dir: str
    directory_path: str
    params: dict[str, Any]
    meta: SkillMetaData
    step_timeout: int
    deadline: Deadline
