"""Cooperative cancellation primitives for remote install scripts."""

from __future__ import annotations

__all__ = ["CANCELLATION_TEMPLATE"]

CANCELLATION_TEMPLATE: str = r"""
import time


class InstallCancelled(Exception):
    pass


class InstallDeadlineExceeded(Exception):
    pass


class CancellationToken:
    def __init__(self, store, *, deadline=None, cancel_message="cancellation requested"):
        self.store = store
        self.deadline = deadline
        self.cancel_message = cancel_message

    @property
    def requested(self):
        return self.store.layout.cancel.exists()

    def request(self, reason):
        self.store.write_cancel(reason)

    def check(self):
        if self.requested:
            raise InstallCancelled(self.cancel_message)
        if self.deadline is not None and time.monotonic() >= self.deadline:
            raise InstallDeadlineExceeded("download deadline exceeded")


def build_attempt_context(
    params,
    attempt_dir,
    *,
    deadline=None,
    cancel_message="cancellation requested",
):
    request = AttemptParams.from_mapping(params)
    store = AttemptStore(attempt_dir)
    cancellation = CancellationToken(
        store,
        deadline=deadline,
        cancel_message=cancel_message,
    )
    return AttemptContext(
        request=request,
        store=store,
        cancellation=cancellation,
    )
"""
