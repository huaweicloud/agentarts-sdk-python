"""Shared remote-script fragments and the unified exec_command entry point.

Each command module only provides a Python template body (TEMPLATE string);
exec_command is responsible for: parameter rendering -> composing the sh
launcher (probe python3/python -> stdin heredoc injection of
PY_COMMON + template) -> dispatch via runtime_client.exec_command ->
locating the RESULT_MARKER line -> parsing the JSON envelope -> returning
the data dict.

check_env is the only special case (a pure sh template with no python
dependency), declared explicitly with template_kind="sh"; exec_command skips
PY_COMMON composition and python probing, executing the rendered sh script
directly; both modes share the same execution path and result parsing.

Unified response protocol: every script outputs exactly one JSON envelope --
on success {"ok": true, "action": <action>, "data": <dict>}, on failure
{"ok": false, "action": <action>, "error": ..., "error_type": ...}.
"""

from __future__ import annotations

import json
import re
import shlex
from typing import TYPE_CHECKING, Any, Literal

from agentarts.sdk.skill.error import (
    SkillAlreadyExistsError,
    SkillError,
    SkillNotFoundError,
    SkillTimeoutError,
    SkillUnauthorizedError,
    SkillUpstreamError,
    SkillValidationError,
)
from agentarts.sdk.skill.models import (
    EXIT_CODE_ALREADY_EXISTS,
    EXIT_CODE_NOT_FOUND,
    RESULT_MARKER,
)

if TYPE_CHECKING:
    from agentarts.sdk.service.runtime_client import RuntimeClient

__all__ = ["PY_COMMON", "RESULT_MARKER", "exec_command"]

PY_COMMON: str = r"""\
import json
import os
import sys
from pathlib import Path

RESULT_MARKER = __RESULT_MARKER__
PARAMS = json.loads(os.environ.get("AGENTARTS_SKILL_PARAMS") or "{}")
ACTION = PARAMS.get("_action") or ""


def emit(obj, code=0):
    print(RESULT_MARKER + json.dumps(
        {"ok": True, "action": ACTION, "data": obj}, ensure_ascii=False), flush=True)
    sys.exit(code)


def fail(msg, code=1, error_type=None):
    payload = {"ok": False, "action": ACTION, "error": str(msg)}
    if error_type:
        payload["error_type"] = error_type
    print(RESULT_MARKER + json.dumps(payload, ensure_ascii=False), flush=True)
    sys.exit(code)


def resolve_inside(base, name):
    base_real = os.path.realpath(base)
    target = os.path.realpath(os.path.join(base_real, name))
    if target == base_real or not target.startswith(base_real + os.sep):
        fail("target path escapes base directory", code=1, error_type="invalid_path")
    return target


def skill_md_path(directory):
    for filename in ("SKILL.md", "skill.md"):
        candidate = os.path.join(directory, filename)
        if os.path.isfile(candidate):
            return candidate
    return None
""".replace("__RESULT_MARKER__", repr(RESULT_MARKER))

_PY_BOOTSTRAP: str = r"""
if command -v python3 >/dev/null 2>&1; then
    __SKILL_PY=python3
elif command -v python >/dev/null 2>&1; then
    __SKILL_PY=python
else
    printf '%s{"ok": false, "action": "__ACTION__", "error": "python3/python not found in sandbox", "error_type": "no_python"}\n' '__MARKER__'
    exit 1
fi
"""


def build_python_script(template: str, params: dict[str, Any], action: str) -> str:
    """Render parameters and compose the sh script (python template): env
    export + python probing + heredoc."""
    merged = {**params, "_action": action}
    params_json = shlex.quote(json.dumps(merged, ensure_ascii=False))
    bootstrap = _PY_BOOTSTRAP.replace("__MARKER__", RESULT_MARKER).replace("__ACTION__", action)
    return f"""\
AGENTARTS_SKILL_PARAMS={params_json}
export AGENTARTS_SKILL_PARAMS
{bootstrap}
"$__SKILL_PY" - <<'__AGENTARTS_SKILL_PY_EOF__'
{PY_COMMON}
{template}
__AGENTARTS_SKILL_PY_EOF__
"""


def exec_command(
    template: str,
    params: dict[str, Any],
    *,
    action: str,
    session_id: str,
    runtime_client: RuntimeClient,
    bearer_token: str,
    agent_name: str | None,
    endpoint: str | None,
    timeout: int,
    template_kind: Literal["python", "sh"] = "python",
) -> dict[str, Any]:
    """Execute a remote script from the given template and parameters and
    return the data dict.

    template_kind="python" (default): template is a Python template body,
    prepended with PY_COMMON and delivered to python3/python via stdin
    heredoc of the sh launcher;
    template_kind="sh": template is an already-rendered pure sh script,
    executed directly (check_env special case).

    Both modes share the same execution path and result parsing: locate the
    RESULT_MARKER line in stdout, parse the JSON envelope, and return the
    data field (dict). Failures raise a SkillError subclass.
    """
    if template_kind == "python":
        script = build_python_script(template, params, action)
    else:
        script = template

    try:
        resp = runtime_client.exec_command(
            agent_name=agent_name,
            session_id=session_id,
            command=["sh", "-c", script],
            chunked=False,
            bearer_token=bearer_token,
            endpoint=endpoint,
            timeout=timeout,
        )
    except SkillError:
        raise
    except Exception as exc:
        raise map_rpc_exception(exc) from exc

    return parse_response(resp)


