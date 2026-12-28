"""get remote script template: read the current full text of SKILL.md on
every call and return it, with no fingerprint negotiation.

The returned data is {"directory_path": str, "content": str}.
"""

from __future__ import annotations

__all__ = ["TEMPLATE"]

TEMPLATE: str = r"""
target = os.path.normpath(os.path.join(PARAMS["workspace_dir"], PARAMS["skill_id"]))
resolve_inside(PARAMS["workspace_dir"], PARAMS["skill_id"])
md = skill_md_path(target)
if not md:
    fail("skill not found", code=4, error_type="not_found")
content = Path(md).read_text(encoding="utf-8", errors="replace")
emit({"directory_path": target, "content": content})
"""
