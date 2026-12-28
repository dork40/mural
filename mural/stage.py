"""The stage: your screens on a painted wall, showing what is on each of them, with the controls below."""
import logging

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, GLib, Graphene, Gtk  # noqa: E402

from . import art, jobs, library, style, thumbs  # noqa: E402

log = logging.getLogger(__name__)

ALL_SCREENS = "*"
PAINT_JOBS = jobs.Workers(1)


class Ratio(Gtk.Widget):
    """One child, as wide as it gets, always in the same shape (so every row of a grid lines up)."""

    def __init__(self, child=None, ratio=16 / 10, natural=172, minimum=110, **props):
        super().__init__(overflow=Gtk.Overflow.HIDDEN, **props)
        self.ratio, self.natural, self.minimum = ratio, natural, minimum
        self.child = None
        self.set_child(child)

    def set_child(self, child):
        if self.child is not None:
            self.child.unparent()
        self.child = child
        if child is not None:
            child.set_parent(self)

    def get_child(self):
        return self.child

    def do_get_request_mode(self):
        return Gtk.SizeRequestMode.HEIGHT_FOR_WIDTH

    def do_measure(self, orientation, for_size):
        if self.child is not None:
            self.child.measure(orientation, -1)        # GTK wants to have asked before it allocates
        if orientation == Gtk.Orientation.HORIZONTAL:
            return self.minimum, self.natural, -1, -1
        n = round((for_size if for_size > 0 else self.natural) / self.ratio)
        return n, n, -1, -1

    def do_size_allocate(self, w, h, _baseline):
        if self.child is not None:
            self.child.allocate(w, h, -1, None)

    def do_dispose(self):
        self.set_child(None)


def make_preview(wp, palette, hover_on=None):
    """A still of a wallpaper. Animated ones move while the pointer is over ``hover_on``.
    Returns (widget, shader view or None)."""
    if wp.kind != "shader":
        pic = Gtk.Picture(content_fit=Gtk.ContentFit.COVER, can_shrink=True)
        return pic, None
    from .render import ShaderView
    try:
        src = library.read_shader(wp.path)
    except OSError:
        return Gtk.Box(), None
    view = ShaderView(src, palette, fps=30)
    view._elapsed = 24.0               # a frame from a little way in looks more like the real thing
    view.pause()
    if hover_on is not None:
        hover = Gtk.EventControllerMotion()
        hover.connect("enter", lambda *_: view.resume())
        hover.connect("leave", lambda *_: view.pause())
        hover_on.add_controller(hover)
    return view, view


def load_thumbnail(workers, wp, pic):
    def done(path):
        GLib.idle_add(lambda: path and pic.set_filename(str(path)) and False)
    workers.submit(wp.path, lambda: thumbs.thumbnail(wp.path, wp.kind), done)


class Wall(Gtk.Widget):
    """The painted wall, the desk and the roller. Drawn once per state, never animated."""

    def __init__(self):
        super().__init__(can_target=False, accessible_role=Gtk.AccessibleRole.PRESENTATION)
        self.on, self.working = False, True
        self.paint, self.stands = (0.43, 0.75, 0.70), []
        self.connect("map", lambda *_: self.queue_draw())
        Adw.StyleManager.get_default().connect("notify::dark", lambda *_: self.queue_draw())

    def set_state(self, on, paint, working=True):
        if (on, paint, working) != (self.on, self.paint, self.working):
            self.on, self.paint, self.working = on, paint, working
            self.queue_draw()

    def do_snapshot(self, snapshot):
        w, h = self.get_width(), self.get_height()
        if w <= 0 or h <= 0:
            return
        dark = Adw.StyleManager.get_default().get_dark()
        c = style.DARK if dark else style.LIGHT
        fg = self.get_color()
        cr = snapshot.append_cairo(Graphene.Rect().init(0, 0, w, h))
        art.draw_wall(cr, w, h, self.on, art.as_paint(self.paint, dark), art.rgb(c["raised"]), art.rgb(c["line"]),
                      art.mix(art.rgb(c["muted"]), (fg.red, fg.green, fg.blue), 0.2),
                      art.rgb("#F2C14E" if dark else "#D9822B"), self.working)
        for x, y, sw, sh in self.stands:
            art.draw_stand(cr, x, y, sw, sh, art.rgb("#0B1214"))


