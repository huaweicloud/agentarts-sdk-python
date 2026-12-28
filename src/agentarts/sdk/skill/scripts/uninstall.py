"""uninstall remote script template: delete <workspace_dir>/<skill_id>;
exit code 4 when it does not exist.

The returned data is an empty dict.
"""

from __future__ import annotations

__all__ = ["TEMPLATE"]

TEMPLATE: str = r"""
import shutil

target = resolve_inside(PARAMS["workspace_dir"], PARAMS["skill_id"])
if not os.path.lexists(target):
    fail("skill not found", code=4, error_type="not_found")
if os.path.islink(target) or not os.path.isdir(target):
    os.unlink(target)
else:
    shutil.rmtree(target)
emit({})
"""
