"""Mural's window: pick a wallpaper, pause it, change settings. Everything goes through here."""
import logging
import os
import sys
import threading
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("Gdk", "4.0")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk  # noqa: E402

from . import config, const, jobs, library, palette, style  # noqa: E402
from .cli import daemon_running, read_status  # noqa: E402
from .stage import ALL_SCREENS, Ratio, Screens, load_thumbnail, make_preview, paint_of  # noqa: E402
from .watch import DaemonWatch  # noqa: E402

log = logging.getLogger(__name__)

APP_ID = const.APP_ID
THUMB_JOBS = jobs.Workers(3)      # each video thumbnail is a whole GStreamer pipeline
FETCH_JOBS = jobs.Workers(3)      # preview downloads, kept apart so a slow network never holds up local files
AUTOSTART = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "autostart" / "mural.desktop"

REASONS = {
    "manual": "Paused",
    "fullscreen": "Paused while a fullscreen app is open",
    "game": "Paused while you're in a game",
    "gamemode": "Paused while GameMode is on",
    "battery": "Paused on battery",
}

# -- settings that live outside config.json --------------------------------------------------
SERVICE = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "systemd" / "user" / "mural.service"


def _systemctl(*args):
    import subprocess
    try:
        return subprocess.run(["systemctl", "--user", *args], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None


def _session_target_active():
    r = _systemctl("is-active", "graphical-session.target")
    return bool(r and r.stdout.strip() == "active")


def autostart_enabled():
    if SERVICE.exists():
        r = _systemctl("is-enabled", "mural.service")
        return bool(r and r.stdout.strip() == "enabled")
    return AUTOSTART.exists()


def set_autostart(on):
    """Start with the desktop. Where the session runs systemd's graphical-session.target (Hyprland,
    Sway, KDE, GNOME...) a user service does it, because many window managers ignore autostart files;
    everywhere else an XDG autostart entry."""
    AUTOSTART.unlink(missing_ok=True)
    if SERVICE.exists():
        _systemctl("disable", "mural.service")
        SERVICE.unlink(missing_ok=True)
        _systemctl("daemon-reload")
    if not on:
        return
    pkg_root = str(Path(__file__).resolve().parent.parent)
    if _session_target_active():
        SERVICE.parent.mkdir(parents=True, exist_ok=True)
        SERVICE.write_text(
            "[Unit]\nDescription=Mural live wallpaper\nPartOf=graphical-session.target\n"
            "After=graphical-session.target\n\n[Service]\n"
            f"Environment=PYTHONPATH={pkg_root}\n"
            f"ExecStart={sys.executable} -m mural.daemon\nRestart=on-failure\nRestartSec=3\n\n"
            "[Install]\nWantedBy=graphical-session.target\n")
        _systemctl("daemon-reload")
        _systemctl("enable", "mural.service")
        return
    AUTOSTART.parent.mkdir(parents=True, exist_ok=True)
    AUTOSTART.write_text("[Desktop Entry]\nType=Application\nName=Mural\nComment=Live wallpaper\n"
                         f"Exec=env PYTHONPATH={pkg_root} {sys.executable} -m mural start\n"
                         "NoDisplay=true\nX-GNOME-Autostart-Phase=Applications\n")


def add_to_library(path):
    """Link a video or picture into ~/.local/share/mural/wallpapers so it stays in the grid."""
    src = Path(path).expanduser().resolve()
    kind = library.kind_of(src)
    if kind not in ("video", "image"):
        return None
    const.USER_WALLPAPERS.mkdir(parents=True, exist_ok=True)
    dest = const.USER_WALLPAPERS / src.name
    n = 1
    while dest.exists() or dest.is_symlink():
        if dest.resolve() == src:
            return dest
        dest = const.USER_WALLPAPERS / f"{src.stem}-{n}{src.suffix}"
        n += 1
    dest.symlink_to(src)
    return dest


def save_choice(ref, screen=ALL_SCREENS):
    cfg = config.load()
    if screen == ALL_SCREENS:
        cfg["wallpaper"] = ref
        cfg["monitors"] = {}
    else:
        cfg["monitors"][screen] = ref
    config.save(cfg)


def status_text(status):
    """(dot css class, sentence) for the line under the header. No status means the daemon is off."""
    if not status:
        return "off", "Off · your normal wallpaper is showing"
    if status.get("error"):
        return "off", f"Mural can't run here: {status['error']}"
    screens = status.get("screens") or {}
    if not screens:
        return "off", "Waiting for a screen"
    names = []
    reasons = set()
    for st in screens.values():
        wp = library.resolve(st.get("wallpaper") or "")
        if wp and wp.name not in names:
            names.append(wp.name)
        if st.get("paused"):
            reasons.add(st.get("reason") or "manual")
    what = " and ".join(names) if names else "nothing"
    if reasons:
        reason = "manual" if "manual" in reasons else sorted(reasons)[0]
        return "paused", f"{REASONS.get(reason, 'Paused')} · {what}"
    return "", f"Showing {what}"


def stage_text(status, on):
    """(heading, sentence) for the stage: what is up, and why it isn't moving if it isn't."""
    if not status:
        return ("Starting…", "") if on else ("Off", "Your normal wallpaper is showing.")
    if status.get("error"):
        return "Can't run here", f"Mural doesn't support this desktop: {status['error']}."
    screens = status.get("screens") or {}
    if not screens:
        return "Waiting for a screen", ""
    names, reasons = [], set()
    for st in screens.values():
        wp = library.resolve(st.get("wallpaper") or "")
        if wp and wp.name not in names:
            names.append(wp.name)
        if st.get("paused"):
            reasons.add(st.get("reason") or "manual")
    if len(names) > 2:
        name = f"{len(names)} wallpapers"
    else:
        name = " and ".join(names) or "Nothing to show"
    if not reasons:
        return name, "On your desktop now." if names else "The file is gone. Pick another one."
    reason = "manual" if "manual" in reasons else sorted(reasons)[0]
    return name, REASONS.get(reason, "Paused") + "."


# -- one wallpaper in the grid -----------------------------------------------------------------
def kind_badge(kind):
    badge = Gtk.Box(spacing=5, css_classes=["kind-badge"], halign=Gtk.Align.START, valign=Gtk.Align.END,
                    can_target=False)
    badge.append(Gtk.Image(icon_name="camera-video-symbolic" if kind == "video" else "image-x-generic-symbolic",
                           pixel_size=12))
    badge.append(Gtk.Label(label="Video" if kind == "video" else "Image"))
    return badge


class Card(Gtk.Button):
    def __init__(self, wp, window):
        super().__init__(css_classes=["wall-card", "flat"], tooltip_text=wp.name)
        self.wp = wp
        self.window = window
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=7)
        self.frame = Ratio(css_classes=["thumb-frame"])
        overlay = Gtk.Overlay(child=self.frame)
        if wp.kind != "shader":                    # say plainly what it is, right on the picture
            overlay.add_overlay(kind_badge(wp.kind))
        self.on_now = Gtk.Image(icon_name="object-select-symbolic", pixel_size=14, css_classes=["on-now"],
                                halign=Gtk.Align.END, valign=Gtk.Align.START, visible=False, can_target=False)
        overlay.add_overlay(self.on_now)
        box.append(overlay)
        box.append(Gtk.Label(label=wp.name, xalign=0, ellipsize=3, max_width_chars=1, css_classes=["name"],
                             margin_start=2))
        self.set_child(box)
        self.connect("clicked", lambda *_: window.choose(self.wp))

        child, self.preview = make_preview(wp, window.palette, hover_on=self)
        self.frame.set_child(child)
        if self.preview is None and wp.kind != "shader":
            load_thumbnail(THUMB_JOBS, wp, child)

        if not wp.builtin and wp.kind != "shader":
            gesture = Gtk.GestureClick(button=Gdk.BUTTON_SECONDARY)
            gesture.connect("pressed", self._menu)
            self.add_controller(gesture)

    def _menu(self, gesture, _n, x, y):
        pop = Gtk.PopoverMenu.new_from_model(self.window.card_menu(self.wp))
        pop.set_parent(self)
        spot = Gdk.Rectangle()
        spot.x, spot.y, spot.width, spot.height = int(x), int(y), 1, 1
        pop.set_pointing_to(spot)
        pop.popup()

    def set_current(self, on):
        (self.add_css_class if on else self.remove_css_class)("current")
        self.on_now.set_visible(on)


