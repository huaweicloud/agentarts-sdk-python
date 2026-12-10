"""Golden-output regression for the destroy operation after moving it to the
management-plane client built on the generated AgentArts SDK.

The generated client is faked, so no network access occurs. Assertions cover the
return value and the exact user-facing messages, which must stay unchanged.
"""

import logging
from types import SimpleNamespace

import pytest

from agentarts.toolkit.operations.runtime import destroy as destroy_mod

NAME = "demo-agent"
REGION = "cn-southwest-2"


class FakeApi:
    def __init__(self, items, delete_exc=None):
        self._items = items
        self._delete_exc = delete_exc
        self.list_calls = []
        self.delete_calls = []

    def list_core_runtimes(self, request):
        self.list_calls.append(request)
        return SimpleNamespace(items=self._items)

    def delete_core_runtime(self, request):
        self.delete_calls.append(request)
        if self._delete_exc is not None:
            raise self._delete_exc
        return SimpleNamespace()


@pytest.fixture
def harness(monkeypatch):
    messages = []
    monkeypatch.setattr(destroy_mod, "echo_success", lambda m: messages.append(("success", m)))
    monkeypatch.setattr(destroy_mod, "echo_error", lambda m: messages.append(("error", m)))
    monkeypatch.setattr(destroy_mod, "echo_info", lambda t, m: messages.append(("info", t)))
    monkeypatch.setattr(destroy_mod, "console", SimpleNamespace(print=lambda *a, **k: None))

    def install(api):
        monkeypatch.setattr(
            "agentarts.sdk.service.ControlPlaneClient",
            lambda *a, **k: SimpleNamespace(sync_client=api),
        )
        return api

    return SimpleNamespace(messages=messages, install=install)


def test_destroys_existing_agent(harness):
    api = harness.install(FakeApi([SimpleNamespace(id="rt-1", name=NAME)]))

    assert destroy_mod.destroy_agent(NAME, REGION) is True
    assert ("success", f"Agent '{NAME}' destroyed successfully") in harness.messages
    assert len(api.delete_calls) == 1
    assert api.delete_calls[0].runtime_id == "rt-1"


def test_absent_agent_returns_false_and_skips_delete(harness, caplog):
    api = harness.install(FakeApi([]))

    with caplog.at_level(logging.WARNING, logger=destroy_mod.__name__):
        assert destroy_mod.destroy_agent(NAME, REGION) is False
    assert ("error", f"Failed to destroy agent '{NAME}'") in harness.messages
    assert f"Agent '{NAME}' not found, nothing to delete" in caplog.text
    assert api.delete_calls == []


def test_matches_exact_name_only(harness):
    api = harness.install(FakeApi([
        SimpleNamespace(id="rt-other", name=NAME + "-canary"),
        SimpleNamespace(id="rt-1", name=NAME),
    ]))

    assert destroy_mod.destroy_agent(NAME, REGION) is True
    assert api.delete_calls[0].runtime_id == "rt-1"


def test_keeps_previous_query_semantics(harness):
    api = harness.install(FakeApi([]))

    destroy_mod.destroy_agent(NAME, REGION)

    request = api.list_calls[0]
    assert request.name == NAME
    assert request.match_type == "EXACT"
    assert request.offset is None
    assert request.limit is None


def test_delete_failure_reports_error_and_returns_false(harness):
    harness.install(FakeApi([SimpleNamespace(id="rt-1", name=NAME)], RuntimeError("boom")))

    assert destroy_mod.destroy_agent(NAME, REGION) is False
    assert ("error", "boom") in harness.messages
