"""A video wallpaper in a real window: it plays, loops, pauses, stops and never reaches for a sound card."""
import json
import os
import re
import shutil
import signal
import struct
import subprocess
import sys
import time
from pathlib import Path

import pytest

DRIVE = Path(__file__).with_name("video_drive.py")


PICTURE = "videotestsrc num-buffers=20 ! video/x-raw,width=320,height=180,framerate=20/1 ! "
SOUND = "audiotestsrc num-buffers=43 ! audioconvert ! "


@pytest.fixture(scope="module")
def make_clip(tmp_path_factory):
    """One second of colour bars, sound or both."""
    if lacking := [t for t in ("gst-launch-1.0", "xvfb-run") if not shutil.which(t)]:
        assert not os.environ.get("CI"), f"CI must run this, but has no {lacking}"
        pytest.skip(f"needs {lacking}")
    folder = tmp_path_factory.mktemp("clip")

    def make(name, *tracks):
        path = folder / name
        mux = "mp4mux" if path.suffix == ".mp4" else "webmmux"
        subprocess.run(["gst-launch-1.0", "-q", *f"{mux} name=m ! filesink location={path}".split(),
                        *" ".join(f"{track} ! m." for track in tracks).split()], check=True, timeout=60)
        return path
    return make


@pytest.fixture(scope="module")
def clip(make_clip):
    return make_clip("sound.webm", PICTURE + "vp8enc deadline=1", SOUND + "vorbisenc")


@pytest.fixture(scope="module")
def silent_clip(make_clip):
    return make_clip("silent.webm", PICTURE + "vp8enc deadline=1")


@pytest.fixture(scope="module")
def mp4_clip(make_clip):
    """The sound ends before the picture. GStreamer's own error doesn't come then when nothing can decode it."""
    return make_clip("sound.mp4", PICTURE + "avenc_mpeg4", SOUND.replace("43", "20") + "avenc_aac ! aacparse")


def drive(clip, player, *more):
    env = {k: v for k, v in os.environ.items() if k != "WAYLAND_DISPLAY"}
    env |= {"GDK_BACKEND": "x11", "GSK_RENDERER": "gl", "LIBGL_ALWAYS_SOFTWARE": "1", "PYTHONDONTWRITEBYTECODE": "1",
            "GST_DEBUG": "GST_ELEMENT_FACTORY:4", "GST_DEBUG_NO_COLOR": "1"}
    if player == "none":
        env["GTK_MEDIA"] = "none"
    r = subprocess.run(["xvfb-run", "-a", "-s", "-screen 0 640x480x24", sys.executable, str(DRIVE), player,
                        str(clip), *more], env=env, capture_output=True, text=True, timeout=120)
    if f"no {player} here" in r.stdout and player != os.environ.get("MUST_PLAY"):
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
def test_says_so_when_nothing_can_decode_a_video(clip, silent_clip, mp4_clip, player):
    for video in (silent_clip, clip, mp4_clip):
        drive(video, player, "undecodable")


@pytest.mark.parametrize("player", ["sink", "gtk"])
def test_says_so_when_there_is_only_sound(make_clip, player):
    for sound in (make_clip("only.mp4", SOUND + "avenc_aac ! aacparse"), make_clip("only.webm", SOUND + "vorbisenc")):
        drive(sound, player, "only-sound")


def test_error_text_is_one_sentence():
    from mural.render import video_error
    page = ("Error from element /GstPlayBin:playbin/GstURIDecodeBin:uridecodebin0: Your installation lacks something.\n"
            "../gst/playback/gstdecodebin2.c(4736): gst_decode_bin_expose ():\nno suitable plugins found:\n")
    assert video_error(page) == "Your installation lacks something."
    page += "Missing decoder: H.264 (High 10 Profile) (video/x-h264, stream-format=(string)avc)\n"
    assert "(H.264 (High 10 Profile))" in video_error(page) and "\n" not in video_error(page)


