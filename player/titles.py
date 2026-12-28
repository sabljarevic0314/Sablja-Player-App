"""What a video's file and folder names tell: a film with its year, or an episode of a show."""

import os
import re
from dataclasses import dataclass

_JUNK = re.compile(r"\b(2160p|1080[pi]|720p|576p|480p|4k|uhd|x ?26[45]|h ?26[45]|hevc|avc|xvid|divx|blu ?ray|b[dr]rip|web ?dl|web ?rip|hdtv|"
                   r"hd ?rip|dvd ?rip|dvd|remux|proper|repack|extended|unrated|remastered|multi|aac|ac3|dts|10 ?bit|hdr\d*)\b.*", re.I)
_EPISODE = (re.compile(r"\bS(\d{1,2}) ?E(\d{1,3})", re.I), re.compile(r"\b(\d{1,2})x(\d{2,3})\b", re.I))
_IN_SEASON = re.compile(r"(?:^|\b(?:episode|epizoda|ep|e) ?|- ?)(\d{1,3})\b", re.I)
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
    above = [tidy(x).strip() for x in os.path.relpath(os.path.dirname(path), root).split(os.sep)] if root else []
    above = [x for x in above if x not in ("", " ", ".")] if above != [""] else []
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


def _show_folder(above):
    """The nearest folder that is not just "Season 2"; in "Show Season 2" the part before it."""
    for x in reversed(above):
        m = _SEASON.search(x)
        name, year = _named(x[:m.start()] if m else x)
        if name:
            return name, year
    return "", 0
