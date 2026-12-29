"""Data models, SKILL.md parsing, and local validation for the skill module.

Corresponds to design doc .doc/add_skill_module.md sec. 2.2 / sec. 4.1:
data classes are unified as pydantic BaseModels -- field types, value bounds,
and business rules live in the model definition (Field constraints +
field_validator, triggered only for provided fields, matching the
"conditional validation" convention in sec. 3); validation failures raise
SkillValidationError (400); serialization goes through model_dump() /
model_validate() (missing fields backfilled with defaults, unknown fields
ignored). No remote dependencies; the config object keyed by session_id and
the default constants live in config.py, and the exception hierarchy is in
error.py.
"""

from __future__ import annotations

import logging
import re
from typing import TYPE_CHECKING, Any

import yaml
from pydantic import BaseModel, Field, ValidationError, field_validator

from agentarts.sdk.skill.common import validate_directory_path, validate_url
from agentarts.sdk.skill.error import SkillUpstreamError, SkillValidationError

if TYPE_CHECKING:
    from agentarts.sdk.skill.install.models import CommitReceipt

logger = logging.getLogger(__name__)

_META_FIELDS = ("name", "description", "version", "tags")


class SkillBaseModel(BaseModel):
    """Uniformly convert pydantic validation failures to SkillValidationError(400)."""

    def __init__(self, **data):
        try:
            super().__init__(**data)
        except ValidationError as exc:
            raise SkillValidationError(str(exc)) from exc

    @classmethod
    def model_validate(cls, obj, **kwargs):
        try:
            return super().model_validate(obj, **kwargs)
        except ValidationError as exc:
            raise SkillValidationError(str(exc)) from exc


# ---------------------------------------------------------------------------
# Shared constants (design doc sec. 3 shared conventions /
# sec. 3 SkillManager constructor parameters)
# ---------------------------------------------------------------------------


#: Marker line prefix emitted by remote scripts (a line in stdout starting
#: with this prefix contains the JSON envelope)
RESULT_MARKER = "__AGENTARTS_SKILL_RESULT__"

#: Remote script exit code conventions (aligned with map_remote_failure)
EXIT_CODE_ALREADY_EXISTS = 3
EXIT_CODE_NOT_FOUND = 4

#: Timeout constants (seconds)
DEFAULT_TIMEOUT = 60
MAX_TIMEOUT_SECONDS = 3600


def _parse_frontmatter_text(fm_text: str | None) -> dict[str, Any]:
    if not fm_text or not fm_text.strip():
        return {}
    try:
        data = yaml.safe_load(fm_text)
    except yaml.YAMLError as exc:
        raise SkillUpstreamError(f"invalid SKILL.md frontmatter: {exc}") from exc
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise SkillUpstreamError("SKILL.md frontmatter must be a mapping")
    return data


def _parse_skill_md(text: str) -> tuple[dict[str, Any], str]:
    match = re.match(r"^---[ \t]*\r?\n(.*?)\r?\n---[ \t]*\r?\n?(.*)$", text, re.S)
    if not match:
        return {}, text
    return _parse_frontmatter_text(match.group(1)), match.group(2)


