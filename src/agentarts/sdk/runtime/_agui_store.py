"""Private SQLite persistence for AG-UI session state and terminal records."""

from __future__ import annotations

import json
import os
import sqlite3
from pathlib import Path
from typing import Any, cast

from ._agui_wire import encode
from .protocols import require


class ThreadStore:
    """One store per application process. Pass a private SQLite file for restart recovery."""

    def __init__(
        self,
        path: str | Path = ":memory:",
        encryption_key: bytes | None = None,
        *,
        max_record_bytes: int = 4 * 1024**2,
    ) -> None:
        if type(max_record_bytes) is not int or not 0 < max_record_bytes <= 64 * 1024**2:
            msg = "Invalid record size limit"
            raise ValueError(msg)
        self.max_record_bytes = max_record_bytes
        self.cipher = None
        if encryption_key is not None:
            from cryptography.hazmat.primitives.ciphers.aead import AESGCM

            if len(encryption_key) != 32:
                msg = "Expected a 32-byte storage key"
                raise ValueError(msg)
            self.cipher = AESGCM(encryption_key)
        if str(path) != ":memory:":
            f = Path(path)
            if f.is_symlink() or f.parent.is_symlink():
                msg = "Invalid storage path"
                raise ValueError(msg)
            fd = os.open(f, os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0), 0o600)
            try:
                if os.name == "posix" and os.fstat(fd).st_mode & 0o077:
                    msg = "Use a private store file with mode 0600"
                    raise ValueError(msg)
            finally:
                os.close(fd)
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS runs (key TEXT PRIMARY KEY, value BLOB NOT NULL)"
        )

    def read(self, key: str) -> dict[str, Any]:
        row = self.db.execute("SELECT value FROM runs WHERE key=?", (key,)).fetchone()
        if not row:
            return {"runs": [], "interrupts": []}
        raw = row[0]
        if self.cipher:
            raw = self.cipher.decrypt(raw[:12], raw[12:], key.encode())
        return cast("dict[str, Any]", json.loads(raw))

    def write(self, key: str, record: dict[str, Any]) -> None:
        raw = encode(record)
        while (
            len(raw) > min(3 * 1024**2, self.max_record_bytes) and len(record.get("runs", [])) > 1
        ):
            record["runs"].pop(0)
            raw = encode(record)
        if self.cipher:
            nonce = os.urandom(12)
            raw = nonce + self.cipher.encrypt(nonce, raw, key.encode())
        count, size = self.db.execute(
            "SELECT count(*),sum(length(value)) FROM runs WHERE key<>?", (key,)
        ).fetchone()
        require(
            count < 1024
            and len(raw) <= self.max_record_bytes
            and (size or 0) + len(raw) <= 64 * 1024**2,
            503,
            "CAPACITY",
        )
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO runs VALUES (?,?)", (key, raw))

    def close(self) -> None:
        self.db.close()
