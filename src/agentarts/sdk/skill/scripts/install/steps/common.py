"""Shared helpers embedded in the background install script."""

from __future__ import annotations

__all__ = ["HELPERS_TEMPLATE"]

HELPERS_TEMPLATE: str = r"""
FRONTMATTER_MAX_BYTES = 65536


def read_frontmatter_text(md_path):
    with open(md_path, "rb") as md_file:
        data = md_file.read(FRONTMATTER_MAX_BYTES + 1)
    text = data.decode("utf-8", errors="replace")
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return ""
    collected = []
    for line in lines[1:]:
        if line.strip() == "---":
            return "\n".join(collected)
        collected.append(line)
    return ""
"""