class DownloadCard(Gtk.Button):
    """A video that isn't on this computer yet: click to download it into your wallpapers."""

    def __init__(self, clip, window):
        super().__init__(css_classes=["wall-card", "flat"], tooltip_text=f"{clip.about}. Click to download "
                                                                         f"({clip.size / 1e6:.0f} MB).")
        self.clip = clip
        self.window = window
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=7)
        self.pic = Gtk.Picture(content_fit=Gtk.ContentFit.COVER, can_shrink=True)
        overlay = Gtk.Overlay(child=Ratio(self.pic, css_classes=["thumb-frame"]))
        self.get_btn = Gtk.Box(spacing=6, css_classes=["kind-badge", "get"], halign=Gtk.Align.START,
                               valign=Gtk.Align.END, can_target=False)
        self.get_btn.append(Gtk.Image(icon_name="folder-download-symbolic", pixel_size=14))
        self.get_label = Gtk.Label(label=f"{clip.size / 1e6:.0f} MB")
        self.get_btn.append(self.get_label)
        overlay.add_overlay(self.get_btn)
        self.bar = Gtk.ProgressBar(valign=Gtk.Align.END, visible=False, margin_start=8, margin_end=8,
                                   margin_bottom=8, can_target=False)
        overlay.add_overlay(self.bar)
        box.append(overlay)
        box.append(Gtk.Label(label=clip.name, xalign=0, ellipsize=3, max_width_chars=1, css_classes=["name"],
                             margin_start=2))
        self.set_child(box)
        self.connect("clicked", lambda *_: self.start())
        self.busy = False

        def fetch():
            from . import catalog
            return catalog.thumbnail(clip)

        def done(path):
            GLib.idle_add(lambda: path and self.pic.set_filename(str(path)) and False)
        FETCH_JOBS.submit(clip.file, fetch, done)

    def start(self):
        if self.busy:
            return
        self.busy = True
        self.get_btn.set_visible(False)
        self.bar.set_visible(True)
        from . import catalog

        def progress(done, total):
            GLib.idle_add(lambda: self.bar.set_fraction(done / total if total else 0) and False)

        def work():
            try:
                path = catalog.download(self.clip, progress)
                GLib.idle_add(self.finished, path, None)
            except Exception as e:  # noqa: BLE001
                GLib.idle_add(self.finished, None, str(e))
        threading.Thread(target=work, daemon=True).start()

    def finished(self, path, err):
        self.busy = False
        if err:
            self.bar.set_visible(False)
            self.get_btn.set_visible(True)
            self.window.toast(f"Couldn't download {self.clip.name}: {err}")
            return False
        self.window.toast(f"{self.clip.name} is in your videos now")
        self.window.build_grid()
        return False


