"""Download engine built on Requests.

The engine runs in its own thread and reports progress through callbacks,
so the GUI never blocks. It supports:

* pausing and resuming an active download,
* resuming a partial download when the server supports HTTP Range requests,
* stopping a download and keeping the partial file for a later attempt.
"""

from __future__ import annotations

import os
import re
import threading
from dataclasses import dataclass
from typing import Callable, Optional
from urllib.parse import unquote, urlparse

import requests

CHUNK_SIZE = 64 * 1024
PART_SUFFIX = ".part"


class DownloadError(Exception):
    """Raised when a download cannot be started or completed."""


@dataclass
class Progress:
    downloaded: int
    total: Optional[int]  # None when the server does not send Content-Length

    @property
    def percent(self) -> Optional[float]:
        if not self.total:
            return None
        return min(100.0, self.downloaded * 100.0 / self.total)


def filename_from_response(response: requests.Response, url: str) -> str:
    """Pick a safe file name from Content-Disposition, falling back to the URL."""
    disposition = response.headers.get("Content-Disposition", "")
    match = re.search(r"filename\*?=(?:UTF-8'')?\"?([^\";]+)\"?", disposition, re.IGNORECASE)
    name = unquote(match.group(1)) if match else os.path.basename(urlparse(url).path)
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .")
    return name or "download.bin"


def _unique_path(path: str) -> str:
    """Return a path that does not exist yet by adding ' (n)' before the extension."""
    if not os.path.exists(path):
        return path
    base, ext = os.path.splitext(path)
    counter = 1
    while os.path.exists(f"{base} ({counter}){ext}"):
        counter += 1
    return f"{base} ({counter}){ext}"


class Downloader:
    """Downloads one file at a time in a background thread."""

    def __init__(
        self,
        on_progress: Callable[[Progress], None],
        on_status: Callable[[str], None],
        on_finished: Callable[[str], None],
        on_error: Callable[[str], None],
        timeout: float = 15.0,
    ) -> None:
        self._on_progress = on_progress
        self._on_status = on_status
        self._on_finished = on_finished
        self._on_error = on_error
        self._timeout = timeout

        self._thread: Optional[threading.Thread] = None
        self._resume_event = threading.Event()  # set = running, clear = paused
        self._stop_event = threading.Event()
        self._session: Optional[requests.Session] = None
        self.final_path: Optional[str] = None

    # ----- public API -------------------------------------------------------

    @property
    def is_active(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self, url: str, dest_dir: str) -> None:
        """Start downloading ``url`` into ``dest_dir``. Raises DownloadError on bad input."""
        if self.is_active:
            raise DownloadError("A download is already running.")
        if not url.lower().startswith(("http://", "https://")):
            raise DownloadError("The link must start with http:// or https://")
        if not os.path.isdir(dest_dir):
            raise DownloadError("Choose an existing folder to save the file in.")

        self._stop_event.clear()
        self._resume_event.set()
        self._thread = threading.Thread(target=self._run, args=(url, dest_dir), daemon=True)
        self._thread.start()

    def pause(self) -> None:
        self._resume_event.clear()
        self._on_status("Paused")

    def resume(self) -> None:
        self._resume_event.set()
        self._on_status("Downloading")

    def stop(self) -> None:
        """Stop the download. The partial file is kept so it can be resumed later."""
        self._stop_event.set()
        self._resume_event.set()  # wake the worker if it is paused
        if self._session is not None:
            self._session.close()

    # ----- worker -----------------------------------------------------------

    def _run(self, url: str, dest_dir: str) -> None:
        try:
            self._download(url, dest_dir)
        except DownloadError as exc:
            self._on_error(str(exc))
        except requests.RequestException as exc:
            if self._stop_event.is_set():
                self._on_status("Stopped. The partial file was kept.")
            else:
                self._on_error(f"Network error: {exc}")
        except OSError as exc:
            self._on_error(f"Could not write the file: {exc}")

    def _download(self, url: str, dest_dir: str) -> None:
        self._on_status("Connecting...")
        self._session = requests.Session()

        # A plain GET with stream=True tells us the file name and size without
        # reading the body yet.
        response = self._session.get(url, stream=True, allow_redirects=True, timeout=self._timeout)
        self._check_status(response)

        name = filename_from_response(response, response.url)
        final_path = os.path.join(dest_dir, name)
        part_path = final_path + PART_SUFFIX

        existing = os.path.getsize(part_path) if os.path.exists(part_path) else 0
        accepts_ranges = response.headers.get("Accept-Ranges", "").lower() == "bytes"
        if existing and accepts_ranges:
            # Ask only for the bytes we are missing. If the server ignores the
            # Range header and sends the whole file, start again from zero.
            response.close()
            response = self._session.get(
                url,
                headers={"Range": f"bytes={existing}-"},
                stream=True,
                allow_redirects=True,
                timeout=self._timeout,
            )
            self._check_status(response)
            if response.status_code != 206:
                existing = 0
        else:
            existing = 0

        length = response.headers.get("Content-Length", "")
        remaining = int(length) if length.isdigit() else None
        total = existing + remaining if remaining is not None else None

        mode = "ab" if existing else "wb"
        downloaded = existing
        self._on_status("Downloading")
        self._on_progress(Progress(downloaded, total))

        with open(part_path, mode) as handle:
            for chunk in response.iter_content(chunk_size=CHUNK_SIZE):
                self._resume_event.wait()  # blocks while paused
                if self._stop_event.is_set():
                    self._on_status("Stopped. The partial file was kept.")
                    return
                if not chunk:
                    continue
                handle.write(chunk)
                downloaded += len(chunk)
                self._on_progress(Progress(downloaded, total))

        if self._stop_event.is_set():
            self._on_status("Stopped. The partial file was kept.")
            return
        if total is not None and downloaded < total:
            raise DownloadError("The connection closed before the file finished. Try again to resume.")

        self.final_path = _unique_path(final_path)
        os.replace(part_path, self.final_path)
        self._on_status("Completed")
        self._on_finished(self.final_path)

    @staticmethod
    def _check_status(response: requests.Response) -> None:
        if response.status_code >= 400:
            raise DownloadError(f"The server returned HTTP {response.status_code}.")
