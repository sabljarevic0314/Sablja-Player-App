"""Who an artist is: a picture from Deezer and a few words from Wikipedia. Only the artist's name is sent, and each answer
is kept in the data folder, so that a name is asked for once."""

import hashlib
import json
import re
import time
from urllib.parse import urlencode

from . import addons
from .config import DATA
from .library import fold

FOLDER = DATA / "artists"
AGAIN = 30 * 86400                      # after this long, look again for an artist nothing was found about
_GUESTS = re.compile(r"\s*(?:;|/|,|\bfeat\.?|\bft\.?|\bfeaturing\b|\bvs\.?|\s[x&]\s).*", re.I)
_MUSIC = re.compile(r"singer|band\b|group|rapper|music|composer|songwriter|\bdj\b|duo|trio|producer|guitarist|pianist|orchestra|vocal|"
                    r"pevač|pjevač|muzič|glazben|grupa|sastav|kompozitor|певач|музич|група|састав|композитор|репер|reper", re.I)


def names(artist):
    """The name as tagged, then without its guests: "A feat. B" is mostly A."""
    first = _GUESTS.sub("", artist).strip()
    return list(dict.fromkeys(n for n in (artist.strip(), first) if n))


def _file(artist, ending):
    return FOLDER / (hashlib.sha1(fold(artist).encode()).hexdigest() + ending)


def _same(a, b):
    def plain(x):
        return re.sub(r"[^a-z0-9]+", "", fold(re.sub(r"\s*\([^)]*\)$", "", x)).removeprefix("the "))
    return bool(plain(a)) and plain(a) == plain(b)


def _fresh(file):
    return file.exists() and (file.stat().st_size > 2 or time.time() - file.stat().st_mtime < AGAIN)


def _keep(file, data):
    FOLDER.mkdir(parents=True, exist_ok=True)
    tmp = file.with_suffix(file.suffix + ".tmp")
    tmp.write_bytes(data)
    tmp.replace(file)


def picture(artist):
    """The picture's bytes, or None. Raises AddonError when the internet does not answer."""
    file = _file(artist, ".jpg")
    if not _fresh(file):
        _keep(file, _find_picture(artist) or b"")
        time.sleep(0.2)                 # Deezer allows 50 questions in 5 seconds
    return file.read_bytes() or None


def _find_picture(artist):
    for name in names(artist):
        found = addons.fetch_json("https://api.deezer.com/search/artist?" + urlencode({"q": name, "limit": 10}))
        if "error" in found:
            raise addons.AddonError("Asked too often")      # not remembered as "has no picture"
        for x in found.get("data") or []:
            url = x.get("picture_big") or ""
            if _same(str(x.get("name", "")), name) and url and "/artist//" not in url:      # "//": Deezer has none
                return addons.fetch_bytes(url)
    return None


def about(artist):
    """{"text", "short", "url"} or None. Only a page of that very name that is about music counts, not a namesake's."""
    file = _file(artist, ".json")
    if not _fresh(file):
        _keep(file, json.dumps(_find_about(artist) or {}).encode())
    return json.loads(file.read_bytes() or b"{}") or None


def _find_about(artist):
    for name in names(artist):
        for lang, search in (("en", name), ("en", f"{name} musician band singer"), ("sh", name), ("sr", name)):
            ask = {"action": "query", "format": "json", "formatversion": 2, "generator": "search", "gsrsearch": search, "gsrlimit": 6,
                   "prop": "extracts|description|info", "exintro": 1, "explaintext": 1, "exlimit": 6, "inprop": "url"}
            found = addons.fetch_json(f"https://{lang}.wikipedia.org/w/api.php?" + urlencode(ask))
            pages = sorted((found.get("query") or {}).get("pages") or [], key=lambda p: p.get("index", 99))
            for p in pages:
                text, short = " ".join(str(p.get("extract") or "").split()), str(p.get("description") or "")
                if text and _same(p["title"], name) and _MUSIC.search(short or text[:200]):
                    return {"text": text[:900], "short": short, "url": p.get("fullurl", "")}
    return None
