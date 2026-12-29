"""Tags and cover art, read with TinyTag. Nothing here writes to a media file."""

import os
import re

from tinytag import TinyTag

from .media import is_video

VARIOUS = {"various artists", "various", "va", "razni izvođači", "razni"}
_NUM = re.compile(r"\d+")
_LEAD = re.compile(r"^\s*(\d{1,3})\s*[-._)]\s*(.+)$")
def _num(value):
    m = _NUM.search(str(value or ""))
    return int(m.group()) if m else 0


def from_path(path):
    """What the file and folder names tell: ".../Artist/(1997) Album/03 - Title.mp3"."""
    name = os.path.splitext(os.path.basename(path))[0]
    m = _LEAD.match(name)
    return {"title": m.group(2) if m else name, "track": int(m.group(1)) if m else 0}


def read(path):
    """Tags of one file; whatever is missing or broken falls back to the file name."""
    t = {"title": "", "artist": "", "albumartist": "", "album": "", "track": 0, "disc": 0, "year": 0, "genre": "", "duration": 0.0}
    try:
        f = TinyTag.get(path)
    except Exception:                           # damaged tags or a format it does not know: still playable
        f = None
    if f is not None:
        t["duration"] = float(f.duration or 0)
        for name in ("title", "artist", "albumartist", "album", "genre"):
            t[name] = str(getattr(f, name) or "").replace("\0", "").strip()
        t["track"], t["disc"] = _num(f.track), _num(f.disc)
        year = re.search(r"\d{4}", str(f.year or ""))
        t["year"] = int(year.group()) if year else 0
    guess = from_path(path)
    t["title"] = t["title"] or guess["title"]
    t["track"] = t["track"] or guess["track"]
    if t["albumartist"].casefold() in VARIOUS or not t["albumartist"]:
        t["albumartist"] = t["artist"]
    return t


def cover(path):
    """The cover's bytes: from the file itself, else a picture next to it. None when there is none."""
    if not is_video(path):
        try:
            if image := TinyTag.get(path, image=True).images.any:
                return image.data
        except Exception:
            pass
    folder = os.path.dirname(path)
    try:
        pics = [n for n in os.listdir(folder) if n.lower().endswith((".jpg", ".jpeg", ".png"))]
    except OSError:
        return None
    for stem in ("cover", "folder", "front", "album"):
        for n in pics:
            if os.path.splitext(n)[0].lower() == stem:
                try:
                    with open(os.path.join(folder, n), "rb") as fh:
                        return fh.read()
                except OSError:
                    return None
    return None
