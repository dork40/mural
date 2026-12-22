"""The wallpaper daemon as the window sees it: up or not, and start/stop it, without ever waiting for it.

D-Bus says when its name comes and goes, so nothing here has to ask."""
import logging
import os
import signal

from gi.repository import Gio, GLib

from . import cli, const

log = logging.getLogger(__name__)


class DaemonWatch:
    """`running` is always current. `changed()` is called on the main loop each time `running` or
    `starting` flips."""

    def __init__(self, running, changed):
        self.running = running          # what the caller just found out, until D-Bus answers
        self.starting = False
        self._changed = changed
        self._proc = None               # the daemon we launched, as long as it can still fail to start
        self._reload = False
        self._id = Gio.bus_watch_name(Gio.BusType.SESSION, const.DAEMON_ID, Gio.BusNameWatcherFlags.NONE,
                                      lambda *_: self._set(True), lambda *_: self._set(False))

    @property
    def on(self):
        return self.running or self.starting

    def _set(self, running):
        if running != self.running:
            self.running = running
            if running:
                self.starting = False
                if self._reload:
                    self.send("reload")
            self._changed()

    # -- start and stop ----------------------------------------------------------------------
    def start(self, failed, wait=6.0):
        """Launch the daemon if it isn't up. `failed()` is called if it gives up or isn't there in `wait` s."""
        if self.on:
            return
        try:
            proc = cli.spawn_daemon()
        except OSError as e:
            log.warning("can't start the daemon: %s", e)
            failed()
            self._changed()
            return
        self._proc, self.starting, self._reload = proc, True, False
        GLib.child_watch_add(GLib.PRIORITY_DEFAULT, proc.pid, lambda _pid, code: self._exited(proc, code, failed))
        GLib.timeout_add(int(wait * 1000), self._time_up, proc, failed)
        self._changed()

    def _exited(self, proc, code, failed):
        proc.returncode = code          # GLib collected it, Popen doesn't need to
        if proc is self._proc:          # D-Bus may still be about to tell what became of its name
            GLib.timeout_add(300, self._after_exit, proc, code, failed)

    def _after_exit(self, proc, code, failed):
        if proc is self._proc and not self.running:
            # one that ran and was told to quit is fine; on a desktop it can't draw on it leaves an error behind
            if self.starting or code or (cli.read_status() or {}).get("error"):
                self._fail(failed)
        return False

    def _time_up(self, proc, failed):
        if proc is self._proc:
            self._proc = None
            if self.starting:
                self._fail(failed)
        return False

    def _fail(self, failed):
        self._proc, self.starting = None, False
        self._changed()
        failed()

    def quit(self):
        if self.starting:               # not listening yet
            proc, self._proc, self.starting = self._proc, None, False
            if proc.returncode is None:
                os.kill(proc.pid, signal.SIGTERM)
            self._changed()
        elif self.running:
            self._proc = None
            self.send("quit")

    def send(self, action):
        """Ask the daemon to do something, without waiting for the answer. While it is still starting only
        a reload makes sense, and that is passed on once it is up."""
        if not self.running:
            self._reload = self._reload or action == "reload"
            return
        if action == "reload":
            self._reload = False

        def sent(bus, result):
            try:
                bus.call_finish(result)
            except GLib.Error as e:
                log.warning("the daemon didn't take %r: %s", action, e.message)
        cli._bus().call(const.DAEMON_ID, const.DAEMON_PATH, "org.gtk.Actions", "Activate",
                        GLib.Variant("(sava{sv})", (action, [], {})), None, Gio.DBusCallFlags.NO_AUTO_START,
                        3000, None, sent)

    def stop(self):
        if self._id:
            Gio.bus_unwatch_name(self._id)
            self._id = 0
