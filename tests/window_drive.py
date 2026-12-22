"""Open Mural's window next to a stand-in daemon and check it follows it. Run by test_window.py, which
gives it a private D-Bus, a private home and a display nobody sees."""
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from mural import catalog, cli, const, gui  # noqa: E402
from gi.repository import GLib  # noqa: E402

FAKE_DAEMON = f"""
from gi.repository import Gio, GLib
Gio.bus_own_name(Gio.BusType.SESSION, {const.DAEMON_ID!r}, 0, None, None, None)
GLib.MainLoop().run()
"""
# Started by the window itself in place of `python -m mural.daemon`: does what the file `mode` says.
STARTED_DAEMON = f"""
import json, os, sys, time
from pathlib import Path
mode, log = Path(os.environ["HOME"], "mode").read_text(), open(Path(os.environ["HOME"], "log"), "a", buffering=1)
print("spawned", file=log)
if mode == "crash":
    sys.exit(1)
if mode == "hang":
    time.sleep(10)
    sys.exit(1)             # the test is over by now; going on would leave this process running for good
time.sleep(1.5)
from gi.repository import Gio
app = Gio.Application(application_id={const.DAEMON_ID!r})
status = Path({str(const.STATUS_PATH)!r})
def write(error=None):
    status.write_text(json.dumps(dict(error=error, manual_pause=False, screens=dict(
        TEST=dict(wallpaper="shader:aurora", paused=False, reason=None)))))
def act(action, _param):
    print(action.get_name(), file=log)
    if action.get_name() == "quit":
        status.unlink()
        app.quit()
for name in ("reload", "pause", "quit"):
    action = Gio.SimpleAction.new(name, None)
    action.connect("activate", act)
    app.add_action(action)
def activate(_app):
    if mode == "unsupported":
        write("unsupported desktop")
        return
    app.hold()
    write()
app.connect("activate", activate)
app.run([])
"""
catalog.thumbnail = lambda clip: None          # no network
asked = []
real_bus = cli._bus
cli._bus = lambda: asked.append(1) or real_bus()


def status(ref="shader:aurora", manual=False):
    const.STATE_DIR.mkdir(parents=True, exist_ok=True)
    tmp = const.STATUS_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps({"manual_pause": manual, "error": None, "screens": {
        "TEST-1": {"wallpaper": ref, "paused": manual, "reason": "manual" if manual else None}}}))
    os.replace(tmp, const.STATUS_PATH)


def spin(seconds):
    loop = GLib.MainLoop()
    GLib.timeout_add(int(seconds * 1000), loop.quit)
    loop.run()


def wait_label(win, text, on, timeout=10):
    start = time.monotonic()
    while (win.status_label.get_label(), win.power.get_active(), win.pause_btn.get_sensitive()) != (text, on, on):
        assert time.monotonic() - start < timeout, \
            f"wanted {text!r}, still {win.status_label.get_label()!r}, switch {win.power.get_active()}"
        spin(0.02)
    return time.monotonic() - start


def start_fake():
    return subprocess.Popen([sys.executable, "-c", FAKE_DAEMON])


def drive(win):
    off = "Off · your normal wallpaper is showing"
    wait_label(win, off, False)

    status()
    fake = start_fake()
    wait_label(win, "Showing Aurora", True)

    asked.clear()
    spin(6.5)
    print(f"D-Bus calls in 6.5 idle seconds: {len(asked)}")
    assert not asked or "--measure" in sys.argv

    status(manual=True)
    wait_label(win, "Paused · Aurora", True)
    status()
    wait_label(win, "Showing Aurora", True)

    # killed outright: status.json stays behind, saying all is well
    fake.send_signal(signal.SIGKILL)
    fake.wait()
    print(f"crash noticed after {wait_label(win, off, False):.2f} s")
    assert const.STATUS_PATH.exists()

    fake = start_fake()                        # and back again
    wait_label(win, "Showing Aurora", True)

    # the picture that's playing gets removed from the library
    pic = const.USER_WALLPAPERS / "beach.png"
    pic.write_bytes(b"")
    status(f"file:{pic}")
    wait_label(win, "Showing Beach", True)
    pic.unlink()
    wait_label(win, "Showing nothing", True)
    fake.kill()
    fake.wait()
    wait_label(win, off, False)


class Gaps:
    """The longest time the window couldn't react to anything."""

    def __init__(self):
        self.reset()
        GLib.timeout_add(10, self._tick)

    def reset(self):
        self.last, self.worst = time.monotonic(), 0.0

    def _tick(self):
        now = time.monotonic()
        self.last, self.worst = now, max(self.worst, now - self.last)
        return True


def wait_for(what, check, timeout=10):
    start = time.monotonic()
    while not check():
        assert time.monotonic() - start < timeout, f"waited in vain: {what}"
        spin(0.02)
    return time.monotonic() - start


