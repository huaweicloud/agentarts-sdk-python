"""Remote downloader cancellation workflow."""

from __future__ import annotations

__all__ = ["CANCEL_HANDLER_TEMPLATE"]

CANCEL_HANDLER_TEMPLATE: str = r"""
import signal
import time


def cancel_result(ctx, state, error=None):
    return ActionResult(ctx.request.install_id, state, error=error)


def read_cancel_status(ctx):
    result = ctx.store.read_status()
    if result.status is ReadStatus.MISSING:
        return StatusRecord("PENDING")
    if result.status is not ReadStatus.OK:
        raise ActionUncertain(
            f"download status is {result.status.value.lower()}: {result.error}"
        )
    return result.value


def write_cancelled(ctx):
    if read_cancel_status(ctx).state == "DONE":
        return False
    ctx.store.clear_download_artifacts()
    ctx.store.write_status(StatusRecord("CANCELLED", "cancellation requested"))
    return True


def wait_for_process_stop(ctx, metadata, seconds, check_done):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if check_done and read_cancel_status(ctx).state == "DONE":
            return cancel_result(ctx, ActionState.DONE)
        inspection = inspect_process(metadata)
        if inspection.status is ProcessStatus.NOT_RUNNING:
            write_cancelled(ctx)
            return cancel_result(ctx, ActionState.CANCELLED)
        if inspection.status is not ProcessStatus.MATCHED:
            return cancel_result(
                ctx,
                ActionState.UNKNOWN,
                inspection.reason or "downloader process identity does not match",
            )
        time.sleep(0.1 if seconds > 1 else 0.05)
    return None


def handle_cancel(ctx):
    if not ctx.store.attempt_dir.is_dir():
        return cancel_result(ctx, ActionState.UNKNOWN, "attempt not found")
    ctx.cancellation.request(ctx.request.reason or "USER")
    if read_cancel_status(ctx).state == "DONE":
        return cancel_result(ctx, ActionState.DONE)

    metadata_result = ctx.store.read_process_metadata()
    if metadata_result.status is ReadStatus.MISSING:
        if read_cancel_status(ctx).state == "PENDING":
            write_cancelled(ctx)
            return cancel_result(ctx, ActionState.CANCELLED)
        return cancel_result(ctx, ActionState.UNKNOWN, "downloader metadata is missing")
    if metadata_result.status is not ReadStatus.OK:
        return cancel_result(
            ctx,
            ActionState.UNKNOWN,
            f"downloader metadata is {metadata_result.status.value.lower()}: {metadata_result.error}",
        )
    metadata = metadata_result.value
    inspection = inspect_process(metadata)
    if inspection.status is not ProcessStatus.MATCHED:
        if read_cancel_status(ctx).state == "DONE":
            return cancel_result(ctx, ActionState.DONE)
        if inspection.status is ProcessStatus.NOT_RUNNING:
            write_cancelled(ctx)
            return cancel_result(ctx, ActionState.CANCELLED)
        return cancel_result(
            ctx,
            ActionState.UNKNOWN,
            inspection.reason or "downloader process identity does not match",
        )

    terminate_process(metadata, signal.SIGTERM)
    result = wait_for_process_stop(ctx, metadata, 3, check_done=True)
    if result is not None:
        return result

    terminate_process(metadata, signal.SIGKILL)
    result = wait_for_process_stop(ctx, metadata, 1, check_done=False)
    if result is not None:
        return result
    return cancel_result(
        ctx,
        ActionState.CANCELLING,
        "downloader did not stop within the cancellation grace period",
    )
"""
