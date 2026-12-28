"""Checksum verification action handler."""

from __future__ import annotations

__all__ = ["VERIFY_HANDLER_TEMPLATE"]

VERIFY_HANDLER_TEMPLATE: str = r"""
def handle_verify(ctx):
    require_attempt(ctx)
    params = ctx.store.read_params(ctx.request.install_id)
    ctx.cancellation.check()
    result = verify(
        ctx.store.layout.archive,
        expected_checksum=params.check_sum,
        checksum_algorithm=params.check_sum_alg,
        cancel_check=ctx.cancellation.check,
    )
    ctx.store.write_verify_result(result)
    return ActionResult(ctx.request.install_id, ActionState.DONE, payload=result)
"""
