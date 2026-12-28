"""Thin dispatcher for verify, extract, commit, probe, and cleanup actions."""

from __future__ import annotations

from agentarts.sdk.skill.scripts.install.handlers import (
    CLEANUP_HANDLER_TEMPLATE,
    COMMIT_HANDLER_TEMPLATE,
    EXTRACT_HANDLER_TEMPLATE,
    PROBE_COMMIT_HANDLER_TEMPLATE,
    VERIFY_HANDLER_TEMPLATE,
)
from agentarts.sdk.skill.scripts.install.runtime import (
    ATTEMPT_TEMPLATE,
    CANCELLATION_TEMPLATE,
    MODELS_TEMPLATE,
)
from agentarts.sdk.skill.scripts.install.steps import (
    CLEANUP_TEMPLATE,
    COMMIT_TEMPLATE,
    EXTRACT_TEMPLATE,
    HELPERS_TEMPLATE,
    VERIFY_TEMPLATE,
)

__all__ = ["TEMPLATE"]

_PRELUDE: str = r"""
import hashlib
import json
import os
import re
import shutil
import stat
import tarfile
import urllib.parse
import zipfile
from datetime import datetime, timezone
from pathlib import Path

STEP = PARAMS.get("step")
INSTALL_ID = PARAMS.get("install_id")
if not INSTALL_ID:
    fail("install_id is required", code=22, error_type="invalid_path")
BASE = resolve_inside(PARAMS["tmp_dir"], PARAMS["skill_id"])
ATTEMPT_DIR = Path(resolve_inside(BASE, INSTALL_ID))
"""

_DISPATCH: str = r"""
HANDLERS = {
    "VERIFY": handle_verify,
    "EXTRACT": handle_extract,
    "COMMIT": handle_commit,
    "PROBE_COMMIT": handle_probe_commit,
    "CLEANUP": handle_cleanup,
}
ctx = None
try:
    ctx = build_attempt_context(PARAMS, ATTEMPT_DIR)
    handler = HANDLERS.get(STEP)
    if handler is None:
        fail(f"unsupported install action: {STEP}", code=22)
    result = handler(ctx)
    emit(result.to_protocol())
except InstallCancelled as exc:
    emit({
        "install_id": INSTALL_ID,
        "state": "CANCELLED",
        "error": str(exc),
    })
except FileExistsError as exc:
    fail(str(exc), code=3)
except AttemptNotFound as exc:
    fail(str(exc), code=4, error_type="not_found")
except ActionUncertain as exc:
    emit({"install_id": INSTALL_ID, "state": "UNKNOWN", "error": str(exc)})
except Exception as exc:
    error = f"{type(exc).__name__}: {exc}"
    if STEP == "COMMIT" and ctx is not None:
        recovered = recover_commit_error(ctx, error)
        if recovered is not None:
            emit(recovered.to_protocol())
    fail(error, code=5, error_type="upstream")
"""

TEMPLATE: str = "\n".join(
    (
        _PRELUDE,
        MODELS_TEMPLATE,
        ATTEMPT_TEMPLATE,
        CANCELLATION_TEMPLATE,
        HELPERS_TEMPLATE,
        VERIFY_TEMPLATE,
        EXTRACT_TEMPLATE,
        COMMIT_TEMPLATE,
        CLEANUP_TEMPLATE,
        VERIFY_HANDLER_TEMPLATE,
        EXTRACT_HANDLER_TEMPLATE,
        COMMIT_HANDLER_TEMPLATE,
        PROBE_COMMIT_HANDLER_TEMPLATE,
        CLEANUP_HANDLER_TEMPLATE,
        _DISPATCH,
    )
)
