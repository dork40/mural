"""Mural's own look: petrol walls, primer white and a loaded roller. Follows light and dark.

"desktop" in the config's window_colors leaves every colour to the desktop's own theme.
"""

DARK = {"bg": "#12282D", "surface": "#1B373E", "raised": "#264850", "line": "#35585F", "text": "#F2F4E9",
        "muted": "#A9C2C0", "accent": "#FF9466", "on_accent": "#2A1006", "good": "#8FD9B6", "warn": "#F3C969"}
LIGHT = {"bg": "#EDF2EA", "surface": "#FFFFFF", "raised": "#DCE7E0", "line": "#C3D2CB", "text": "#153033",
         "muted": "#4A6466", "accent": "#B23F18", "on_accent": "#FFFFFF", "good": "#1F6B4C", "warn": "#8A5A00"}


def colours_css(c):
    pairs = {
        "window-bg-color": c["bg"], "window-fg-color": c["text"],
        "view-bg-color": c["bg"], "view-fg-color": c["text"],
        "headerbar-bg-color": c["bg"], "headerbar-fg-color": c["text"], "headerbar-backdrop-color": c["bg"],
        "headerbar-border-color": c["line"],
        "card-bg-color": c["surface"], "card-fg-color": c["text"],
        "dialog-bg-color": c["bg"], "dialog-fg-color": c["text"],
        "popover-bg-color": c["raised"], "popover-fg-color": c["text"],
        "thumbnail-bg-color": c["raised"], "thumbnail-fg-color": c["text"],
        "accent-bg-color": c["accent"], "accent-fg-color": c["on_accent"], "accent-color": c["accent"],
        "success-color": c["good"], "warning-color": c["warn"],
    }
    named = "\n".join(f"@define-color {k.replace('-', '_')} {v};" for k, v in pairs.items())
    return named + "\n:root {\n" + "\n".join(f"  --{k}: {v};" for k, v in pairs.items()) + "\n}\n"


CSS = """
/* type: size and weight only */
.stage-name { font-size: 1.75em; font-weight: 800; }
.section-title { font-weight: 700; font-size: 1.24em; }
.quiet { font-size: 0.9em; color: alpha(currentColor, 0.76); }
.name { font-weight: 600; }

/* wallpapers */
.wall-card { padding: 0; border-radius: 10px; background: none; font-weight: normal; }
.wall-card .thumb-frame { border-radius: 9px; background: alpha(@window_fg_color, 0.08);
                          transition: box-shadow 140ms ease; }
.wall-card:hover .thumb-frame { box-shadow: 0 0 0 2px alpha(@window_fg_color, 0.45); }
.wall-card:focus-visible { outline: none; }
.wall-card:focus-visible .thumb-frame { box-shadow: 0 0 0 3px @window_fg_color; }
.wall-card.current .thumb-frame { box-shadow: 0 0 0 3px @accent_color; }
.wall-card.current:focus-visible .thumb-frame { box-shadow: 0 0 0 3px @accent_color, 0 0 0 6px @window_fg_color; }
.wall-card .on-now { background: @accent_bg_color; color: @accent_fg_color; border-radius: 99px; padding: 4px;
                     margin: 8px; }
.kind-badge { background: rgba(8, 20, 23, 0.72); color: white; border-radius: 6px; padding: 3px 7px;
              font-size: 0.82em; font-weight: 600; margin: 7px; }
.kind-badge.get { background: @accent_bg_color; color: @accent_fg_color; }
.wall-card progressbar { background: rgba(8, 20, 23, 0.72); border-radius: 99px; padding: 5px; }

/* the stage */
.controls { background: @card_bg_color; color: @card_fg_color; border-radius: 12px; padding: 8px 8px 8px 14px; }
.screen { padding: 0; min-width: 0; min-height: 0; border-radius: 6px; background: #0b1214; border: 3px solid #0b1214;
          box-shadow: 0 6px 16px rgba(0, 0, 0, 0.28); }
.screen > .glass { border-radius: 3px; background: #243f45; }
button.screen:hover { border-color: #3a5157; background: #3a5157; }
button.screen:checked { border-color: @accent_color; background: @accent_color; }
button.screen:focus-visible { outline: 2px solid @window_fg_color; outline-offset: 2px; }
.screen-off { color: #cfe0dd; }

/* room for your own files */
.drop-here { border: 2px dashed alpha(@window_fg_color, 0.30); border-radius: 14px; padding: 20px; }
.drop-here.over { border-color: @accent_color; background: alpha(@accent_bg_color, 0.12); }

/* login screen */
.sketch-clock { font-weight: 300; color: white; text-shadow: 0 1px 4px rgba(0, 0, 0, 0.5); }
.sketch-field { border-radius: 5px; background: rgba(0, 0, 0, 0.55); border: 1px solid rgba(255, 255, 255, 0.25); }
.sketch-field.focus { border-color: @accent_color; }
.primary-action { padding: 10px 18px; border-radius: 99px; font-weight: 700; }
.pick:checked, .pick:checked:hover { background: none; }
.pick:checked .thumb-frame { box-shadow: 0 0 0 3px @accent_color; }
.empty-title { font-size: 1.6em; font-weight: 800; }
"""
