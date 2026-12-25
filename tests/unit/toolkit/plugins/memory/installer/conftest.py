"""Pytest configuration for the agentarts memory installer tests.

The installer lives in ``agentarts.toolkit.plugins.memory.installer`` and is
importable once the SDK is installed (editable).  No sys.path hacks needed.
"""

from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def isolate_installer_home(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Keep installer paths inside the test home on both POSIX and Windows."""
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    # Hermes checks these before falling back to ~/.hermes. Tests can override them.
    monkeypatch.delenv("HERMES_HOME", raising=False)
    monkeypatch.delenv("LOCALAPPDATA", raising=False)
