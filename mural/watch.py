"""Know whether the wallpaper daemon is up without asking: D-Bus says when its name comes and goes."""
from gi.repository import Gio

from . import const


class DaemonWatch:
    """`running` is always current. `changed()` is called on the main loop each time it flips."""

    def __init__(self, running, changed):
        self.running = running          # what the caller just found out, until D-Bus answers
        self._changed = changed
        self._id = Gio.bus_watch_name(Gio.BusType.SESSION, const.DAEMON_ID, Gio.BusNameWatcherFlags.NONE,
                                      lambda *_: self._set(True), lambda *_: self._set(False))

    def _set(self, running):
        if running != self.running:
            self.running = running
            self._changed()

    def stop(self):
        if self._id:
            Gio.bus_unwatch_name(self._id)
            self._id = 0
