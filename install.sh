#!/usr/bin/env bash
# Mural installer:  curl -fsSL https://raw.githubusercontent.com/dork40/mural/main/install.sh | bash
#
# Installs what Mural needs from your distro's own repos (Arch, Fedora, Debian/Ubuntu, openSUSE),
# puts Mural in ~/.local, starts it with your desktop, and on GNOME adds the Mural extension.
# Outside your home folder it only adds the distro packages and two small files for the login screen
# in /usr/lib/mural.
#   --uninstall   remove Mural and those two files (keeps your config and wallpapers, and the packages)
#   --no-deps     skip the package install
set -euo pipefail

REPO=${MURAL_REPO:-https://github.com/dork40/mural}
REF=${MURAL_REF:-${MURAL_BRANCH:-}}   # empty = the latest tagged release
APP=${XDG_DATA_HOME:-$HOME/.local/share}/mural/app
BIN=$HOME/.local/bin
AUTOSTART=${XDG_CONFIG_HOME:-$HOME/.config}/autostart/mural.desktop
EXT_UUID=mural@dork40.github.io
EXT_DIR=${XDG_DATA_HOME:-$HOME/.local/share}/gnome-shell/extensions/$EXT_UUID
HELPER=/usr/lib/mural/mural-login-helper
XSETUP=/usr/lib/mural/sddm-xsetup
SDDM_CONF=/etc/sddm.conf
SDDM_CONF_D=/etc/sddm.conf.d
SDDM_THEME=/usr/share/sddm/themes/mural

b=$'\e[1m' d=$'\e[2m' r=$'\e[0m'
say() { printf '%s==>%s %s\n' "$b" "$r" "$*"; }
note() { printf '    %s%s%s\n' "$d" "$*" "$r"; }
die() { printf '%serror:%s %s\n' "$b" "$r" "$*" >&2; exit 1; }

[[ $EUID -eq 0 ]] && die "run this as your normal user (it asks for sudo when it needs it)"

# true when one of the login-screen files is there and came with a distro package (the Arch one, say)
helpers_packaged() {
    local f
    for f in "$HELPER" "$XSETUP"; do
        [[ -e $f ]] || continue
        if { pacman -Qo "$f" || rpm -qf "$f" || dpkg -S "$f"; } >/dev/null 2>&1; then return 0; fi
    done
    return 1
}

# Takes the two login-screen files away again. If SDDM still uses Mural, your old login screen is put
# back first, so SDDM never points at a file that is gone. When that fails, both files stay.
remove_helpers() {
    [[ -e $HELPER || -e $XSETUP ]] || return 0
    if helpers_packaged; then
        note "$HELPER belongs to a package of your distro, so it stays"
        return 0
    fi
    if ! { command -v pacman || command -v rpm || command -v dpkg; } >/dev/null; then
        note "can't tell whether $HELPER and $XSETUP belong to a package, so they stay"
        return 1
    fi
    if [[ -e $SDDM_CONF_D/zz-mural-theme.conf || -e $SDDM_CONF_D/zz-mural-display.conf ]]; then
        say "Putting your old login screen back"
        if ! sudo "$HELPER" restore >/dev/null; then
            note "that didn't work, so $HELPER and $XSETUP stay"
            return 1
        fi
    fi
    local used
    used=$(grep -lsE '^[^#]*/usr/lib/mural/' "$SDDM_CONF" "$SDDM_CONF_D"/* || true)
    if [[ -n $used ]]; then
        note "$HELPER and $XSETUP stay, because this still uses them: ${used//$'\n'/, }"
        return 1
    fi
    if ! sudo rm -f "$HELPER" "$XSETUP"; then
        note "couldn't remove $HELPER and $XSETUP"
        return 1
    fi
    sudo rmdir "${HELPER%/*}" 2>/dev/null || true         # only goes when nothing else is in it
    if [[ -d $SDDM_THEME ]]; then
        note "the login screen's copy of your wallpaper is still in $SDDM_THEME, delete it if you like"
    fi
}

if [[ ${1:-} == --uninstall ]]; then
    "$BIN/mural" stop >/dev/null 2>&1 || true
    systemctl --user disable --now mural.service >/dev/null 2>&1 || true
    rm -rf "$APP" "$BIN/mural" "$AUTOSTART" "$EXT_DIR" "${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user/mural.service" \
        "${XDG_DATA_HOME:-$HOME/.local/share}/applications/io.github.dork40.Mural.desktop" \
        "${XDG_DATA_HOME:-$HOME/.local/share}/icons/hicolor/scalable/apps/io.github.dork40.Mural.svg"
    remove_helpers || die "Mural is gone from your home folder, but its login-screen files are still in ${HELPER%/*} (see above)"
    say "Mural removed. Your settings are still in ~/.config/mural and ~/.local/share/mural."
    exit 0
fi

# -- packages -------------------------------------------------------------------------
. /etc/os-release 2>/dev/null || true
family=""
for id in ${ID:-} ${ID_LIKE:-}; do
    case $id in
        arch|cachyos|endeavouros|manjaro) family=arch; break ;;
        fedora|rhel|centos|nobara|bazzite) family=fedora; break ;;
        debian|ubuntu|linuxmint|pop) family=debian; break ;;
        opensuse*|suse) family=suse; break ;;
    esac
done

# the version apt would install, nothing when it can't
apt_version() { LC_ALL=C apt-cache policy "$1" 2>/dev/null | awk '$1 == "Candidate:" && $2 != "(none)" {print $2}'; }

install_deps() {
    case $family in
    arch)
        sudo pacman -S --needed --noconfirm python python-gobject python-cairo gtk4 libadwaita gtk4-layer-shell \
            gst-plugin-gtk4 gst-plugins-base gst-plugins-good gst-libav gst-plugin-va python-xlib python-i3ipc qt6-shadertools qt6-multimedia ;;
    fedora)
        local p="python3-gobject python3-cairo gtk4 libadwaita gtk4-layer-shell gstreamer1-plugins-base gstreamer1-plugins-good
                 gstreamer1-plugin-gtk4 gstreamer1-plugin-libav gstreamer1-plugins-bad-free python3-xlib python3-i3ipc"
        if [[ -e /run/ostree-booted ]]; then
            note "atomic system (Silverblue/Bazzite/...): layering with rpm-ostree, a reboot finishes it"
            # shellcheck disable=SC2086
            sudo rpm-ostree install --idempotent --allow-inactive $p
        else
            # shellcheck disable=SC2086
            sudo dnf install -y $p
            # Fedora's libav plugin can't decode H.264, this one can; not every Fedora relative has it
            sudo dnf install -y gstreamer1-plugin-openh264 || true
        fi ;;
    debian)
        sudo apt-get update -q
        # with the older GTK of Debian 12 or Ubuntu 22.04 the window can't open
        local gtk adw
        gtk=$(apt_version gir1.2-gtk-4.0) adw=$(apt_version gir1.2-adw-1)
        gtk=${gtk:-0} adw=${adw:-0}
        if ! dpkg --compare-versions "$gtk" ge 4.12 || ! dpkg --compare-versions "$adw" ge 1.5; then
            die "Mural needs GTK 4.12 and libadwaita 1.5, and ${PRETTY_NAME:-this system} has GTK ${gtk%%[+-]*} and libadwaita ${adw%%[+-]*}.
  It works from Ubuntu 24.04 and Debian 13 on. Nothing was installed."
        fi
        local p="python3 python3-gi python3-gi-cairo gir1.2-gtk-4.0 gir1.2-adw-1 gir1.2-gstreamer-1.0 gir1.2-gst-plugins-base-1.0
                 gstreamer1.0-plugins-base gstreamer1.0-plugins-good gstreamer1.0-libav
                 python3-xlib python3-i3ipc"
        # not every release has these: add them when this one does
        for opt in libgtk4-layer-shell0 gir1.2-gtk4layershell-1.0 gstreamer1.0-plugins-bad; do
            [[ -n $(apt_version "$opt") ]] && p+=" $opt"
        done
        # what shows the videos. Ubuntu 24.04 doesn't have the first one, GTK's own player does it there
        if [[ -n $(apt_version gstreamer1.0-gtk4) ]]; then
            p+=" gstreamer1.0-gtk4"
        else
            p+=" libgtk-4-media-gstreamer"
        fi
        # shellcheck disable=SC2086
        sudo DEBIAN_FRONTEND=noninteractive apt-get install -y $p ;;
    suse)
        # Leap 15 can't run Mural, and zypper would only complain about a package it doesn't know
        if [[ ${VERSION_ID:-} == 15.* ]]; then
            die "Mural needs libadwaita 1.5 and Python 3.11, and ${PRETTY_NAME:-this system} comes with older ones.
  It works on openSUSE Tumbleweed and from Leap 16.0 on. Nothing was installed."
        fi
        # plugins-bad has the H.264 decoder, the libav plugin comes without one here.
        # glycin-loaders reads and writes the PNG thumbnails, and openSUSE's gdk-pixbuf doesn't ask for it.
        # python3-base is /usr/bin/python3, which Leap 16.0 has in a package of its own
        local p="python3-base python3-gobject python3-gobject-cairo typelib-1_0-Gtk-4_0 typelib-1_0-Adw-1 typelib-1_0-Gst-1_0
                 gstreamer-plugins-base gstreamer-plugins-good gstreamer-plugins-bad gstreamer-plugins-rs
                 gstreamer-plugins-libav glycin-loaders python3-python-xlib python3-i3ipc"
        # Leap 16.0 doesn't have these two, and zypper installs nothing when one name is unknown.
        # 104 is its "not found"; after any other error they stay on the list, so zypper says what's wrong
        local rc
        for opt in libgtk4-layer-shell0 typelib-1_0-Gtk4LayerShell-1_0; do
            rc=0
            sudo zypper -n search -x "$opt" >/dev/null 2>&1 || rc=$?
            [[ $rc == 104 ]] || p+=" $opt"
        done
        # shellcheck disable=SC2086
        sudo zypper -n install $p ;;
    *)
        die "don't know how to install packages on '${PRETTY_NAME:-this system}'. Install by hand:
  PyGObject, GTK 4, gtk4-layer-shell, GStreamer (base, good, libav, gtk4 sink), python-xlib
then run again with --no-deps" ;;
    esac
}

if [[ ${1:-} != --no-deps ]]; then
    say "Installing what Mural needs (${PRETTY_NAME:-$family})"
    install_deps
fi

# -- Mural itself -----------------------------------------------------------------------
src=""
here=$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")" 2>/dev/null && pwd || true)
if [[ -n $here && -f $here/mural/daemon.py ]]; then
    src=$here                                         # running from a checkout
else
    say "Downloading Mural"
    tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT
    api=https://api.github.com/repos/${REPO#https://github.com/}
    sums=""
    if [[ -z $REF ]]; then
        rel=$(curl -fsSL "$api/releases/latest") || die "couldn't look up the latest Mural release"
        REF=$(grep -o '"tag_name": *"[^"]*"' <<<"$rel" | head -1 | sed 's/.*"\([^"]*\)"$/\1/')
        [[ -n $REF ]] || die "couldn't find the latest Mural release"
        sums=$(grep -o 'https://[^"]*/SHA256SUMS"' <<<"$rel" | head -1 | tr -d '"' || true)
    fi
    # resolve the tag/branch to a commit so the download can't change under us
    sha=$(curl -fsSL "$api/commits/$REF" -H 'Accept: application/vnd.github.sha' 2>/dev/null || true)
    [[ $sha =~ ^[0-9a-f]{40}$ ]] || die "couldn't resolve Mural $REF to a commit"
    note "$REF ($sha)"
    curl -fsSL -o "$tmp/src.tar.gz" "$REPO/archive/$sha.tar.gz"
    if [[ -n $sums ]]; then
        want=$(curl -fsSL "$sums" | awk -v f="mural-$REF.tar.gz" '$2==f || $2=="*"f {print $1}')
        [[ -n $want ]] && { echo "$want  $tmp/src.tar.gz" | sha256sum -c --quiet - || die "checksum mismatch, not installing"; }
    fi
    tar -xzf "$tmp/src.tar.gz" -C "$tmp" --strip-components=1; rm -f "$tmp/src.tar.gz"
    src=$tmp
fi

say "Installing to $APP"
"$BIN/mural" stop >/dev/null 2>&1 || true
rm -rf "$APP"; mkdir -p "$APP" "$BIN"
cp -r "$src/mural" "$APP/"
find "$APP" -name __pycache__ -prune -exec rm -rf {} +
cat > "$BIN/mural" <<EOF
#!/bin/sh
# Mural launcher (installed by install.sh)
PYTHONPATH="$APP\${PYTHONPATH:+:\$PYTHONPATH}" exec /usr/bin/python3 -m mural "\$@"
EOF
chmod +x "$BIN/mural"

# the login-screen helper runs as root, so it lives where only root can change it
if helpers_packaged; then
    note "the login-screen helper comes from your distro's Mural package, leaving it alone"
else
    sudo install -Dm755 "$src/data/mural-login-helper" "$src/data/sddm-xsetup" -t "${HELPER%/*}"
fi

DATA=${XDG_DATA_HOME:-$HOME/.local/share}
install -Dm644 "$src/data/io.github.dork40.Mural.svg" "$DATA/icons/hicolor/scalable/apps/io.github.dork40.Mural.svg"
mkdir -p "$DATA/applications"
sed "s|^Exec=mural$|Exec=$BIN/mural|" "$src/data/io.github.dork40.Mural.desktop" > "$DATA/applications/io.github.dork40.Mural.desktop"
update-desktop-database -q "$DATA/applications" 2>/dev/null || true

desk=${XDG_CURRENT_DESKTOP:-}
if [[ ${desk,,} == *gnome* ]] || command -v gnome-shell >/dev/null; then
    say "Adding the Mural GNOME Shell extension"
    rm -rf "$EXT_DIR"; mkdir -p "$(dirname "$EXT_DIR")"
    cp -r "$src/gnome-extension/$EXT_UUID" "$EXT_DIR"
    gnome-extensions enable "$EXT_UUID" 2>/dev/null ||
        note "log out and back in once to finish setting up Mural on GNOME"
fi

# -- check it runs ----------------------------------------------------------------------
PYTHONPATH="$APP${PYTHONPATH:+:$PYTHONPATH}" /usr/bin/python3 -c 'import gi; gi.require_version("Gtk","4.0"); gi.require_version("Adw","1"); gi.require_version("Gst","1.0"); from gi.repository import Gtk, Adw, Gst; from mural import gl, render' \
    || die "a dependency is missing (see the error above)"

# Most .mp4 files are H.264, and some distros leave its decoder out. Two grey frames of it show
# whether this system can play them; looking for the plugin is not enough, it can be an empty stand-in.
plays_h264() {
    /usr/bin/python3 - 2>/dev/null <<'EOF'
import base64, sys
import gi
gi.require_version("Gst", "1.0")
from gi.repository import Gst
CLIP = ("AAAAAWdkAA2ssgKD9gIgAAADACAAAAeB4oVJAAAAAWjrw8siwAAAAWWIhAr//vZzfCVyWON5kvcs"
        "vy6Ely/YgwfWgADFOgk56vm7uVFAEhAAApIeVhoJDSnEZHm6HQAAAAFBmjsQn/3xAAAf4A==")
Gst.init(None)
pipe = Gst.parse_launch("appsrc name=src caps=video/x-h264,stream-format=byte-stream,alignment=au,width=320,"
                        "height=240,framerate=30/1 ! decodebin ! fakesink")
pipe.set_state(Gst.State.PAUSED)
src = pipe.get_by_name("src")
src.emit("push-buffer", Gst.Buffer.new_wrapped(base64.b64decode(CLIP)))
src.emit("end-of-stream")
ok = pipe.get_state(10 * Gst.SECOND)[0] == Gst.StateChangeReturn.SUCCESS
pipe.set_state(Gst.State.NULL)
sys.exit(0 if ok else 1)
EOF
}

# Asks the Mural that was just installed. 0.4.0 and older can't say, they only know GStreamer's GTK 4 sink.
shows_videos() {
    PYTHONPATH="$APP${PYTHONPATH:+:$PYTHONPATH}" /usr/bin/python3 - 2>/dev/null <<'EOF'
import sys
from mural import render
if hasattr(render, "video_player"):
    sys.exit(0 if render.video_player() else 1)
render.init_gst(render.Gst)
sys.exit(0 if render.Gst.ElementFactory.find("gtk4paintablesink") else 1)
EOF
}

has_layer_shell() {
    /usr/bin/python3 -c 'import gi; gi.require_version("Gtk4LayerShell", "1.0")' 2>/dev/null
}

if [[ -e /run/ostree-booted && ${1:-} != --no-deps ]]; then
    :                                                 # the new packages only show up after a reboot
elif ! shows_videos; then
    say "Video wallpapers won't play with this version of Mural on this system"
    note "GStreamer's GTK 4 video sink is missing (gstreamer1.0-gtk4, gst-plugin-gtk4 or similar)."
    if [[ $family == debian ]]; then
        note "Ubuntu has it from 25.04 on, Debian from 13 on. Mural versions after 0.4.0 can also use libgtk-4-media-gstreamer."
    fi
    note "Everything else works without it: animated wallpapers and pictures."
elif ! plays_h264; then
    say "Most .mp4 videos won't play yet: this system has no working H.264 decoder"
    case $family in
    suse)
        note "openSUSE gets it from its own \"Open H.264 Codec\" repo, which may be switched off here. To get it:"
        note "  sudo zypper modifyrepo --enable repo-openh264"
        note "  sudo zypper install --from repo-openh264 libopenh264-8"
        note "More about it: https://en.opensuse.org/OpenH264" ;;
    fedora)
        note "Fedora gets it from its \"fedora-cisco-openh264\" repo, which may be switched off here. To get it:"
        note "  sudo dnf install --enablerepo=fedora-cisco-openh264 gstreamer1-plugin-openh264 openh264" ;;
    *)
        note "Look for your distro's GStreamer libav or openh264 plugin." ;;
    esac
    note "Everything else works without it: animated wallpapers, pictures and .webm videos."
fi
if [[ ! -e /run/ostree-booted ]] && ! has_layer_shell; then
    say "Mural works on GNOME and on X11 desktops here, but not on Hyprland, Sway or KDE with Wayland"
    note "Those need gtk4-layer-shell, which isn't installed."
    case $family in
    debian) note "Ubuntu has it from 25.04 on, Debian from 13 on." ;;
    suse) note "openSUSE Tumbleweed has it, Leap 16.0 doesn't." ;;
    esac
fi

printf '\n%sMural is installed.%s Open it from your app menu to pick a wallpaper.\n' "$b" "$r"