def scan_marker(stdout: str) -> dict[str, Any] | None:
    """Scan stdout in reverse for the RESULT_MARKER line and parse the JSON
    envelope.

    Returns the JSON dict following the marker in the last line containing
    the marker; returns None if the marker is missing or the JSON is
    corrupted.
    """
    for line in reversed(stdout.splitlines()):
        if RESULT_MARKER in line:
            payload_text = line.split(RESULT_MARKER, 1)[1].strip()
            try:
                parsed = json.loads(payload_text)
            except json.JSONDecodeError:
                return None
            return parsed if isinstance(parsed, dict) else None
    return None


def parse_response(resp: Any) -> dict[str, Any]:
    """Locate the RESULT_MARKER line in an exec_command response, parse the
    envelope, and return the data dict."""
    if not isinstance(resp, dict):
        raise SkillError(f"invalid exec_command response type: {type(resp).__name__}")
    body = resp
    if isinstance(resp.get("data"), dict) and (
        "stdout" in resp["data"] or "exit_code" in resp["data"] or "exitCode" in resp["data"]
    ):
        body = resp["data"]

    stdout = str(body.get("stdout") or "")
    stderr = str(body.get("stderr") or "")
    raw_code = body.get("exit_code", body.get("exitCode", 0))
    try:
        exit_code = int(raw_code or 0)
    except (TypeError, ValueError):
        exit_code = 1

    marker_obj = scan_marker(stdout)

    if exit_code != 0:
        raise map_remote_failure(
            exit_code, stderr, marker_obj, fallback_message="remote command failed"
        )
    if marker_obj is None:
        raise SkillUpstreamError(
            f"failed to parse remote script response (marker missing or JSON corrupted): stderr={stderr!r}"
        )
    if not marker_obj.get("ok"):
        raise map_remote_failure(
            exit_code, stderr, marker_obj, fallback_message="remote reported failure"
        )
    data = marker_obj.get("data")
    return data if isinstance(data, dict) else {}


def map_rpc_exception(exc: Exception) -> SkillError:
    """Map an RPC-layer exception to a SkillError subclass (HTTP status
    code aligned)."""
    msg = str(exc)
    lower = msg.lower()
    if (
        isinstance(exc, TimeoutError)
        or "timeout" in type(exc).__name__.lower()
        or "timed out" in lower
    ):
        return SkillTimeoutError(msg)
    match = re.search(r"HTTP\s+(\d{3})", msg, re.I)
    code = int(match.group(1)) if match else None
    if code in (401, 403) or "unauthorized" in lower:
        return SkillUnauthorizedError(msg)
    if code == 404:
        return SkillNotFoundError(msg)
    if code == 409:
        return SkillAlreadyExistsError(msg)
    if code in (408, 504):
        return SkillTimeoutError(msg)
    return SkillError(msg)


def map_remote_failure(
    exit_code: int,
    stderr: str,
    data: dict[str, Any] | None,
    fallback_message: str,
) -> SkillError:
    """Map a remote exit code / envelope error_type to a SkillError
    subclass."""
    error_message = str((data or {}).get("error") or stderr or fallback_message)
    error_type = (data or {}).get("error_type")
    kwargs: dict[str, Any] = {"remote_stderr": stderr, "exit_code": exit_code}
    if exit_code == 22:
        return SkillValidationError(error_message)
    if exit_code == EXIT_CODE_ALREADY_EXISTS:
        return SkillAlreadyExistsError(error_message, **kwargs)
    if exit_code == EXIT_CODE_NOT_FOUND or error_type == "not_found":
        return SkillNotFoundError(error_message, **kwargs)
    if exit_code in (401, 403) or error_type == "unauthorized":
        return SkillUnauthorizedError(error_message, **kwargs)
    if exit_code in (124, 408, 504) or error_type == "timeout":
        return SkillTimeoutError(error_message, **kwargs)
    if exit_code in (5, 502) or error_type == "upstream":
        return SkillUpstreamError(error_message, **kwargs)
    if error_type == "invalid_path":
        return SkillValidationError(error_message)
    return SkillError(f"{error_message} (exit_code={exit_code}, stderr={stderr})", **kwargs)
