"""install.sh into a throwaway home, and the package lists that go with it."""
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent


def install(tmp_path, missing="nothing_at_all", **extra):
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
            "PYTHONDONTWRITEBYTECODE": "1", "GST_REGISTRY": str(tmp_path.parent / "gst-registry")} | extra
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


# -- the two login-screen files outside the home folder ------------------------------------------
class Machine:
    """A copy of the checkout whose install.sh and helper see <tmp>/root instead of the real /usr, /etc
    and /var. sudo just runs the command, and the package managers know the files listed in `owned`."""

    def __init__(self, tmp_path):
        self.root, self.home, self.src = tmp_path / "root", tmp_path / "home", tmp_path / "src"
        self.owned, self.tools = tmp_path / "owned", tmp_path / "tools"
        self.lib = self.root / "usr/lib/mural"
        self.conf = self.root / "etc/sddm.conf.d"
        for d in (self.home, self.src, self.tools, self.conf, self.root / "usr/share/sddm/themes"):
            d.mkdir(parents=True)
        self.owned.write_text("")
        for name in ("mural", "data", "gnome-extension"):
            shutil.copytree(REPO / name, self.src / name, ignore=shutil.ignore_patterns("__pycache__"))
        for name in ("install.sh", "data/mural-login-helper", "data/sddm-xsetup"):
            text = (REPO / name).read_text()
            for path in ("/usr/lib/mural", "/usr/share/sddm", "/etc/sddm", "/etc/mural", "/var/lib/mural", "/etc/os-release"):
                text = text.replace(path, f"{self.root}{path}")
            (self.src / name).write_text(text)
        self.tool("sudo", 'exec "$@"')
        self.tool("gnome-extensions", "exit 0")
        self.tool("systemctl", "exit 0")
        self.tool("pacman", f'[ "$1" = -Qo ] && grep -qxF "$2" "{self.owned}"')
        for name in ("rpm", "dpkg"):
            self.tool(name, "exit 1")

    def tool(self, name, body):
        (self.tools / name).write_text(f"#!/bin/sh\n{body}\n")
        (self.tools / name).chmod(0o755)

    def run(self, *args):
        env = {k: v for k, v in os.environ.items() if not k.startswith(("XDG_", "MURAL_", "DBUS_"))}
        env |= {"HOME": str(self.home), "PATH": f"{self.tools}:{env['PATH']}", "PYTHONDONTWRITEBYTECODE": "1",
                "GST_REGISTRY": str(self.home.parent.parent / "gst-registry")}
        return subprocess.run(["bash", str(self.src / "install.sh"), *args], env=env, capture_output=True,
                              text=True, timeout=60)

    def files(self):
        return sorted(p.name for p in self.lib.iterdir()) if self.lib.exists() else None

    def use_on_login_screen(self):
        theme = self.home / "theme"
        theme.mkdir()
        for name in ("Main.qml", "metadata.desktop", "theme.conf"):
            (theme / name).write_text("x")
        subprocess.run(["sh", str(self.lib / "mural-login-helper"), "apply", str(theme), "auto"], check=True,
                       capture_output=True)
        assert str(self.lib) in (self.conf / "zz-mural-display.conf").read_text()

    def sddm_config(self):
        return "".join(p.read_text() for p in sorted(self.conf.iterdir()))


HELPERS = ["mural-login-helper", "sddm-xsetup"]
not_root = pytest.mark.skipif(os.geteuid() == 0, reason="install.sh refuses to run as root")


@pytest.fixture
def machine(tmp_path):
    m = Machine(tmp_path)
    r = m.run("--no-deps")
    assert r.returncode == 0, r.stdout + r.stderr
    assert m.files() == HELPERS and all((m.lib / f).stat().st_mode & 0o7777 == 0o755 for f in HELPERS)
    return m


@not_root
def test_uninstall_takes_the_login_files_away_and_keeps_yours(machine):
    config, video = machine.home / ".config/mural/config.json", machine.home / ".local/share/mural/library/clip.mp4"
    for f in (config, video):
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text("mine")
    r = machine.run("--uninstall")
    assert r.returncode == 0 and machine.files() is None, r.stdout + r.stderr
    assert config.exists() and video.exists()
    assert machine.run("--uninstall").returncode == 0          # a second time is fine too


@not_root
def test_uninstall_leaves_other_files_in_the_folder(machine):
    (machine.lib / "something-else").write_text("x")
    assert machine.run("--uninstall").returncode == 0
    assert machine.files() == ["something-else"]


@not_root
def test_a_package_keeps_its_login_files(machine):
    machine.owned.write_text("".join(f"{machine.lib / f}\n" for f in HELPERS))
    machine.use_on_login_screen()
    before = machine.sddm_config()
    for f in HELPERS:
        (machine.lib / f).write_text("from the package")
    r = machine.run("--no-deps")
    assert r.returncode == 0, r.stdout + r.stderr
    r = machine.run("--uninstall")
    assert r.returncode == 0, r.stdout + r.stderr
    assert [(machine.lib / f).read_text() for f in HELPERS] == ["from the package"] * 2
    assert machine.sddm_config() == before


