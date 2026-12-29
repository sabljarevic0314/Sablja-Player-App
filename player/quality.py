"""The picture size of an add-on's stream, read from the words it is described with (add-ons give no field for it)."""

import re

ORDER = ("4K", "1080p", "720p", "SD", "Other")
SEEDERS = (0, 2, 5, 10, 25, 50, 100)        # the choices for "at least so many"
_LINES = re.compile(r"(?<![a-z0-9])(2160|1440|1080|720|576|480|360)[pi](?![a-z0-9])", re.I)
_WORDS = (("4K", re.compile(r"(?<![a-z0-9])(4k|uhd)(?![a-z0-9])", re.I)), ("1080p", re.compile(r"(?<![a-z0-9])(fhd|full ?hd)(?![a-z0-9])", re.I)))
_SEEDERS = re.compile(r"(?:👤|\bseed(?:er)?s?\s*:)\s*(\d+)", re.I)


def resolution(stream):
    """One of ORDER. A stated number of lines counts for more than words like "4K remaster"."""
    text = " ".join(str(x or "") for x in (stream.get("name"), stream.get("title"), stream.get("description"),
                                           (stream.get("behaviorHints") or {}).get("filename")))
    if m := _LINES.search(text):
        lines = int(m.group(1))
        return "4K" if lines > 1440 else "1080p" if lines >= 1080 else "720p" if lines == 720 else "SD"
    return next((name for name, words in _WORDS if words.search(text)), "Other")


def seeders(stream):
    """How many share the torrent, as add-ons such as Torrentio and TorrentsDB write it ("👤 158"); -1 when not told."""
    text = " ".join(str(stream.get(k) or "") for k in ("title", "description"))
    m = _SEEDERS.search(text)
    return int(m.group(1)) if m else -1


def shared(stream, least):
    """Do enough people share it? A source that does not tell, such as a direct link, always passes."""
    return not 0 <= seeders(stream) < least


def same(stream):
    """What two entries have in common when they lead to the same thing: add-ons list one torrent many times."""
    return str(stream.get("infoHash") or stream.get("url") or stream.get("externalUrl") or "").casefold()


def preferred(rows, want):
    """The (add-on, stream) rows of the wanted size, the most shared first; all of them, in the add-ons' own order,
    when there are none, or no wish."""
    return sorted((r for r in rows if resolution(r[1]) == want), key=lambda r: -seeders(r[1])) or list(rows)
