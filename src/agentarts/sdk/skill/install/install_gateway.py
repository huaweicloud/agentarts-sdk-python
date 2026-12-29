"""Adapter between SDK installation policies and remote script protocols."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from agentarts.sdk.skill.error import SkillError, SkillTimeoutError
from agentarts.sdk.skill.install.models import (
    ActionResult,
    DownloadStatus,
    InstallCancelReason,
    InstallContext,
    InstallState,
)
from agentarts.sdk.skill.scripts.install import actions, cancel, status, submit

ExecFn = Callable[..., dict[str, Any]]


class InstallGateway:
    """Execute remote installation actions without owning local run state."""

    def __init__(self, *, exec_fn: ExecFn) -> None:
        self._exec = exec_fn

    def submit_download(self, ctx: InstallContext) -> ActionResult:
        try:
            params = dict(ctx.params)
            params["download_timeout"] = ctx.deadline.cap(ctx.step_timeout)
        except SkillTimeoutError as exc:
            return self._error_result(InstallState.UNKNOWN, exc)
        return self._execute(
            submit.SUBMIT_TEMPLATE,
            submit.prepare_submit_params(params),
            ctx=ctx,
            action="install_download",
        )

    def probe_download(self, ctx: InstallContext) -> DownloadStatus:
        data = self._exec(
            status.TEMPLATE,
            ctx.params,
            action="install_status",
            session_id=ctx.session_id,
            timeout=ctx.deadline.cap(ctx.step_timeout),
        )
        return DownloadStatus.model_validate(data)

    def cancel(
        self,
        ctx: InstallContext,
        reason: InstallCancelReason,
    ) -> ActionResult:
        return self._execute(
            cancel.TEMPLATE,
            {**ctx.params, "reason": reason.value},
            ctx=ctx,
            action="install_cancel",
            respect_deadline=False,
            failure_state=InstallState.UNKNOWN,
        )

    def verify(self, ctx: InstallContext) -> ActionResult:
        return self._execute(
            actions.TEMPLATE,
            {**ctx.params, "step": "VERIFY"},
            ctx=ctx,
            action="install_verify",
        )

    def extract(self, ctx: InstallContext) -> ActionResult:
        return self._execute(
            actions.TEMPLATE,
            {**ctx.params, "step": "EXTRACT"},
            ctx=ctx,
            action="install_extract",
        )

    def commit(self, ctx: InstallContext) -> ActionResult:
        return self._execute(
            actions.TEMPLATE,
            {**ctx.params, "step": "COMMIT"},
            ctx=ctx,
            action="install_commit",
        )

    def probe_commit(self, ctx: InstallContext) -> ActionResult:
        return self._execute(
            actions.TEMPLATE,
            {**ctx.params, "step": "PROBE_COMMIT"},
            ctx=ctx,
            action="install_probe_commit",
        )

    def cleanup(self, ctx: InstallContext) -> ActionResult:
        return self._execute(
            actions.TEMPLATE,
            {**ctx.params, "step": "CLEANUP"},
            ctx=ctx,
            action="install_cleanup",
        )

    def _execute(
        self,
        template: str,
        params: dict[str, Any],
        *,
        ctx: InstallContext,
        action: str,
        respect_deadline: bool = True,
        failure_state: InstallState = InstallState.FAIL,
    ) -> ActionResult:
        try:
            timeout = ctx.deadline.cap(ctx.step_timeout) if respect_deadline else ctx.step_timeout
            data = self._exec(
                template,
                params,
                action=action,
                session_id=ctx.session_id,
                timeout=timeout,
            )
        except SkillTimeoutError as exc:
            return self._error_result(InstallState.UNKNOWN, exc)
        except SkillError as exc:
            return self._error_result(failure_state, exc)
        return self._parse_result(data)

    @staticmethod
    def _parse_result(data: dict[str, Any]) -> ActionResult:
        if not isinstance(data, dict):
            return ActionResult(
                state=InstallState.UNKNOWN,
                error="remote action returned a non-object result",
            )
        try:
            state = InstallState(data.get("state"))
        except (TypeError, ValueError):
            state = InstallState.UNKNOWN
        payload = data.get("result")
        error = data.get("error")
        if state is InstallState.UNKNOWN and not error:
            error = "remote action outcome is unknown"
        return ActionResult(
            state=state,
            payload=payload if isinstance(payload, dict) else {},
            error=str(error) if error else None,
        )

    @staticmethod
    def _error_result(state: InstallState, exc: Exception) -> ActionResult:
        return ActionResult(state=state, error=str(exc))
