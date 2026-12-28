"""SkillManager: the single orchestrator of skill resource management
(sec. 5.1), decoupled from any session (Pattern A).

Hierarchy:
- SkillManager itself is not bound to any session_id / workspace_dir; it only
  holds the transport/auth/local-config file paths; every public method takes
  session_id as its first (required) parameter and workspace_dir as the
  second addressing parameter (default DEFAULT_WORKSPACE_DIR), so each call
  addresses exactly one target skill management unit.
- Delegated component: SkillConfigManager (config.py, managing config and
  registry under a two-level key of (session_id, workspace_dir)).
- BoundSkillManager is an optional thin view layer: construction locks in one
  (session_id, workspace_dir), methods no longer take either, everything
  forwards to the same SkillManager, and it holds no independent state.

No cross-call caching (sec. 4.1): no L1 directory snapshot, no L2 body cache,
and no accompanying fingerprint/TTL/LRU/invalidation protocol; list rescans
the directory remotely on every call, get re-reads the body remotely on every
call, and every return reflects the state observed by this remote execution,
never substituting historical results for a fresh remote read.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable
from typing import TYPE_CHECKING, Any, Literal

from agentarts.sdk.skill.common import (
    validate_int_range,
    validate_str_not_null,
    validate_total_timeout,
)
from agentarts.sdk.skill.config import (
    DEFAULT_WORKSPACE_DIR,
    SkillConfig,
    SkillConfigManager,
)
from agentarts.sdk.skill.error import (
    SkillNotFoundError,
    SkillValidationError,
)
from agentarts.sdk.skill.install.install_executor import InstallExecutor
from agentarts.sdk.skill.install.install_gateway import InstallGateway
from agentarts.sdk.skill.install.install_registry import InstallRunManager
from agentarts.sdk.skill.models import (
    DEFAULT_TIMEOUT,
    MAX_TIMEOUT_SECONDS,
    CheckEnvResult,
    SkillContent,
    SkillEntry,
    SkillListResult,
    SkillMetaData,
    _parse_frontmatter_text,
)
from agentarts.sdk.skill.scripts import check_env, get, uninstall
from agentarts.sdk.skill.scripts import list as list_scripts
from agentarts.sdk.skill.scripts.common import exec_command

if TYPE_CHECKING:
    from agentarts.sdk.service.runtime_client import RuntimeClient
    from agentarts.sdk.skill.install.models import InstallProgress

logger = logging.getLogger(__name__)


class SkillManager:
    """Public core entry point (doc sec. 3), session-agnostic. Shared conventions:

    - Sandbox addressing: session_id is the required first parameter of every
      public method; workspace_dir is the second addressing parameter
      (default DEFAULT_WORKSPACE_DIR); (session_id, workspace_dir) together
      uniquely identify one skill management unit; an empty session_id raises
      SkillValidationError (400) -- it is never generated randomly and never
      implicitly falls back to Context (callers that need Context read it
      themselves and pass it in).
    - Auth: bearer_token is a required constructor parameter, passed through
      by SkillManager to RuntimeClient; the Context workload token is not
      read, and SkillManager does not depend on AgentArtsRuntimeContext.
    - Transport: runtime_client is a required constructor parameter injected
      by the caller; SkillManager never constructs a RuntimeClient
      internally -- endpoint / SSL / signing mode and other infrastructure
      context are managed by the application composition layer.
    - Directory resolution: when tmp_dir is not passed explicitly, the field
      of that unit's SkillConfig is used (unregistered units backfill the
      module default /tmp); workspace_dir, as part of the addressing key,
      cannot fall back to config and takes DEFAULT_WORKSPACE_DIR only when
      the caller omits it; explicit overrides go through the same path safety
      validation (invalid values raise 400).
    - No cross-call caching (sec. 4.1): list / get re-observe the target
      sandbox remotely on every call, reading no directory snapshot or body
      cache and carrying no fingerprint negotiation; every return reflects
      the state observed at execution time.
    - timeout can be overridden per remote call, capped at
      MAX_TIMEOUT_SECONDS (3600s).
    """

    def __init__(
        self,
        runtime_client: RuntimeClient,
        bearer_token: str | None = None,
        agent_name: str | None = None,
        endpoint: str | None = None,
        timeout: int = DEFAULT_TIMEOUT,
    ) -> None:
        """bearer_token is required (non-empty; empty raises
        SkillValidationError(400)) and serves as the credential for the
        Runtime data plane.

        runtime_client is required: the caller assembles the RuntimeClient at
        the application composition layer (endpoint, SSL, signing mode, and
        other infrastructure context); SkillManager does not construct it
        internally, to stay within the responsibility boundary of skill
        resource management.
        """
        validate_str_not_null(bearer_token, "bearer_token")
        self._bearer_token = bearer_token
        self.agent_name = agent_name
        self._endpoint = endpoint
        self.timeout = self._check_timeout(timeout)
        self._runtime_client = runtime_client
        self._config_manager = SkillConfigManager()
        self._install_run_manager = InstallRunManager()
        self._install_executor = InstallExecutor(
            gateway=InstallGateway(exec_fn=lambda *args, **kwargs: self.exec(*args, **kwargs)),
            config_manager=self._config_manager,
            install_run_manager=self._install_run_manager,
        )

    # ------------------------------------------------------------------
    # Config: purely local read/write keyed by (session_id, workspace_dir),
    # no remote calls (sec. 3.1 / sec. 3.2)
    # ------------------------------------------------------------------

    def set_config(self, session_id: str, config: SkillConfig) -> bool:
        """Replace the config entry of the (session_id, config.workspace_dir)
        unit in skill_config.json entirely.

        config was already validated by pydantic at construction time
        (including safe paths for workspace_dir / tmp_dir); configs of other
        units are unaffected.

        Returns:
            True on success; any failure raises a SkillError subclass.
        """
        validate_str_not_null(session_id, "session_id")
        return self._config_manager.set_config(session_id, config)

    def get_config(
        self, session_id: str, workspace_dir: str = DEFAULT_WORKSPACE_DIR
    ) -> SkillConfig:
        """Read the full config of the (session_id, workspace_dir) unit
        (including the items registry and default paths); unregistered units
        return validated defaults for the requested workspace_dir."""
        validate_str_not_null(session_id, "session_id")
        return self._config_manager.get_config(session_id, workspace_dir)

    # ------------------------------------------------------------------
    # Environment probing (sec. 3.8)
    # ------------------------------------------------------------------

    def check_env(
        self,
        session_id: str,
        *,
        tools: Iterable[str] | None = None,
        timeout: int | None = None,
    ) -> CheckEnvResult:
        """Probe the sandbox toolchain and return a dict of tool name ->
        availability."""
        validate_str_not_null(session_id, "session_id")
        script = check_env.render(list(tools) if tools else None)
        data = self.exec(
            script,
            {},
            action="check_env",
            session_id=session_id,
            timeout=timeout,
            template_kind="sh",
        )
        return CheckEnvResult(tools=data.get("tools", {}))

    # ------------------------------------------------------------------
    # Lifecycle actions
    # ------------------------------------------------------------------

    def install(
        self,
        session_id: str,
        workspace_dir: str,
        meta: SkillMetaData,
        *,
        force: bool = False,
        timeout: int | None = None,
        total_timeout: float = 1800,
    ) -> str:
        """Start an asynchronous installation and return its install ID.

        Progress and cancellation are controlled through this manager. Set
        force=True to explicitly retry an installation whose previous outcome
        is UNKNOWN; an active installation always conflicts.
        """
        validate_str_not_null(session_id, "session_id")
        if meta is not None and not isinstance(meta, SkillMetaData):
            meta = SkillMetaData.model_validate(meta)
        if meta is None or not meta.skill_id:
            raise SkillValidationError("meta.skill_id is required and must be non-empty")
        total_timeout = validate_total_timeout(total_timeout)
        step_timeout = self._check_timeout(timeout)
        run = self._install_executor.install(
            session_id,
            workspace_dir,
            meta,
            force=force,
            step_timeout=step_timeout,
            total_timeout=total_timeout,
        )
        return run.install_id

    def cancel_install(
        self,
        session_id: str,
        workspace_dir: str,
        skill_id: str,
        *,
        timeout: float | None = 30,
    ) -> InstallProgress:
        """Cancel the latest installation and return its latest snapshot."""
        validate_str_not_null(session_id, "session_id")
        validate_str_not_null(skill_id, "skill_id")
        run = self._install_run_manager.get(session_id, workspace_dir, skill_id)
        if run is None:
            raise SkillNotFoundError(f"no install run found for skill_id={skill_id!r}")
        return run.cancel(timeout=timeout)

    def install_progress(
        self,
        session_id: str,
        workspace_dir: str,
        skill_id: str,
    ) -> InstallProgress:
        """Return the latest installation snapshot for a skill."""
        validate_str_not_null(session_id, "session_id")
        validate_str_not_null(skill_id, "skill_id")
        run = self._install_run_manager.get(session_id, workspace_dir, skill_id)
        if run is None:
            raise SkillNotFoundError(f"no install run found for skill_id={skill_id!r}")
        return run.progress(refresh=True)

    def uninstall(
        self,
        session_id: str,
        workspace_dir: str,
        skill_id: str,
        *,
        ignore_missing: bool = False,
        timeout: int | None = None,
    ) -> None:
        """Delete the target directory (default <resolved
        workspace_dir>/<skill_id>, sec. 3.5).

        The local registry entry is kept (its on_disk becomes False);
        when the target does not exist, ignore_missing=True returns silently,
        otherwise SkillNotFoundError (404) is raised.
        """
        validate_str_not_null(session_id, "session_id")
        validate_str_not_null(skill_id, "skill_id")
        cfg = self.get_config(session_id, workspace_dir)
        try:
            self.exec(
                uninstall.TEMPLATE,
                {"workspace_dir": cfg.workspace_dir, "skill_id": skill_id},
                action="uninstall",
                session_id=session_id,
                timeout=timeout,
            )
        except SkillNotFoundError:
            if ignore_missing:
                return
            raise
        return

    def list(
        self,
        session_id: str,
        workspace_dir: str,
        *,
        max_results: int | None = None,
        timeout: int | None = None,
    ) -> SkillListResult:
        """Registry entries + on-disk flags, optionally merging orphan skills
        (sec. 3.6).

        Config options (defaults of include_orphan_skills / max_results) come
        from that (session_id, workspace_dir) unit's SkillConfig; every call
        rescans one level of the resolved workspace_dir remotely (no
        directory snapshot, no fingerprint); the remote script only returns
        directory paths, SKILL.md existence, and raw frontmatter text, while
        frontmatter semantics are parsed centrally by the skill models;
        on_disk of registry entries is determined by whether SKILL.md exists
        under each entry.directory_path; orphans are merged from this scan
        only when include_orphan_skills=True (directory_path points to the
        scanned directory).
        Results beyond max_results are truncated with truncated set.
        """
        validate_str_not_null(session_id, "session_id")
        cfg = self.get_config(session_id, workspace_dir)
        validate_int_range(max_results, key_name="max_results", max_val=100_000)
        limit = max_results if max_results is not None else cfg.max_results

        check_dirs = sorted({it.directory_path for it in cfg.items})
        data = self.exec(
            list_scripts.TEMPLATE,
            {"workspace_dir": cfg.workspace_dir, "check_dirs": check_dirs},
            action="list",
            session_id=session_id,
            timeout=timeout,
        )

        skills = data.get("skills", {})
        existing_dirs = set(data.get("existing_dirs", []))
        items: list[SkillEntry] = []
        registered_ids: set[str] = set()
        for item in cfg.items:
            registered_ids.add(item.skill_id)
            items.append(item.model_copy(update={"on_disk": item.directory_path in existing_dirs}))

        if cfg.include_orphan_skills:
            for sid in sorted(skills):
                if sid in registered_ids:
                    continue
                scan_entry = skills.get(sid) or {}
                fm = _parse_frontmatter_text(scan_entry.get("frontmatter"))
                items.append(
                    SkillEntry(
                        skill_id=sid,
                        meta=SkillMetaData.from_frontmatter(fm, sid),
                        directory_path=scan_entry.get("path")
                        or f"{cfg.workspace_dir.rstrip('/')}/{sid}",
                        on_disk=True,
                    )
                )

        truncated = len(items) > limit
        return SkillListResult(items=items[:limit], truncated=truncated)

    def get(
        self,
        session_id: str,
        workspace_dir: str,
        skill_id: str,
        *,
        timeout: int | None = None,
    ) -> SkillContent:
        """Read a single skill, always returning the current full SKILL.md
        body (sec. 3.7, no caching).

        Every call reads the current text remotely, carrying no historical
        fingerprint and not accepting an unchanged empty-body response;
        meta prefers the registry record of that session (frontmatter
        backfills empty provided values; a mismatch only warns, never
        overrides); orphan meta comes from frontmatter;
        raises SkillNotFoundError (404) when not found.
        """
        validate_str_not_null(session_id, "session_id")
        validate_str_not_null(skill_id, "skill_id")
        cfg = self.get_config(session_id, workspace_dir)

        data = self.exec(
            get.TEMPLATE,
            {"workspace_dir": cfg.workspace_dir, "skill_id": skill_id},
            action="get",
            session_id=session_id,
            timeout=timeout,
        )

        text = data.get("content", "")
        directory_path = data.get("directory_path") or ""
        expected_dir = f"{cfg.workspace_dir.rstrip('/')}/{skill_id}"
        item = next(
            (
                it
                for it in cfg.items
                if it.skill_id == skill_id and it.directory_path == expected_dir
            ),
            None,
        ) or next((it for it in cfg.items if it.skill_id == skill_id), None)

        return SkillContent.from_skill_md(
            text,
            skill_id=skill_id,
            directory_path=directory_path or expected_dir,
            base_meta=item.meta if item is not None else None,
        )

    def close(self, timeout: float = 30) -> None:
        """Request cancellation of all active installations owned by this manager."""
        for run in self._install_run_manager.list():
            if not run.is_terminal:
                run.cancel(timeout=timeout)

    # ------------------------------------------------------------------
    # View factory and internals (doc sec. 5.1 / sec. 5.2)
    # ------------------------------------------------------------------

    def for_session(
        self, session_id: str, workspace_dir: str = DEFAULT_WORKSPACE_DIR
    ) -> BoundSkillManager:
        """Create a thin view (BoundSkillManager) keyed solely by
        (session_id, workspace_dir), sharing this manager's state."""
        return BoundSkillManager(self, session_id, workspace_dir)

    def _check_timeout(self, timeout: int | None) -> int:
        return validate_int_range(
            timeout,
            key_name="timeout",
            max_val=MAX_TIMEOUT_SECONDS,
            default=getattr(self, "timeout", DEFAULT_TIMEOUT),
        )

    def exec(
        self,
        template: str,
        params: dict[str, Any],
        *,
        action: str,
        session_id: str,
        timeout: int | None = None,
        template_kind: Literal["python", "sh"] = "python",
    ) -> dict[str, Any]:
        """Unified remote execution entry point: binds the manager's fixed
        state; callers only pass the parameters that vary."""
        return exec_command(
            template=template,
            params=params,
            action=action,
            session_id=session_id,
            runtime_client=self._runtime_client,
            bearer_token=self._bearer_token,
            agent_name=self.agent_name,
            endpoint=self._endpoint,
            timeout=self._check_timeout(timeout),
            template_kind=template_kind,
        )


# todo: I will add the thin view layer myself later; do not add it for now
