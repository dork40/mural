"""Plays a clip with Mural's video view: video_drive.py sink|gtk|none <clip> [undecodable|only-sound].
Run by test_videos.py."""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from mural import render  # noqa: E402
from gi.repository import GLib, Gst, Gtk  # noqa: E402

player, clip, *trouble = sys.argv[1:]
Gtk.init()
render.init_gst(Gst)
if player != "sink":
    sink = Gst.Registry.get().lookup_feature("gtk4paintablesink")
    if sink:                                     # as on Ubuntu 24.04
        Gst.Registry.get().remove_feature(sink)
if trouble == ["undecodable"]:
    registry = Gst.Registry.get()
    for caps in ("video/x-vp8", "video/mpeg, mpegversion=4"):
        decoders = Gst.ElementFactory.list_get_elements(
            Gst.ELEMENT_FACTORY_TYPE_DECODER | Gst.ELEMENT_FACTORY_TYPE_MEDIA_VIDEO, Gst.Rank.NONE)
        for f in Gst.ElementFactory.list_filter(decoders, Gst.Caps.from_string(caps), Gst.PadDirection.SINK, False):
            f.load()                             # or it is back as soon as its plug-in is loaded for the sound
            registry.remove_feature(registry.lookup_feature(f.get_name()))
found = render.video_player()
if found != (None if player == "none" else player):
    print(f"no {player} here, but {found}")
    sys.exit(1)

frames = []


def spin(seconds):
    loop = GLib.MainLoop()
    GLib.timeout_add(int(seconds * 1000), loop.quit)
    loop.run()


def new_frames(seconds):
    before = len(frames)
    spin(seconds)
    return len(frames) - before


view = render.video_view(clip)
if player == "none":
    assert view.error == render.NO_VIDEO_PLAYER
    view.pause()
    view.resume()
    view.stop()
    print("video ok, told")
    sys.exit(0)

if trouble:
    told = []
    view.on_error = lambda: told.append(view.error)
    win = Gtk.Window(child=view)
    win.present()
    end = time.monotonic() + 20
    while not told and time.monotonic() < end:
        spin(0.05)
    spin(0.5)
    assert len(told) == 1, told
    if trouble == ["only-sound"]:
        assert told[0] == "This file has only sound in it, no video", told
    else:
        assert told[0].startswith("Nothing installed here can decode this video"), told
        assert ("(MPEG-4" if clip.endswith(".mp4") else "(VP8)") in told[0], told
    view.resume()
    view.stop()
    print("video ok, told")
    sys.exit(0)

view.get_paintable().connect("invalidate-contents", lambda *_: frames.append(1))
win = Gtk.Window(default_width=320, default_height=180, child=view)
win.present()
end = time.monotonic() + 20
while len(frames) < 5 and time.monotonic() < end:
    spin(0.05)
playing = new_frames(4)                          # the clip is one second long, so this takes three loops
assert view.error is None and playing > 40, (view.error, playing)
view.pause()
spin(0.5)
assert view.paused and new_frames(1) == 0
view.resume()
assert not view.paused and new_frames(2) > 15
view.stop()
spin(0.2)
assert view.get_paintable() is None or new_frames(1) == 0
print(f"video ok, {playing} frames in 4 s")
