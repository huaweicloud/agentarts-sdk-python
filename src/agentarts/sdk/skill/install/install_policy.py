"""Deadline, polling, and reconciliation policies for Skill installation."""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import TYPE_CHECKING

from agentarts.sdk.skill.error import SkillError, SkillTimeoutError, SkillValidationError
from agentarts.sdk.skill.install.errors import (
    InstallActionError,
    InstallCancelled,
    UncertainActionError,
)
from agentarts.sdk.skill.install.models import (
    ActionResult,
    CommitReceipt,
    DownloadStatus,
    InstallContext,
    InstallStage,
    InstallState,
)

if TYPE_CHECKING:
    from agentarts.sdk.skill.install.install_gateway import InstallGateway
    from agentarts.sdk.skill.install.install_run import InstallRun


class Deadline:
    """Compute action timeouts from one monotonic installation deadline."""

    def __init__(self, total_timeout: float) -> None:
        self.total_timeout = float(total_timeout)
        self._deadline = time.monotonic() + self.total_timeout

    def remaining(self) -> float:
        return self._deadline - time.monotonic()

    def cap(self, step_timeout: int) -> int:
        remaining = self.remaining()
        if remaining <= 0:
            raise SkillTimeoutError("install total deadline exceeded")
        return max(1, min(step_timeout, int(remaining)))


class DownloadWaiter:
    """Observe one downloader without deciding the install run's terminal state."""

    def __init__(
        self,
        gateway: InstallGateway,
        *,
        max_probe_failures: int = 3,
        initial_interval: float = 1.0,
        max_interval: float = 5.0,
    ) -> None:
        self._gateway = gateway
        self._max_probe_failures = max_probe_failures
        self._initial_interval = initial_interval
        self._max_interval = max_interval

    def wait(self, run: InstallRun, ctx: InstallContext) -> DownloadStatus:
        failures = 0
        interval = self._initial_interval
        while not run.is_terminal:
            try:
                status = run.probe()
                failures = 0
                if status is None:
                    time.sleep(0.1)
                    continue
            except SkillError as exc:
                failures += 1
                if failures >= self._max_probe_failures:
                    raise UncertainActionError(
                        "download probe failed three consecutive times"
                    ) from exc
                time.sleep(interval)
                interval = min(self._max_interval, interval * 2)
                continue

            if status.state is InstallState.DONE:
                if not status.artifact_exists:
                    raise UncertainActionError("downloader reported DONE without an artifact")
                run.complete_stage(InstallStage.DOWNLOAD)
                return status
            if status.state is InstallState.FAIL:
                raise InstallActionError(status.error or "download failed")
            if status.state is InstallState.CANCELLED:
                raise InstallCancelled(status.error or "download cancelled")
            if status.state is InstallState.UNKNOWN:
                raise UncertainActionError(status.error or "download outcome is unknown")

            time.sleep(interval)
            interval = min(self._max_interval, interval + 0.5)

        snapshot = run.progress()
        if snapshot.state is InstallState.CANCELLED:
            raise InstallCancelled(snapshot.error or "download cancelled")
        if snapshot.state is InstallState.UNKNOWN:
            raise UncertainActionError(snapshot.error or "download outcome is unknown")
        raise InstallActionError(snapshot.error or "download did not complete")


class CommitReconciler:
    """Confirm commit receipts through read-only probes."""

    def __init__(self, gateway: InstallGateway, *, max_attempts: int = 3) -> None:
        self._gateway = gateway
        self._max_attempts = max_attempts

    def receipt(self, ctx: InstallContext, result: ActionResult) -> CommitReceipt:
        try:
            receipt = CommitReceipt.model_validate(result.payload)
        except SkillValidationError as exc:
            raise UncertainActionError(f"invalid commit receipt: {exc}") from exc
        if receipt.install_id != ctx.install_id or receipt.skill_id != ctx.meta.skill_id:
            raise UncertainActionError("commit receipt install_id or skill_id does not match")
        return receipt

    def reconcile(
        self,
        ctx: InstallContext,
        original_error: str,
        *,
        is_terminal: Callable[[], bool],
    ) -> CommitReceipt:
        last_error = original_error
        for attempt in range(self._max_attempts):
            if is_terminal():
                raise UncertainActionError(last_error)
            result = self._gateway.probe_commit(ctx)
            if result.state is InstallState.DONE:
                return self.receipt(ctx, result)
            if result.state is InstallState.FAIL:
                raise InstallActionError(result.error or "commit failed")
            last_error = result.error or last_error
            if attempt < self._max_attempts - 1:
                time.sleep(0.5 * (attempt + 1))
        raise UncertainActionError(f"commit outcome could not be confirmed: {last_error}")
