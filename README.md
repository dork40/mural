# Mural

Live wallpapers for Linux: animated wallpapers, videos and pictures, on your desktop and your login screen.

![Mural](docs/app.png)

## What it does

- **Animated wallpapers** that take their colours from your theme (pywal, or the
  [Obsidian](https://github.com/dork40/hyprland-rice) rice), so they match the rest of your desktop
- **Free 4K videos:** seven looping clips of Earth at night from the Space Station (NASA, public
  domain), one click each
- **Your own videos,** looped smoothly and always muted
- **Images:** JPG, PNG, WebP, AVIF, HEIC, JPEG XL and animated GIFs
- **Login screen too:** put any of them behind your SDDM login, at your screen's full resolution
  and refresh rate
- **Gets out of the way:** pauses by itself for games, fullscreen apps and GameMode, and on
  battery if you like. Paused means no CPU or GPU use
- A different wallpaper on each screen, if you want

| | | |
|---|---|---|
| ![Aurora](docs/aurora.jpg) Aurora | ![Nebula](docs/nebula.jpg) Nebula | ![Liquid Glass](docs/liquid.jpg) Liquid Glass |
| ![Starfield](docs/starfield.jpg) Starfield | ![Soft Gradient](docs/gradient.jpg) Soft Gradient | ![Free videos](docs/videos.jpg) free NASA videos |

## Install

One command for Arch, Fedora, Ubuntu (24.04 or newer), Debian (13 or newer) and openSUSE
(Tumbleweed or Leap 16.0; run it again to update):

```sh
curl -fsSL https://raw.githubusercontent.com/dork40/mural/main/install.sh | bash
```

Like to read a script first? [install.sh](install.sh) is commented at the top.

It installs the libraries Mural needs from your distro's own repos, puts Mural in `~/.local`,
adds a small helper to `/usr/lib/mural` for the login screen, and starts Mural with your
desktop. Then open **Mural** from your app menu.

To remove it again (your wallpapers and settings are kept, and SDDM gets its old login screen back):

```sh
curl -fsSL https://raw.githubusercontent.com/dork40/mural/main/install.sh | bash -s -- --uninstall
```

**On Arch, prefer pacman?** Mural is also in the signed [dork40 pacman repo](https://github.com/dork40/arch-repo),
so updates come with `sudo pacman -Syu`:

```sh
curl -sL dork40.github.io/mural | bash
```

If you used the first command before, remove that copy first, with the command above. Otherwise pacman
stops with "exists in filesystem", because two files in `/usr/lib/mural` are already there. If you had
Mural on your login screen, switch it on again in the app afterwards.

## Using it

- Click a wallpaper to put it on your desktop. Hover an animated one to see it move.
- **Free videos** at the bottom: click one to download it (8–85 MB).
- **Add** (or drag files onto the window) adds your own videos and images. Right-click to remove.
- The switch under the picture of your desk turns Mural on and off. Off means your normal wallpaper is back.
- The pause button freezes the wallpaper. The line under the wallpaper's name tells you
  if it paused by itself, and why.
- If a video or picture can't be shown, that line says why, and you see your normal wallpaper until you pick
  another one. Clicking the same one again gives it another try.
- With more than one screen, click the screen in the picture first, then a wallpaper.
- **Preferences** (in the menu): theme colours, the window's own colours, smoothness, when to pause, start with your
  desktop.

## Login screen

![The login screen tab](docs/login.png)

The **Login screen** tab puts a Mural wallpaper behind your login box: pick one, press **Use on
login screen** and enter your password. Animated ones are drawn live by your graphics card at your
screen's full refresh rate. Under **Screen size and speed** you can also choose the login screen's resolution
and refresh rate. **Put my old login screen back** undoes it.

This works where SDDM is the login screen (KDE, and most Arch and Hyprland setups).

## Privacy & security

- No account and no tracking. Your wallpapers and settings stay on your computer.
- The only downloads are the free videos you click, which come from this repo's GitHub releases.
- The Arch package is signed and verified by pacman.
- Changing the login screen asks for your password each time, and can be undone from the app.

## Requirements

Linux with Hyprland, Sway, i3, KDE Plasma, XFCE or GNOME (all tested). It should also work on
niri, river, Wayfire, labwc, Openbox and other X11 desktops. On GNOME, Mural adds a small Shell
extension, so log out and back in once after installing.

Ubuntu 24.04, and what is built on it like Linux Mint 22, leaves out two things Mural likes to have:

- No gtk4-layer-shell, so there Mural works on GNOME and on X11 desktops, but not on Hyprland, Sway or
  KDE with Wayland.
- No GTK 4 video sink for GStreamer. Mural versions after 0.4.0 play videos through GTK itself instead;
  0.4.0 only shows animated wallpapers and pictures there.

Ubuntu 25.04 and Debian 13 have both.

openSUSE Leap 16.0 has no gtk4-layer-shell either, so the first point is true there too. Videos play as
usual. Tumbleweed has everything. Leap 15 is too old for Mural.

## How heavy is it?

Measured on a Ryzen laptop with a Radeon RX 7700S, 1920×1200:

| | CPU | GPU |
|---|---|---|
| Animated | ~3% | 4–8% |
| 1080p video | ~4% | hardware decode |
| Image | 0% | 0% |
| Paused | 0% | 0% |
| Animated login screen, 165 Hz | ~0% | ~14% (only while you're on it) |

## License

GPL-3.0-or-later. The built-in animated wallpapers are original. The videos are cut from NASA's
public-domain "Earth in 4K" films from the International Space Station; NASA doesn't endorse Mural.

In short: free to use, change and fork, without any warranty, and at your own risk.
See the [disclaimer](DISCLAIMER.md).
