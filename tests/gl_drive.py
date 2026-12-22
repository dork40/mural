"""Builds and draws shaders for real, on the software driver and without a screen. Run by test_gl.py.

  gl_drive.py offscreen <gl|gles>   every built-in shader, straight into a texture
  gl_drive.py window                ShaderView in a GTK window, on whatever display is set
"""
import ctypes
import sys
from ctypes import c_int, c_uint, c_void_p
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from mural import const, gl, palette, shaderlib  # noqa: E402

W, H = 64, 48
COLOURS = palette.Palette((0.9, 0.2, 0.1), (0.1, 0.8, 0.3), (0.2, 0.3, 0.9), (0.05, 0.1, 0.2))
TWO_COLOURS = """
void main() {
    vec2 at = gl_FragCoord.xy / iResolution.xy;
    fragColor = vec4(at.x < 0.5 ? uAccent1 : uAccent2, 1.0);
}
"""
read_pixels = gl.load("glReadPixels", None, c_int, c_int, c_int, c_int, c_uint, c_uint, c_void_p)


def pixels(w, h):
    data = ctypes.create_string_buffer(w * h * 4)
    read_pixels(0, 0, w, h, gl.GL_RGBA, gl.GL_UNSIGNED_BYTE, data)
    return [tuple(data.raw[i:i + 3]) for i in range(0, w * h * 4, 4)]


def near(got, want):
    return all(abs(g - w * 255) <= 2 for g, w in zip(got, want))


def context(es):
    """An EGL context with no window or display server (Mesa's surfaceless platform)."""
    egl = ctypes.CDLL("libEGL.so.1")
    for name, result, args in (("eglGetPlatformDisplay", c_void_p, [c_uint, c_void_p, c_void_p]),
                               ("eglInitialize", c_uint, [c_void_p] * 3), ("eglBindAPI", c_uint, [c_uint]),
                               ("eglCreateContext", c_void_p, [c_void_p] * 4),
                               ("eglMakeCurrent", c_uint, [c_void_p] * 4)):
        f = getattr(egl, name)
        f.restype, f.argtypes = result, args
    display = egl.eglGetPlatformDisplay(0x31DD, None, None)
    assert egl.eglInitialize(display, None, None), "no surfaceless EGL"
    assert egl.eglBindAPI(0x30A0 if es else 0x30A2)
    version = (3, 0) if es else (3, 3)
    ctx = egl.eglCreateContext(display, None, None, (c_int * 5)(0x3098, version[0], 0x30FB, version[1], 0x3038))
    assert ctx and egl.eglMakeCurrent(display, None, None, ctx), "no OpenGL context"


def offscreen(es):
    context(es)
    from mural import render

    class View:                                 # ShaderView's drawing without the GTK widget around it
        scale, error, _fbo = 1.0, None, None
        palette = COLOURS
        _ensure_fbo, _drop_fbo = render.ShaderView._ensure_fbo, render.ShaderView._drop_fbo

        def anim_time(self):
            return 12.0

    screen = View()
    screen._ensure_fbo(gl, W, H)
    assert gl.glGetIntegerv(gl.GL_DRAW_FRAMEBUFFER_BINDING) == screen._fbo[0]
    gl.glViewport(0, 0, W, H)
    assert gl.glGetIntegerv(gl.GL_VIEWPORT) == (0, 0, W, H)

    def draw(source, scale):
        view = View()
        view.scale = scale
        view._prog = render._link(gl, shaderlib.vertex_source(es), shaderlib.fragment_source(source, es))
        view._vao = gl.glGenVertexArrays(1)
        view._loc = {n: gl.glGetUniformLocation(view._prog, n) for n in shaderlib.UNIFORM_NAMES}
        render.ShaderView._on_render(view, None, None)
        assert gl.glGetIntegerv(gl.GL_DRAW_FRAMEBUFFER_BINDING) == screen._fbo[0]
        assert gl.glGetIntegerv(gl.GL_VIEWPORT) == (0, 0, W, H)
        seen = pixels(W, H)
        view._drop_fbo(gl)
        gl.glDeleteVertexArrays(1, [view._vao])
        gl.glDeleteProgram(view._prog)
        return seen

    for scale in (1.0, 0.5):
        seen = draw(TWO_COLOURS, scale)
        assert near(seen[0], COLOURS.accent1) and near(seen[W - 1], COLOURS.accent2), (scale, seen[0], seen[W - 1])
    shaders = sorted(const.BUILTIN_SHADERS.glob("*.frag"))
    for path in shaders:
        source = path.read_text()
        assert len(set(draw(source, shaderlib.render_scale(source)))) > 1, f"{path.stem} is one flat colour"
    try:
        draw("void main() { fragColor = nonsense; }", 1.0)
    except RuntimeError as e:
        assert "nonsense" in str(e), e
    else:
        raise AssertionError("a broken shader was accepted")
    print(f"gl ok, {len(shaders)} shaders")


def window():
    from mural import render
    from gi.repository import GLib, Gtk
    seen = {}

    class Watched(render.ShaderView):
        def _on_render(self, area, ctx):
            done = super()._on_render(area, ctx)
            _x, _y, w, h = gl.glGetIntegerv(gl.GL_VIEWPORT)
            row = pixels(w, h)
            seen[self.name] = (row[0], row[w - 1], self.error)
            return done

    Gtk.init()
    win, box = Gtk.Window(default_width=300, default_height=100), Gtk.Box()
    for name, source in (("good", TWO_COLOURS), ("half", TWO_COLOURS), ("broken", "void main() { nonsense; }")):
        view = Watched(source, COLOURS)
        view.name = name
        if name == "half":
            view.scale = 0.5
        box.append(view)
    win.set_child(box)
    win.present()
    loop = GLib.MainLoop()
    GLib.timeout_add(50, lambda: len(seen) < 3 or loop.quit())
    GLib.timeout_add_seconds(20, loop.quit)
    loop.run()
    assert len(seen) == 3, f"only drew {sorted(seen)}"
    for name in ("good", "half"):
        left, right, error = seen[name]
        assert error is None and near(left, COLOURS.accent1) and near(right, COLOURS.accent2), (name, seen[name])
    left, right, error = seen["broken"]
    assert "nonsense" in error and near(left, COLOURS.background) and near(right, COLOURS.background), seen["broken"]
    win.destroy()                               # unrealize: programs and textures are given back
    print("gl ok, window")


if sys.argv[1] == "window":
    window()
else:
    offscreen(sys.argv[2] == "gles")
