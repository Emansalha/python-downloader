import os
import time

import pytest

from downloader import DownloadError, Downloader, filename_from_response
from downloader.core import PART_SUFFIX


class Recorder:
    def __init__(self):
        self.progress = []
        self.statuses = []
        self.finished = None
        self.errors = []

    def make(self):
        return Downloader(
            on_progress=self.progress.append,
            on_status=self.statuses.append,
            on_finished=lambda p: setattr(self, "finished", p),
            on_error=self.errors.append,
        )


def wait_until(predicate, timeout=10):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(0.02)
    return False


def test_downloads_file_and_uses_content_disposition_name(server, payload, tmp_path):
    rec = Recorder()
    d = rec.make()
    d.start(f"{server}/file", str(tmp_path))
    assert wait_until(lambda: rec.finished or rec.errors)
    assert rec.errors == []
    assert os.path.basename(rec.finished) == "sample app.zip"
    with open(rec.finished, "rb") as f:
        assert f.read() == payload
    assert not os.path.exists(rec.finished + PART_SUFFIX)
    assert rec.progress[-1].percent == pytest.approx(100.0)
    assert rec.progress[-1].total == len(payload)


def test_name_collision_adds_counter(server, payload, tmp_path):
    (tmp_path / "sample app.zip").write_bytes(b"old")
    rec = Recorder()
    d = rec.make()
    d.start(f"{server}/file", str(tmp_path))
    assert wait_until(lambda: rec.finished or rec.errors)
    assert os.path.basename(rec.finished) == "sample app (1).zip"
    assert (tmp_path / "sample app.zip").read_bytes() == b"old"


def test_resumes_from_partial_file_when_server_supports_ranges(server, payload, tmp_path):
    part = tmp_path / ("sample app.zip" + PART_SUFFIX)
    part.write_bytes(payload[:100_000])
    rec = Recorder()
    d = rec.make()
    d.start(f"{server}/file", str(tmp_path))
    assert wait_until(lambda: rec.finished or rec.errors)
    assert rec.errors == []
    with open(rec.finished, "rb") as f:
        assert f.read() == payload


def test_restarts_when_server_ignores_range(server_no_ranges, payload, tmp_path):
    part = tmp_path / ("sample app.zip" + PART_SUFFIX)
    part.write_bytes(payload[:100_000])  # stale partial data
    rec = Recorder()
    d = rec.make()
    d.start(f"{server_no_ranges}/file", str(tmp_path))
    assert wait_until(lambda: rec.finished or rec.errors)
    assert rec.errors == []
    with open(rec.finished, "rb") as f:
        assert f.read() == payload


def test_pause_then_resume_completes(slow_server, payload, tmp_path):
    rec = Recorder()
    d = rec.make()
    d.start(f"{slow_server}/file", str(tmp_path))
    time.sleep(0.2)
    d.pause()
    time.sleep(0.3)
    paused_at = max((p.downloaded for p in rec.progress), default=0)
    time.sleep(0.5)
    assert max(p.downloaded for p in rec.progress) <= paused_at + 4096  # no progress while paused
    assert rec.finished is None
    d.resume()
    assert wait_until(lambda: rec.finished or rec.errors, timeout=20)
    assert rec.errors == []
    with open(rec.finished, "rb") as f:
        assert f.read() == payload


def test_stop_keeps_partial_file(slow_server, payload, tmp_path):
    rec = Recorder()
    d = rec.make()
    d.start(f"{slow_server}/file", str(tmp_path))
    assert wait_until(lambda: rec.progress and rec.progress[-1].downloaded > 0)
    d.stop()
    assert wait_until(lambda: not d.is_active)
    assert rec.finished is None
    assert any(s.startswith("Stopped") for s in rec.statuses)
    part = tmp_path / ("sample app.zip" + PART_SUFFIX)
    assert part.exists() and 0 < part.stat().st_size < len(payload)


def test_http_error_is_reported(server, tmp_path):
    rec = Recorder()
    d = rec.make()
    d.start(f"{server}/missing", str(tmp_path))
    assert wait_until(lambda: rec.errors)
    assert "404" in rec.errors[0]


def test_rejects_bad_input(tmp_path):
    d = Downloader(lambda p: None, lambda s: None, lambda p: None, lambda m: None)
    with pytest.raises(DownloadError):
        d.start("ftp://example.com/file", str(tmp_path))
    with pytest.raises(DownloadError):
        d.start("https://example.com/file", str(tmp_path / "missing-folder"))


def test_filename_sanitising():
    class FakeResponse:
        headers = {"Content-Disposition": 'attachment; filename="bad:name?.txt"'}
        url = "https://example.com/x"

    assert filename_from_response(FakeResponse(), "https://example.com/x") == "bad_name_.txt"

    class NoHeader:
        headers = {}

    assert filename_from_response(NoHeader(), "https://example.com/files/setup.exe?v=2") == "setup.exe"


def test_restart_after_stop_resumes_from_partial(slow_server, payload, tmp_path):
    rec = Recorder()
    d = rec.make()
    d.start(f"{slow_server}/file", str(tmp_path))
    assert wait_until(lambda: rec.progress and rec.progress[-1].downloaded > 50_000)
    d.stop()
    assert wait_until(lambda: not d.is_active)
    part = tmp_path / ("sample app.zip" + PART_SUFFIX)
    saved = part.stat().st_size
    assert saved > 0

    rec2 = Recorder()
    d2 = rec2.make()
    d2.start(f"{slow_server}/file", str(tmp_path))
    assert wait_until(lambda: rec2.finished or rec2.errors, timeout=30)
    assert rec2.errors == []
    assert rec2.progress[0].downloaded == saved  # continued, did not restart
    with open(rec2.finished, "rb") as f:
        assert f.read() == payload
