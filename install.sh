#!/usr/bin/env bash
# Mural installer:  curl -fsSL https://raw.githubusercontent.com/dork40/mural/main/install.sh | bash
#
# Installs what Mural needs from your distro's own repos (Arch, Fedora, Debian/Ubuntu, openSUSE),
# puts Mural in ~/.local, starts it with your desktop, and on GNOME adds the Mural extension.
# Nothing outside your home folder is touched apart from the distro packages.
#   --uninstall   remove Mural (keeps your config and wallpapers)
#   --no-deps     skip the package install
set -euo pipefail

REPO=${MURAL_REPO:-https://github.com/dork40/mural}
REF=${MURAL_REF:-${MURAL_BRANCH:-}}   # empty = the latest tagged release
APP=${XDG_DATA_HOME:-$HOME/.local/share}/mural/app
BIN=$HOME/.local/bin
AUTOSTART=${XDG_CONFIG_HOME:-$HOME/.config}/autostart/mural.desktop
EXT_UUID=mural@dork40.github.io
EXT_DIR=${XDG_DATA_HOME:-$HOME/.local/share}/gnome-shell/extensions/$EXT_UUID

b=$'\e[1m' d=$'\e[2m' r=$'\e[0m'
say() { printf '%s==>%s %s\n' "$b" "$r" "$*"; }
note() { printf '    %s%s%s\n' "$d" "$*" "$r"; }
die() { printf '%serror:%s %s\n' "$b" "$r" "$*" >&2; exit 1; }

[[ $EUID -eq 0 ]] && die "run this as your normal user (it asks for sudo when it needs it)"

if [[ ${1:-} == --uninstall ]]; then
    "$BIN/mural" stop >/dev/null 2>&1 || true
    systemctl --user disable --now mural.service >/dev/null 2>&1 || true
    rm -rf "$APP" "$BIN/mural" "$AUTOSTART" "$EXT_DIR" "${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user/mural.service" \
        "${XDG_DATA_HOME:-$HOME/.local/share}/applications/io.github.dork40.Mural.desktop" \
        "${XDG_DATA_HOME:-$HOME/.local/share}/icons/hicolor/scalable/apps/io.github.dork40.Mural.svg"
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
        fi ;;
    debian)
        sudo apt-get update -q
        local p="python3 python3-gi python3-gi-cairo gir1.2-gtk-4.0 gir1.2-adw-1 gir1.2-gstreamer-1.0 gir1.2-gst-plugins-base-1.0
                 gstreamer1.0-plugins-base gstreamer1.0-plugins-good gstreamer1.0-libav gstreamer1.0-gtk4
                 python3-xlib python3-i3ipc"
        # layer-shell and VA-API decoding are newer packages: add them when the release has them
        for opt in libgtk4-layer-shell0 gir1.2-gtk4layershell-1.0 gstreamer1.0-plugins-bad; do
            apt-cache show "$opt" >/dev/null 2>&1 && p+=" $opt"
        done
        # shellcheck disable=SC2086
        sudo DEBIAN_FRONTEND=noninteractive apt-get install -y $p ;;
    suse)
        sudo zypper -n install python3-gobject python3-gobject-cairo typelib-1_0-Gtk-4_0 typelib-1_0-Adw-1 libgtk4-layer-shell0 typelib-1_0-Gtk4LayerShell-1_0 \
            typelib-1_0-Gst-1_0 gstreamer-plugins-base gstreamer-plugins-good gstreamer-plugins-rs gstreamer-plugins-libav \
            python3-python-xlib python3-i3ipc ;;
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
sudo install -Dm755 "$src/data/mural-login-helper" "$src/data/sddm-xsetup" -t /usr/lib/mural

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

printf '\n%sMural is installed.%s Open it from your app menu to pick a wallpaper.\n' "$b" "$r"
