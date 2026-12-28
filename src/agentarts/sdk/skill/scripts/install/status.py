"""Thin entry template for read-only downloader status queries."""

from __future__ import annotations

from agentarts.sdk.skill.scripts.install.handlers.status import STATUS_HANDLER_TEMPLATE
from agentarts.sdk.skill.scripts.install.runtime import (
    ATTEMPT_TEMPLATE,
    CANCELLATION_TEMPLATE,
    MODELS_TEMPLATE,
    PROCESS_TEMPLATE,
)

__all__ = ["TEMPLATE"]

_BODY: str = r"""
install_id = PARAMS.get("install_id") or PARAMS.get("timestamp")
if not install_id:
    fail("install_id is required", code=22, error_type="invalid_path")
base = resolve_inside(PARAMS["tmp_dir"], PARAMS["skill_id"])
attempt = resolve_inside(base, install_id)

try:
    ctx = build_attempt_context(PARAMS, attempt)
    result = handle_status(ctx)
    emit(result.to_protocol())
except Exception as exc:
    fail(f"{type(exc).__name__}: {exc}", code=5, error_type="upstream")
"""

TEMPLATE: str = "\n".join(
    (
        MODELS_TEMPLATE,
        ATTEMPT_TEMPLATE,
        CANCELLATION_TEMPLATE,
        PROCESS_TEMPLATE,
        STATUS_HANDLER_TEMPLATE,
        _BODY,
    )
)