class SkillMetaData(SkillBaseModel):
    """Skill metadata; reused by both the install input and the registry
    (items) records.

    Merge rules (sec. 2.2): caller-provided values take precedence; remote
    frontmatter only backfills fields whose provided value is empty, and a
    mismatch with a provided value is logged as a warning without overriding.
    The install input requires skill_id to be non-empty (supplied explicitly
    by the caller; the SDK neither derives it nor enforces naming rules);
    remaining validation lives in this model (field_validators trigger only
    for provided fields, see sec. 3 conditional validation):
    download_url must be http/https; check_sum_alg is passed through to the
    runtime hashing library as-is with no allowlist; size_types / tags are
    stored and passed through without value-semantic validation.
    """

    skill_id: str | None = Field(default=None, min_length=1)
    name: str | None = None
    description: str | None = None
    version: str | None = None
    download_url: str | None = None
    check_sum: str | None = None
    check_sum_alg: str = "sha256"
    size_types: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)

    @classmethod
    def from_frontmatter(cls, frontmatter: dict[str, Any], skill_id: str) -> SkillMetaData:
        kwargs: dict[str, Any] = {"skill_id": skill_id}
        for key in ("name", "description", "version"):
            if frontmatter.get(key) is not None:
                kwargs[key] = str(frontmatter[key])
        tags = frontmatter.get("tags")
        if isinstance(tags, list):
            kwargs["tags"] = [str(tag) for tag in tags]
        return cls(**kwargs)

    def merge_frontmatter(self, frontmatter: dict[str, Any], skill_id: str) -> SkillMetaData:
        if self.skill_id is None:
            self.skill_id = skill_id
        for key in _META_FIELDS:
            frontmatter_value = frontmatter.get(key)
            if frontmatter_value is None or frontmatter_value in ("", []):
                continue
            if key == "tags":
                if not isinstance(frontmatter_value, list):
                    continue
                frontmatter_value = [str(tag) for tag in frontmatter_value]
            else:
                frontmatter_value = str(frontmatter_value)
            current_value = getattr(self, key)
            if current_value is None or current_value in ("", []):
                setattr(self, key, frontmatter_value)
            elif current_value != frontmatter_value:
                logger.warning(
                    "skill %s metadata field %s conflicts with frontmatter; "
                    "keeping provided value %r (frontmatter=%r)",
                    skill_id,
                    key,
                    current_value,
                    frontmatter_value,
                )
        return self

    @field_validator("download_url")
    @classmethod
    def check_download_url(cls, value: str | None) -> str | None:
        return validate_url(value)


class SkillEntry(SkillBaseModel):
    """Registry entry (sec. 2.2).

    on_disk semantics: computed at list time by checking whether SKILL.md
    exists under directory_path; entries written by set_config are not
    checked for on-disk presence; intermediate states of asynchronous
    installs are always False.
    """

    skill_id: str = Field(min_length=1)
    meta: SkillMetaData
    directory_path: str
    on_disk: bool = False

    @field_validator("directory_path")
    @classmethod
    def check_directory_path(cls, value: str) -> str:
        return validate_directory_path(value)

    @classmethod
    def from_install_receipt(
        cls,
        receipt: CommitReceipt,
        *,
        base_meta: SkillMetaData,
    ) -> SkillEntry:
        meta = base_meta.model_copy(deep=True)
        for field in SkillMetaData.model_fields:
            current = getattr(meta, field)
            if (current is None or current == []) and receipt.meta.get(field) is not None:
                setattr(meta, field, receipt.meta[field])
        meta.merge_frontmatter(
            _parse_frontmatter_text(receipt.frontmatter),
            receipt.skill_id,
        )
        return cls(
            skill_id=receipt.skill_id,
            meta=meta,
            directory_path=receipt.directory_path,
            on_disk=True,
        )


class SkillContent(SkillEntry):
    """get output (sec. 2.2): always includes the SKILL.md body on top of
    SkillEntry, with no toggle."""

    instructions: str = ""

    @classmethod
    def from_skill_md(
        cls,
        text: str,
        *,
        skill_id: str,
        directory_path: str,
        base_meta: SkillMetaData | None = None,
        on_disk: bool = True,
    ) -> SkillContent:
        frontmatter, instructions = _parse_skill_md(text)
        meta = (
            base_meta.model_copy(deep=True)
            if base_meta is not None
            else SkillMetaData(skill_id=skill_id)
        )
        meta.merge_frontmatter(frontmatter, skill_id)
        return cls(
            skill_id=skill_id,
            meta=meta,
            directory_path=directory_path,
            on_disk=on_disk,
            instructions=instructions,
        )


class SkillListResult(SkillBaseModel):
    """list output (sec. 2.2)."""

    items: list[SkillEntry] = Field(default_factory=list)
    truncated: bool = False


class CheckEnvResult(SkillBaseModel):
    """check_env output: tool name -> availability (True=available,
    False=unavailable)."""

    tools: dict[str, bool] = Field(default_factory=dict)
