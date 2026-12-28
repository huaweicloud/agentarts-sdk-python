"""Thread-safe control object for one SDK-controlled Skill installation."""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from datetime import datetime, timezone
from typing import TYPE_CHECKING

from agentarts.sdk.skill.error import SkillError
from agentarts.sdk.skill.install.models import (
    ActionResult,
    DownloadStatus,
    InstallCancelReason,
    InstallProgress,
    InstallStage,
    InstallState,
)

if TYPE_CHECKING:
    from agentarts.sdk.skill.models import SkillEntry

logger = logging.getLogger(__name__)

TERMINAL_STATES = frozenset(
    {
        InstallState.DONE,
        InstallState.FAIL,
        InstallState.CANCELLED,
        InstallState.UNKNOWN,
    }
)

ProbeCallback = Callable[[], DownloadStatus]
CancelCallback = Callable[[], ActionResult]
WorkerCallback = Callable[["InstallRun"], None]
TerminalCallback = Callable[["InstallRun"], None]


class _InstallStateMachine:
    """Own snapshots and domain transitions; synchronization lives in InstallRun."""

    def __init__(self, directory_path: str) -> None:
        self.snapshot = InstallProgress(
            state=InstallState.PENDING,
            directory_path=directory_path,
            updated_at=datetime.now(timezone.utc),
        )
        self.result: SkillEntry | None = None

    @property
    def is_terminal(self) -> bool:
        return self.snapshot.state in TERMINAL_STATES

    def start(self) -> None:
        self.snapshot.state = InstallState.RUNNING
        self._touch()

    def set_stage(self, stage: InstallStage) -> None:
        if self.is_terminal:
            return
        self.snapshot.stage = stage
        self._touch()

    def complete_stage(self, stage: InstallStage) -> None:
        if self.is_terminal:
            return
        if stage not in self.snapshot.completed_stages:
            self.snapshot.completed_stages.append(stage)
        self._touch()

    def update_download(self, values: dict[str, object]) -> None:
        for field in ("downloaded_bytes", "total_bytes", "percent"):
            if field in values:
                setattr(self.snapshot, field, values[field])
        self._touch()

    def apply_download_probe(self, status: DownloadStatus) -> None:
        self.snapshot.downloaded_bytes = status.downloaded_bytes
        self.snapshot.total_bytes = status.total_bytes
        self.snapshot.percent = status.percent
        if status.updated_at is not None:
            self.snapshot.updated_at = status.updated_at
        else:
            self._touch()
        if status.state is InstallState.FAIL:
            self._set_terminal(InstallState.FAIL, status.error)
        elif status.state is InstallState.CANCELLED:
            self._set_terminal(InstallState.CANCELLED, status.error)
        elif status.state is InstallState.UNKNOWN:
            self._set_terminal(
                InstallState.UNKNOWN,
                status.error or "download outcome could not be confirmed",
            )

    def request_cancel(self, reason: InstallCancelReason) -> None:
        if self.snapshot.reason is None:
            self.snapshot.reason = reason
        self.snapshot.state = InstallState.CANCELLING
        self._touch()

    def succeed(self, entry: SkillEntry) -> bool:
        if self.is_terminal:
            return False
        self.result = entry.model_copy(deep=True)
        self.snapshot.directory_path = entry.directory_path
        self.snapshot.completed_stages = list(InstallStage)
        self.snapshot.percent = 100.0
        self.snapshot.stage = InstallStage.COMMIT
        return self._set_terminal(InstallState.DONE)

    def fail(self, error: str) -> bool:
        return self._set_terminal(InstallState.FAIL, error)

    def unknown(self, error: str) -> bool:
        return self._set_terminal(InstallState.UNKNOWN, error)

    def cancelled(self, error: str | None) -> bool:
        return self._set_terminal(InstallState.CANCELLED, error)

    def _set_terminal(self, state: InstallState, error: str | None = None) -> bool:
        if self.is_terminal:
            return False
        self.snapshot.state = state
        self.snapshot.error = error
        self._touch()
        return True

    def _touch(self) -> None:
        self.snapshot.updated_at = datetime.now(timezone.utc)


