"""Draw the small marks the style sheet needs as files: the arrow of a drop-down and the tick of a check box."""

from pathlib import Path

from PIL import Image, ImageDraw

OUT = Path(__file__).resolve().parent.parent / "assets"
for name, color, points in (("down", "#8a909c", [(3, 6), (8, 11), (13, 6)]), ("tick_dark", "#1c1038", [(3, 8), (7, 12), (13, 4)]),
                            ("tick_light", "#ffffff", [(3, 8), (7, 12), (13, 4)])):
    im = Image.new("RGBA", (128, 128))
    ImageDraw.Draw(im).line([(x * 8, y * 8) for x, y in points], fill=color, width=16, joint="curve")
    im.resize((32, 32), Image.LANCZOS).save(OUT / f"{name}.png")
