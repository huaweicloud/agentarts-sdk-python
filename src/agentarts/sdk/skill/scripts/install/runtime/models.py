"""Standard-library data models embedded in remote install scripts."""

from __future__ import annotations

__all__ = ["MODELS_TEMPLATE"]

MODELS_TEMPLATE: str = r"""
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Generic, Optional, TypeVar


class AttemptInvalid(RuntimeError):
    pass


class AttemptNotFound(RuntimeError):
    pass


class ActionFailure(RuntimeError):
    pass


class ActionUncertain(RuntimeError):
    pass


class ActionState(str, Enum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    CANCELLING = "CANCELLING"
    DONE = "DONE"
    FAIL = "FAIL"
    CANCELLED = "CANCELLED"
    UNKNOWN = "UNKNOWN"


class ReadStatus(str, Enum):
    OK = "OK"
    MISSING = "MISSING"
    INVALID = "INVALID"
    UNREADABLE = "UNREADABLE"


T = TypeVar("T")


@dataclass(frozen=True)
class ReadResult(Generic[T]):
    status: ReadStatus
    value: Optional[T] = None
    error: Optional[str] = None

    @classmethod
    def ok(cls, value):
        return cls(ReadStatus.OK, value=value)

    @classmethod
    def missing(cls):
        return cls(ReadStatus.MISSING, error="file does not exist")

    @classmethod
    def invalid(cls, error):
        return cls(ReadStatus.INVALID, error=str(error))

    @classmethod
    def unreadable(cls, error):
        return cls(ReadStatus.UNREADABLE, error=str(error))


@dataclass(frozen=True)
class StatusRecord:
    state: str
    error: Optional[str] = None


@dataclass(frozen=True)
class CommitStatusRecord:
    install_id: str
    state: str
    error: Optional[str] = None

    @classmethod
    def from_mapping(cls, value):
        if not isinstance(value, dict):
            raise AttemptInvalid("commit status must be an object")
        return cls(
            install_id=_required_string(value, "install_id"),
            state=_required_string(value, "state"),
            error=_optional_string(value.get("error")),
        )

    def to_mapping(self):
        value = {"install_id": self.install_id, "state": self.state}
        if self.error:
            value["error"] = self.error
        return value


def _required_string(value, key):
    item = value.get(key)
    if not isinstance(item, str) or not item.strip():
        raise AttemptInvalid(f"{key} must be a non-empty string")
    return item


def _optional_string(value):
    if value is None:
        return None
    if not isinstance(value, str):
        raise AttemptInvalid("expected a string value")
    return value


def _string_tuple(value, key):
    if value is None:
        return ()
    if not isinstance(value, (list, tuple)):
        raise AttemptInvalid(f"{key} must be an array")
    return tuple(str(item) for item in value)


@dataclass(frozen=True)
class AttemptParams:
    install_id: str
    skill_id: str
    workspace_dir: str
    tmp_dir: str
    directory_path: str
    download_url: Optional[str] = None
    check_sum: Optional[str] = None
    check_sum_alg: str = "sha256"
    force: bool = False
    name: Optional[str] = None
    description: Optional[str] = None
    version: Optional[str] = None
    size_types: tuple = ()
    tags: tuple = ()
    timestamp: Optional[str] = None
    download_timeout: Optional[float] = None
    reason: Optional[str] = None

    @classmethod
    def from_mapping(cls, value):
        if not isinstance(value, dict):
            raise AttemptInvalid("attempt params must be an object")
        force = value.get("force", False)
        if not isinstance(force, bool):
            raise AttemptInvalid("force must be a boolean")
        download_timeout = value.get("download_timeout")
        if download_timeout is not None:
            try:
                download_timeout = float(download_timeout)
            except (TypeError, ValueError) as exc:
                raise AttemptInvalid("download_timeout must be numeric") from exc
        return cls(
            install_id=_required_string(value, "install_id"),
            skill_id=_required_string(value, "skill_id"),
            workspace_dir=_required_string(value, "workspace_dir"),
            tmp_dir=_required_string(value, "tmp_dir"),
            directory_path=_required_string(value, "directory_path"),
            download_url=_optional_string(value.get("download_url")),
            check_sum=_optional_string(value.get("check_sum")),
            check_sum_alg=str(value.get("check_sum_alg") or "sha256"),
            force=force,
            name=_optional_string(value.get("name")),
            description=_optional_string(value.get("description")),
            version=_optional_string(value.get("version")),
            size_types=_string_tuple(value.get("size_types"), "size_types"),
            tags=_string_tuple(value.get("tags"), "tags"),
            timestamp=_optional_string(value.get("timestamp")),
            download_timeout=download_timeout,
            reason=_optional_string(value.get("reason")),
        )

    def to_mapping(self):
        return {
            "install_id": self.install_id,
            "timestamp": self.timestamp or self.install_id,
            "skill_id": self.skill_id,
            "workspace_dir": self.workspace_dir,
            "tmp_dir": self.tmp_dir,
            "directory_path": self.directory_path,
            "download_url": self.download_url,
            "check_sum": self.check_sum,
            "check_sum_alg": self.check_sum_alg,
            "force": self.force,
            "name": self.name,
            "description": self.description,
            "version": self.version,
            "size_types": list(self.size_types),
            "tags": list(self.tags),
            "download_timeout": self.download_timeout,
            "reason": self.reason,
        }

    def meta_mapping(self):
        value = {
            "name": self.name,
            "description": self.description,
            "version": self.version,
            "download_url": self.download_url,
            "check_sum": self.check_sum,
            "check_sum_alg": self.check_sum_alg,
            "size_types": list(self.size_types),
            "tags": list(self.tags),
        }
        return {key: item for key, item in value.items() if item is not None}


@dataclass(frozen=True)
class ProcessMetadata:
    pid: int
    pgid: int
    process_start_token: Optional[str] = None
    boot_id: Optional[str] = None

    @classmethod
    def from_mapping(cls, value):
        if not isinstance(value, dict):
            raise AttemptInvalid("process metadata must be an object")
        try:
            pid = int(value["pid"])
            pgid = int(value["pgid"])
        except (KeyError, TypeError, ValueError) as exc:
            raise AttemptInvalid("invalid process pid or pgid") from exc
        return cls(
            pid=pid,
            pgid=pgid,
            process_start_token=_optional_string(value.get("process_start_token")),
            boot_id=_optional_string(value.get("boot_id")),
        )

    def to_mapping(self):
        return {
            "pid": self.pid,
            "pgid": self.pgid,
            "process_start_token": self.process_start_token,
            "boot_id": self.boot_id,
        }


class ProcessStatus(str, Enum):
    MATCHED = "MATCHED"
    NOT_RUNNING = "NOT_RUNNING"
    MISMATCHED = "MISMATCHED"
    UNKNOWN = "UNKNOWN"


@dataclass(frozen=True)
class ProcessInspection:
    status: ProcessStatus
    reason: Optional[str] = None

    def protocol_value(self):
        if self.status is ProcessStatus.MATCHED:
            return True
        if self.status in (ProcessStatus.NOT_RUNNING, ProcessStatus.MISMATCHED):
            return False
        return None


@dataclass
class DownloadProgress:
    downloaded_bytes: int = 0
    total_bytes: Optional[int] = None
    updated_at: Optional[str] = None
    error: Optional[str] = None
    completed_stages: list = field(default_factory=list)

    @classmethod
    def from_mapping(cls, value):
        if not isinstance(value, dict):
            raise AttemptInvalid("download progress must be an object")
        downloaded = _non_negative_int(value.get("downloaded_bytes", 0), "downloaded_bytes")
        total_value = value.get("total_bytes")
        total = (
            None
            if total_value is None
            else _non_negative_int(total_value, "total_bytes")
        )
        completed = value.get("completed_stages") or []
        if not isinstance(completed, list):
            raise AttemptInvalid("completed_stages must be an array")
        return cls(
            downloaded_bytes=downloaded,
            total_bytes=total,
            updated_at=_optional_string(value.get("updated_at")),
            error=_optional_string(value.get("error")),
            completed_stages=[str(item) for item in completed],
        )

    def to_mapping(self):
        return {
            "stage": "DOWNLOAD",
            "completed_stages": self.completed_stages,
            "downloaded_bytes": self.downloaded_bytes,
            "total_bytes": self.total_bytes,
            "updated_at": self.updated_at,
            "error": self.error,
        }


def _non_negative_int(value, key):
    if isinstance(value, bool):
        raise AttemptInvalid(f"{key} must be a non-negative integer")
    try:
        parsed = int(value)
    except (TypeError, ValueError) as exc:
        raise AttemptInvalid(f"{key} must be a non-negative integer") from exc
    if parsed < 0:
        raise AttemptInvalid(f"{key} must be a non-negative integer")
    return parsed


@dataclass(frozen=True)
class ArtifactObservation:
    exists: bool
    partial_exists: bool
    actual_size: int
    error: Optional[str] = None


@dataclass(frozen=True)
class DownloadObservation:
    status: ReadResult
    progress: ReadResult
    process_metadata: ReadResult
    process: ProcessInspection
    artifact: ArtifactObservation
    cancel_requested: bool
    attempt_age_seconds: float


@dataclass(frozen=True)
class CommitReceiptData:
    install_id: str
    skill_id: str
    directory_path: str
    committed_at: Optional[str] = None
    meta: dict = field(default_factory=dict)
    frontmatter: str = ""

    @classmethod
    def from_mapping(cls, value):
        if not isinstance(value, dict):
            raise AttemptInvalid("commit receipt must be an object")
        meta = value.get("meta")
        if meta is None:
            meta = {}
        if not isinstance(meta, dict):
            raise AttemptInvalid("commit receipt meta must be an object")
        frontmatter = value.get("frontmatter")
        if frontmatter is None:
            frontmatter = ""
        if not isinstance(frontmatter, str):
            raise AttemptInvalid("commit receipt frontmatter must be a string")
        return cls(
            install_id=_required_string(value, "install_id"),
            skill_id=_required_string(value, "skill_id"),
            directory_path=_required_string(value, "directory_path"),
            committed_at=_optional_string(value.get("committed_at")),
            meta=dict(meta),
            frontmatter=frontmatter,
        )

    def to_mapping(self):
        return {
            "install_id": self.install_id,
            "skill_id": self.skill_id,
            "directory_path": self.directory_path,
            "path": self.directory_path,
            "committed_at": self.committed_at,
            "frontmatter": self.frontmatter,
            "meta": dict(self.meta),
        }


@dataclass(frozen=True)
class CommitObservation:
    install_id: str
    expected_skill_id: str
    expected_directory_path: str
    receipt: ReadResult
    commit_status: ReadResult
    target_skill_md_exists: bool


@dataclass(frozen=True)
class ActionResult:
    install_id: str
    state: ActionState
    payload: dict = field(default_factory=dict)
    error: Optional[str] = None

    def to_protocol(self):
        value = {"install_id": self.install_id, "state": self.state.value}
        if self.payload:
            value["result"] = self.payload
        if self.error:
            value["error"] = self.error
        return value


@dataclass(frozen=True)
class DownloadStatusResult:
    install_id: str
    state: ActionState
    downloaded_bytes: int = 0
    total_bytes: Optional[int] = None
    percent: Optional[float] = None
    updated_at: Optional[str] = None
    directory_path: Optional[str] = None
    artifact_exists: bool = False
    process_matches: Optional[bool] = None
    cancel_requested: bool = False
    error: Optional[str] = None

    def to_protocol(self):
        return {
            "install_id": self.install_id,
            "state": self.state.value,
            "stage": "DOWNLOAD",
            "completed_stages": ["DOWNLOAD"] if self.state is ActionState.DONE else [],
            "downloaded_bytes": self.downloaded_bytes,
            "total_bytes": self.total_bytes,
            "percent": self.percent,
            "updated_at": self.updated_at,
            "directory_path": self.directory_path,
            "error": self.error,
            "artifact_exists": self.artifact_exists,
            "process_matches": self.process_matches,
            "cancel_requested": self.cancel_requested,
        }


@dataclass(frozen=True)
class AttemptContext:
    request: AttemptParams
    store: Any
    cancellation: Any
"""
