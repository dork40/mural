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


def main():
    app = gui.App()
    result = [1]

    def go():
        try:
            drive(app.window)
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
