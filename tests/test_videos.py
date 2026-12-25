"""A video wallpaper in a real window: it plays, loops, pauses, stops and never reaches for a sound card."""
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

DRIVE = Path(__file__).with_name("video_drive.py")


@pytest.fixture(scope="module")
def clip(tmp_path_factory):
    """One second of colour bars, with sound."""
    if lacking := [t for t in ("gst-launch-1.0", "xvfb-run") if not shutil.which(t)]:
        assert not os.environ.get("CI"), f"CI must run this, but has no {lacking}"
        pytest.skip(f"needs {lacking}")
    path = tmp_path_factory.mktemp("clip") / "bars.webm"
    subprocess.run(["gst-launch-1.0", "-q", *(
        "videotestsrc num-buffers=20 ! video/x-raw,width=320,height=180,framerate=20/1 ! vp8enc deadline=1 "
        f"! webmmux name=m ! filesink location={path} audiotestsrc num-buffers=43 ! audioconvert ! vorbisenc ! m.").split()],
        check=True, timeout=60)
    return path


def drive(clip, player):
    env = {k: v for k, v in os.environ.items() if k != "WAYLAND_DISPLAY"}
    env |= {"GDK_BACKEND": "x11", "GSK_RENDERER": "gl", "LIBGL_ALWAYS_SOFTWARE": "1", "PYTHONDONTWRITEBYTECODE": "1",
            "GST_DEBUG": "GST_ELEMENT_FACTORY:4", "GST_DEBUG_NO_COLOR": "1"}
    if player == "none":
        env["GTK_MEDIA"] = "none"
    r = subprocess.run(["xvfb-run", "-a", sys.executable, str(DRIVE), player, str(clip)], env=env,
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
