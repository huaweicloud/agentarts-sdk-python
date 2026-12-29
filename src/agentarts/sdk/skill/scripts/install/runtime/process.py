"""Typed process observation and guarded termination for remote scripts."""

from __future__ import annotations

__all__ = ["PROCESS_TEMPLATE"]

PROCESS_TEMPLATE: str = r"""
import os
from pathlib import Path


def capture_process_identity(process=None):
    pid = os.getpid() if process is None else process.pid
    pgid = os.getpgid(pid) if process is None and hasattr(os, "getpgid") else pid
    metadata = ProcessMetadata(
        pid=pid,
        pgid=pgid,
        process_start_token=None,
        boot_id=None,
    )
    try:
        boot_id = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
        stat_text = Path(f"/proc/{pid}/stat").read_text()
        start_token = stat_text.rsplit(") ", 1)[1].split()[19]
        metadata = ProcessMetadata(
            pid=pid,
            pgid=pgid,
            process_start_token=start_token,
            boot_id=boot_id,
        )
    except (OSError, IndexError):
        pass
    return metadata


def inspect_process(metadata):
    if metadata is None:
        return ProcessInspection(ProcessStatus.UNKNOWN, "metadata_missing")
    if metadata.process_start_token is None or metadata.boot_id is None:
        return ProcessInspection(ProcessStatus.UNKNOWN, "metadata_incomplete")
    try:
        stat_text = Path(f"/proc/{metadata.pid}/stat").read_text()
        fields = stat_text.rsplit(") ", 1)[1].split()
        if fields[0] == "Z":
            return ProcessInspection(ProcessStatus.NOT_RUNNING, "process_is_zombie")
        actual_start = fields[19]
        actual_pgid = int(fields[2])
        actual_boot = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    except FileNotFoundError:
        return ProcessInspection(ProcessStatus.NOT_RUNNING, "process_not_found")
    except (OSError, IndexError, ValueError) as exc:
        return ProcessInspection(ProcessStatus.UNKNOWN, f"process_unreadable: {exc}")
    if (
        actual_start != metadata.process_start_token
        or actual_boot != metadata.boot_id
        or actual_pgid != metadata.pgid
    ):
        return ProcessInspection(ProcessStatus.MISMATCHED, "process_identity_mismatch")
    return ProcessInspection(ProcessStatus.MATCHED)


def terminate_process(metadata, sig):
    if inspect_process(metadata).status is not ProcessStatus.MATCHED:
        return False
    try:
        if metadata.pgid == metadata.pid:
            os.killpg(metadata.pgid, sig)
        else:
            os.kill(metadata.pid, sig)
        return True
    except ProcessLookupError:
        return False
"""
