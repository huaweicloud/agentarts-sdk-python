"""Thin entry template for guarded downloader cancellation."""

from __future__ import annotations

from agentarts.sdk.skill.scripts.install.handlers.cancel import CANCEL_HANDLER_TEMPLATE
from agentarts.sdk.skill.scripts.install.runtime import (
    ATTEMPT_TEMPLATE,
    CANCELLATION_TEMPLATE,
    MODELS_TEMPLATE,
    PROCESS_TEMPLATE,
)

__all__ = ["TEMPLATE"]

_BODY: str = r"""
install_id = PARAMS.get("install_id")
if not install_id:
    fail("install_id is required", code=22, error_type="invalid_path")
base = resolve_inside(PARAMS["tmp_dir"], PARAMS["skill_id"])
attempt = resolve_inside(base, install_id)

try:
    ctx = build_attempt_context(PARAMS, attempt)
    result = handle_cancel(ctx)
    emit(result.to_protocol())
except ActionUncertain as exc:
    emit({"install_id": install_id, "state": "UNKNOWN", "error": str(exc)})
except Exception as exc:
    fail(f"{type(exc).__name__}: {exc}", code=5, error_type="upstream")
"""

TEMPLATE: str = "\n".join(
    (
        MODELS_TEMPLATE,
        ATTEMPT_TEMPLATE,
        CANCELLATION_TEMPLATE,
        PROCESS_TEMPLATE,
        CANCEL_HANDLER_TEMPLATE,
        _BODY,
    )
)
