"""Archive extraction action handler."""

from __future__ import annotations

__all__ = ["EXTRACT_HANDLER_TEMPLATE"]

EXTRACT_HANDLER_TEMPLATE: str = r"""
def handle_extract(ctx):
    require_attempt(ctx)
    params = ctx.store.read_params(ctx.request.install_id)
    ctx.cancellation.check()
    try:
        extracted_dir = extract(
            ctx.store.layout.archive,
            ctx.store.layout.extracted,
            download_url=params.download_url or "",
            cancel_check=ctx.cancellation.check,
        )
    except InstallCancelled:
        shutil.rmtree(ctx.store.layout.extracted, ignore_errors=True)
        raise
    result = {"path": extracted_dir.as_posix()}
    ctx.store.write_extract_result(result)
    return ActionResult(ctx.request.install_id, ActionState.DONE, payload=result)
"""
