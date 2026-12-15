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

**Arch and Arch-based** (from the signed [dork40 pacman repo](https://github.com/dork40/arch-repo)):

```sh
curl -fsSL https://raw.githubusercontent.com/dork40/arch-repo/main/setup.sh | bash
sudo pacman -S mural
```

Updates then come with `sudo pacman -Syu`. The shortcut `curl -sL dork40.github.io/mural | bash`
does the same two steps.

**Fedora, Ubuntu, Debian, openSUSE:**

```sh
curl -fsSL https://raw.githubusercontent.com/dork40/mural/main/install.sh | bash
```

This installs the libraries Mural needs from your distro's own repos, puts Mural in `~/.local`,
adds a small helper to `/usr/lib/mural` for the login screen, and starts Mural with your
desktop. `install.sh --uninstall` removes it again (your wallpapers and settings are kept).

**Prefer to read the script first?**

```sh
curl -fsSLO https://raw.githubusercontent.com/dork40/mural/main/install.sh
less install.sh
bash install.sh
```

Then open **Mural** from your app menu.

## Using it

- Click a wallpaper to put it on your desktop. Hover an animated one to see it move.
- **Free videos** at the bottom: click one to download it (8–85 MB).
- **+** (or drag files onto the window) adds your own videos and images. Right-click to remove.
- The switch at the top left turns Mural on and off. Off means your normal wallpaper is back.
- The pause button freezes the wallpaper. The line under the title tells you if it paused by
  itself, and why.
- With more than one screen, pick the screen at the top left before you click a wallpaper.
- **Preferences** (in the menu): theme colours, smoothness, when to pause, start with your
  desktop.

## Login screen

![The login screen tab](docs/login.png)

The **Login screen** tab puts a Mural wallpaper behind your login box: pick one, press **Use on
login screen** and enter your password. Animated ones are drawn live by your graphics card at your
screen's full refresh rate. Under **Screen** you can also choose the login screen's resolution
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