# -- main window -------------------------------------------------------------------------------
class Window(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="Mural", default_width=980, default_height=720)
        self.palette = palette.load(config.load().get("colors", "auto"))
        self.cards = []
        self.screen = ALL_SCREENS

        self._error = self._frozen = False
        self.status = ""               # the whole state in one sentence (screen readers, tests)

        view = Adw.ToolbarView()
        header = Adw.HeaderBar()
        self.add_btn = Gtk.Button(tooltip_text="Add videos or images (Ctrl+O)",
                                  child=Adw.ButtonContent(icon_name="list-add-symbolic", label="Add"))
        self.add_btn.connect("clicked", lambda *_: self.pick_files())
        header.pack_start(self.add_btn)
        menu = Gio.Menu()
        menu.append("Preferences", "app.preferences")
        menu.append("About Mural", "app.about")
        header.pack_end(Gtk.MenuButton(icon_name="open-menu-symbolic", menu_model=menu, primary=True,
                                       tooltip_text="Menu"))
        view.add_top_bar(header)

        self.toasts = Adw.ToastOverlay()
        self.content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=30, margin_start=4, margin_end=24,
                               margin_top=14, margin_bottom=32)
        self.grid_scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True, hexpand=True)
        self.columns = Gtk.Box(spacing=20)
        self.columns.append(self._build_stage())
        self.columns.append(self.grid_scroll)
        self.grid_scroll.set_child(self.content)
        # narrow windows: everything in one scrolling column, the stage first
        self.wall_page = Adw.Bin(child=self.columns)

        # two tabs: the desktop wallpaper, and the login screen
        from .gui_login import LoginPage
        self.stack = Adw.ViewStack()
        self.stack.add_titled_with_icon(self.wall_page, "wallpaper", "Wallpaper",
                                        "preferences-desktop-wallpaper-symbolic")
        self.login_page = LoginPage(self)
        self.stack.add_titled_with_icon(self.login_page, "login", "Login screen", "system-lock-screen-symbolic")
        self.stack.connect("notify::visible-child-name", lambda *_: self._on_tab())
        switcher = Adw.ViewSwitcher(stack=self.stack, policy=Adw.ViewSwitcherPolicy.WIDE)
        header.set_title_widget(switcher)
        bottom = Adw.ViewSwitcherBar(stack=self.stack)
        view.add_bottom_bar(bottom)
        self._wall_only = [self.add_btn]

        self.toasts.set_child(self.stack)
        view.set_content(self.toasts)
        self.set_content(view)
        self.set_size_request(360, 420)

        narrow = Adw.Breakpoint.new(Adw.BreakpointCondition.parse("max-width: 760sp"))
        narrow.connect("apply", lambda *_: self._set_narrow(True))
        narrow.connect("unapply", lambda *_: self._set_narrow(False))
        self.add_breakpoint(narrow)
        tiny = Adw.Breakpoint.new(Adw.BreakpointCondition.parse("max-width: 560sp"))
        tiny.connect("apply", lambda *_: self._set_narrow(True))
        tiny.connect("unapply", lambda *_: self._set_narrow(False))
        tiny.add_setter(header, "title-widget", Adw.WindowTitle(title="Mural"))
        tiny.add_setter(bottom, "reveal", True)
        self.add_breakpoint(tiny)

        drop = Gtk.DropTarget.new(Gdk.FileList, Gdk.DragAction.COPY)
        drop.connect("drop", self._on_drop)
        drop.connect("enter", lambda *_: (self._drop_hint(True), Gdk.DragAction.COPY)[1])
        drop.connect("leave", lambda *_: self._drop_hint(False))
        self.add_controller(drop)

        self.build_grid()
        self.refresh_screens()
        self.daemon = DaemonWatch(daemon_running(), self.refresh_status)   # also notices a crash
        self.refresh_status()
        self._watches = []
        for path in (const.STATUS_PATH, const.CONFIG_PATH):
            path.parent.mkdir(parents=True, exist_ok=True)
            mon = Gio.File.new_for_path(str(path)).monitor_file(Gio.FileMonitorFlags.WATCH_MOVES, None)
            mon.set_rate_limit(250)
            mon.connect("changed", lambda *_: GLib.idle_add(self._on_changed))
            self._watches.append(mon)
        lib_dir = Gio.File.new_for_path(str(const.USER_WALLPAPERS))
        const.USER_WALLPAPERS.mkdir(parents=True, exist_ok=True)
        mon = lib_dir.monitor_directory(Gio.FileMonitorFlags.WATCH_MOVES, None)
        mon.set_rate_limit(500)
        mon.connect("changed", lambda *_: GLib.idle_add(self._on_library_changed))
        self._watches.append(mon)
        self.connect("notify::is-active", lambda *_: self.is_active() and self.refresh_status())

    # -- the stage -------------------------------------------------------------------------
    def _build_stage(self):
        self.screens = Screens(THUMB_JOBS, self._pick_screen)
        self.name_label = Gtk.Label(xalign=0, wrap=True, lines=3, ellipsize=3, max_width_chars=1, hexpand=True,
                                    css_classes=["stage-name"])
        self.why_label = Gtk.Label(xalign=0, wrap=True, max_width_chars=1, css_classes=["quiet"])

        self.power = Gtk.Switch(valign=Gtk.Align.CENTER, tooltip_text="Turn the live wallpaper on or off")
        self._power_sig = self.power.connect("notify::active", self._on_power)
        power_label = Gtk.Label(label="Live wallpaper", xalign=0, hexpand=True, ellipsize=3, mnemonic_widget=self.power)
        self.pause_face = Adw.ButtonContent(icon_name="media-playback-pause-symbolic", label="Pause")
        self.pause_btn = Gtk.Button(child=self.pause_face)
        self.pause_btn.connect("clicked", lambda *_: self.toggle_pause())
        controls = Gtk.Box(spacing=10, css_classes=["controls"], margin_top=12)
        controls.append(power_label)
        controls.append(self.power)
        controls.append(self.pause_btn)

        # with more than one screen: click one to choose where the next wallpaper goes
        self.every_btn = Gtk.ToggleButton(label="All screens", active=True, css_classes=["pill"])
        self.every_btn.connect("clicked", lambda *_: self._pick_screen(ALL_SCREENS))
        self.where_label = Gtk.Label(xalign=0, wrap=True, max_width_chars=1, hexpand=True, css_classes=["quiet"])
        self.where = Gtk.Box(spacing=10, visible=False, margin_top=10)
        self.where.append(self.every_btn)
        self.where.append(self.where_label)

        info = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, valign=Gtk.Align.START)
        for w in (self.name_label, self.why_label, controls, self.where):
            info.append(w)
        self.stage = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16, width_request=330, hexpand=False,
                             margin_start=24, margin_top=14, margin_bottom=16)
        self.stage.append(self.screens)
        self.stage.append(info)
        return self.stage

    def _set_narrow(self, narrow):
        """One column on narrow windows: the stage scrolls away with the grid."""
        self.login_page.set_narrow(narrow)
        inside = self.stage.get_parent() is self.content
        if narrow == inside:
            return
        self.stage.get_parent().remove(self.stage)
        self.stage.set_margin_start(0 if narrow else 24)
        self.stage.set_size_request(-1 if narrow else 330, -1)
        self.content.set_margin_start(16 if narrow else 4)
        self.content.set_margin_end(16 if narrow else 24)
        if narrow:
            self.content.prepend(self.stage)
        else:
            self.columns.prepend(self.stage)

    def _drop_hint(self, on):
        hint = getattr(self, "drop_here", None)
        if hint is not None:
            (hint.add_css_class if on else hint.remove_css_class)("over")

    def toast(self, text, timeout=3):
        self.toasts.add_toast(Adw.Toast(title=text, timeout=timeout))

    def _on_tab(self):
        on_login = self.stack.get_visible_child_name() == "login"
        for w in self._wall_only:
            w.set_visible(not on_login)
        self.login_page.set_previewing(on_login)
        if on_login:
            self.login_page.reload()

    # -- grid ------------------------------------------------------------------------------
    def build_grid(self):
        for card in self.cards:
            if card.preview is not None:
                card.preview.pause()
        self.cards = []
        child = self.content.get_first_child()
        while child is not None:
            following = child.get_next_sibling()
            if child is not self.stage:
                self.content.remove(child)
            child = following
        walls = library.list_all()
        animated = [w for w in walls if w.kind == "shader"]
        mine = [w for w in walls if w.kind != "shader"]
        self.drop_here = None
        self._section("Animated", animated)
        if mine:
            self._section("Your videos and images", mine)
        else:
            self._own_files_hint()
        self._free_section()
        self.mark_current()
        return False

    @staticmethod
    def _flow():
        return Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, homogeneous=True, min_children_per_line=2,
                           max_children_per_line=6, column_spacing=16, row_spacing=18, valign=Gtk.Align.START)

    def _section_box(self, title, about=None):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        head = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
        head.append(Gtk.Label(label=title, xalign=0, css_classes=["section-title"]))
        if about:
            head.append(Gtk.Label(label=about, xalign=0, wrap=True, css_classes=["quiet"]))
        box.append(head)
        self.content.append(box)
        return box

    def _section(self, title, walls):
        box = self._section_box(title)
        flow = self._flow()
        for wp in walls:
            card = Card(wp, self)
            self.cards.append(card)
            flow.append(card)
        box.append(flow)

    def _own_files_hint(self):
        box = self._section_box("Your videos and images")
        self.drop_here = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, css_classes=["drop-here"])
        self.drop_here.append(Gtk.Label(label="Drop videos or images anywhere in this window. They stay where they "
                                              "are, and videos never make a sound.", wrap=True,
                                        justify=Gtk.Justification.CENTER))
        pick = Gtk.Button(label="Choose files…", halign=Gtk.Align.CENTER, css_classes=["pill"])
        pick.connect("clicked", lambda *_: self.pick_files())
        self.drop_here.append(pick)
        box.append(self.drop_here)

    def _free_section(self):
        from . import catalog
        todo = [c for c in catalog.CLIPS if not catalog.installed(c)]
        if not todo:
            return
        box = self._section_box("Free videos", "Earth at night from the Space Station, in 4K, by NASA. "
                                               "Click one to download it; each loops without a seam.")
        flow = self._flow()
        for clip in todo:
            flow.append(DownloadCard(clip, self))
        box.append(flow)

    def mark_current(self):
        cfg = config.load()
        if self.screen == ALL_SCREENS:
            current = {cfg["wallpaper"]} if not cfg["monitors"] else set(cfg["monitors"].values()) | {cfg["wallpaper"]}
        else:
            current = {config.wallpaper_for(cfg, self.screen)}
        for card in self.cards:
            card.set_current(card.wp.ref in current)
        self._show_screens(cfg)

    def _show_screens(self, cfg):
        """What each screen shows, and what paint that puts on the wall."""
        for name, button in self.screens.buttons.items():
            button.show(library.resolve(config.wallpaper_for(cfg, name)) if self.daemon_on() else None, self.palette)
        self.screens.mark(self.screen)
        main = cfg["wallpaper"] if self.screen == ALL_SCREENS else config.wallpaper_for(cfg, self.screen)
        self._paint_ref = main

        def painted(colour):
            if self._paint_ref == main:
                self.screens.wall.set_state(self.daemon_on(), colour, not self._frozen)
        wall = self.screens.wall
        wall.set_state(self.daemon_on(), wall.paint, not self._frozen)
        paint_of(library.resolve(main), self.palette, painted)

    def daemon_on(self):
        watch = getattr(self, "daemon", None)
        return bool(watch and watch.on) and not self._error

    def card_menu(self, wp):
        m = Gio.Menu()
        m.append("Remove from Mural", f"app.remove::{wp.path}")
        return m

    # -- actions ---------------------------------------------------------------------------
    def choose(self, wp):
        save_choice(wp.ref, self.screen)
        if self.daemon.on:
            self.daemon.send("reload")
        else:
            self.turn_on()
        where = "" if self.screen == ALL_SCREENS else f" on {self.screen}"
        self.toasts.add_toast(Adw.Toast(title=f"{wp.name}{where}", timeout=2))
        self.mark_current()
        GLib.timeout_add(800, self._on_changed)

    def toggle_pause(self):
        st = read_status() or {}
        if not self.daemon.running:
            self.turn_on()
            return
        self.daemon.send("resume" if st.get("manual_pause") else "pause")

    def _on_power(self, sw, _p):
        if sw.get_active():
            self.turn_on()
        else:
            self.daemon.quit()
            GLib.timeout_add(700, self._on_changed)

    def turn_on(self):
        self.daemon.start(lambda: self.toast("Mural couldn't start on this desktop", 4))

    def pick_files(self):
        dialog = Gtk.FileDialog(title="Add videos or images")
        filters = Gio.ListStore.new(Gtk.FileFilter)
        f = Gtk.FileFilter(name="Videos and images")
        for ext in sorted(const.VIDEO_EXTS | const.IMAGE_EXTS):
            f.add_suffix(ext.lstrip("."))
        filters.append(f)
        dialog.set_filters(filters)
        dialog.open_multiple(self, None, self._on_files_picked)

    def _on_files_picked(self, dialog, result):
        try:
            files = dialog.open_multiple_finish(result)
        except GLib.Error:
            return
        self.add_files([files.get_item(i).get_path() for i in range(files.get_n_items())])

    def _on_drop(self, _target, value, _x, _y):
        self.add_files([f.get_path() for f in value.get_files() if f.get_path()])
        return True

    def add_files(self, paths):
        added = [p for p in paths if add_to_library(p)]
        skipped = len(paths) - len(added)
        if added:
            self.build_grid()
            if len(added) == 1:
                wp = library.resolve(library.ref_for_path(const.USER_WALLPAPERS / Path(added[0]).name)) or \
                    library.resolve(library.ref_for_path(added[0]))
                if wp:
                    self.choose(wp)
        if skipped:
            self.toasts.add_toast(Adw.Toast(title=f"{skipped} file(s) skipped: not a video or image", timeout=3))

    # -- screens & status --------------------------------------------------------------------
    def refresh_screens(self):
        monitors = Gdk.Display.get_default().get_monitors()
        geometry = []
        for i in range(monitors.get_n_items()):
            m = monitors.get_item(i)
            g = m.get_geometry()
            geometry.append((m.get_connector() or f"Screen {i + 1}", g.x, g.y, g.width, g.height))
        self.set_screens(geometry)
        if not hasattr(self, "_mon_sig"):
            self._mon_sig = monitors.connect("items-changed", lambda *_: self.refresh_screens())

    def set_screens(self, geometry):
        """[(connector, x, y, width, height)]"""
        self.screens.set_screens(geometry)
        names = [g[0] for g in geometry]
        self.where.set_visible(len(names) > 1)
        self._pick_screen(self.screen if self.screen in names else ALL_SCREENS)

    def _pick_screen(self, name):
        self.screen = name
        everywhere = name == ALL_SCREENS
        self.every_btn.set_active(everywhere)
        self.where_label.set_label("The next wallpaper goes on every screen." if everywhere
                                   else f"The next wallpaper goes on {name}.")
        self.mark_current()

    def refresh_status(self):
        running, on = self.daemon.running, self.daemon.on
        st = read_status() if running else None
        _cls, text = status_text(st) if st or not on else ("off", "Starting…")
        name, why = stage_text(st, on)
        self.status = text
        self._error = bool(st and st.get("error"))
        shown = ((st or {}).get("screens") or {}).values()
        self._frozen = bool(shown) and all(x.get("paused") for x in shown)
        self.power.handler_block(self._power_sig)          # reflect the real state without re-triggering
        self.power.set_active(on)
        self.power.handler_unblock(self._power_sig)
        self.name_label.set_label(name)
        self.name_label.set_tooltip_text(name)
        self.why_label.set_label(why)
        self.why_label.set_visible(bool(why))
        manual = bool(st and st.get("manual_pause"))
        self.pause_face.set_icon_name("media-playback-start-symbolic" if manual else "media-playback-pause-symbolic")
        self.pause_face.set_label("Play" if manual else "Pause")
        self.pause_btn.set_tooltip_text("Let the wallpaper move again" if manual else
                                        "Freeze the wallpaper. Paused uses no CPU or GPU")
        self.pause_btn.set_sensitive(running)
        self._show_screens(config.load())

    def _on_changed(self):
        new = palette.load(config.load().get("colors", "auto"))
        if new != self.palette:
            self.palette = new
            for card in self.cards:
                if card.preview is not None:
                    card.preview.set_palette(new)
            for button in self.screens.buttons.values():
                if button.view is not None:
                    button.view.set_palette(new)
        self.refresh_status()
        self.mark_current()
        return False

    def _on_library_changed(self):
        self.build_grid()
        self.refresh_status()          # the wallpaper that's playing may be the one that went away
        return False


