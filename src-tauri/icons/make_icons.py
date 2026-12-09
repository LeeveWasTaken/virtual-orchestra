"""The shell's icons: the app's stage in the hall. Under one tall gold arch an orchestra seen from the stalls, three
rows of lit seats on a warm floor (strings gold in front, winds green, brass orange at the back, as the stage colours
them), and sparks rising from them as from the stage's flames; a dark tile in the app's colours.

    python src-tauri/icons/make_icons.py      # writes icon.png (256 px) and icon.ico (16 to 256 px) next to this file

Needs Pillow and numpy. The outputs are committed; run this only to change the drawing. Sizes of 32 px and less
draw three seats and no sparks: more would blur into each other there.
"""
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

HERE = Path(__file__).resolve().parent
SS = 4  # supersampling; the drawing is in units of a 256 px icon
BG_TOP, BG_EDGE = np.array([22, 33, 48.0]), np.array([4, 6, 11.0])
GOLD = (243, 207, 122)
GREEN = (120, 214, 146)
ORANGE = (242, 146, 84)
RED = (236, 90, 108)
TILE = (10, 10, 246, 246, 54)  # left, top, right, bottom, corner radius
ARCH = (40, 216, 112)  # left, right, where the round head springs from the sides
FLOOR = 212  # where the arch stands
FRONT = 218  # the conductor's place: the rows curve around it
# radius around the conductor, half-angle of the row (degrees), seats, seat radius, colours (one, or one per seat)
ROWS = [
    (94, 60, 9, 6.5, [RED, ORANGE, ORANGE, ORANGE, ORANGE, ORANGE, ORANGE, ORANGE, RED]),
    (62, 62, 7, 7.5, [GREEN]),
    (30, 64, 4, 8.5, [GOLD]),
]
SPARKS = 40


def _f(img: Image.Image) -> np.ndarray:
    return np.asarray(img, dtype=np.float64)


def _seat(depth_r: float, a_deg: float) -> tuple[float, float, float]:
    """A seat at radius r and angle a around the conductor, on a floor seen at a low angle: x, y and how near it is."""
    a = np.radians(a_deg)
    x, z = depth_r * np.sin(a), depth_r * np.cos(a)
    near = 1 - z / 260
    return 128 + x * near, FRONT - z * 0.6, near


def draw(size: int) -> Image.Image:
    n = size * SS
    u = n / 256
    small = size <= 32

    # the tile: a cool light from above fading to the app's near-black, a warm floor under the orchestra
    yy, xx = np.mgrid[0:n, 0:n] / u
    t = np.clip(np.hypot(xx - 128, (yy - 24) * 0.8) / 240, 0, 1) ** 0.8
    canvas = BG_TOP * (1 - t)[..., None] + BG_EDGE * t[..., None]
    floor = np.exp(-(((xx - 128) / 96) ** 2 + ((yy - 190) / 30) ** 2))
    canvas += np.array([150, 110, 50.0]) * 0.45 * floor[..., None]
    canvas += np.array(GOLD, dtype=np.float64) * 0.06 * np.exp(-(((xx - 128) / 70) ** 2 + ((yy - 130) / 70) ** 2))[..., None]

    # the hall: the arch, a second line inside it, and the floor
    lines = Image.new("L", (n, n), 0)
    d = ImageDraw.Draw(lines)
    left, right, spring = ARCH
    floor_y = FLOOR if not small else 224

    def arch(inset: float, value: int, width: float) -> None:
        l, r_ = left + inset, right - inset
        r = (r_ - l) / 2
        w = round(width * u)
        d.arc([l * u, (spring - r) * u, r_ * u, (spring + r) * u], 180, 360, fill=value, width=w)
        d.line([(l * u, spring * u), (l * u, floor_y * u)], fill=value, width=w)
        d.line([(r_ * u, spring * u), (r_ * u, floor_y * u)], fill=value, width=w)

    if small:
        arch(-6, 255, 8 if size <= 16 else 6)
    else:
        arch(0, 255, 3.5)
        arch(10, 140, 2)
        d.line([((left + 10) * u, floor_y * u), ((right - 10) * u, floor_y * u)], fill=90, width=round(2 * u))
    a = _f(lines)[..., None] / 255 * 0.9
    canvas = canvas * (1 - a) + np.array(GOLD) * 0.92 * a

    # the seats and the sparks: drawn crisp, then blurred twice for their glow
    lights = Image.new("RGB", (n, n), (0, 0, 0))
    d = ImageDraw.Draw(lights)
    seats = []
    if small:
        seats = [(80, 196, 17, GREEN), (176, 196, 17, ORANGE), (128, 206, 21, GOLD)]
    else:
        for rr, half, count, rad, colours in ROWS:
            for i in range(count):
                x, y, near = _seat(rr, -half + 2 * half * i / (count - 1))
                seats.append((x, y, rad * near, colours[i] if len(colours) == count else colours[0]))
        rng = np.random.default_rng(5)  # the sparks: the same every run
        for _ in range(SPARKS):
            x, y, rad, col = seats[rng.integers(len(seats))]
            rise = 12 + 84 * rng.random() ** 1.3
            fade = 1 - rise / 110
            sx = x + rng.normal(0, 6) * (0.5 + rise / 60)
            sr = rng.uniform(1.6, 3.2) * (0.55 + 0.45 * fade)
            sc = tuple(round(c * (0.45 + 0.55 * fade)) for c in col)
            d.ellipse([(sx - sr) * u, (y - rise - sr) * u, (sx + sr) * u, (y - rise + sr) * u], fill=sc)
    for x, y, rad, col in seats:
        d.ellipse([(x - rad) * u, (y - rad) * u, (x + rad) * u, (y + rad) * u], fill=col)
    crisp = _f(lights)
    near = _f(lights.filter(ImageFilter.GaussianBlur(4 * u)))
    far = _f(lights.filter(ImageFilter.GaussianBlur(16 * u)))
    canvas += far * (1.0 if not small else 0.5) + near * 0.6
    core = crisp.max(axis=2, keepdims=True) > 0
    lit = crisp * 0.78 + 255 * 0.22  # a seat's centre is lighter than its colour
    canvas = np.where(core, np.maximum(canvas, lit), canvas)

    # a thin gold rim, then the tile's shape as the alpha
    tl, tt, tr, tb, radius = TILE
    box = [tl * u, tt * u, tr * u, tb * u]
    rim = Image.new("L", (n, n), 0)
    ImageDraw.Draw(rim).rounded_rectangle(box, radius * u, outline=255, width=round((3 if not small else 8) * u))
    rim_a = _f(rim)[..., None] / 255 * (0.4 if not small else 0.5)
    canvas = canvas * (1 - rim_a) + np.array(GOLD) * rim_a
    img = Image.fromarray(np.clip(canvas, 0, 255).astype(np.uint8), "RGB").convert("RGBA")
    alpha = Image.new("L", (n, n), 0)
    ImageDraw.Draw(alpha).rounded_rectangle(box, radius * u, fill=255)
    img.putalpha(alpha)
    return img.resize((size, size), Image.LANCZOS)


if __name__ == "__main__":
    sizes = [16, 24, 32, 48, 64, 128, 256]
    images = {s: draw(s) for s in sizes}
    images[256].save(HERE / "icon.png", optimize=True)
    images[256].save(HERE / "icon.ico", sizes=[(s, s) for s in sizes], append_images=[images[s] for s in sizes[:-1]])
    print("wrote", HERE / "icon.png", "and", HERE / "icon.ico")
