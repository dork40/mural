"""Shaders built and drawn by a real OpenGL driver (Mesa's software one), with Mural's own small binding."""
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

DRIVE = Path(__file__).with_name("gl_drive.py")
ENV = {**os.environ, "LIBGL_ALWAYS_SOFTWARE": "1", "MURAL_GL_DEBUG": "1", "PYTHONDONTWRITEBYTECODE": "1"}


def drive(*command, env=ENV):
    r = subprocess.run([*command], env=env, capture_output=True, text=True, timeout=120)
    if "no surfaceless EGL" in r.stderr and not os.environ.get("CI"):
        pytest.skip("needs Mesa")
    assert r.returncode == 0 and "gl ok" in r.stdout and "Traceback" not in r.stderr, r.stdout + r.stderr


@pytest.mark.parametrize("api", ["gl", "gles"])
def test_builtin_shaders_draw(api):
    drive(sys.executable, str(DRIVE), "offscreen", api)


def test_shader_view_in_a_window():
    if not shutil.which("xvfb-run"):
        assert not os.environ.get("CI"), "CI must run this, but has no xvfb-run"
        pytest.skip("needs xvfb-run")
    env = {k: v for k, v in ENV.items() if k != "WAYLAND_DISPLAY"}
    # openSUSE's xvfb-run gives a screen with 8 bits per pixel unless told otherwise, too few for OpenGL
    drive("xvfb-run", "-a", "-s", "-screen 0 640x480x24", sys.executable, str(DRIVE), "window",
          env={**env, "GDK_BACKEND": "x11", "GSK_RENDERER": "gl"})


def test_pyopengl_is_not_loaded():
    code = "import sys; from mural import render, gl; assert 'OpenGL' not in sys.modules"
    subprocess.run([sys.executable, "-c", code], check=True, cwd=DRIVE.parent.parent, env=ENV)