class Desktop:
    """The wallpaper process on a virtual screen whose own background, the "normal wallpaper", is white."""

    def __init__(self, tmp_path, wallpaper):
        if lacking := [t for t in ("dbus-run-session", "xvfb-run") if not shutil.which(t)]:
            assert not os.environ.get("CI"), f"CI must run this, but has no {lacking}"
            pytest.skip(f"needs {lacking}")
        self.tmp = tmp_path
        self.config = tmp_path / "config/mural/config.json"
        self.config.parent.mkdir(parents=True)
        self.show(wallpaper)

    def __enter__(self):
        env = {k: v for k, v in os.environ.items() if k not in ("WAYLAND_DISPLAY", "DBUS_SESSION_BUS_ADDRESS")}
        env |= {"HOME": str(self.tmp), "GDK_BACKEND": "x11", "GTK_A11Y": "none", "LIBGL_ALWAYS_SOFTWARE": "1",
                "XDG_CURRENT_DESKTOP": "", "MURAL_BACKEND": "x11", "PYTHONDONTWRITEBYTECODE": "1"}
        for var in ("CONFIG", "DATA", "STATE", "CACHE"):
            env[f"XDG_{var}_HOME"] = str(self.tmp / var.lower())
        self.env = env
        self.log = open(self.tmp / "log", "w+")
        self.daemon = subprocess.Popen(
            ["xvfb-run", "-a", "-s", f"-screen 0 640x480x24 -wr -fbdir {self.tmp}", "dbus-run-session", "--",
             "sh", "-c", 'echo "$DBUS_SESSION_BUS_ADDRESS" > "$HOME/bus"; exec "$0" -m mural.daemon', sys.executable],
            cwd=DRIVE.parent.parent, env=env, stdout=self.log, stderr=self.log, start_new_session=True)
        return self

    def __exit__(self, *_):
        os.killpg(self.daemon.pid, signal.SIGTERM)
        self.daemon.wait(20)
        self.log.close()

    def show(self, wallpaper):
        new = self.config.with_suffix(".new")
        new.write_text(json.dumps({"wallpaper": f"file:{wallpaper}", "lock_screen": True}))
        new.replace(self.config)

    def pick(self, wallpaper):
        """`mural set`, which asks the wallpaper process for the same thing as a click in the window."""
        env = self.env | {"DBUS_SESSION_BUS_ADDRESS": (self.tmp / "bus").read_text().strip()}
        subprocess.run([sys.executable, "-m", "mural", "set", str(wallpaper)], cwd=DRIVE.parent.parent, env=env,
                       check=True, capture_output=True, timeout=30)

    def tries(self, wallpaper):
        return (self.tmp / "log").read_text().count(f"can't show file:{wallpaper}")

    def pixel(self):
        """(red, green, blue) in the middle of the screen, out of the file Xvfb keeps it in (XWD)."""
        screen = self.tmp / "Xvfb_screen0"
        data = screen.read_bytes() if screen.exists() else b""
        if len(data) < 640 * 480 * 4:            # not up yet
            return None
        head = struct.unpack(">25I", data[:100])
        size, height, line, colours = head[0], head[5], head[12], head[19]
        at = size + 12 * colours + height // 2 * line + line // 2
        blue, green, red = data[at:at + 3]
        return red, green, blue

    def errors(self):
        status = self.tmp / "state/mural/status.json"
        screens = json.loads(status.read_text())["screens"].values() if status.exists() else ()
        return [s["error"] for s in screens if s["error"]]

    def wait(self, what, seconds=20):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if got := what():
                return got
            time.sleep(0.1)
        raise AssertionError((self.tmp / "log").read_text())


def picture(path, rgb):
    import gi
    gi.require_version("GdkPixbuf", "2.0")
    from gi.repository import GdkPixbuf
    pb = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, False, 8, 64, 48)
    pb.fill(int.from_bytes(bytes((*rgb, 255)), "big"))
    pb.savev(str(path), "png", [], [])
    return path


def first_pixel(path):
    from gi.repository import GdkPixbuf
    return tuple(GdkPixbuf.Pixbuf.new_from_file(str(path)).get_pixels()[:3])


def test_the_running_wallpaper_reports_a_broken_video(tmp_path):
    """The error comes after the wallpaper is up, and has to reach the status the window reads."""
    video = tmp_path / "broken.mp4"
    video.write_text("not a video")
    with Desktop(tmp_path, video) as desktop:
        assert "\n" not in desktop.wait(desktop.errors)[0]


@pytest.mark.parametrize("name", ["broken.mp4", "broken.png"])
def test_the_normal_wallpaper_shows_when_ours_cannot(tmp_path, name):
    red, white = (255, 0, 0), (255, 255, 255)
    good, broken = picture(tmp_path / "red.png", red), tmp_path / name
    broken.write_text("neither a video nor a picture")
    with Desktop(tmp_path, good) as desktop:
        for _ in range(2):                       # and the next one that works comes up again
            desktop.wait(lambda: desktop.pixel() == red)
            desktop.show(broken)
            desktop.wait(desktop.errors)
            time.sleep(1.5)                      # the lock screen's picture is taken after a moment
            assert desktop.pixel() == white
            lock = desktop.tmp / "cache/mural/lock.png"
            assert not lock.exists() or first_pixel(lock) == red, "a black picture on the lock screen"
            desktop.show(good)
        desktop.wait(lambda: desktop.pixel() == red and not desktop.errors())


@pytest.mark.parametrize("name", ["repaired.webm", "repaired.png"])
def test_picking_a_failed_wallpaper_again_tries_it_again(tmp_path, name, silent_clip):
    white, wallpaper = (255, 255, 255), tmp_path / name
    wallpaper.write_text("neither a video nor a picture")
    with Desktop(tmp_path, wallpaper) as desktop:
        desktop.wait(desktop.errors)
        desktop.wait(lambda: desktop.pixel() == white)
        desktop.pick(wallpaper)                  # still broken: one more try, not one for every change it hears of
        desktop.wait(lambda: desktop.tries(wallpaper) == 2)
        time.sleep(1.5)
        assert desktop.tries(wallpaper) == 2 and desktop.errors() and desktop.pixel() == white
        if name.endswith(".png"):
            picture(wallpaper, (255, 0, 0))
        else:
            shutil.copy(silent_clip, wallpaper)
        desktop.show(wallpaper)                  # a changed setting alone doesn't bring it back
        time.sleep(1.5)
        assert desktop.tries(wallpaper) == 2 and desktop.errors()
        desktop.pick(wallpaper)
        desktop.wait(lambda: desktop.pixel() not in (white, (0, 0, 0)) and not desktop.errors())
