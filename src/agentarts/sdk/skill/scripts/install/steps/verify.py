"""Checksum verification stage executed by a short SDK-driven action."""

from __future__ import annotations

__all__ = ["VERIFY_TEMPLATE"]

VERIFY_TEMPLATE: str = r"""
def verify(archive_path, *, expected_checksum, checksum_algorithm, cancel_check=None):
    if cancel_check is None:
        cancel_check = lambda: None
    cancel_check()
    archive_path = Path(archive_path)
    actual_size = archive_path.stat().st_size
    if not expected_checksum:
        return {
            "size": actual_size,
            "checksum": None,
            "algorithm": checksum_algorithm or "sha256",
            "verified": False,
        }

    algorithm = checksum_algorithm or "sha256"
    hasher = hashlib.new(algorithm)
    with open(archive_path, "rb") as archive_file:
        while True:
            cancel_check()
            chunk = archive_file.read(1024 * 1024)
            if not chunk:
                break
            hasher.update(chunk)
    actual = hasher.hexdigest().lower()
    if actual != str(expected_checksum).lower():
        raise ValueError(f"checksum mismatch: expected {expected_checksum}, got {actual}")
    cancel_check()
    return {
        "size": actual_size,
        "checksum": actual,
        "algorithm": algorithm,
        "verified": True,
    }
"""
