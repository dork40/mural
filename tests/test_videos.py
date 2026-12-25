"""A video wallpaper in a real window: it plays, loops, pauses, stops and never reaches for a sound card."""
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

DRIVE = Path(__file__).with_name("video_drive.py")


@pytest.fixture(scope="module")
def clip(tmp_path_factory):
    """One second of colour bars, with sound."""
    if lacking := [t for t in ("gst-launch-1.0", "xvfb-run") if not shutil.which(t)]:
        assert not os.environ.get("CI"), f"CI must run this, but has no {lacking}"
        pytest.skip(f"needs {lacking}")
    path = tmp_path_factory.mktemp("clip") / "sound.webm"
    subprocess.run(["gst-launch-1.0", "-q", *(
        "videotestsrc num-buffers=20 ! video/x-raw,width=320,height=180,framerate=20/1 ! vp8enc deadline=1 "
        f"! webmmux name=m ! filesink location={path} audiotestsrc num-buffers=43 ! audioconvert ! vorbisenc ! m.").split()],
        check=True, timeout=60)
    return path


@pytest.fixture(scope="module")
def silent_clip(clip):
    path = clip.with_name("silent.webm")
    subprocess.run(["gst-launch-1.0", "-q", *(
        "videotestsrc num-buffers=20 ! video/x-raw,width=320,height=180,framerate=20/1 ! vp8enc deadline=1 "
        f"! webmmux ! filesink location={path}").split()], check=True, timeout=60)
    return path


def drive(clip, player, *more):
    env = {k: v for k, v in os.environ.items() if k != "WAYLAND_DISPLAY"}
    env |= {"GDK_BACKEND": "x11", "GSK_RENDERER": "gl", "LIBGL_ALWAYS_SOFTWARE": "1", "PYTHONDONTWRITEBYTECODE": "1",
            "GST_DEBUG": "GST_ELEMENT_FACTORY:4", "GST_DEBUG_NO_COLOR": "1"}
    if player == "none":
        env["GTK_MEDIA"] = "none"
    r = subprocess.run(["xvfb-run", "-a", sys.executable, str(DRIVE), player, str(clip), *more], env=env,
                       capture_output=True, text=True, timeout=120)
    if f"no {player} here" in r.stdout and not (os.environ.get("CI") and player == "gtk"):
        pytest.skip(f"this system has no {player} player")
    out = r.stdout + r.stderr                    # xvfb-run mixes the two
    ours = "\n".join(line for line in out.splitlines() if "GST_ELEMENT_FACTORY" not in line)
    assert r.returncode == 0 and "video ok" in ours and "Traceback" not in ours, ours
    return set(re.findall(r'creating element "([^"]+)"', out))


@pytest.mark.parametrize("player", ["sink", "gtk"])
def test_video_plays_without_sound(clip, player):
    made = drive(clip, player)
    assert any("vp8dec" in e or "vavp8" in e for e in made), made
    assert not made & {"pulsesink", "pipewiresink", "alsasink", "jackaudiosink", "osssink", "oss4sink", "openalsink"}


def test_says_so_when_nothing_can_play_videos(clip):
    drive(clip, "none")


@pytest.mark.parametrize("player", ["sink", "gtk"])
def test_says_so_when_nothing_can_decode_a_video(clip, silent_clip, player):
    for video in (silent_clip, clip):
        drive(video, player, "undecodable")


def test_error_text_is_one_sentence():
    from mural.render import video_error
    page = ("Error from element /GstPlayBin:playbin/GstURIDecodeBin:uridecodebin0: Your installation lacks something.\n"
            "../gst/playback/gstdecodebin2.c(4736): gst_decode_bin_expose ():\nno suitable plugins found:\n")
    assert video_error(page) == "Your installation lacks something."
    page += "Missing decoder: H.264 (High 10 Profile) (video/x-h264, stream-format=(string)avc)\n"
    assert "(H.264 (High 10 Profile))" in video_error(page) and "\n" not in video_error(page)


def test_the_running_wallpaper_reports_a_broken_video(tmp_path):
    """The error comes after the wallpaper is up, and has to reach the status the window reads."""
    if lacking := [t for t in ("dbus-run-session", "xvfb-run") if not shutil.which(t)]:
        assert not os.environ.get("CI"), f"CI must run this, but has no {lacking}"
        pytest.skip(f"needs {lacking}")
    video = tmp_path / "broken.mp4"
    video.write_text("not a video")
    env = {k: v for k, v in os.environ.items() if k not in ("WAYLAND_DISPLAY", "DBUS_SESSION_BUS_ADDRESS")}
    env |= {"HOME": str(tmp_path), "GDK_BACKEND": "x11", "GTK_A11Y": "none", "LIBGL_ALWAYS_SOFTWARE": "1",
            "XDG_CURRENT_DESKTOP": "", "MURAL_BACKEND": "x11", "PYTHONDONTWRITEBYTECODE": "1"}
    for var in ("CONFIG", "DATA", "STATE", "CACHE"):
        env[f"XDG_{var}_HOME"] = str(tmp_path / var.lower())
    config = tmp_path / "config/mural/config.json"
    config.parent.mkdir(parents=True)
    config.write_text(json.dumps({"wallpaper": f"file:{video}"}))
    status, seen = tmp_path / "state/mural/status.json", None
    with open(tmp_path / "log", "w+") as log:
        daemon = subprocess.Popen(["xvfb-run", "-a", "dbus-run-session", "--", sys.executable, "-m", "mural.daemon"],
                                  cwd=DRIVE.parent.parent, env=env, stdout=log, stderr=log, start_new_session=True)
        try:
            end = time.monotonic() + 20
            while not seen and time.monotonic() < end:
                time.sleep(0.1)
                if status.exists():
                    seen = [s["error"] for s in json.loads(status.read_text())["screens"].values() if s["error"]]
        finally:
            os.killpg(daemon.pid, signal.SIGTERM)
            daemon.wait(20)
        log.seek(0)
        assert seen and "\n" not in seen[0], log.read()
