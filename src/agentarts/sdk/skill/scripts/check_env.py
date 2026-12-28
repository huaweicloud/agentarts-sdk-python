"""check_env remote script template: probe tool availability one by one via
command -v.

The probe script itself is pure sh (it is the bootstrap probe whose job is
to confirm python3/python exist), so it is declared explicitly with
template_kind="sh" and does not go through the PY_COMMON / python heredoc
path.
The returned data is {"tools": {"python3": true, "sed": true, "python": false}}.
"""

from __future__ import annotations

import shlex

from agentarts.sdk.skill.models import RESULT_MARKER

__all__ = ["TEMPLATE", "render"]

DEFAULT_TOOLS = [
    "sh",
    "sed",
    "tr",
    "head",
    "python3",
    "python",
]

TEMPLATE: str = r"""
set +e
TOOLS_JSON=""
SEP=""
for TOOL_NAME in __TOOL_ARGS__; do
    if command -v "$TOOL_NAME" >/dev/null 2>&1; then
        TOOLS_JSON="$TOOLS_JSON$SEP\"$TOOL_NAME\":true"
    else
        TOOLS_JSON="$TOOLS_JSON$SEP\"$TOOL_NAME\":false"
    fi
    SEP=,
done
printf '%s{"ok": true, "action": "check_env", "data": {"tools": {%s}}}\n' '__MARKER__' "$TOOLS_JSON"
"""


def render(extra_tools: list[str] | None = None) -> str:
    """Render the check_env sh script (filling in the tool list and marker
    constants)."""
    tools: list[str] = list(DEFAULT_TOOLS)
    for tool in extra_tools or []:
        if tool not in tools:
            tools.append(str(tool))
    tool_args = " ".join(shlex.quote(tool) for tool in tools)
    return (
        TEMPLATE.replace("__TOOL_ARGS__", tool_args)
        .replace("__MARKER__", RESULT_MARKER)
        .lstrip("\n")
    )
