"""Attempt cleanup action handler."""

from __future__ import annotations

__all__ = ["CLEANUP_HANDLER_TEMPLATE"]

CLEANUP_HANDLER_TEMPLATE: str = r"""
def handle_cleanup(ctx):
    cleanup(ctx.store.attempt_dir)
    return ActionResult(ctx.request.install_id, ActionState.DONE)
"""
