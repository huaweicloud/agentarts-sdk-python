"""Orchestrates the remote installation workflow for one skill attempt."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING
from uuid import uuid4

from agentarts.sdk.skill.error import SkillError
from agentarts.sdk.skill.install.errors import (
    InstallActionError,
    InstallCancelled,
    UncertainActionError,
)
from agentarts.sdk.skill.install.install_policy import (
    CommitReconciler,
    Deadline,
    DownloadWaiter,
)
from agentarts.sdk.skill.install.install_run import InstallRun
from agentarts.sdk.skill.install.models import (
    ActionResult,
    CommitReceipt,
    InstallCancelReason,
    InstallContext,
    InstallStage,
    InstallState,
)
from agentarts.sdk.skill.models import SkillEntry, SkillMetaData

if TYPE_CHECKING:
    from agentarts.sdk.skill.config import SkillConfigManager
    from agentarts.sdk.skill.install.install_gateway import InstallGateway
    from agentarts.sdk.skill.install.install_registry import InstallRunManager

logger = logging.getLogger(__name__)


class InstallExecutor:
    """Own the download/verify/extract/commit/cleanup use case."""

    def __init__(
        self,
        *,
        gateway: InstallGateway,
        config_manager: SkillConfigManager,
        install_run_manager: InstallRunManager,
    ) -> None:
        self._gateway = gateway
        self._config_manager = config_manager
        self._install_run_manager = install_run_manager
        self._download_waiter = DownloadWaiter(gateway)
        self._commit_reconciler = CommitReconciler(gateway)

    def install(
        self,
        session_id: str,
        workspace_dir: str,
        meta: SkillMetaData,
        *,
        force: bool = False,
        step_timeout: int,
        total_timeout: float,
    ) -> InstallRun:
        cfg = self._config_manager.get_config(session_id, workspace_dir)
        skill_id = meta.skill_id
        directory_path = f"{cfg.workspace_dir.rstrip('/')}/{skill_id}"
        install_id = uuid4().hex
        params = {
            **meta.model_copy(deep=True).model_dump(),
            "workspace_dir": cfg.workspace_dir,
            "tmp_dir": cfg.tmp_dir,
            "directory_path": directory_path,
            "install_id": install_id,
            "timestamp": install_id,
            "force": force,
        }
        context = InstallContext(
            session_id=session_id,
            install_id=install_id,
            workspace_dir=cfg.workspace_dir,
            directory_path=directory_path,
            params=params,
            meta=meta.model_copy(deep=True),
            step_timeout=step_timeout,
            deadline=Deadline(total_timeout),
        )
        run: InstallRun
        run = InstallRun(
            install_id=install_id,
            session_id=session_id,
            workspace_dir=cfg.workspace_dir,
            skill_id=skill_id,
            directory_path=directory_path,
            total_timeout=total_timeout,
            probe_callback=lambda: self._gateway.probe_download(context),
            cancel_callback=lambda: self._gateway.cancel(
                context,
                run.progress().reason or InstallCancelReason.USER,
            ),
            on_terminal=self._install_run_manager.release,
        )
        self._install_run_manager.register(run, force=force)
        run.start(lambda current: self._execute_install(current, context))
        return run

    def _execute_install(self, run: InstallRun, ctx: InstallContext) -> None:
        try:
            self._download(run, ctx)
            self._run_stage(run, ctx, InstallStage.VERIFY)
            self._run_stage(run, ctx, InstallStage.EXTRACT)
            receipt = self._commit_with_reconciliation(run, ctx)
            entry = self._build_entry(ctx, receipt)
            self._config_manager.upsert_item(
                run.session_id,
                run.workspace_dir,
                entry,
            )
            if run.succeed(entry):
                self._cleanup(ctx)
        except InstallCancelled as exc:
            run.cancelled(str(exc) or None)
        except UncertainActionError as exc:
            run.unknown(str(exc))
        except InstallActionError as exc:
            run.fail(str(exc))
        except Exception as exc:
            logger.exception("unexpected installation error for %s", run.install_id)
            run.fail(f"internal installation error: {type(exc).__name__}: {exc}")

    def _download(self, run: InstallRun, ctx: InstallContext) -> None:
        self._ensure_active(run)
        run.set_stage(InstallStage.DOWNLOAD)
        result = self._gateway.submit_download(ctx)
        if result.state in (
            InstallState.PENDING,
            InstallState.RUNNING,
            InstallState.DONE,
            InstallState.UNKNOWN,
        ):
            run.mark_remote_ready()
        elif result.state is InstallState.CANCELLED:
            raise InstallCancelled(result.error or "download cancelled")
        else:
            raise InstallActionError(result.error or "download submission failed")
        self._download_waiter.wait(run, ctx)

    def _run_stage(
        self,
        run: InstallRun,
        ctx: InstallContext,
        stage: InstallStage,
    ) -> None:
        self._ensure_active(run)
        run.set_stage(stage)
        if stage is InstallStage.VERIFY:
            result = self._gateway.verify(ctx)
        elif stage is InstallStage.EXTRACT:
            result = self._gateway.extract(ctx)
        else:
            raise ValueError(f"unsupported standard install stage: {stage}")
        self._require_done(result, stage)
        run.complete_stage(stage)

    def _commit_with_reconciliation(
        self,
        run: InstallRun,
        ctx: InstallContext,
    ) -> CommitReceipt:
        self._ensure_active(run)
        run.set_stage(InstallStage.COMMIT)
        result = self._gateway.commit(ctx)
        if result.state is InstallState.UNKNOWN:
            return self._commit_reconciler.reconcile(
                ctx,
                result.error or "commit outcome is unknown",
                is_terminal=lambda: run.is_terminal,
            )
        if result.state is InstallState.CANCELLED:
            raise InstallCancelled(result.error or "commit cancelled")
        if result.state is not InstallState.DONE:
            raise InstallActionError(result.error or "commit failed")
        return self._commit_reconciler.receipt(ctx, result)

    @staticmethod
    def _require_done(result: ActionResult, stage: InstallStage) -> None:
        if result.state is InstallState.DONE:
            return
        if result.state is InstallState.CANCELLED:
            raise InstallCancelled(result.error or f"{stage.value} cancelled")
        if result.state is InstallState.UNKNOWN:
            raise UncertainActionError(
                result.error or f"{stage.value} outcome could not be confirmed"
            )
        raise InstallActionError(result.error or f"{stage.value} failed")

    @staticmethod
    def _build_entry(ctx: InstallContext, receipt: CommitReceipt) -> SkillEntry:
        try:
            return SkillEntry.from_install_receipt(receipt, base_meta=ctx.meta)
        except SkillError as exc:
            raise InstallActionError(str(exc)) from exc

    def _cleanup(self, ctx: InstallContext) -> None:
        result = self._gateway.cleanup(ctx)
        if result.state is not InstallState.DONE:
            logger.warning(
                "failed to clean install attempt %s: %s",
                ctx.install_id,
                result.error or result.state.value,
            )

    @staticmethod
    def _ensure_active(run: InstallRun) -> None:
        if run.cancel_requested:
            raise InstallCancelled("installation cancellation requested")
        if not run.is_terminal:
            return
        snapshot = run.progress()
        if snapshot.state is InstallState.CANCELLED:
            raise InstallCancelled(snapshot.error or "installation cancelled")
        if snapshot.state is InstallState.UNKNOWN:
            raise UncertainActionError(snapshot.error or "installation outcome is unknown")
        raise InstallActionError(snapshot.error or "installation is already terminal")
