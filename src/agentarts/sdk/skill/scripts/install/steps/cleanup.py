"""Attempt-directory cleanup stage executed by a short SDK-driven action."""

from __future__ import annotations

__all__ = ["CLEANUP_TEMPLATE"]

CLEANUP_TEMPLATE: str = r"""
def cleanup(attempt_dir):
    shutil.rmtree(attempt_dir, ignore_errors=True)
"""
