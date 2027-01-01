"""Encoding and identifiers shared by AG-UI storage, event reduction and HTTP."""

from __future__ import annotations

import json
import re
from typing import Any

from agentarts.sdk.utils.agui_input import AguiInputError


def encode(value: Any) -> bytes:
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()


def identifier(value: Any, field: str) -> str:
    if (
        not isinstance(value, str)
        or not value
        or len(value.encode("utf-16-le")) > 512
        or re.search(r"[\x00-\x1f\x7f]", value)
    ):
        raise AguiInputError([], message=f"Invalid {field}")
    return value
