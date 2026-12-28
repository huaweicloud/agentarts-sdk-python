"""Read-only commit observation and pure receipt reconciliation."""

from __future__ import annotations

__all__ = ["PROBE_COMMIT_HANDLER_TEMPLATE"]

PROBE_COMMIT_HANDLER_TEMPLATE: str = r"""
def observe_commit(ctx):
    params = ctx.store.read_params(ctx.request.install_id)
    receipt = ctx.store.read_receipt()
    target = (
        Path(receipt.value.directory_path)
        if receipt.status is ReadStatus.OK
        else Path(params.directory_path)
    )
    return CommitObservation(
        install_id=ctx.request.install_id,
        expected_skill_id=params.skill_id,
        expected_directory_path=params.directory_path,
        receipt=receipt,
        commit_status=ctx.store.read_commit_status(),
        target_skill_md_exists=skill_md_path(target) is not None,
    )


def resolve_commit_probe(observation):
    mismatch_error = None
    if observation.receipt.status is ReadStatus.INVALID:
        return ActionResult(
            observation.install_id,
            ActionState.UNKNOWN,
            error=f"invalid commit receipt: {observation.receipt.error}",
        )
    if observation.receipt.status is ReadStatus.UNREADABLE:
        return ActionResult(
            observation.install_id,
            ActionState.UNKNOWN,
            error=f"commit receipt is unreadable: {observation.receipt.error}",
        )
    if observation.receipt.status is ReadStatus.OK:
        receipt = observation.receipt.value
        if (
            receipt.install_id == observation.install_id
            and receipt.skill_id == observation.expected_skill_id
            and observation.target_skill_md_exists
        ):
            return ActionResult(
                observation.install_id,
                ActionState.DONE,
                payload=receipt.to_mapping(),
            )
        mismatch_error = "commit receipt identity or target SKILL.md does not match"

    if observation.commit_status.status is ReadStatus.OK:
        if observation.commit_status.value.state == "FAIL":
            return ActionResult(
                observation.install_id,
                ActionState.FAIL,
                error=observation.commit_status.value.error or "commit failed",
            )
    elif observation.commit_status.status in (ReadStatus.INVALID, ReadStatus.UNREADABLE):
        return ActionResult(
            observation.install_id,
            ActionState.UNKNOWN,
            error=(
                f"commit status is {observation.commit_status.status.value.lower()}: "
                f"{observation.commit_status.error}"
            ),
        )
    return ActionResult(
        observation.install_id,
        ActionState.UNKNOWN,
        error=mismatch_error or "no matching commit receipt was found",
    )


def handle_probe_commit(ctx):
    if not ctx.store.attempt_dir.is_dir():
        return ActionResult(
            ctx.request.install_id,
            ActionState.UNKNOWN,
            error="attempt not found",
        )
    return resolve_commit_probe(observe_commit(ctx))
"""