class ScreenButton(Gtk.ToggleButton):
    """One monitor, showing its wallpaper."""

    def __init__(self, name, workers):
        super().__init__(css_classes=["screen", "flat"], overflow=Gtk.Overflow.HIDDEN)
        self.name, self.workers = name, workers
        self.shown = None
        self.view = None
        self.glass = Adw.Bin(css_classes=["glass"], overflow=Gtk.Overflow.HIDDEN)
        self.set_child(self.glass)

    def show(self, wp, palette):
        ref = wp.ref if wp else None
        if ref == self.shown:
            return
        self.shown = ref
        if self.view is not None:
            self.view.pause()
        self.view = None
        if wp is None:
            self.glass.set_child(None)
        else:
            pic, self.view = make_preview(wp, palette)
            if self.view is None:
                load_thumbnail(self.workers, wp, pic)
            self.glass.set_child(pic)
        self.set_tooltip_text(f"{self.name}: {wp.name}" if wp else self.name)


class Screens(Gtk.Widget):
    """The wall with the monitors standing in front of it, laid out like the real ones."""

    ASPECT = 0.82

    def __init__(self, workers, on_pick, natural=320):
        super().__init__(overflow=Gtk.Overflow.HIDDEN)
        self.workers, self.on_pick, self.natural = workers, on_pick, natural
        self.wall = Wall()
        self.aspect = self.ASPECT
        self.wall.set_parent(self)
        self.geometry = []
        self.buttons = {}
        self._syncing = False

    def set_screens(self, geometry):
        """[(name, x, y, width, height)] in desktop pixels."""
        if geometry == self.geometry:
            return
        self.geometry = geometry
        for b in self.buttons.values():
            b.unparent()
        self.buttons = {}
        for name, *_rest in geometry:
            b = ScreenButton(name, self.workers)
            b.set_can_target(len(geometry) > 1)
            b.set_focusable(len(geometry) > 1)
            b.connect("clicked", lambda _b, n=name: self.on_pick(n))
            b.set_parent(self)
            self.buttons[name] = b
        self.queue_resize()

    def mark(self, name):
        for n, b in self.buttons.items():
            b.set_active(n == name and len(self.buttons) > 1)

    def do_get_request_mode(self):
        return Gtk.SizeRequestMode.HEIGHT_FOR_WIDTH

    def do_measure(self, orientation, for_size):
        self.wall.measure(orientation, -1)
        for b in self.buttons.values():
            b.measure(orientation, -1)
        if orientation == Gtk.Orientation.HORIZONTAL:
            return 150, self.natural, -1, -1
        n = round((for_size if for_size > 0 else self.natural) * self.aspect)
        return n, n, -1, -1

    def do_size_allocate(self, w, h, _baseline):
        many = len(self.geometry) > 1
        box_w, box_h = w * (0.86 if many else 0.68), h * (0.56 if many else 0.52 if self.aspect > 0.7 else 0.62)
        left, floor = (w * 0.07 if many else w * 0.12), h * 0.90
        stand = h * (0.10 if many else 0.13)
        top = floor - stand - box_h
        stands = []
        for name, x, y, bw, bh in art.arrange(self.geometry, box_w, box_h):
            rect = Gdk.Rectangle()
            rect.x, rect.y, rect.width, rect.height = round(left + x), round(top + y), bw, bh
            self.buttons[name].size_allocate(rect, -1)
            if y + bh >= box_h - 8:                      # others hang on the wall
                stands.append((left + x + bw / 2, top + y + bh, min(bw, box_h * 1.4), floor - top - y - bh))
        self.wall.stands = stands
        self.wall.allocate(w, h, -1, None)
        self.wall.queue_draw()

    def do_dispose(self):
        for b in self.buttons.values():
            b.unparent()
        self.buttons = {}
        if self.wall is not None:
            self.wall.unparent()
            self.wall = None


