"""Generate the app icon (sabre through music notes over a bold "S") as PNG + multi-size Windows .ico.

    .venv/Scripts/python tools/make_icon.py

Same family as the other Sablja apps: gradient rounded tile, white S, a curved sabre crossing it.
Here the sabre skewers music notes. Sizes <= 48 px get a simplified drawing.
Requires Pillow (dev-only).
"""

from __future__ import annotations

import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "assets"
FONT = Path(r"C:\Windows\Fonts\seguibl.ttf")  # Segoe UI Black

TOP, BOTTOM = (142, 104, 240), (52, 24, 118)      # violet -> deep indigo
GOLD, GOLD_DARK = (255, 200, 61), (214, 146, 18)
STEEL, STEEL_DARK = (246, 247, 250), (196, 202, 212)
GRIP = (40, 32, 36)
INK = (38, 18, 84)


def _gradient(size: int) -> Image.Image:
    g = Image.linear_gradient("L").resize((size * 2, size * 2)).rotate(45, resample=Image.BICUBIC)
    g = g.crop((size // 2, size // 2, size // 2 + size, size // 2 + size))
    return Image.composite(Image.new("RGB", (size, size), BOTTOM), Image.new("RGB", (size, size), TOP), g)


def _sabre(S: int, simple: bool) -> Image.Image:
    k = S / 1024
    layer = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    cx, cy = 512, 512

    def P(x, y):
        return ((cx + x) * k, (cy + y) * k)

    tip, guard = -400, 190
    half = 24 if simple else 16

    def curve(x):
        t = (guard - x) / (guard - tip)
        return -38 * t * t
    xs = list(range(tip + 50, guard + 1, 10))
    top = [P(x, curve(x) - half) for x in xs]
    bottom = [P(x, curve(x) + half) for x in reversed(xs)]
    tip_pt = P(tip, curve(tip) - half * 0.4)
    d.polygon([tip_pt, *top, *bottom], fill=STEEL)
    d.polygon([tip_pt, *[P(x, curve(x)) for x in xs], *bottom], fill=STEEL_DARK)
    gw, gh = (30, 82) if simple else (26, 74)
    d.rounded_rectangle([P(guard, -gh), P(guard + gw, gh)], radius=10 * k, fill=GOLD)
    grip_end = guard + gw + (95 if simple else 110)
    gr = 26 if simple else 20
    d.rounded_rectangle([P(guard + gw - 2, -gr), P(grip_end, gr)], radius=6 * k, fill=GRIP)
    if not simple:
        for bx in range(guard + gw + 22, grip_end - 10, 30):
            d.line([P(bx - 8, -gr + 2), P(bx + 8, gr - 2)], fill=GOLD_DARK, width=int(6 * k))
    pr = 28 if simple else 22
    d.ellipse([P(grip_end - 4, -pr), P(grip_end - 4 + 2 * pr, pr)], fill=GOLD)
    p0, p1, p2 = (guard + gw / 2, gh - 6), ((guard + grip_end) / 2 + 10, gh + 70), (grip_end + pr - 6, pr - 4)
    pts = [P((1 - t) ** 2 * p0[0] + 2 * (1 - t) * t * p1[0] + t * t * p2[0],
             (1 - t) ** 2 * p0[1] + 2 * (1 - t) * t * p1[1] + t * t * p2[1]) for t in (i / 30 for i in range(31))]
    d.line(pts, fill=GOLD, width=int((24 if simple else 18) * k), joint="curve")
    return layer.rotate(45, resample=Image.BICUBIC, center=(cx * k, cy * k))


def _note(S: int, simple: bool, angle: float) -> Image.Image:
    """A pair of joined eighth notes, tilted by `angle`."""
    k, pad = S / 1024, 40
    w, h = (290, 290) if simple else (250, 262)
    im = Image.new("RGBA", (int((w + 2 * pad) * k), int((h + 2 * pad) * k)), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    stem, rx, ry = (34, 58, 44) if simple else (26, 50, 37)

    def draw(grow, fill):
        P = lambda x, y: ((pad + x) * k, (pad + y) * k)
        left, right, low = 2 * rx - stem, w - stem, h - ry
        for x, y in ((left, low), (right, low - 30)):
            d.rectangle([P(x - grow, 30 - grow), P(x + stem + grow, y + grow)], fill=fill)
            d.ellipse([P(x + stem - 2 * rx - grow, y - ry - grow), P(x + stem + grow, y + ry + grow)], fill=fill)
        beam = 78 if simple else 62
        d.polygon([P(left - grow, 30 - grow), P(right + stem + grow, -grow), P(right + stem + grow, beam + grow),
                   P(left - grow, beam + 30 + grow)], fill=fill)
    draw(16 if simple else 11, INK)
    draw(0, GOLD)
    return im.rotate(angle, resample=Image.BICUBIC, expand=True)


def render(size: int) -> Image.Image:
    simple = size <= 48
    S = max(size * 4, 1024)
    k = S / 1024
    margin, radius = (24, 210) if simple else (56, 230)
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).rounded_rectangle([margin * k, margin * k, S - margin * k, S - margin * k],
                                           radius=radius * k, fill=255)
    img.paste(_gradient(S), (0, 0), mask)

    font = ImageFont.truetype(str(FONT), int((860 if simple else 760) * k))
    pos = (S / 2, S / 2 + (0 if simple else 10 * k))
    sh = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    ImageDraw.Draw(sh).text((pos[0], pos[1] + 14 * k), "S", font=font, anchor="mm", fill=(20, 6, 60, 110))
    img.alpha_composite(sh.filter(ImageFilter.GaussianBlur(12 * k)))
    ImageDraw.Draw(img).text(pos, "S", font=font, anchor="mm", fill=(255, 255, 255, 255))

    sabre = _sabre(S, simple)
    layers = [sabre]
    c45 = math.cos(math.radians(45))

    def along(x):  # point on the blade axis (local x) after the 45 degree rotation
        return ((512 + x * c45) * k, (512 - x * c45) * k)
    placements = [(-120, -7)] if simple else [(-225, 9), (-20, -8)]
    notes = []
    for x, ang in placements:
        n_img = _note(S, simple, ang)
        px, py = along(x)
        notes.append((n_img, (int(px - n_img.width / 2), int(py - n_img.height / 2))))
    # shadow for everything on the sabre, then sabre, then the notes
    shadow_src = sabre.copy()
    for one, p in notes:
        shadow_src.alpha_composite(one, p)
    shadow = Image.new("RGBA", (S, S), (16, 4, 50, 0))
    shadow.putalpha(shadow_src.getchannel("A").point(lambda a: a * 0.45))
    img.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(10 * k)), (int(8 * k), int(14 * k)))
    img.alpha_composite(sabre)
    for one, p in notes:
        img.alpha_composite(one, p)
    img.putalpha(Image.composite(img.getchannel("A"), Image.new("L", (S, S), 0), mask))
    return img.resize((size, size), Image.LANCZOS)


def main() -> None:
    OUT.mkdir(exist_ok=True)
    big = render(1024)
    big.save(OUT / "icon.png")
    sizes = [16, 24, 32, 48, 64, 128, 256]
    frames = {s: render(s) for s in sizes}
    frames[256].save(OUT / "icon.ico", sizes=[(s, s) for s in sizes], append_images=[frames[s] for s in sizes if s != 256])
    sheet = Image.new("RGBA", (1024 + 40 + 256 + 20, 1024), (255, 255, 255, 255))
    sheet.alpha_composite(big, (0, 0))
    y = 20
    for s in (256, 64, 48, 32, 24, 16):
        sheet.alpha_composite(frames[s], (1064, y))
        y += s + 20
    sheet.save(ROOT / "tools" / "icon_preview.png")
    print("wrote", ", ".join(p.name for p in OUT.iterdir()))


if __name__ == "__main__":
    main()
