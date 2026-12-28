"""Tags and cover art, read with mutagen. Nothing here writes to a media file."""

import os
import re

import mutagen

from .media import is_video

VARIOUS = {"various artists", "various", "va", "razni izvođači", "razni"}
_NUM = re.compile(r"\d+")
_LEAD = re.compile(r"^\s*(\d{1,3})\s*[-._)]\s*(.+)$")
# one name -> the keys used by ID3, Vorbis comments, MP4, ASF and APE
KEYS = {
    "title": ("TIT2", "title", "\xa9nam", "Title"),
    "artist": ("TPE1", "artist", "\xa9ART", "Author", "Artist"),
    "albumartist": ("TPE2", "albumartist", "aART", "WM/AlbumArtist", "Album Artist"),
    "album": ("TALB", "album", "\xa9alb", "WM/AlbumTitle", "Album"),
    "track": ("TRCK", "tracknumber", "trkn", "WM/TrackNumber", "Track"),
    "disc": ("TPOS", "discnumber", "disk", "WM/PartOfSet", "Disc"),
    "year": ("TDRC", "date", "\xa9day", "WM/Year", "Year"),
    "genre": ("TCON", "genre", "\xa9gen", "WM/Genre", "Genre"),
}


def _text(tags, keys):
    for k in keys:
        try:
            v = tags.get(k)
        except (KeyError, ValueError):          # Vorbis comments refuse some key names
            continue
        if v is None:
            continue
        v = getattr(v, "text", v)
        if isinstance(v, (list, tuple)):
            v = v[0] if v else ""
        if isinstance(v, (list, tuple)):        # MP4 track numbers: (3, 12)
            v = v[0]
        if s := str(v).replace("\0", "").strip():
            return s
    return ""


def _num(text):
    m = _NUM.search(text)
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
        f = mutagen.File(path)
    except Exception:                           # damaged tags: still playable
        f = None
    if f is not None:
        t["duration"] = float(getattr(f.info, "length", 0) or 0)
        if f.tags:
            for name, keys in KEYS.items():
                t[name] = _text(f.tags, keys)
            t["track"], t["disc"] = _num(t["track"]), _num(t["disc"])
            m = re.search(r"\d{4}", t["year"])
            t["year"] = int(m.group()) if m else 0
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
            f = mutagen.File(path)
            if data := _embedded(f):
                return data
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


def _embedded(f):
    if f is None:
        return None
    if getattr(f, "pictures", None):            # FLAC
        return f.pictures[0].data
    tags = f.tags
    if not tags:
        return None
    if hasattr(tags, "getall") and (pics := tags.getall("APIC")):
        return pics[0].data
    if "covr" in tags and tags["covr"]:
        return bytes(tags["covr"][0])
    if "metadata_block_picture" in tags:        # Ogg / Opus
        import base64
        from mutagen.flac import Picture
        return Picture(base64.b64decode(tags["metadata_block_picture"][0])).data
    return None
