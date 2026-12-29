"""Generate the app icon as PNG + multi-size Windows .ico: a sabre slicing a big neon "S" at sunset.

    .venv/Scripts/python tools/make_icon.py [preview.png]

Hot pink, cyan and purple over a striped sun, with a film strip along the bottom. Every size is the same
picture, so the taskbar, the window and the shortcut match; sizes <= 48 px only get a thicker sabre,
heavier outlines, fewer stripes and bigger film holes, or they would blur away.
Pass a path to also write a sheet showing every size on light and dark.
Requires Pillow (dev-only).
"""

from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

OUT = Path(__file__).resolve().parent.parent / "assets"
FONT = Path(r"C:\Windows\Fonts\seguibl.ttf")  # Segoe UI Black
SIZES = [16, 24, 32, 48, 64, 128, 256]

NIGHT, PURPLE, MAGENTA = (22, 8, 56), (84, 22, 128), (226, 38, 140)
SUN_TOP, SUN_MID, SUN_BOTTOM = (255, 226, 92), (255, 122, 76), (255, 34, 146)
CYAN, CYAN_LIGHT = (24, 232, 255), (176, 252, 255)
PINK = (255, 36, 156)
STEEL, STEEL_SHADE = (255, 255, 255), (255, 190, 230)
GOLD = (255, 205, 66)
INK = (24, 6, 52)


def _vertical(S: int, stops: list[tuple[float, tuple[int, int, int]]]) -> Image.Image:
    """Top-to-bottom gradient; `stops` are (position 0..1, colour)."""
    column = Image.new("RGB", (1, 256))
    for y in range(256):
        t = y / 255
        (a, ca), (b, cb) = stops[0], stops[-1]
        for lo, hi in zip(stops, stops[1:]):
            if lo[0] <= t <= hi[0]:
                (a, ca), (b, cb) = lo, hi
                break
        f = min(max((t - a) / ((b - a) or 1), 0), 1)
        column.putpixel((0, y), tuple(round(p + (q - p) * f) for p, q in zip(ca, cb)))
    return column.resize((S, S), Image.BILINEAR).convert("RGBA")


def _solid(mask: Image.Image, colour: tuple[int, int, int], opacity: float = 1.0) -> Image.Image:
    layer = Image.new("RGBA", mask.size, colour + (0,))
    layer.putalpha(mask.point(lambda a: int(a * opacity)))
    return layer


def _grow(mask: Image.Image, r: float) -> Image.Image:
    """Dilate a mask by about `r` pixels with round corners."""
    if r <= 0:
        return mask
    return mask.filter(ImageFilter.GaussianBlur(r / 1.6)).point(lambda a: min(255, max(0, (a - 14) * 12)))


def _glow(img: Image.Image, mask: Image.Image, colour, radius: float, opacity: float) -> None:
    blurred = mask.filter(ImageFilter.GaussianBlur(radius)).point(lambda a: min(255, a * 2))
    img.alpha_composite(_solid(blurred, colour, opacity))


def _background(S: int, simple: bool) -> Image.Image:
    k = S / 1024
    img = _vertical(S, [(0, NIGHT), (0.45, PURPLE), (1, MAGENTA)])

    cx, cy, r = 512, 500, 370 if simple else 345
    sun = Image.new("L", (S, S), 0)
    d = ImageDraw.Draw(sun)
    d.ellipse([(cx - r) * k, (cy - r) * k, (cx + r) * k, (cy + r) * k], fill=255)
    slits = [(590, 36), (700, 46)] if simple else [(540, 10), (594, 16), (652, 23), (716, 30), (786, 38)]
    for y, h in slits:
        d.rectangle([0, y * k, S, (y + h) * k], fill=0)
    _glow(img, sun, SUN_BOTTOM, 40 * k, 0.45)
    colours = _vertical(S, [(0, SUN_TOP), ((cy - r) / 1024, SUN_TOP), (cy / 1024, SUN_MID),
                            ((cy + r) / 1024, SUN_BOTTOM), (1, SUN_BOTTOM)])
    colours.putalpha(sun)
    img.alpha_composite(colours)
    return img


def _film_strip(img: Image.Image, simple: bool) -> None:
    S = img.width
    k = S / 1024
    d = ImageDraw.Draw(img)
    top, bottom = 800, 1024
    d.rectangle([0, top * k, S, bottom * k], fill=INK + (255,))
    d.rectangle([0, top * k, S, (top + 7) * k], fill=CYAN + (255,))
    if simple:
        for x in range(100, 1024, 180):
            d.rectangle([x * k, (top + 55) * k, (x + 95) * k, (top + 130) * k], fill=PINK + (255,))
        return
    for x in range(62, 1024, 90):
        d.rounded_rectangle([x * k, (top + 30) * k, (x + 44) * k, (top + 66) * k], radius=8 * k, fill=PINK + (255,))
        d.rounded_rectangle([x * k, (top + 140) * k, (x + 44) * k, (top + 176) * k], radius=8 * k, fill=PINK + (255,))


def _letter(S: int, simple: bool) -> Image.Image:
    """Mask of the big "S" shared by the Sablja apps."""
    k = S / 1024
    font = ImageFont.truetype(str(FONT), int((790 if simple else 730) * k))
    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).text((552 * k, (462 if simple else 468) * k), "S", font=font, anchor="mm", fill=255)
    return mask


