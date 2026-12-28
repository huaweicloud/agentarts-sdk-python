"""Reusable downloader and SDK-driven install action fragments."""

from agentarts.sdk.skill.scripts.install.steps.cleanup import CLEANUP_TEMPLATE
from agentarts.sdk.skill.scripts.install.steps.commit import COMMIT_TEMPLATE
from agentarts.sdk.skill.scripts.install.steps.common import HELPERS_TEMPLATE
from agentarts.sdk.skill.scripts.install.steps.download import DOWNLOAD_TEMPLATE
from agentarts.sdk.skill.scripts.install.steps.extract import EXTRACT_TEMPLATE
from agentarts.sdk.skill.scripts.install.steps.verify import VERIFY_TEMPLATE

__all__ = [
    "CLEANUP_TEMPLATE",
    "COMMIT_TEMPLATE",
    "DOWNLOAD_TEMPLATE",
    "EXTRACT_TEMPLATE",
    "HELPERS_TEMPLATE",
    "VERIFY_TEMPLATE",
]