class InstallRun:
    """Own synchronization, cancellation, probing, and one install state machine."""

    def __init__(
        self,
        *,
        install_id: str,
        session_id: str,
        workspace_dir: str,
        skill_id: str,
        directory_path: str,
        total_timeout: float = 1800,
        probe_callback: ProbeCallback | None = None,
        cancel_callback: CancelCallback | None = None,
        on_terminal: TerminalCallback | None = None,
    ) -> None:
        if not isinstance(total_timeout, (int, float)) or isinstance(total_timeout, bool):
            raise ValueError("total_timeout must be a positive number")
        if total_timeout <= 0:
            raise ValueError("total_timeout must be a positive number")
        self.install_id = install_id
        self.session_id = session_id
        self.workspace_dir = workspace_dir
        self.skill_id = skill_id
        self.key = (session_id, workspace_dir, skill_id)
        self.total_timeout = float(total_timeout)
        self._probe_callback = probe_callback
        self._cancel_callback = cancel_callback
        self._on_terminal = on_terminal

        self._state = _InstallStateMachine(directory_path)
        self._lock = threading.RLock()
        self._condition = threading.Condition(self._lock)
        self._probe_lock = threading.Lock()
        self._cancel_lock = threading.Lock()
        self._cancel_event = threading.Event()
        self._remote_ready = False
        self._cancel_sent = False
        self._started = False
        self._terminal_callback_called = False
        self._probe_version = 0
        self._worker: threading.Thread | None = None
        self._timer = threading.Timer(self.total_timeout, self._expire)
        self._timer.daemon = True

    @property
    def result(self) -> SkillEntry | None:
        with self._lock:
            return self._state.result.model_copy(deep=True) if self._state.result else None

    @property
    def is_terminal(self) -> bool:
        with self._lock:
            return self._state.is_terminal

    @property
    def cancel_requested(self) -> bool:
        return self._cancel_event.is_set()

    @property
    def remote_ready(self) -> bool:
        with self._lock:
            return self._remote_ready

    def start(self, worker: WorkerCallback) -> None:
        with self._lock:
            if self._started:
                raise RuntimeError("install run has already been started")
            self._started = True
            self._state.start()
            self._worker = threading.Thread(
                target=self._run_worker,
                args=(worker,),
                name=f"skill-install-{self.install_id}",
                daemon=True,
            )
            self._timer.start()
            self._worker.start()
            self._condition.notify_all()

    def _run_worker(self, worker: WorkerCallback) -> None:
        try:
            worker(self)
        except Exception as exc:
            logger.exception("unexpected install worker error for %s", self.install_id)
            self.fail(f"internal install worker error: {type(exc).__name__}: {exc}")
        finally:
            with self._lock:
                self._timer.cancel()
                self._condition.notify_all()

    def progress(self, *, refresh: bool = False) -> InstallProgress:
        if refresh:
            with self._lock:
                snapshot = self._state.snapshot
                should_probe = (
                    snapshot.state in (InstallState.RUNNING, InstallState.CANCELLING)
                    and snapshot.stage is InstallStage.DOWNLOAD
                    and self._remote_ready
                )
            if should_probe:
                self.probe()
        return self._copy_snapshot()

    def wait(self, timeout: float | None = 60) -> InstallProgress:
        deadline = None if timeout is None else time.monotonic() + self._validate_wait(timeout)
        with self._condition:
            while self._state.snapshot.state not in TERMINAL_STATES:
                remaining = None if deadline is None else deadline - time.monotonic()
                if remaining is not None and remaining <= 0:
                    break
                self._condition.wait(remaining)
            return self._state.snapshot.model_copy(deep=True)

    def cancel(self, timeout: float | None = 30) -> InstallProgress:
        return self._request_cancel(InstallCancelReason.USER, timeout)

    def _expire(self) -> None:
        self._request_cancel(InstallCancelReason.TIMEOUT, 0)

    def _request_cancel(
        self,
        reason: InstallCancelReason,
        timeout: float | None,
    ) -> InstallProgress:
        wait_timeout = self._validate_wait(timeout) if timeout is not None else None
        with self._condition:
            if self._state.snapshot.state in (
                InstallState.DONE,
                InstallState.FAIL,
                InstallState.CANCELLED,
            ):
                return self._state.snapshot.model_copy(deep=True)
            if self._state.snapshot.state is InstallState.UNKNOWN:
                self._cancel_sent = False
                self._terminal_callback_called = False
            self._state.request_cancel(reason)
            self._cancel_event.set()
            remote_ready = self._remote_ready
            self._condition.notify_all()
        if remote_ready:
            self._send_remote_cancel()
        return self.wait(wait_timeout)

    def mark_remote_ready(self) -> None:
        with self._condition:
            if self._state.is_terminal:
                return
            self._remote_ready = True
            should_cancel = self._cancel_event.is_set()
            self._condition.notify_all()
        if should_cancel:
            self._send_remote_cancel()

    def _send_remote_cancel(self) -> ActionResult | None:
        with self._cancel_lock:
            with self._lock:
                if self._cancel_sent or not self._remote_ready or self._state.is_terminal:
                    return None
                self._cancel_sent = True
            if self._cancel_callback is None:
                return None
            try:
                response = self._cancel_callback()
            except SkillError as exc:
                self.unknown(f"cancel outcome could not be confirmed: {exc}")
                return None
            except Exception as exc:
                logger.exception("unexpected cancel callback error for %s", self.install_id)
                self.unknown(f"internal cancel error: {type(exc).__name__}: {exc}")
                return None
            if response.state is InstallState.CANCELLED:
                self.cancelled(error=response.error)
            elif response.state is InstallState.UNKNOWN:
                self.unknown(response.error or "cancel outcome could not be confirmed")
            return response

    def probe(self) -> DownloadStatus | None:
        with self._lock:
            version = self._probe_version
        with self._probe_lock:
            with self._lock:
                if version != self._probe_version:
                    return None
                if self._state.is_terminal or not self._remote_ready:
                    return None
            if self._probe_callback is None:
                return None
            response = self._probe_callback()
            with self._condition:
                self._probe_version += 1
                self._state.apply_download_probe(response)
                self._condition.notify_all()
            self._notify_terminal()
            return response

    def set_stage(self, stage: InstallStage) -> None:
        with self._condition:
            self._state.set_stage(stage)
            self._condition.notify_all()

    def complete_stage(self, stage: InstallStage) -> None:
        with self._condition:
            self._state.complete_stage(stage)
            self._condition.notify_all()

    def update_download(self, **values: object) -> None:
        with self._condition:
            self._state.update_download(values)
            self._condition.notify_all()

    def succeed(self, entry: SkillEntry) -> bool:
        with self._condition:
            changed = self._state.succeed(entry)
            if changed:
                self._timer.cancel()
                self._condition.notify_all()
        self._notify_terminal()
        return changed

    def fail(self, error: str) -> bool:
        with self._condition:
            changed = self._state.fail(error)
            if changed:
                self._timer.cancel()
                self._condition.notify_all()
        self._notify_terminal()
        return changed

    def unknown(self, error: str) -> bool:
        with self._condition:
            changed = self._state.unknown(error)
            if changed:
                self._timer.cancel()
                self._condition.notify_all()
        self._notify_terminal()
        return changed

    def cancelled(self, error: str | None = None) -> bool:
        with self._condition:
            changed = self._state.cancelled(error)
            if changed:
                self._timer.cancel()
                self._condition.notify_all()
        self._notify_terminal()
        return changed

    def _notify_terminal(self) -> None:
        with self._lock:
            if not self._state.is_terminal or self._terminal_callback_called:
                return
            self._terminal_callback_called = True
            callback = self._on_terminal
        if callback is not None:
            callback(self)

    def _copy_snapshot(self) -> InstallProgress:
        with self._lock:
            return self._state.snapshot.model_copy(deep=True)

    @staticmethod
    def _validate_wait(timeout: float | None) -> float:
        if not isinstance(timeout, (int, float)) or isinstance(timeout, bool) or timeout < 0:
            raise ValueError("timeout must be a non-negative number or None")
        return float(timeout)