class SidePage(Gtk.Box):
    """A page with a fixed side column and a scrolling main one; both scroll as one column when narrow.

    ``side`` must have a set_shape(shape) for "side", "wide" (on top, next to its text) and "tall"."""

    def __init__(self, side, main):
        super().__init__()
        self.side, self.main = side, main
        self.shape = "side"
        self.side_scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, child=side, width_request=372,
                                              hexpand=False)       # set, so the labels inside can't widen it
        self.main_scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, child=main, hexpand=True,
                                              vexpand=True)
        for w, start, end in ((side, 24, 18), (main, 4, 24)):
            w.set_margin_top(14)
            w.set_margin_bottom(28)
            w.set_margin_start(start)
            w.set_margin_end(end)
        self.append(self.side_scroll)
        self.append(self.main_scroll)

    def set_shape(self, shape):
        if shape == self.shape:
            return
        self.shape = shape
        on_top = shape != "side"
        if on_top and self.side.get_parent() is not self.main:
            self.side_scroll.set_child(None)
            self.main.prepend(self.side)
        elif not on_top:
            self.main.remove(self.side)
            self.side_scroll.set_child(self.side)
        self.side_scroll.set_visible(not on_top)
        self.side.set_margin_top(0 if on_top else 14)
        self.side.set_margin_bottom(0 if on_top else 28)
        self.side.set_margin_start(0 if on_top else 24)
        self.side.set_margin_end(0 if on_top else 18)
        self.main.set_margin_start(16 if on_top else 4)
        self.main.set_margin_end(16 if on_top else 24)
        self.side.set_shape(shape)

    def start_at_top(self):
        """Opening a page moves the keyboard to its first picture; don't let that scroll the heading away."""
        for scroll in (self.main_scroll, self.side_scroll):
            view = scroll.get_child()
            if view is None:              # the side column is empty while it sits on top of the main one
                continue
            view.set_scroll_to_focus(False)
            GLib.timeout_add(400, lambda v=view: (v.set_scroll_to_focus(True), False)[1])


class Side(Gtk.Box):
    """The drawing with the words and buttons that belong to it, below it or next to it."""

    def __init__(self, drawing, info):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        self.drawing = drawing
        info.set_hexpand(True)
        info.set_valign(Gtk.Align.START)
        self.append(drawing)
        self.append(info)

    def set_shape(self, shape):
        beside = shape == "wide"
        self.set_orientation(Gtk.Orientation.HORIZONTAL if beside else Gtk.Orientation.VERTICAL)
        self.set_spacing(20 if beside else 16)
        self.drawing.set_hexpand(not beside)
        self.drawing.set_size_request(290 if beside else -1, -1)
        self.drawing.aspect = 0.62 if shape == "tall" else self.drawing.ASPECT
        self.drawing.queue_resize()


def paint_of(wp, palette, done):
    """The colour to paint the wall in for a wallpaper; done(rgb) may come later, from its thumbnail."""
    if wp is None:
        return
    if wp.kind == "shader":
        accents = (palette.accent1, palette.accent2, palette.accent3)
        done(accents[(sum(map(ord, wp.ref)) + 1) % 3])
        return

    def work():
        from gi.repository import GdkPixbuf
        path = thumbs.thumbnail(wp.path, wp.kind)
        if path is None:
            return None
        pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(str(path), 24, 24, False)
        return art.pick_paint(pb.get_pixels(), pb.get_n_channels(), pb.get_rowstride(), 24, 24)

    def deliver(colour):
        GLib.idle_add(lambda: (colour and done(colour), False)[1])
    PAINT_JOBS.submit(wp.path, work, deliver)
