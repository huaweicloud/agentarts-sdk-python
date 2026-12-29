"""Shared validation helpers for the skill module.

Parameter validation logic that would otherwise live inside the models /
Manager is centralized here and reused by models.py / config.py /
manager.py; any validation failure raises SkillValidationError (400).
"""

from __future__ import annotations

import math
import re
from urllib.parse import urlparse

from agentarts.sdk.skill.error import SkillValidationError

#: Safe path for workspace_dir / tmp_dir: POSIX absolute path, alphanumeric
#: plus . _ - / only
SAFE_ABS_PATH_PATTERN: re.Pattern[str] = re.compile(r"^/[A-Za-z0-9._/-]+$")


def validate_str_not_null(content: str | None, key_name: str) -> str:
    """Validate that a string is non-empty (None, non-str, or blank raises 400).

    Shared by fields such as session_id / skill_id / bearer_token; only
    key_name differs.
    """
    if not isinstance(content, str) or not content.strip():
        raise SkillValidationError(f"{key_name!r} is missing or empty")
    return content


def validate_int_range(
    value: int | None,
    *,
    key_name: str,
    min_val: int = 1,
    max_val: int,
    default: int | None = None,
) -> int | None:
    """Validate that an integer is within [min_val, max_val].

    Falls back to default when value is None; returns None when default is
    also None. Shared by fields such as timeout / max_results; only the
    bounds and key_name differ.
    """
    resolved = default if value is None else value
    if resolved is None:
        return None
    if not isinstance(resolved, int) or resolved < min_val or resolved > max_val:
        raise SkillValidationError(
            f"{key_name} must be within [{min_val}, {max_val}]: {resolved!r}"
        )
    return resolved


def validate_total_timeout(total_timeout: float) -> float:
    """Validate and normalize a positive finite total timeout."""
    if (
        not isinstance(total_timeout, (int, float))
        or isinstance(total_timeout, bool)
        or not math.isfinite(total_timeout)
        or total_timeout <= 0
    ):
        raise SkillValidationError("total_timeout must be a positive finite number")
    return float(total_timeout)


def validate_url(value: str | None) -> str | None:
    """Validate that a URL uses http/https only (None passes)."""
    if value is not None and urlparse(value).scheme.lower() not in ("http", "https"):
        raise SkillValidationError(f"url only supports http/https: {value!r}")
    return value


def validate_file_path(file_path: str) -> str:
    """Validate a safe absolute path (POSIX, no special chars, no .., no //).

    Shared by sandbox paths such as workspace_dir / tmp_dir.
    """
    if (
        not SAFE_ABS_PATH_PATTERN.match(file_path)
        or ".." in file_path.split("/")
        or "//" in file_path
    ):
        raise SkillValidationError(
            f"path must be an absolute path without special characters: {file_path!r}"
        )
    return file_path


def validate_directory_path(value: str) -> str:
    """Validate directory_path: POSIX or Windows absolute paths allowed;
    .. traversal and control characters rejected."""
    normalized = value.replace("\\", "/")
    if (
        not (normalized.startswith("/") or re.match(r"^[A-Za-z]:/", normalized))
        or ".." in normalized.split("/")
        or any(ch in value for ch in ("\x00", "\n", "\r"))
    ):
        raise SkillValidationError(f"invalid directory_path: {value!r}")
    return value
