"""What a video's file and folder names tell: a film with its year, or an episode of a show."""

import os
import re
from dataclasses import dataclass

_JUNK = re.compile(r"\b(2160p|1080[pi]|720p|576p|480p|4k|uhd|x ?26[45]|h ?26[45]|hevc|avc|xvid|divx|blu ?ray|b[dr]rip|web ?dl|web ?rip|hdtv|"
                   r"hd ?rip|dvd ?rip|dvd|remux|proper|repack|extended|unrated|remastered|multi|aac|ac3|dts|10 ?bit|hdr\d*)\b.*", re.I)
_EPISODE = (re.compile(r"\bS(\d{1,2}) ?E(\d{1,3})", re.I), re.compile(r"\b(\d{1,2})x(\d{2,3})\b", re.I))
_IN_SEASON = re.compile(r"(?:^|\b(?:episode|epizoda|ep|e) ?|- ?)(\d{1,3})\b", re.I)
_NUMBERS = (re.compile(r" - (\d{1,4})(?:v\d)?\b"), re.compile(r"\b(?:episode|epizoda|ep|e) ?(\d{1,4})\b", re.I),
            re.compile(r" (?!(?:19|20)\d\d$)(\d{2,4})(?:v\d)?$"), re.compile(r"^(\d{1,3})\b"))        # as anime is usually named
_SEASON = re.compile(r"\b(?:season|series|sezona|s) ?(\d{1,2})\b", re.I)
_YEAR = re.compile(r"(?<=\S)[ (]+((?:19|20)\d{2})\b(?!p)")


@dataclass(slots=True)
class Title:
    name: str                   # the film, or the show
    year: int = 0
    season: int = 0             # 0 with episode 0: a film
    episode: int = 0
    detail: str = ""            # the episode's own name


def tidy(text):
    text = re.sub(r"\[[^\]]*\]", " ", text)
    text = re.sub(r"[._]+", " ", text)
    return re.sub(r"\s+", " ", text)


def clean(text):
    return re.sub(r"[({]\s*[)}]?\s*$", "", _JUNK.sub("", text)).strip(" -–")


def _named(text):
    """(name, year): the last year in the text counts, so "2001 A Space Odyssey (1968)" works."""
    years = list(_YEAR.finditer(text))
    if years:
        return clean(text[:years[-1].start()]), int(years[-1].group(1))
    return clean(text), 0


def read(path, root=""):
    """root: the library folder it was found in, whose own name says nothing."""
    stem = tidy(os.path.splitext(os.path.basename(path))[0]).strip()
    above = _above(path, root)
    season = next((m for x in above[-1:] if (m := _SEASON.search(x))), None)
    for pattern in _EPISODE:
        if m := pattern.search(stem):
            show, year = _named(stem[:m.start()])
            if not show:
                show, year = _show_folder(above)
            return Title(show or "Unknown show", year, int(m.group(1)), int(m.group(2)), clean(stem[m.end():].lstrip(" -")))
    if season and (m := _IN_SEASON.search(stem)):
        show, year = _show_folder(above)
        if show:
            return Title(show, year, int(season.group(1)), int(m.group(1)), clean(stem[m.end():].lstrip(" -")))
    name, year = _named(stem)
    return Title(name or stem, year)


def read_as(path, root, kind):
    """The same for a folder or file of which the user has said what it is: "films", "shows" or "anime"."""
    t = read(path, root)
    if kind == "films":
        stem = tidy(os.path.splitext(os.path.basename(path))[0]).strip()
        name, year = _named(stem)
        return Title(name or stem, year)
    if t.season or t.episode:
        return t
    stem = tidy(os.path.splitext(os.path.basename(path))[0]).strip()
    folder, year = _show_folder(_above(path, root))
    text = clean(stem) or stem
    if m := next((m for x in _NUMBERS if (m := x.search(text))), None):
        show, found = _named(text[:m.start()])
        if show or folder:
            return Title(show or folder, found or year, 1, int(m.group(1)), clean(text[m.end():].lstrip(" -")))
    if kind == "shows":                                         # no number at all: an extra of the show its folder names
        return Title(folder or _named(tidy(os.path.basename(root)))[0] or t.name, year, 0, 0, clean(stem) or stem)
    return t                                                    # an anime film


def _above(path, root):
    out = [tidy(x).strip() for x in os.path.relpath(os.path.dirname(path), root).split(os.sep)] if root else []
    return [x for x in out if x not in ("", " ", ".")] if out != [""] else []


def _show_folder(above):
    """The nearest folder that is not just "Season 2"; in "Show Season 2" the part before it."""
    for x in reversed(above):
        m = _SEASON.search(x)
        name, year = _named(x[:m.start()] if m else x)
        if name:
            return name, year
    return "", 0
