"""list remote script template: scan one level of directories under
workspace_dir and return directory paths, SKILL.md existence, and raw
frontmatter text.

Full Markdown bodies are not returned; frontmatter reads have an explicit
byte cap, and exceeding the cap or having an incomplete format (missing
closing ---) fails explicitly (exit 5 / upstream) instead of being silently
treated as valid empty metadata.
YAML semantic parsing of frontmatter is centralized in the SDK skill models.
The returned data is {"skills": {name: {"path": str, "frontmatter": str}}, "existing_dirs": [str]}.
"""

from __future__ import annotations

__all__ = ["TEMPLATE"]

TEMPLATE: str = """\
FRONTMATTER_MAX_BYTES = 65536


def read_frontmatter_text(md_path, name):
    with open(md_path, "rb") as md_file:
        data = md_file.read(FRONTMATTER_MAX_BYTES + 1)
    text = data.decode("utf-8", errors="replace")
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return ""
    collected = []
    for line in lines[1:]:
        if line.strip() == "---":
            return "\\n".join(collected)
        collected.append(line)
    if len(data) > FRONTMATTER_MAX_BYTES:
        fail(
            "SKILL.md frontmatter exceeds %d byte limit: %s" % (FRONTMATTER_MAX_BYTES, name),
            code=5,
            error_type="upstream",
        )
    fail("SKILL.md frontmatter missing closing ---: %s" % name, code=5, error_type="upstream")


workspace_dir = os.path.abspath(PARAMS["workspace_dir"])
skills = {}
if os.path.isdir(workspace_dir):
    for name in sorted(os.listdir(workspace_dir)):
        dir_path = os.path.join(workspace_dir, name)
        if not os.path.isdir(dir_path):
            continue
        md_path = skill_md_path(dir_path)
        if not md_path:
            continue
        fm_text = read_frontmatter_text(md_path, name)
        skills[name] = {"path": os.path.normpath(dir_path), "frontmatter": fm_text}

existing_dirs = []
for dir_path in PARAMS.get("check_dirs") or []:
    if skill_md_path(dir_path):
        existing_dirs.append(dir_path)

emit({"skills": skills, "existing_dirs": existing_dirs})
"""
