"""In-memory identity and concurrency index for Skill install runs."""

from __future__ import annotations

import threading

from agentarts.sdk.skill.error import SkillAlreadyExistsError, SkillNotFoundError
from agentarts.sdk.skill.install.install_run import TERMINAL_STATES, InstallRun
from agentarts.sdk.skill.install.models import InstallState


class InstallRunManager:
    """Index runs without starting threads or performing remote I/O."""

    def __init__(self) -> None:
        self._runs: dict[str, InstallRun] = {}
        self._latest: dict[tuple[str, str, str], str] = {}
        self._active: dict[tuple[str, str, str], str] = {}
        self._lock = threading.RLock()

    def register(self, run: InstallRun, *, force: bool = False) -> str:
        with self._lock:
            if run.install_id in self._runs:
                raise SkillAlreadyExistsError(f"install_id already registered: {run.install_id}")
            active_id = self._active.get(run.key)
            active = self._runs.get(active_id) if active_id is not None else None
            if active is not None and not active.is_terminal:
                raise SkillAlreadyExistsError(
                    f"an install is already active for skill_id={run.skill_id!r}"
                )
            latest_id = self._latest.get(run.key)
            if latest_id is not None:
                latest = self._runs[latest_id]
                if latest.progress().state is InstallState.UNKNOWN and not force:
                    raise SkillAlreadyExistsError(
                        "the previous install outcome is UNKNOWN; reconcile it and retry with "
                        "force=True"
                    )
                self.discard(latest_id)
            self._runs[run.install_id] = run
            self._latest[run.key] = run.install_id
            self._active[run.key] = run.install_id
            return run.install_id

    def get(self, session_id: str, workspace_dir: str, skill_id: str) -> InstallRun | None:
        with self._lock:
            install_id = self._latest.get((session_id, workspace_dir, skill_id))
            return self._runs.get(install_id) if install_id is not None else None

    def get_by_id(self, install_id: str) -> InstallRun:
        with self._lock:
            try:
                return self._runs[install_id]
            except KeyError as exc:
                raise SkillNotFoundError(f"install run not found: {install_id}") from exc

    def release(self, run: InstallRun) -> None:
        with self._lock:
            if run.progress().state not in TERMINAL_STATES:
                return
            if (
                run.progress().state is not InstallState.UNKNOWN
                and self._active.get(run.key) == run.install_id
            ):
                del self._active[run.key]

    def discard(self, install_id: str) -> InstallRun:
        with self._lock:
            run = self.get_by_id(install_id)
            if run.progress().state not in TERMINAL_STATES:
                raise SkillAlreadyExistsError("only a terminal install run can be discarded")
            del self._runs[install_id]
            if self._latest.get(run.key) == install_id:
                del self._latest[run.key]
            if self._active.get(run.key) == install_id:
                del self._active[run.key]
            return run

    def list(self) -> list[InstallRun]:
        with self._lock:
            return list(self._runs.values())
