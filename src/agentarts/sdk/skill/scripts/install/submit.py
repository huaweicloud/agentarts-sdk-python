"""Submit and detached downloader templates using typed attempt runtime."""

from __future__ import annotations

from typing import Any

from agentarts.sdk.skill.scripts.install.runtime import (
    ATTEMPT_TEMPLATE,
    CANCELLATION_TEMPLATE,
    MODELS_TEMPLATE,
    PROCESS_TEMPLATE,
)
from agentarts.sdk.skill.scripts.install.steps import DOWNLOAD_TEMPLATE

__all__ = ["SUBMIT_TEMPLATE", "BACKGROUND_TEMPLATE", "prepare_submit_params"]

_SUBMIT_BODY: str = r"""
import subprocess

request = AttemptParams.from_mapping(PARAMS)
tmp_base = resolve_inside(request.tmp_dir, request.skill_id)
os.makedirs(tmp_base, exist_ok=True)
attempt_dir = resolve_inside(tmp_base, request.install_id)
os.makedirs(attempt_dir, exist_ok=False)
attempt = AttemptStore(attempt_dir)
attempt.write_status(StatusRecord("PENDING"))
attempt.write_params(request)
attempt.layout.run_py.write_text(PARAMS["_background_template"], encoding="utf-8")
log_file = open(attempt.layout.download_log, "ab", buffering=0)
try:
    process = subprocess.Popen(
        [sys.executable, "run.py"],
        cwd=attempt_dir,
        stdin=subprocess.DEVNULL,
        stdout=log_file,
        stderr=log_file,
        start_new_session=True,
    )
finally:
    log_file.close()

attempt.write_process_metadata(capture_process_identity(process))
emit({
    "install_id": request.install_id,
    "timestamp": request.install_id,
    "state": "PENDING",
})
"""

_BACKGROUND_PRELUDE: str = r"""
import json
import os
import subprocess
import time
import urllib.parse
import urllib.request
from pathlib import Path

ATTEMPT_DIR = Path(os.path.dirname(os.path.abspath(__file__)))
RAW_PARAMS = json.loads((ATTEMPT_DIR / "params.json").read_text("utf-8"))
DEADLINE = time.monotonic() + float(RAW_PARAMS.get("download_timeout") or 10**9)
PROGRESS = DownloadProgress()


def redacted_error(exc):
    message = f"{type(exc).__name__}: {exc}"
    url = CTX.request.download_url or ""
    if url:
        parsed = urllib.parse.urlsplit(url)
        safe_url = urllib.parse.urlunsplit(
            (parsed.scheme, parsed.netloc, parsed.path, "", "")
        )
        message = message.replace(url, safe_url)
    return message


def update_download_progress(downloaded_bytes, total_bytes):
    PROGRESS.downloaded_bytes = downloaded_bytes
    PROGRESS.total_bytes = total_bytes
    CTX.store.write_progress(PROGRESS)
"""

_BACKGROUND_MAIN: str = r"""
CTX = build_attempt_context(
    RAW_PARAMS,
    ATTEMPT_DIR,
    deadline=DEADLINE,
    cancel_message="download cancellation requested",
)


def main():
    CTX.store.write_process_metadata(capture_process_identity())
    CTX.store.write_status(StatusRecord("RUNNING"))
    CTX.store.write_progress(PROGRESS)
    try:
        CTX.cancellation.check()
        result = download(
            CTX.request.download_url,
            CTX.store.layout.archive,
            timeout=min(30, float(CTX.request.download_timeout or 30)),
            progress_callback=update_download_progress,
            cancel_check=CTX.cancellation.check,
        )
        CTX.cancellation.check()
        PROGRESS.completed_stages = ["DOWNLOAD"]
        CTX.store.write_progress(PROGRESS)
        CTX.store.write_download_result(result)
        CTX.store.write_status(StatusRecord("DONE"))
    except InstallCancelled as exc:
        CTX.store.clear_download_artifacts()
        PROGRESS.error = str(exc)
        CTX.store.write_progress(PROGRESS)
        CTX.store.write_status(StatusRecord("CANCELLED", str(exc)))
    except Exception as exc:
        CTX.store.clear_download_artifacts()
        error = redacted_error(exc)
        PROGRESS.error = error
        CTX.store.write_progress(PROGRESS)
        CTX.store.write_status(StatusRecord("FAIL", error))


if __name__ == "__main__":
    main()
"""

SUBMIT_TEMPLATE: str = "\n".join(
    (MODELS_TEMPLATE, ATTEMPT_TEMPLATE, PROCESS_TEMPLATE, _SUBMIT_BODY)
)
BACKGROUND_TEMPLATE: str = "\n".join(
    (
        MODELS_TEMPLATE,
        ATTEMPT_TEMPLATE,
        CANCELLATION_TEMPLATE,
        PROCESS_TEMPLATE,
        _BACKGROUND_PRELUDE,
        DOWNLOAD_TEMPLATE,
        _BACKGROUND_MAIN,
    )
)


def prepare_submit_params(params: dict[str, Any]) -> dict[str, Any]:
    merged = dict(params)
    merged["_background_template"] = BACKGROUND_TEMPLATE.lstrip("\n")
    return merged
