"""Workspace commit action handler and critical-section error recovery."""

from __future__ import annotations

__all__ = ["COMMIT_HANDLER_TEMPLATE"]

COMMIT_HANDLER_TEMPLATE: str = r"""
def staging_path(params):
    return Path(params.workspace_dir) / (".installing-" + params.install_id)


def handle_commit(ctx):
    require_attempt(ctx)
    params = ctx.store.read_params(ctx.request.install_id)
    ctx.cancellation.check()
    ctx.store.write_commit_status(
        CommitStatusRecord(ctx.request.install_id, "PREPARED")
    )
    extract_result = ctx.store.read_extract_result()
    if extract_result.status is not ReadStatus.OK:
        raise ActionFailure(
            f"could not read extract result: {extract_result.status.value}: {extract_result.error}"
        )
    extracted_path = extract_result.value.get("path")
    if not isinstance(extracted_path, str) or not extracted_path:
        raise ActionFailure("extract result does not contain a valid path")
    staging = staging_path(params)
    try:
        receipt = commit(
            Path(extracted_path),
            workspace_dir=params.workspace_dir,
            target=Path(params.directory_path),
            staging=staging,
            force=params.force,
            meta=params.meta_mapping(),
            install_id=ctx.request.install_id,
            skill_id=params.skill_id,
            attempt_store=ctx.store,
            cancel_check=ctx.cancellation.check,
        )
    except InstallCancelled:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    return ActionResult(
        ctx.request.install_id,
        ActionState.DONE,
        payload=receipt.to_mapping(),
    )


def recover_commit_error(ctx, error):
    status = ctx.store.read_commit_status()
    if status.status in (ReadStatus.INVALID, ReadStatus.UNREADABLE):
        return ActionResult(
            ctx.request.install_id,
            ActionState.UNKNOWN,
            error=f"{error}; commit status could not be confirmed: {status.error}",
        )
    if status.status is ReadStatus.OK:
        if status.value.state in ("COMMITTING", "DONE"):
            return ActionResult(ctx.request.install_id, ActionState.UNKNOWN, error=error)
        if status.value.state == "FAIL":
            return ActionResult(
                ctx.request.install_id,
                ActionState.FAIL,
                error=status.value.error or error,
            )
    ctx.store.write_commit_status(
        CommitStatusRecord(ctx.request.install_id, "FAIL", error)
    )
    return None
"""
