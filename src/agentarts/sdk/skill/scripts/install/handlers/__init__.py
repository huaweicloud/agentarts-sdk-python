"""Business handlers embedded in remote installation entry scripts."""

from agentarts.sdk.skill.scripts.install.handlers.cancel import CANCEL_HANDLER_TEMPLATE
from agentarts.sdk.skill.scripts.install.handlers.cleanup import CLEANUP_HANDLER_TEMPLATE
from agentarts.sdk.skill.scripts.install.handlers.commit import COMMIT_HANDLER_TEMPLATE
from agentarts.sdk.skill.scripts.install.handlers.extract import EXTRACT_HANDLER_TEMPLATE
from agentarts.sdk.skill.scripts.install.handlers.probe_commit import PROBE_COMMIT_HANDLER_TEMPLATE
from agentarts.sdk.skill.scripts.install.handlers.status import STATUS_HANDLER_TEMPLATE
from agentarts.sdk.skill.scripts.install.handlers.verify import VERIFY_HANDLER_TEMPLATE

__all__ = [
    "CANCEL_HANDLER_TEMPLATE",
    "CLEANUP_HANDLER_TEMPLATE",
    "COMMIT_HANDLER_TEMPLATE",
    "EXTRACT_HANDLER_TEMPLATE",
    "PROBE_COMMIT_HANDLER_TEMPLATE",
    "STATUS_HANDLER_TEMPLATE",
    "VERIFY_HANDLER_TEMPLATE",
]