def _sabre(S: int, simple: bool) -> tuple[Image.Image, Image.Image, Image.Image]:
    """(coloured layer, silhouette mask, blade mask), tip towards the top right."""
    k = S / 1024
    layer = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    blade = Image.new("L", (S, S), 0)
    d, b = ImageDraw.Draw(layer), ImageDraw.Draw(blade)

    def P(x, y):
        return ((512 + x) * k, (512 + y) * k)

    guard, tip = (-226, 532) if simple else (-236, 508)
    wide = 40 if simple else 27          # half width of the blade at the guard
    bend = 92

    def axis(t):
        return guard + (tip - guard) * t, -bend * t * t

    steps = [i / 60 for i in range(61)]
    spine, edge = [], []
    for t in steps:
        x, y = axis(t)
        # widens a little towards the point (the yelman), then both sides meet at the tip
        flare = 1.0 + 0.25 * max(0.0, 1 - abs(t - 0.76) / 0.16)
        taper = 1.0 if t < 0.76 else max(0.0, 1 - (t - 0.76) / 0.24)
        spine.append(P(x, y - wide * min(taper * 1.15, 1.0)))
        edge.append(P(x, y + wide * flare * taper ** 0.7))
    outline = spine + edge[::-1]
    d.polygon(outline, fill=STEEL + (255,))
    d.polygon([P(*axis(t)) for t in steps] + edge[::-1], fill=STEEL_SHADE + (255,))
    b.polygon(outline, fill=255)

    cross_w, cross_h = (58, 132) if simple else (36, 98)
    d.rounded_rectangle([P(guard - cross_w, -cross_h), P(guard, cross_h)], radius=cross_w * k / 2, fill=GOLD)
    end = guard - cross_w - (128 if simple else 142)
    grip = 44 if simple else 27
    d.rounded_rectangle([P(end, -grip), P(guard - cross_w + 4, grip)], radius=10 * k, fill=INK)
    if not simple:
        for x in range(end + 30, guard - cross_w - 12, 34):
            d.line([P(x - 9, -grip + 3), P(x + 9, grip - 3)], fill=PINK, width=int(10 * k))
    pommel = 50 if simple else 34
    d.ellipse([P(end - pommel, -pommel), P(end + pommel * 0.7, pommel)], fill=GOLD)
    p0, p1, p2 = (guard - cross_w / 2, cross_h - 14), ((guard + end) / 2 - 30, cross_h + 82), (end - 6, pommel - 8)
    bow = [P(*(((1 - t) ** 2 * p0[i] + 2 * (1 - t) * t * p1[i] + t * t * p2[i]) for i in (0, 1))) for t in steps]
    d.line(bow, fill=GOLD, width=int((40 if simple else 24) * k), joint="curve")

    def turn(im):
        return im.rotate(45, resample=Image.BICUBIC, center=(512 * k, 512 * k))

    layer, blade = turn(layer), turn(blade)
    return layer, layer.getchannel("A"), blade


def render(size: int) -> Image.Image:
    simple = size <= 48
    S = max(size * 4, 1024)
    k = S / 1024
    margin, radius = (24, 220) if simple else (48, 230)

    img = _background(S, simple)
    _film_strip(img, simple)

    letter = _letter(S, simple)
    sabre, silhouette, blade = _sabre(S, simple)
    # the sabre cuts the letter: clear a lane around the blade
    cut = ImageChops.subtract(letter, _grow(blade, (30 if simple else 24) * k))

    _glow(img, cut, CYAN, 34 * k, 0.75)
    img.alpha_composite(_solid(_grow(cut, (30 if simple else 17) * k), INK))
    face = _vertical(S, [(0, STEEL), (0.32, STEEL), (0.55, CYAN_LIGHT), (0.8, CYAN), (1, CYAN)])
    face.putalpha(cut)
    img.alpha_composite(face)

    _glow(img, silhouette, PINK, 30 * k, 0.95)
    img.alpha_composite(_solid(_grow(silhouette, (24 if simple else 12) * k), INK if simple else PINK))
    img.alpha_composite(sabre)

    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).rounded_rectangle([margin * k, margin * k, S - margin * k, S - margin * k],
                                           radius=radius * k, fill=255)
    rim = 34 if simple else 11
    inner = Image.new("L", (S, S), 0)
    ImageDraw.Draw(inner).rounded_rectangle([(margin + rim) * k, (margin + rim) * k, S - (margin + rim) * k,
                                             S - (margin + rim) * k], radius=(radius - rim) * k, fill=255)
    img.alpha_composite(_solid(ImageChops.subtract(mask, inner), PINK))
    img.putalpha(mask)
    return img.resize((size, size), Image.LANCZOS)


def _preview(path: Path, big: Image.Image, frames: dict[int, Image.Image]) -> None:
    sheet = Image.new("RGBA", (1024 + 2 * 300, 1024), (243, 243, 243, 255))
    sheet.paste((32, 32, 32, 255), (1324, 0, 1624, 1024))
    sheet.alpha_composite(big, (0, 0))
    for x in (1046, 1346):
        y = 20
        for s in reversed(SIZES):
            sheet.alpha_composite(frames[s], (x, y))
            y += s + 24
    for x, s in ((1130, 16), (1430, 32)):  # pixel-doubled, to judge the smallest sizes
        sheet.alpha_composite(frames[s].resize((s * 4, s * 4), Image.NEAREST), (x, 800 if s == 32 else 850))
    sheet.save(path)


def main() -> None:
    OUT.mkdir(exist_ok=True)
    big = render(1024)
    big.save(OUT / "icon.png")
    frames = {s: render(s) for s in SIZES}
    frames[256].save(OUT / "icon.ico", sizes=[(s, s) for s in SIZES],
                     append_images=[frames[s] for s in SIZES if s != 256])
    if len(sys.argv) > 1:
        _preview(Path(sys.argv[1]), big, frames)
    print("wrote icon.png and icon.ico to", OUT)


if __name__ == "__main__":
    main()
