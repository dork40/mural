"""What Mural draws itself: a wall being painted, with a roller that shows whether the wallpaper is on.

Plain cairo, no widgets, so it can be rendered and tested without a display.
"""
import colorsys
import math


def rgb(value):
    return tuple(int(value[i:i + 2], 16) / 255 for i in (1, 3, 5))


def mix(a, b, t):
    return tuple(x + (y - x) * t for x, y in zip(a, b))


def as_paint(colour, dark=True):
    """Any colour, as something you'd put on a wall: not black, not white, not neon."""
    h, light, s = colorsys.rgb_to_hls(*colour)
    low, high = (0.40, 0.62) if dark else (0.52, 0.72)
    return colorsys.hls_to_rgb(h, min(max(light, low), high), min(s, 0.55))


def pick_paint(pixels, channels, stride, width, height):
    """The most telling colour of a small picture: the strongest hue, weighted by how vivid it is."""
    buckets = {}
    total = [0.0, 0.0, 0.0]
    for y in range(height):
        for x in range(width):
            i = y * stride + x * channels
            r, g, b = pixels[i] / 255, pixels[i + 1] / 255, pixels[i + 2] / 255
            h, s, v = colorsys.rgb_to_hsv(r, g, b)
            total = [t + c for t, c in zip(total, (r, g, b))]
            weight = s * v
            if weight > 0.05:
                acc = buckets.setdefault(int(h * 12) % 12, [0.0] * 4)
                for k, c in enumerate((r, g, b)):
                    acc[k] += c * weight
                acc[3] += weight
    if buckets:
        acc = max(buckets.values(), key=lambda a: a[3])
        return tuple(c / acc[3] for c in acc[:3])
    n = max(1, width * height)
    return tuple(t / n for t in total)


def rounded(cr, x, y, w, h, r):
    r = max(0.0, min(r, w / 2, h / 2))
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    cr.arc(x + r, y + r, r, math.pi, 1.5 * math.pi)
    cr.close_path()


def _pass(cr, x0, x1, y, h, wobble):
    """One pull of the roller: straight along the edges, ragged where it was lifted."""
    cr.move_to(x0 + wobble * 0.4, y)
    cr.line_to(x1, y)
    steps = 6
    for i in range(1, steps + 1):
        off = (wobble if i % 2 else -wobble * 0.7) * (1.0 if i < steps else 0)
        cr.line_to(x1 + off, y + h * i / steps)
    cr.line_to(x0, y + h)
    for i in range(steps - 1, 0, -1):
        cr.line_to(x0 + (wobble * 0.8 if i % 2 else -wobble * 0.5), y + h * i / steps)
    cr.close_path()
    cr.fill()


def draw_roller(cr, x, y, size, paint, metal, handle, loaded=True):
    """A paint roller with its sleeve centred on (x, y), sleeve upright, handle hanging down to the right."""
    s = size
    cr.set_line_width(s * 0.055)
    cr.set_line_cap(1)
    cr.set_line_join(1)
    cr.set_source_rgb(*metal)
    cr.move_to(x, y - s * 0.56)
    cr.line_to(x + s * 0.30, y - s * 0.56)
    cr.line_to(x + s * 0.30, y + s * 0.10)
    cr.line_to(x + s * 0.46, y + s * 0.26)
    cr.line_to(x + s * 0.46, y + s * 0.44)
    cr.stroke()
    cr.set_source_rgb(*handle)
    rounded(cr, x + s * 0.385, y + s * 0.40, s * 0.15, s * 0.56, s * 0.07)
    cr.fill()
    cr.set_source_rgba(1, 1, 1, 0.22)
    rounded(cr, x + s * 0.415, y + s * 0.46, s * 0.035, s * 0.40, s * 0.02)
    cr.fill()
    sleeve = paint if loaded else (0.93, 0.92, 0.87)
    cr.set_source_rgb(*mix(sleeve, (0, 0, 0), 0.06))
    rounded(cr, x - s * 0.14, y - s * 0.48, s * 0.28, s * 0.96, s * 0.06)
    cr.fill()
    cr.set_source_rgb(*mix(sleeve, (1, 1, 1), 0.28))
    rounded(cr, x - s * 0.10, y - s * 0.45, s * 0.07, s * 0.90, s * 0.035)
    cr.fill()
    cr.set_source_rgb(*mix(metal, (0, 0, 0), 0.25))
    rounded(cr, x - s * 0.11, y - s * 0.52, s * 0.22, s * 0.05, s * 0.02)
    cr.fill()


def draw_wall(cr, w, h, on, paint, wall, line, metal, handle, working=True, radius=14):
    """The room behind the screens. on: painted, with the roller at the end of its stroke while the wallpaper
    moves (working) and put down while it is paused. Off: a bare wall and a clean roller."""
    cr.save()
    rounded(cr, 0, 0, w, h, radius)
    cr.clip()
    cr.set_source_rgb(*wall)
    cr.paint()
    floor = h * 0.90
    rows = ((0.07, 0.09, 0.84), (0.05, 0.36, 0.95), (0.09, 0.63, 0.90))
    tall = 0.285 * h
    if on:
        for i, (x0, y, x1) in enumerate(rows):
            cr.set_source_rgb(*(paint if i != 1 else mix(paint, (1, 1, 1), 0.05)))
            _pass(cr, x0 * w, x1 * w, y * h, min(tall, floor - y * h), w * 0.010)
    cr.set_source_rgb(*line)
    cr.rectangle(0, floor, w, h - floor)
    cr.fill()
    cr.set_source_rgb(*mix(line, (1, 1, 1), 0.12))
    cr.rectangle(0, floor, w, max(1.5, h * 0.012))
    cr.fill()
    if on and working:
        draw_roller(cr, 0.84 * w, 0.09 * h + tall / 2, tall * 0.98, paint, metal, handle)
    else:
        # put down on the desk until it is needed
        cr.save()
        cr.translate(w * 0.86, floor - h * 0.045)
        cr.rotate(math.pi / 2)
        draw_roller(cr, 0, 0, tall * 0.62, paint, metal, handle, loaded=on)
        cr.restore()
    cr.restore()


def draw_stand(cr, x, y, w, h, colour):
    """The foot of a monitor whose lower edge is centred on (x, y)."""
    cr.set_source_rgb(*colour)
    cr.move_to(x - w * 0.09, y - 1)
    cr.line_to(x + w * 0.09, y - 1)
    cr.line_to(x + w * 0.11, y + h)
    cr.line_to(x - w * 0.11, y + h)
    cr.close_path()
    cr.fill()
    rounded(cr, x - w * 0.22, y + h - max(3, h * 0.22), w * 0.44, max(3, h * 0.22), 2)
    cr.fill()


def arrange(screens, box_w, box_h, gap=6):
    """Fit (name, x, y, w, h) desktop rectangles into a box, keeping how they sit next to each other.

    Returns [(name, x, y, w, h)] in box pixels, standing on the box's lower edge as a group."""
    if not screens:
        return []
    left = min(s[1] for s in screens)
    top = min(s[2] for s in screens)
    width = max(s[1] + s[3] for s in screens) - left
    height = max(s[2] + s[4] for s in screens) - top
    if width <= 0 or height <= 0:
        return []
    k = min(box_w / width, box_h / height)
    dx, dy = (box_w - width * k) / 2, box_h - height * k
    out = []
    for name, x, y, w, h in screens:
        half = gap / 2 if len(screens) > 1 else 0
        out.append((name, round(dx + (x - left) * k + half), round(dy + (y - top) * k + half),
                    max(12, round(w * k - 2 * half)), max(12, round(h * k - 2 * half))))
    return out
