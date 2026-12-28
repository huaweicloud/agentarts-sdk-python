"""Archive extraction stage executed by a short SDK-driven action."""

from __future__ import annotations

__all__ = ["EXTRACT_TEMPLATE"]

EXTRACT_TEMPLATE: str = r"""
def safe_name(name):
    if not name or name.startswith(("/", "\\")) or re.match(r"^[A-Za-z]:", name):
        return False
    return ".." not in name.replace("\\", "/").split("/")


def copy_stream(source, target, cancel_check):
    with open(source, "rb") as source_file, open(target, "wb") as target_file:
        while True:
            cancel_check()
            chunk = source_file.read(1024 * 1024)
            if not chunk:
                break
            target_file.write(chunk)


def extract(archive_path, extract_dir, *, download_url, cancel_check=None):
    if cancel_check is None:
        cancel_check = lambda: None
    cancel_check()
    archive_path = Path(archive_path)
    extract_dir = Path(extract_dir)
    if extract_dir.exists():
        shutil.rmtree(extract_dir)
    extract_dir.mkdir(parents=True, exist_ok=True)

    if zipfile.is_zipfile(archive_path):
        with zipfile.ZipFile(archive_path) as zip_file:
            for info in zip_file.infolist():
                cancel_check()
                if not safe_name(info.filename) or stat.S_ISLNK(info.external_attr >> 16):
                    raise ValueError(f"unsafe zip member: {info.filename}")
                zip_file.extract(info, extract_dir)
    elif tarfile.is_tarfile(archive_path):
        with tarfile.open(archive_path) as tar_file:
            for member in tar_file:
                cancel_check()
                if not safe_name(member.name) or not (member.isfile() or member.isdir()):
                    raise ValueError(f"unsafe tar member: {member.name}")
                tar_file.extract(member, extract_dir)
    else:
        url_path = urllib.parse.urlparse(download_url).path.lower()
        if url_path.endswith((".zip", ".tar", ".gz", ".tgz")):
            raise ValueError("corrupted or unsupported archive")
        copy_stream(archive_path, extract_dir / "SKILL.md", cancel_check)

    candidates = [extract_dir] + sorted(p for p in extract_dir.iterdir() if p.is_dir())
    for candidate_dir in candidates:
        cancel_check()
        if (candidate_dir / "SKILL.md").is_file() or (candidate_dir / "skill.md").is_file():
            return candidate_dir
    raise FileNotFoundError("SKILL.md not found in package")
"""