# -- preferences ---------------------------------------------------------------------------------
class Preferences(Adw.PreferencesDialog):
    def __init__(self, daemon):
        super().__init__(title="Preferences")
        self.daemon = daemon
        self.cfg = config.load()
        page = Adw.PreferencesPage()

        look = Adw.PreferencesGroup(title="Look")
        colors = Adw.SwitchRow(title="Match my theme's colours",
                               subtitle="Animated wallpapers use your pywal or rice colours")
        colors.set_active(self.cfg["colors"] == "auto")
        colors.connect("notify::active", lambda r, _p: self.save(colors="auto" if r.get_active() else "default"))
        look.add(colors)
        own = Adw.SwitchRow(title="Use my desktop's colours in this window",
                            subtitle="Otherwise Mural's own, in light or dark")
        own.set_active(self.cfg["window_colors"] == "desktop")
        own.connect("notify::active", self._on_window_colours)
        look.add(own)
        fps_choices = [15, 30, 60]
        fps = Adw.ComboRow(title="Smoothness", subtitle="Higher is smoother but uses more power",
                           model=Gtk.StringList.new(["Low (15 fps)", "Normal (30 fps)", "High (60 fps)"]))
        cur = min(range(3), key=lambda i: abs(fps_choices[i] - self.cfg["fps"]))
        fps.set_selected(cur)
        fps.connect("notify::selected", lambda r, _p: self.save(fps=fps_choices[r.get_selected()]))
        look.add(fps)
        page.add(look)

        pause = Adw.PreferencesGroup(title="Pause automatically",
                                     description="A paused wallpaper uses no CPU or GPU at all.")
        for key, title, sub in (
                ("pause_on_fullscreen", "When an app is fullscreen", "Only on the screen it covers"),
                ("pause_on_game", "When I'm in a game", "Steam, Proton, Minecraft, emulators and more"),
                ("pause_on_gamemode", "When GameMode is on", None),
                ("pause_on_battery", "On battery", "Saves power on laptops")):
            row = Adw.SwitchRow(title=title, subtitle=sub or "")
            row.set_active(bool(self.cfg[key]))
            row.connect("notify::active", lambda r, _p, k=key: self.save(**{k: r.get_active()}))
            pause.add(row)
        page.add(pause)

        start = Adw.PreferencesGroup(title="Startup")
        auto = Adw.SwitchRow(title="Start with my desktop", subtitle="Your wallpaper comes back when you log in")
        auto.set_active(autostart_enabled())
        auto.connect("notify::active", lambda r, _p: set_autostart(r.get_active()))
        start.add(auto)
        page.add(start)
        self.add(page)

    def _on_window_colours(self, row, _p):
        self.save(window_colors="desktop" if row.get_active() else "mural")
        app = Gio.Application.get_default()
        if app is not None:
            app.apply_colours()

    def save(self, **changes):
        self.cfg = config.load()
        self.cfg.update(changes)
        config.save(self.cfg)
        self.daemon.send("reload")


