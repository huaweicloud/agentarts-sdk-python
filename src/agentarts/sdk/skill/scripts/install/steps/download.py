"""Downloader implementations and explicit fallback policy."""

from __future__ import annotations

__all__ = ["DOWNLOAD_TEMPLATE"]

DOWNLOAD_TEMPLATE: str = r"""
import http.client
import urllib.error


class DownloadHelperError(RuntimeError):
    pass


def run_download_command(command, partial_path, cancel_check):
    try:
        process = subprocess.Popen(
            command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
    except OSError as exc:
        raise DownloadHelperError(f"could not start download helper: {exc}") from exc
    try:
        while True:
            try:
                stdout, stderr = process.communicate(timeout=0.2)
                break
            except subprocess.TimeoutExpired:
                cancel_check()
        if process.returncode != 0:
            raise DownloadHelperError(
                f"download helper exited with code {process.returncode}: "
                + stderr.decode("utf-8", errors="replace")[-2000:]
            )
        return partial_path.stat().st_size
    except Exception:
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=2)
        raise


def download_with_urllib(
    url,
    partial_path,
    *,
    timeout,
    progress_callback,
    cancel_check,
):
    with urllib.request.urlopen(url, timeout=timeout) as response:
        content_length = response.headers.get("Content-Length")
        try:
            total_bytes = int(content_length) if content_length else None
        except ValueError:
            total_bytes = None

        downloaded_bytes = 0
        last_reported = 0
        with open(partial_path, "wb") as output:
            while True:
                cancel_check()
                chunk = response.read(1024 * 1024)
                if not chunk:
                    break
                output.write(chunk)
                downloaded_bytes += len(chunk)
                if (
                    progress_callback is not None
                    and downloaded_bytes - last_reported >= 1024 * 1024
                ):
                    progress_callback(downloaded_bytes, total_bytes)
                    last_reported = downloaded_bytes

    if total_bytes is not None and downloaded_bytes != total_bytes:
        raise ValueError(
            f"incomplete download: expected {total_bytes} bytes, "
            f"got {downloaded_bytes}"
        )
    return downloaded_bytes, total_bytes


def download_with_command(command, partial_path, cancel_check):
    cancel_check()
    downloaded_bytes = run_download_command(command, partial_path, cancel_check)
    return downloaded_bytes, None


def should_fallback(exc):
    if isinstance(exc, urllib.error.HTTPError):
        return exc.code in (408, 429, 500, 502, 503, 504)
    return isinstance(
        exc,
        (urllib.error.URLError, TimeoutError, http.client.HTTPException),
    )


def download_with_fallback(
    url,
    partial_path,
    *,
    timeout,
    progress_callback,
    cancel_check,
):
    partial_path.unlink(missing_ok=True)
    try:
        return download_with_urllib(
            url,
            partial_path,
            timeout=timeout,
            progress_callback=progress_callback,
            cancel_check=cancel_check,
        )
    except (InstallCancelled, InstallDeadlineExceeded):
        raise
    except (urllib.error.URLError, TimeoutError, http.client.HTTPException) as exc:
        if not should_fallback(exc):
            raise
        first_error = exc

    for command in (
        ["curl", "-fsSL", url, "-o", str(partial_path)],
        ["wget", "-q", "-O", str(partial_path), url],
    ):
        partial_path.unlink(missing_ok=True)
        try:
            return download_with_command(command, partial_path, cancel_check)
        except (InstallCancelled, InstallDeadlineExceeded):
            raise
        except DownloadHelperError:
            continue
    raise first_error


def download(url, archive_path, *, timeout=30, progress_callback=None, cancel_check=None):
    if not url:
        raise ValueError("download_url is required")
    if cancel_check is None:
        cancel_check = lambda: None

    archive_path = Path(archive_path)
    partial_path = Path(str(archive_path) + ".part")
    try:
        downloaded_bytes, total_bytes = download_with_fallback(
            url,
            partial_path,
            timeout=timeout,
            progress_callback=progress_callback,
            cancel_check=cancel_check,
        )
        cancel_check()
        downloaded_bytes = partial_path.stat().st_size
        os.replace(partial_path, archive_path)
        if progress_callback is not None:
            progress_callback(downloaded_bytes, total_bytes)
        return {
            "path": archive_path.as_posix(),
            "size": downloaded_bytes,
            "total_size": total_bytes,
        }
    except Exception:
        partial_path.unlink(missing_ok=True)
        raise
"""
