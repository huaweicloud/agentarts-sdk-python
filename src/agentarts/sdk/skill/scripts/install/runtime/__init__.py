"""Shared standard-library runtime fragments for remote installation."""

from agentarts.sdk.skill.scripts.install.runtime.attempt import ATTEMPT_TEMPLATE
from agentarts.sdk.skill.scripts.install.runtime.cancellation import CANCELLATION_TEMPLATE
from agentarts.sdk.skill.scripts.install.runtime.models import MODELS_TEMPLATE
from agentarts.sdk.skill.scripts.install.runtime.process import PROCESS_TEMPLATE

__all__ = [
    "ATTEMPT_TEMPLATE",
    "CANCELLATION_TEMPLATE",
    "MODELS_TEMPLATE",
    "PROCESS_TEMPLATE",
]
