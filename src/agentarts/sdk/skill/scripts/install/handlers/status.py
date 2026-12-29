"""Download observation and pure download-state reduction."""

from __future__ import annotations

__all__ = ["STATUS_HANDLER_TEMPLATE"]

STATUS_HANDLER_TEMPLATE: str = r"""
import time


def observe_artifact(layout):
    exists = layout.archive.is_file()
    partial_exists = layout.partial_archive.is_file()
    try:
        actual_size = (
            layout.archive.stat().st_size
            if exists
            else layout.partial_archive.stat().st_size
            if partial_exists
            else 0
        )
        return ArtifactObservation(
            exists=exists,
            partial_exists=partial_exists,
            actual_size=actual_size,
        )
    except OSError as exc:
        return ArtifactObservation(
            exists=exists,
            partial_exists=partial_exists,
            actual_size=0,
            error=str(exc),
        )


def observe_download(ctx):
    store = ctx.store
    status = store.read_status()
    progress = store.read_progress()
    metadata = store.read_process_metadata()
    if metadata.status is ReadStatus.OK:
        process = inspect_process(metadata.value)
    elif metadata.status is ReadStatus.MISSING:
        process = inspect_process(None)
    else:
        process = ProcessInspection(
            ProcessStatus.UNKNOWN,
            f"process_metadata_{metadata.status.value.lower()}: {metadata.error}",
        )
    try:
        attempt_age = max(0.0, time.time() - store.attempt_dir.stat().st_mtime)
    except OSError:
        attempt_age = float("inf")
    return DownloadObservation(
        status=status,
        progress=progress,
        process_metadata=metadata,
        process=process,
        artifact=observe_artifact(store.layout),
        cancel_requested=ctx.cancellation.requested,
        attempt_age_seconds=attempt_age,
    )


def resolve_download_status(observation, install_id, directory_path):
    status = (
        observation.status.value
        if observation.status.status is ReadStatus.OK
        else StatusRecord("PENDING")
    )
    progress = (
        observation.progress.value
        if observation.progress.status is ReadStatus.OK
        else DownloadProgress()
    )
    downloaded = max(observation.artifact.actual_size, progress.downloaded_bytes)
    total = progress.total_bytes
    decision_error = None

    if observation.artifact.error:
        decision_error = f"artifact could not be inspected: {observation.artifact.error}"
    elif observation.status.status in (ReadStatus.INVALID, ReadStatus.UNREADABLE):
        decision_error = f"download status is {observation.status.status.value.lower()}: {observation.status.error}"
    elif observation.progress.status in (ReadStatus.INVALID, ReadStatus.UNREADABLE):
        decision_error = f"download progress is {observation.progress.status.value.lower()}: {observation.progress.error}"
    elif observation.process_metadata.status in (ReadStatus.INVALID, ReadStatus.UNREADABLE):
        decision_error = f"process metadata is {observation.process_metadata.status.value.lower()}: {observation.process_metadata.error}"

    if decision_error is not None:
        state = ActionState.UNKNOWN
    elif status.state == "DONE":
        if observation.artifact.exists:
            state = ActionState.DONE
        else:
            state = ActionState.UNKNOWN
            decision_error = "downloader reported DONE without an artifact"
    elif status.state == "FAIL":
        state = ActionState.FAIL
    elif status.state == "CANCELLED":
        state = ActionState.CANCELLED
    elif (
        observation.cancel_requested
        and observation.process.status is ProcessStatus.NOT_RUNNING
    ):
        state = ActionState.CANCELLED
    elif observation.process.status is ProcessStatus.MATCHED:
        state = ActionState.RUNNING if status.state == "RUNNING" else ActionState.PENDING
    elif observation.process_metadata.status is ReadStatus.MISSING and (
        status.state == "PENDING" or observation.attempt_age_seconds < 30
    ):
        state = ActionState.PENDING
    else:
        state = ActionState.UNKNOWN

    if state is ActionState.DONE:
        percent = 100.0
    elif total is not None and total > 0:
        percent = min(100.0, downloaded * 100.0 / total)
    else:
        percent = None

    if state is ActionState.UNKNOWN and not decision_error:
        decision_error = "downloader exited without a terminal status or identity mismatch"
    error = decision_error or status.error or progress.error
    return DownloadStatusResult(
        install_id=install_id,
        state=state,
        downloaded_bytes=downloaded,
        total_bytes=total,
        percent=percent,
        updated_at=progress.updated_at,
        directory_path=directory_path,
        artifact_exists=observation.artifact.exists,
        process_matches=observation.process.protocol_value(),
        cancel_requested=observation.cancel_requested,
        error=error,
    )


def handle_status(ctx):
    if not ctx.store.attempt_dir.is_dir():
        return DownloadStatusResult(
            install_id=ctx.request.install_id,
            state=ActionState.UNKNOWN,
            directory_path=ctx.request.directory_path,
            error="install attempt does not exist",
        )
    observation = observe_download(ctx)
    return resolve_download_status(
        observation,
        ctx.request.install_id,
        ctx.request.directory_path,
    )
"""