def drive_start(win):
    off, home = "Off · your normal wallpaper is showing", Path(os.environ["HOME"])
    python = home / "python"
    (home / "daemon.py").write_text(STARTED_DAEMON)
    python.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{home}/daemon.py"\n')
    python.chmod(0o755)
    sys.executable = str(python)
    toasts = []
    add_toast = win.toasts.add_toast
    win.toasts.add_toast = lambda t: toasts.append(t.get_title()) or add_toast(t)
    measure = "--measure" in sys.argv
    wait_label(win, off, False)
    gaps = Gaps()

    def mode(name):
        (home / "mode").write_text(name)
        (home / "log").write_text("")
        toasts.clear()
        spin(0.1)
        gaps.reset()

    def did():
        return (home / "log").read_text().split()

    def smooth(what):
        spin(0.05)
        print(f"{what}: window blocked for up to {gaps.worst * 1000:.0f} ms")
        assert gaps.worst < 0.5 or measure, f"{what} blocked the window for {gaps.worst:.2f} s"

    def card(name):
        next(c for c in win.cards if c.wp.ref == f"shader:{name}").emit("clicked")

    # the switch: says so while it starts, and stays on whatever refreshes the window meanwhile
    mode("ok")
    win.power.set_active(True)
    if not measure:
        spin(0.3)
        win.refresh_status()
        assert (win.status_label.get_label(), win.power.get_active()) == ("Starting…", True)
        card("nebula")                              # picked before the daemon can hear about it
    took = wait_label(win, "Showing Aurora", True)
    print(f"started after {took:.1f} s")
    smooth("switch on")
    if measure:
        win.power.set_active(False)
        wait_label(win, off, False)
        for name in ("crash", "hang"):
            mode(name)
            win.power.set_active(True)
            wait_for("the toast", lambda: toasts)
            smooth(name)
        return
    wait_for("the reload", lambda: did() == ["spawned", "reload"])
    win.toggle_pause()
    wait_for("the pause", lambda: did()[-1] == "pause")
    win.power.set_active(False)
    wait_label(win, off, False)
    assert did()[-1] == "quit" and "Mural couldn't start on this desktop" not in toasts

    # picking a wallpaper starts it too, only once however often you click
    mode("ok")
    card("nebula")
    card("aurora")
    wait_label(win, "Showing Aurora", True)
    smooth("picking a wallpaper")
    assert did().count("spawned") == 1
    win.power.set_active(False)
    wait_label(win, off, False)

    # changed your mind before it was up: it never comes up
    mode("ok")
    win.power.set_active(True)
    wait_for("the start", lambda: did() == ["spawned"])
    win.power.set_active(False)
    wait_label(win, off, False)
    spin(2.5)
    assert (did(), toasts, win.daemon.running) == (["spawned"], [], False)
    smooth("off again while starting")

    for name, limit in (("crash", 3), ("unsupported", 5), ("hang", 7)):
        mode(name)
        win.power.set_active(True)
        took = wait_for("the toast", lambda: toasts)
        print(f"{name}: told after {took:.1f} s")
        assert took < limit
        wait_label(win, off, False) if name != "unsupported" else spin(0.2)
        assert not win.power.get_active()
        smooth(name)
        spin(1)
        assert toasts == ["Mural couldn't start on this desktop"]


CLIPS = {f"clip-{i:02}.webm": (i % 3 * 100 + 25, i // 3 % 3 * 100 + 25, i // 9 * 100 + 25) for i in range(24)}


def make_clips():
    """24 short videos, each one its own plain colour."""
    const.ensure_dirs()
    pipes = []
    for name, (r, g, b) in CLIPS.items():
        pipes += (f"videotestsrc num-buffers=20 pattern=solid-color foreground-color={0xff << 24 | r << 16 | g << 8 | b} "
                  "! video/x-raw,width=320,height=180,framerate=10/1 ! vp8enc deadline=1 ! webmmux "
                  f"! filesink location={const.USER_WALLPAPERS / name}").split()
    # its own plugin list, so the window still starts without one, like the first time on a new computer
    subprocess.run(["gst-launch-1.0", "-q", *pipes], check=True, timeout=60,
                   env=os.environ | {"GST_REGISTRY": str(Path(os.environ["HOME"], "clips-registry"))})


def drive_thumbs(win):
    """Every video gets its picture, and its own one."""
    from gi.repository import GdkPixbuf
    pics = {c.wp.path.name: c.frame.get_child() for c in win.cards if c.wp.kind == "video"}
    assert pics.keys() == CLIPS.keys()

    def shown():
        return [name for name, pic in pics.items() if pic.get_paintable()]
    start = time.monotonic()
    while len(shown()) < len(pics) and time.monotonic() - start < 30:
        spin(0.05)
    print(f"{len(shown())} of {len(pics)} thumbnails after {time.monotonic() - start:.1f} s")
    assert len(shown()) == len(pics), f"no picture for {sorted(pics.keys() - shown())}"
    for name, pic in pics.items():
        got = GdkPixbuf.Pixbuf.new_from_file(pic.get_file().get_path()).get_pixels()[:3]
        assert all(abs(a - b) < 25 for a, b in zip(got, CLIPS[name])), f"{name} shows {tuple(got)}, not {CLIPS[name]}"


def main():
    if "thumbs" in sys.argv:
        make_clips()
    app = gui.App()
    result = [1]

    def go():
        try:
            (drive_start if "start" in sys.argv else drive_thumbs if "thumbs" in sys.argv else drive)(app.window)
            result[0] = 0
            print("window ok")
        except BaseException:  # noqa: BLE001
            import traceback
            traceback.print_exc()
        sys.stdout.flush()
        os._exit(result[0])
    app.connect_after("activate", lambda *_: GLib.timeout_add(200, go) and None)
    app.run(["mural"])


main()
