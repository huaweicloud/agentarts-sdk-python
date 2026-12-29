"""Workspace commit with a final cooperative cancel point and install receipt."""

from __future__ import annotations

__all__ = ["COMMIT_TEMPLATE"]

COMMIT_TEMPLATE: str = r"""
def copy_tree_with_cancel(source, target, cancel_check):
    source = Path(source)
    target = Path(target)
    cancel_check()
    if source.is_symlink():
        raise ValueError(f"symbolic links are not supported: {source}")
    if source.is_dir():
        target.mkdir(parents=True, exist_ok=True)
        for child in source.iterdir():
            copy_tree_with_cancel(child, target / child.name, cancel_check)
    else:
        copy_stream(source, target, cancel_check)


def commit(
    extracted_dir,
    *,
    workspace_dir,
    target,
    staging,
    force,
    meta,
    install_id,
    skill_id,
    attempt_store,
    cancel_check=None,
):
    if cancel_check is None:
        cancel_check = lambda: None
    cancel_check()
    workspace_dir = Path(workspace_dir).resolve()
    workspace_dir.mkdir(parents=True, exist_ok=True)
    target = Path(target)
    staging = Path(staging)

    target_realpath = Path(os.path.realpath(target))
    if workspace_dir not in target_realpath.parents:
        raise ValueError(f"target escapes workspace_dir: {target}")
    if os.path.lexists(target) and not force:
        raise FileExistsError(f"AlreadyExists: {target}")

    if staging.exists():
        shutil.rmtree(staging, ignore_errors=True)
    copy_tree_with_cancel(extracted_dir, staging, cancel_check)
    cancel_check()

    attempt_store.write_commit_status(
        CommitStatusRecord(install_id, "COMMITTING")
    )
    if os.path.lexists(target):
        if target.is_symlink() or not target.is_dir():
            target.unlink()
        else:
            shutil.rmtree(target)
    os.rename(staging, target)

    skill_md_path = target / "SKILL.md"
    if not skill_md_path.is_file():
        skill_md_path = target / "skill.md"
    receipt = CommitReceiptData(
        install_id=install_id,
        skill_id=skill_id,
        directory_path=target.as_posix(),
        committed_at=datetime.now(timezone.utc).isoformat(),
        frontmatter=read_frontmatter_text(skill_md_path),
        meta=meta,
    )
    attempt_store.write_receipt(receipt)
    attempt_store.write_commit_status(CommitStatusRecord(install_id, "DONE"))
    return receipt
"""
