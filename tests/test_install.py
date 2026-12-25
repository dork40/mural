"""install.sh into a throwaway home, and the package lists that go with it."""
import os
import re
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent


def install(tmp_path, missing):
    """Runs install.sh --no-deps from this checkout as if the Python module `missing` was not installed."""
    home, tools, block = tmp_path / "home", tmp_path / "tools", tmp_path / "block"
    for d in (home, tools, block):
        d.mkdir()
    for name in ("sudo", "gnome-extensions"):    # nothing outside the throwaway home is touched
        (tools / name).write_text("#!/bin/sh\nexit 0\n")
        (tools / name).chmod(0o755)
    (block / f"{missing}.py").write_text(f"raise ImportError('no module {missing}')\n")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("XDG_", "MURAL_", "DBUS_"))}
    env |= {"HOME": str(home), "PATH": f"{tools}:{env['PATH']}", "PYTHONPATH": str(block),
            "PYTHONDONTWRITEBYTECODE": "1"}
    r = subprocess.run(["bash", str(REPO / "install.sh"), "--no-deps"], env=env, capture_output=True,
                       text=True, timeout=60)
    return r, home, env


@pytest.mark.skipif(os.geteuid() == 0, reason="install.sh refuses to run as root")
def test_installs_without_pyopengl(tmp_path):
    r, home, env = install(tmp_path, "OpenGL")
    assert r.returncode == 0 and "Mural is installed" in r.stdout, r.stdout + r.stderr
    listed = subprocess.run([home / ".local/bin/mural", "list"], env=env, capture_output=True, text=True, timeout=60)
    assert listed.returncode == 0 and listed.stdout, listed.stderr


@pytest.mark.skipif(os.geteuid() == 0, reason="install.sh refuses to run as root")
def test_says_when_something_is_missing(tmp_path):
    r, _home, _env = install(tmp_path, "gi")
    assert r.returncode != 0 and "a dependency is missing" in r.stderr, r.stdout + r.stderr


def test_pyopengl_is_not_asked_for():
    for name in ("install.sh", "packaging/aur/PKGBUILD", "packaging/aur/.SRCINFO", "tests/vm/desktop-test.sh"):
        assert not re.search(r"python3?-(py)?opengl|import OpenGL|PyOpenGL", (REPO / name).read_text(), re.I), name


def test_srcinfo_matches_pkgbuild():
    aur = REPO / "packaging/aur"
    fields = ("pkgver", "pkgrel", "depends", "makedepends", "optdepends", "sha256sums")
    show = "; ".join(f'printf "{f} = %s\\n" "${{{f}[@]}}"' for f in fields)
    built = subprocess.run(["bash", "-c", f"source ./PKGBUILD; {show}"], cwd=aur, check=True,
                           capture_output=True, text=True).stdout.splitlines()
    info = [line.strip() for line in (aur / ".SRCINFO").read_text().splitlines()]
    assert sorted(built) == sorted(line for line in info if line.split(" = ")[0] in fields)
