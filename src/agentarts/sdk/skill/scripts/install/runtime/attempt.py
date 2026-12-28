"""Attempt layout and explicit storage results for remote install scripts."""

from __future__ import annotations

__all__ = ["ATTEMPT_TEMPLATE"]

ATTEMPT_TEMPLATE: str = r"""
import json
import os
from datetime import datetime, timezone
from pathlib import Path


class AttemptLayout:
    def __init__(self, attempt_dir):
        self.root = Path(attempt_dir)
        self.params = self.root / "params.json"
        self.status = self.root / "status"
        self.progress = self.root / "progress.json"
        self.process_metadata = self.root / "download_process.json"
        self.archive = self.root / "download.bin"
        self.partial_archive = self.root / "download.bin.part"
        self.receipt = self.root / "result.json"
        self.commit_status = self.root / "commit_status.json"
        self.verify_result = self.root / "verify.json"
        self.extract_result = self.root / "extract.json"
        self.download_result = self.root / "download_result.json"
        self.cancel = self.root / "cancel"
        self.extracted = self.root / "extracted"
        self.run_py = self.root / "run.py"
        self.download_log = self.root / "download.log"


class AttemptStore:
    def __init__(self, attempt_dir):
        self.layout = AttemptLayout(attempt_dir)
        self.attempt_dir = self.layout.root

    @staticmethod
    def _atomic_write(path, text):
        temporary_path = Path(str(path) + ".tmp")
        temporary_path.write_text(text, encoding="utf-8")
        os.replace(temporary_path, path)

    def _write_json(self, path, value):
        self._atomic_write(path, json.dumps(value, ensure_ascii=False))

    @staticmethod
    def _read_json(path, parser):
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except FileNotFoundError:
            return ReadResult.missing()
        except OSError as exc:
            return ReadResult.unreadable(exc)
        try:
            value = json.loads(text)
            return ReadResult.ok(parser(value))
        except (AttemptInvalid, TypeError, ValueError, KeyError) as exc:
            return ReadResult.invalid(exc)

    def read_params(self, install_id):
        result = self._read_json(self.layout.params, AttemptParams.from_mapping)
        if result.status is not ReadStatus.OK:
            raise AttemptInvalid(
                f"could not read attempt params: {result.status.value}: {result.error}"
            )
        if result.value.install_id != install_id:
            raise AttemptInvalid("attempt install_id does not match")
        return result.value

    def write_params(self, params):
        self._write_json(self.layout.params, params.to_mapping())

    def read_progress(self):
        return self._read_json(self.layout.progress, DownloadProgress.from_mapping)

    def write_progress(self, progress):
        progress.updated_at = datetime.now(timezone.utc).isoformat()
        self._write_json(self.layout.progress, progress.to_mapping())

    def read_process_metadata(self):
        return self._read_json(
            self.layout.process_metadata,
            ProcessMetadata.from_mapping,
        )

    def write_process_metadata(self, metadata):
        self._write_json(self.layout.process_metadata, metadata.to_mapping())

    def read_receipt(self):
        return self._read_json(self.layout.receipt, CommitReceiptData.from_mapping)

    def write_receipt(self, receipt):
        self._write_json(self.layout.receipt, receipt.to_mapping())

    def read_commit_status(self):
        return self._read_json(
            self.layout.commit_status,
            CommitStatusRecord.from_mapping,
        )

    def write_commit_status(self, status):
        self._write_json(self.layout.commit_status, status.to_mapping())

    def read_status(self):
        try:
            text = self.layout.status.read_text(encoding="utf-8", errors="replace")
        except FileNotFoundError:
            return ReadResult.missing()
        except OSError as exc:
            return ReadResult.unreadable(exc)
        lines = text.splitlines()
        state = lines[0].strip() if lines else "PENDING"
        error = lines[1].strip() if len(lines) > 1 else None
        return ReadResult.ok(StatusRecord(state=state or "PENDING", error=error))

    def write_status(self, status):
        text = status.state + ("\n" + status.error if status.error else "") + "\n"
        self._atomic_write(self.layout.status, text)

    @staticmethod
    def _result_mapping(value):
        if not isinstance(value, dict):
            raise AttemptInvalid("step result must be an object")
        return value

    def read_extract_result(self):
        return self._read_json(self.layout.extract_result, self._result_mapping)

    def write_extract_result(self, result):
        self._write_json(self.layout.extract_result, result)

    def write_verify_result(self, result):
        self._write_json(self.layout.verify_result, result)

    def write_download_result(self, result):
        self._write_json(self.layout.download_result, result)

    def write_cancel(self, reason):
        self._atomic_write(self.layout.cancel, reason + "\n")

    def clear_download_artifacts(self):
        self.layout.partial_archive.unlink(missing_ok=True)
        self.layout.archive.unlink(missing_ok=True)


def require_attempt(ctx):
    if not ctx.store.attempt_dir.is_dir():
        raise AttemptNotFound("install attempt not found")
"""