@not_root
def test_uninstall_puts_the_old_login_screen_back(machine):
    (machine.conf / "theme.conf").write_text("[Theme]\nCurrent=breeze\n")
    machine.use_on_login_screen()
    r = machine.run("--uninstall")
    assert r.returncode == 0 and machine.files() is None, r.stdout + r.stderr
    assert machine.sddm_config() == "[Theme]\nCurrent=breeze\n"


@not_root
def test_uninstall_keeps_files_the_login_screen_still_needs(machine):
    own = machine.conf / "my-own.conf"
    own.write_text(f"[X11]\nDisplayCommand={machine.lib}/sddm-xsetup\n")
    r = machine.run("--uninstall")
    assert r.returncode != 0 and str(own) in r.stdout and machine.files() == HELPERS, r.stdout + r.stderr
    own.write_text(f"[X11]\n#DisplayCommand={machine.lib}/sddm-xsetup\n")
    assert machine.run("--uninstall").returncode == 0 and machine.files() is None


@not_root
def test_uninstall_without_root_says_what_is_left(machine):
    machine.use_on_login_screen()
    before = machine.sddm_config()
    machine.tool("sudo", "exit 1")
    r = machine.run("--uninstall")
    assert r.returncode != 0 and str(machine.lib) in r.stderr, r.stdout + r.stderr
    assert machine.files() == HELPERS and machine.sddm_config() == before


# -- Debian and Ubuntu, where the packages depend on the release ----------------------------------
OLD = {"gir1.2-gtk-4.0": "4.6.9+ds-0ubuntu0.22.04.2", "gir1.2-adw-1": "1.1.7-0ubuntu0.22.04.1"}
NOBLE = {"gir1.2-gtk-4.0": "4.14.5+ds-0ubuntu0.10", "gir1.2-adw-1": "1.5.0-1ubuntu2",
         "gstreamer1.0-plugins-bad": "1.24.2-1ubuntu4", "libgtk-4-media-gstreamer": "4.14.5+ds-0ubuntu0.10"}
NEWER = NOBLE | {"gstreamer1.0-gtk4": "0.13.5-1", "libgtk4-layer-shell0": "1.0.4-2",
                 "gir1.2-gtk4layershell-1.0": "1.0.4-2"}


def apt_install(tmp_path, release):
    """Runs install.sh against a pretend apt that has the packages of one release. Gives what it asked for."""
    m = Machine(tmp_path)
    (m.root / "etc/os-release").write_text('ID=ubuntu\nID_LIKE=debian\nPRETTY_NAME="Test Ubuntu"\n')
    wanted = tmp_path / "wanted"
    policy = "".join(f"{name}) echo '{name}:'; echo '  Candidate: {version}' ;;\n" for name, version in release.items())
    m.tool("apt-cache", f'case "$2" in\n{policy}esac')
    m.tool("apt-get", f'[ "$1" != install ] || echo "$@" > "{wanted}"')
    m.tool("sudo", 'case "$1" in *=*) export "$1"; shift ;; esac; exec "$@"')
    m.tool("dpkg", '[ "$1" = --compare-versions ] && [ "$(printf "%s\\n" "$2" "$4" | sort -V | head -1)" = "$4" ]')
    r = m.run()
    return r, wanted.read_text().split() if wanted.exists() else []


@not_root
@pytest.mark.parametrize("release", [NOBLE, NEWER], ids=["noble", "newer"])
def test_apt_is_only_asked_for_what_the_release_has(tmp_path, release):
    r, wanted = apt_install(tmp_path, release)
    assert r.returncode == 0, r.stdout + r.stderr
    varies = set(NEWER) & set(wanted)
    assert varies <= set(release) and "gstreamer1.0-libav" in wanted
    assert ("gstreamer1.0-gtk4" in wanted) != ("libgtk-4-media-gstreamer" in wanted), "one way to show videos"
    assert ("gstreamer1.0-gtk4" in wanted) == ("gstreamer1.0-gtk4" in release)


@not_root
def test_too_old_a_release_is_told_before_anything_is_installed(tmp_path):
    r, wanted = apt_install(tmp_path, OLD)
    assert r.returncode != 0 and not wanted, r.stdout + r.stderr
    assert "needs GTK 4.12" in r.stderr and "Test Ubuntu has GTK 4.6.9 and libadwaita 1.1.7." in r.stderr
    assert not (tmp_path / "home/.local/share/mural/app").exists()


# -- openSUSE, where Leap has fewer packages than Tumbleweed --------------------------------------
LAYER_SHELL = {"libgtk4-layer-shell0", "typelib-1_0-Gtk4LayerShell-1_0"}


