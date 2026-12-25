"""Colours, the drawn wall and the words on the stage: no display needed."""
import cairo
import pytest

from mural import art, config, style


def luminance(c):
    lin = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in art.rgb(c)]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def contrast(a, b):
    hi, lo = sorted((luminance(a), luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


@pytest.mark.parametrize("c", [style.DARK, style.LIGHT], ids=["dark", "light"])
def test_everything_reads(c):
    for ground in ("bg", "surface", "raised"):
        assert contrast(c["text"], c[ground]) >= 7
        assert contrast(c["muted"], c[ground]) >= 4.5
        assert contrast(c["accent"], c[ground]) >= 4.5
    assert contrast(c["on_accent"], c["accent"]) >= 4.5


def draw(**kw):
    s = cairo.ImageSurface(cairo.FORMAT_ARGB32, 200, 160)
    args = dict(on=True, paint=(0.8, 0.4, 0.2), wall=(0.2, 0.3, 0.3), line=(0.3, 0.4, 0.4), metal=(0.8, 0.8, 0.8),
                handle=(0.9, 0.7, 0.2)) | kw
    art.draw_wall(cairo.Context(s), 200, 160, **args)
    return bytes(s.get_data())


def test_the_wall_shows_on_paused_and_off():
    on, paused, off = draw(), draw(working=False), draw(on=False)
    assert len({on, paused, off}) == 3
    assert on == draw()


def test_paint_is_never_black_white_or_neon():
    for colour in ((0, 0, 0), (1, 1, 1), (0, 1, 0), (1, 0, 1)):
        for dark in (True, False):
            paint = art.as_paint(colour, dark)
            assert 0.15 < sum(paint) / 3 < 0.9


def test_paint_comes_from_the_strongest_colour():
    pixels = bytes([10, 10, 12] * 12 + [230, 90, 40] * 4)
    r, g, b = art.pick_paint(pixels, 3, 12, 4, 4)
    assert r > g > b
    assert art.pick_paint(bytes([128] * 12), 3, 6, 2, 2) == pytest.approx((0.502,) * 3, abs=0.01)


def test_screens_keep_their_places():
    real = [("eDP-1", 0, 360, 1536, 960), ("DP-1", 1536, 0, 2560, 1440), ("HDMI-A-1", 4096, 0, 1080, 1920)]
    placed = {n: (x, y, w, h) for n, x, y, w, h in art.arrange(real, 300, 120)}
    assert placed["eDP-1"][0] < placed["DP-1"][0] < placed["HDMI-A-1"][0]
    assert placed["HDMI-A-1"][3] > placed["HDMI-A-1"][2]          # a portrait screen stays portrait
    for x, y, w, h in placed.values():
        assert x >= 0 and y >= 0 and x + w <= 301 and y + h <= 121
    a, b = placed["eDP-1"], placed["DP-1"]
    assert a[0] + a[2] <= b[0]                                    # and they don't overlap
    assert art.arrange([], 300, 120) == []


def test_window_colours_setting():
    assert config.clean({})["window_colors"] == "mural"
    assert config.clean({"window_colors": "desktop"})["window_colors"] == "desktop"


def test_stage_words():
    gui = pytest.importorskip("mural.gui")
    playing = {"screens": {"A": {"wallpaper": "shader:aurora", "paused": False, "reason": None}}}
    assert gui.stage_text(None, False)[0] == "Off"
    assert gui.stage_text(None, True)[0] == "Starting…"
    assert gui.stage_text(playing, True) == ("Aurora", "On your desktop now.")
    playing["screens"]["A"].update(paused=True, reason="game")
    assert gui.stage_text(playing, True) == ("Aurora", "Paused while you're in a game.")
    assert gui.stage_text({"error": "no display"}, True)[0] == "Can't run here"


def test_stage_says_why_a_video_is_not_there(tmp_path):
    gui = pytest.importorskip("mural.gui")
    clip = tmp_path / "beach.mp4"
    clip.write_bytes(b"")
    screen = {"wallpaper": f"file:{clip}", "paused": False, "reason": None, "error": "Videos can't play here."}
    assert gui.stage_text({"screens": {"A": screen}}, True) == ("Beach", "Videos can't play here.")
    screen["error"] = None
    assert gui.stage_text({"screens": {"A": screen}}, True) == ("Beach", "On your desktop now.")
