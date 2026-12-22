"""The real window in a private session: own D-Bus, own home, drawn to a GTK broadway display nobody sees."""
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent


def missing():
    lacking = [t for t in ("gtk4-broadwayd", "dbus-run-session") if not shutil.which(t)]
    import gi
    try:
        gi.require_version("Adw", "1")
    except ValueError:
        lacking.append("libadwaita")
    return ", ".join(lacking)


@pytest.fixture
def session():
    if lacking := missing():
        assert not os.environ.get("CI"), f"CI must run this, but has no {lacking}"
        pytest.skip(f"needs {lacking}")
    tmp = Path(tempfile.mkdtemp(prefix="mural-"))
    run = tmp / "run"
    run.mkdir(mode=0o700)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    env = {k: v for k, v in os.environ.items() if k not in ("WAYLAND_DISPLAY", "DISPLAY", "DBUS_SESSION_BUS_ADDRESS")}
    env.update(HOME=str(tmp), XDG_RUNTIME_DIR=str(run), GDK_BACKEND="broadway", BROADWAY_DISPLAY=":7",
               GSK_RENDERER="cairo", GSETTINGS_BACKEND="memory", GTK_A11Y="none",
               XDG_CURRENT_DESKTOP="", PYTHONDONTWRITEBYTECODE="1")
    for var, name in (("CONFIG", "c"), ("DATA", "d"), ("STATE", "s"), ("CACHE", "k")):
        env[f"XDG_{var}_HOME"] = str(tmp / name)
    server = subprocess.Popen(["gtk4-broadwayd", "-a", "127.0.0.1", "-p", str(port), ":7"], env=env,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        end = time.monotonic() + 10
        while not list(run.glob("broadway*")):
            assert server.poll() is None and time.monotonic() < end, "broadway didn't start"
            time.sleep(0.05)
        yield env
    finally:
        server.terminate()
        server.wait()
        shutil.rmtree(tmp, ignore_errors=True)


def drive(session, *args):
    r = subprocess.run(["dbus-run-session", "--", sys.executable, str(HERE / "window_drive.py"), *args], env=session,
                       capture_output=True, text=True, timeout=120)
    assert r.returncode == 0 and "window ok" in r.stdout, r.stdout + r.stderr


def test_window_follows_the_daemon_without_polling(session):
    drive(session)


def test_window_keeps_working_while_the_daemon_starts(session):
    drive(session, "start")


def test_every_video_gets_its_thumbnail(session):
    if not shutil.which("gst-launch-1.0"):
        assert not os.environ.get("CI"), "CI must run this, but has no gst-launch-1.0"
        pytest.skip("needs gst-launch-1.0")
    drive(session, "thumbs")