# -- application -----------------------------------------------------------------------------
class App(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.DEFAULT_FLAGS)
        self.window = None

    def do_startup(self):
        Adw.Application.do_startup(self)
        Adw.StyleManager.get_default().set_color_scheme(Adw.ColorScheme.PREFER_DARK)
        css = Gtk.CssProvider()
        css.load_from_string(style.CSS)
        display = Gdk.Display.get_default()
        Gtk.StyleContext.add_provider_for_display(display, css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        self._colours = Gtk.CssProvider()
        Gtk.StyleContext.add_provider_for_display(display, self._colours, Gtk.STYLE_PROVIDER_PRIORITY_USER)
        self.apply_colours()
        Adw.StyleManager.get_default().connect("notify::dark", lambda *_: self.apply_colours())
        for name, cb, ptype in (("preferences", lambda *_: Preferences(self.window.daemon).present(self.window), None),
                                ("about", lambda *_: self.about(), None),
                                ("add", lambda *_: self.window.pick_files(), None),
                                ("remove", self.remove, GLib.VariantType.new("s"))):
            a = Gio.SimpleAction.new(name, ptype)
            a.connect("activate", cb)
            self.add_action(a)
        self.set_accels_for_action("app.preferences", ["<Control>comma"])
        self.set_accels_for_action("app.add", ["<Control>o"])
        self.set_accels_for_action("window.close", ["<Control>w", "<Control>q"])

    def apply_colours(self):
        """Mural's palette for light or dark, or nothing at all to leave it to the desktop's theme."""
        dark = Adw.StyleManager.get_default().get_dark()
        own = config.load()["window_colors"] != "desktop"
        self._colours.load_from_string(style.colours_css(style.DARK if dark else style.LIGHT) if own else "")

    def do_activate(self):
        if self.window is None:
            self.window = Window(self)
            self._gnome_setup()
        self.window.present()

    def _gnome_setup(self):
        """On GNOME the wallpaper needs Mural's Shell extension switched on."""
        from .surface import GNOME_EXTENSION, gnome_extension_enabled, is_gnome
        if not is_gnome() or gnome_extension_enabled():
            return
        try:
            bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
            bus.call_sync("org.gnome.Shell.Extensions", "/org/gnome/Shell/Extensions",
                          "org.gnome.Shell.Extensions", "EnableExtension",
                          GLib.Variant("(s)", (GNOME_EXTENSION,)), None, Gio.DBusCallFlags.NONE, 3000, None)
        except GLib.Error:
            pass
        if not gnome_extension_enabled():
            self.window.toasts.add_toast(Adw.Toast(
                title="Log out and back in once to finish setting Mural up on GNOME", timeout=0))

    def remove(self, _action, param):
        p = Path(param.get_string())
        if p.parent == const.USER_WALLPAPERS and (p.is_symlink() or p.exists()):
            p.unlink()          # only our link (or copy) in Mural's folder; the original file stays
        self.window.build_grid()

    def about(self):
        Adw.AboutDialog(application_name="Mural", application_icon=APP_ID, version=const.VERSION,
                        developer_name="dork40", website="https://github.com/dork40/mural",
                        issue_url="https://github.com/dork40/mural/issues",
                        license_type=Gtk.License.GPL_3_0,
                        comments="Live wallpapers for Linux").present(self.window)


def main():
    logging.basicConfig(level=os.environ.get("MURAL_LOG", "WARNING"))
    os.environ.setdefault("GSK_RENDERER", "gl")
    return App().run(sys.argv[:1])


if __name__ == "__main__":
    sys.exit(main())