def zypper_install(tmp_path, missing=(), broken="", version="16.0"):
    """Runs install.sh against a pretend zypper without the `missing` packages. Like the real one it gives 104
    for a package it can't find, and then installs nothing. Gives what was installed."""
    m = Machine(tmp_path)
    (m.root / "etc/os-release").write_text(
        f'ID="opensuse-leap"\nID_LIKE="suse opensuse"\nVERSION_ID="{version}"\nPRETTY_NAME="Test Leap"\n')
    wanted = tmp_path / "wanted"
    lacks = "".join(f'case " $* " in *" {name} "*) exit 104 ;; esac\n' for name in missing)
    m.tool("zypper", f'case " $* " in *" search "*) {broken or ":"} ;; esac\n{lacks}'
                     f'case " $* " in *" install "*) echo "$@" > "{wanted}" ;; esac')
    r = m.run()
    return r, set(wanted.read_text().split()) if wanted.exists() else set()


@not_root
@pytest.mark.parametrize("missing, version", [(LAYER_SHELL, "16.0"), (set(), "20261224")], ids=["leap", "tumbleweed"])
def test_zypper_is_only_asked_for_what_the_release_has(tmp_path, missing, version):
    r, wanted = zypper_install(tmp_path, missing, version=version)
    assert r.returncode == 0, r.stdout + r.stderr
    assert wanted & LAYER_SHELL == LAYER_SHELL - missing
    assert {"python3-base", "typelib-1_0-Gtk-4_0", "gstreamer-plugins-rs", "gstreamer-plugins-bad", "glycin-loaders"} <= wanted


@not_root
def test_leap_15_is_told_before_anything_is_installed(tmp_path):
    r, wanted = zypper_install(tmp_path, version="15.6")
    assert r.returncode != 0 and not wanted, r.stdout + r.stderr
    assert "Test Leap comes with older ones" in r.stderr and "from Leap 16.0 on" in r.stderr
    assert not (tmp_path / "home/.local/share/mural/app").exists()


@not_root
def test_a_failed_zypper_search_leaves_nothing_out(tmp_path):
    """Only "not found" means the release lacks it. After anything else zypper itself should say what's wrong."""
    r, wanted = zypper_install(tmp_path, broken="exit 7")
    assert r.returncode == 0 and LAYER_SHELL <= wanted, r.stdout + r.stderr


@not_root
def test_says_when_no_video_can_play(tmp_path):
    empty = tmp_path / "no-plugins"
    empty.mkdir()
    r, _home, _env = install(tmp_path, GTK_MEDIA="none", GST_REGISTRY=str(tmp_path / "registry"),
                             GST_PLUGIN_SYSTEM_PATH_1_0=str(empty), GST_PLUGIN_PATH_1_0=str(empty))
    assert r.returncode == 0 and "Mural is installed" in r.stdout, r.stdout + r.stderr
    assert "Video wallpapers won't play" in r.stdout and "H.264" not in r.stdout


# -- H.264, which some distros leave out ----------------------------------------------------------
def h264_decoders():
    gi = pytest.importorskip("gi")
    gi.require_version("Gst", "1.0")
    from gi.repository import Gst
    Gst.init(None)
    kinds = Gst.ElementFactory.list_get_elements(Gst.ELEMENT_FACTORY_TYPE_DECODER, Gst.Rank.NONE)
    return [f.get_name() for f in Gst.ElementFactory.list_filter(
        kinds, Gst.Caps.from_string("video/x-h264"), Gst.PadDirection.SINK, False)]


@not_root
def test_says_when_mp4_videos_cannot_play(tmp_path):
    off = ",".join(f"{name}:NONE" for name in h264_decoders())
    r, _home, _env = install(tmp_path, GST_PLUGIN_FEATURE_RANK=off)
    assert r.returncode == 0 and "no working H.264 decoder" in r.stdout, r.stdout + r.stderr
    assert "Mural is installed" in r.stdout


@not_root
@pytest.mark.skipif("avdec_h264" not in h264_decoders(), reason="GStreamer's libav plugin is not installed")
def test_quiet_when_mp4_videos_play(tmp_path):
    r, _home, _env = install(tmp_path)
    assert r.returncode == 0 and "H.264" not in r.stdout, r.stdout + r.stderr


def test_installer_asks_for_an_h264_decoder():
    """Where the libav plugin can't decode H.264, the package that can is on the list."""
    text = (REPO / "install.sh").read_text()
    lists = {name: text.split(f"\n    {name})\n", 1)[1].split(";;", 1)[0] for name in ("fedora", "suse")}
    assert "gstreamer1-plugin-openh264" in lists["fedora"]
    assert "gstreamer-plugins-bad " in lists["suse"]


def test_installer_asks_for_the_picture_loaders_on_opensuse():
    """Its gdk-pixbuf installs without them and then can't even save a PNG. The other distros' brings them along."""
    suse = (REPO / "install.sh").read_text().split("\n    suse)\n", 1)[1].split(";;", 1)[0]
    assert "glycin-loaders" in [word for line in suse.splitlines() if "#" not in line for word in line.split()]
