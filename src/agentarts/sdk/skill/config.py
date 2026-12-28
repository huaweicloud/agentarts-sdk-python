from __future__ import annotations

import threading

from pydantic import Field, field_validator

from agentarts.sdk.skill.common import validate_file_path
from agentarts.sdk.skill.models import (
    SkillBaseModel,
    SkillEntry,
    SkillMetaData,
)

#: Default values for SkillConfig.workspace_dir / tmp_dir (sandbox-internal
#: directories, not local SDK directories)
DEFAULT_WORKSPACE_DIR: str = "/tmp/agentarts/skills"
DEFAULT_TMP_DIR: str = "/tmp"


class SkillConfig(SkillBaseModel):
    """
    SDK configuration of a single skill management unit (sec. 2.2; serialized
    form under the sessions key of skill_config.json).

    A skill management unit is uniquely identified by (session_id,
    workspace_dir); workspace_dir is both part of the unit key and a field of
    SkillConfig (used as the remote script directory parameter).
    Validation is co-located with the model definition:
    - max_results in [1, 100000] (Field ge/le constraints)
    - workspace_dir / tmp_dir are safe absolute paths (validate_file_path)
    Construction validates immediately; out-of-range/invalid values raise
    SkillValidationError(400) instead of being silently backfilled.
    set_config replaces the whole unit config keyed by (session_id,
    workspace_dir) without incremental merging; get_config for an
    unregistered unit constructs validated defaults for the requested
    workspace_dir. Serialization goes through model_dump() / model_validate().
    """

    workspace_dir: str = DEFAULT_WORKSPACE_DIR
    tmp_dir: str = DEFAULT_TMP_DIR
    include_orphan_skills: bool = False
    max_results: int = Field(default=20000, ge=1, le=100_000)
    items: list[SkillEntry] = Field(default_factory=list)

    @field_validator("workspace_dir", "tmp_dir")
    @classmethod
    def check_sandbox_dir(cls, value: str) -> str:
        return validate_file_path(value)


#: Default config constant: get_config for an unregistered unit returns its
#: model_copy(deep=True); must not be modified in place
DEFAULT_SKILL_CONFIG = SkillConfig()


def is_unset(value: object) -> bool:
    """'Unset' test for meta fields: None or an empty list counts as unset
    and can be backfilled from the current result."""
    return value is None or value == []


class SkillConfigManager:
    def __init__(self) -> None:
        """
        configs config cache: (session_id, workspace_dir) => SkillConfig
        """
        self.configs: dict[tuple[str, str], SkillConfig] = {}
        self._lock = threading.RLock()

    def get_config(
        self,
        session_id: str,
        workspace_dir: str,
    ) -> SkillConfig:
        with self._lock:
            config = self.configs.get((session_id, workspace_dir))
            if config is None:
                return SkillConfig(workspace_dir=workspace_dir)
            return config.model_copy(deep=True)

    def set_config(
        self,
        session_id: str,
        config: SkillConfig,
    ) -> bool:
        with self._lock:
            self.configs[(session_id, config.workspace_dir)] = config.model_copy(deep=True)
        return True

    def upsert_item(
        self,
        session_id: str,
        workspace_dir: str,
        entry: SkillEntry,
    ) -> bool:
        """Idempotently upsert an entry after commit confirmation (key =
        (session_id, workspace_dir, entry.skill_id)).

        Repeated queries / retries do not duplicate; directory_path takes the
        actual on-disk path of this run (the path in result.json) and does not
        overwrite meta fields already set by the user. Returns True when a new
        entry was created, False when an existing entry was updated.
        """
        with self._lock:
            config = self.get_config(session_id, workspace_dir)

            existing: SkillEntry | None = None
            for item in config.items:
                if item.skill_id == entry.skill_id:
                    existing = item
                    break

            if existing is None:
                config.items.append(entry)
                created = True
            else:
                # Update: directory_path follows the actual on-disk path of
                # this run; meta backfills empty fields only, and any value
                # already set by the user (via install / set_config) is kept
                existing.directory_path = entry.directory_path
                existing.on_disk = entry.on_disk
                existing.meta = existing.meta.model_copy(
                    update={
                        field: getattr(entry.meta, field)
                        for field in SkillMetaData.model_fields
                        if is_unset(getattr(existing.meta, field))
                    }
                )
                created = False

            self.configs[(session_id, workspace_dir)] = config
            return created
