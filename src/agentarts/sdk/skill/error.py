"""Exception hierarchy of the skill module.

Corresponds to design doc .doc/add_skill_module.md sec. 2.2:
all exceptions inherit SkillError(RuntimeError); the base class carries an
http_code attribute so agents can surface it through an HTTP interface.
Business failures of asynchronous installs are retained in installation
progress snapshots rather than raised by progress queries or cancellation.
"""

from __future__ import annotations


class SkillError(RuntimeError):
    """Base exception. http_code is a class attribute and can be overridden
    per instance via the constructor.

    Unclassified remote execution failures use the base class itself,
    http_code defaults to 500, and remote stderr plus exit code are attached
    (remote_stderr / exit_code).
    """

    http_code: int = 500

    def __init__(
        self,
        message: str = "",
        *,
        http_code: int | None = None,
        remote_stderr: str | None = None,
        exit_code: int | None = None,
    ) -> None:
        super().__init__(message)
        if http_code is not None:
            self.http_code = http_code
        self.remote_stderr = remote_stderr
        self.exit_code = exit_code


class SkillValidationError(SkillError):
    """Parameter validation failed (400): invalid url / workspace_dir /
    tmp_dir, empty skill_id, missing or empty session_id."""

    http_code = 400


class SkillUnauthorizedError(SkillError):
    """Authentication failed (401): token missing or expired, invalid AK/SK."""

    http_code = 401


class SkillNotFoundError(SkillError):
    """Target not found (404): the target skill_id does not exist (remote
    exit code 4) or the target sandbox does not exist."""

    http_code = 404


class SkillAlreadyExistsError(SkillError):
    """Install target already exists and no overwrite was requested
    (409, remote exit code 3)."""

    http_code = 409


class SkillUpstreamError(SkillError):
    """Upstream operations inside the sandbox failed, such as download,
    extraction, or checksum verification (502)."""

    http_code = 502


class SkillTimeoutError(SkillError):
    """Remote command execution timed out (504)."""

    http_code = 504
