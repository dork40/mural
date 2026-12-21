import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from mural import catalog, jobs, thumbs

ROOT = Path(__file__).resolve().parent.parent


def wait_for(cond, timeout=5):
    end = time.monotonic() + timeout
    while not cond():
        assert time.monotonic() < end, "timed out"
        time.sleep(0.005)


# -- workers -----------------------------------------------------------------------------
def test_never_more_than_count_at_once():
    pool, lock, now, peak, done = jobs.Workers(3), threading.Lock(), [0], [0], []

    def work():
        with lock:
            now[0] += 1
            peak[0] = max(peak[0], now[0])
        time.sleep(0.01)
        with lock:
            now[0] -= 1
    for i in range(20):
        pool.submit(i, work, done.append)
    wait_for(lambda: len(done) == 20)
    assert peak[0] == 3


def test_same_key_runs_once_and_everyone_hears():
    pool, gate, runs, done = jobs.Workers(2), threading.Event(), [], []

    def work():
        runs.append(1)
        gate.wait(5)
        return "pic"
    for _ in range(3):
        pool.submit("a", work, done.append)
    gate.set()
    wait_for(lambda: len(done) == 3)
    assert done == ["pic"] * 3 and len(runs) == 1
    pool.submit("a", work, done.append)            # finished: asking again is a new job
    wait_for(lambda: len(done) == 4)
    assert len(runs) == 2


def test_failures_do_not_stop_the_queue():
    pool, done = jobs.Workers(1), []

    def bad_callback(_result):
        raise RuntimeError("callback")
    pool.submit("a", lambda: 1 / 0, done.append)
    pool.submit("b", lambda: "x", bad_callback)
    pool.submit("c", lambda: "ok", done.append)
    wait_for(lambda: len(done) == 2)
    assert done == [None, "ok"]


def test_idle_workers_wake_up_again():
    pool, done = jobs.Workers(2), []
    for i in range(30):
        pool.submit(i, lambda: 1, done.append)
        wait_for(lambda n=i + 1: len(done) == n)


# -- thumbnails are complete or absent ---------------------------------------------------
@pytest.fixture
def clip(tmp_path, monkeypatch):
    monkeypatch.setattr(thumbs, "THUMB_DIR", tmp_path / "thumbs")
    f = tmp_path / "a.mp4"
    f.write_bytes(b"x")
    return f


def test_half_written_thumbnail_is_not_cached(clip, monkeypatch):
    def broken(_path, out):
        out.write_bytes(b"half")
        assert not thumbs.cache_path(clip).exists()
        raise OSError("disk full")
    monkeypatch.setattr(thumbs, "_video", broken)
    assert thumbs.thumbnail(clip, "video") is None
    assert list(thumbs.THUMB_DIR.iterdir()) == []


def test_finished_thumbnail_is_cached(clip, monkeypatch):
    calls = []
    monkeypatch.setattr(thumbs, "_video", lambda _p, out: calls.append(1) or bool(out.write_bytes(b"png")))
    out = thumbs.thumbnail(clip, "video")
    assert out.read_bytes() == b"png" and thumbs.thumbnail(clip, "video") == out
    assert len(calls) == 1 and list(thumbs.THUMB_DIR.iterdir()) == [out]


def test_broken_preview_download_leaves_nothing(tmp_path, monkeypatch):
    class Reply:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def read(self):
            raise OSError("connection lost")
    monkeypatch.setattr(catalog.const, "CACHE_DIR", tmp_path)
    monkeypatch.setattr(catalog.urllib.request, "urlopen", lambda *_a, **_k: Reply())
    c = catalog.Clip("x.mp4", "X", "", 1, "")
    assert catalog.thumbnail(c) is None
    assert list((tmp_path / "catalog").iterdir()) == []


def test_gstreamer_is_ready_before_anyone_uses_it():
    class SlowGst:                       # like the real one: says yes before the plugins are loaded
        started = ready = False
        inits = 0

        def is_initialized(self):
            return self.started

        def init(self, _args):
            self.started = True
            self.inits += 1
            time.sleep(0.05)
            self.ready = True
    gst, seen = SlowGst(), []

    def use():
        thumbs.init_gst(gst)
        seen.append(gst.ready)
    threads = [threading.Thread(target=use) for _ in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert seen == [True] * 6 and gst.inits == 1


# -- start time --------------------------------------------------------------------------
def test_cli_does_not_load_what_it_rarely_needs():
    code = ("import sys, mural.cli; "
            "print([m for m in ('logging', 'tempfile', 'subprocess', 'gi') if m in sys.modules])")
    out = subprocess.run([sys.executable, "-S", "-c", code], cwd=ROOT, capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "[]"
