import pytest

from player import quality
from test_ui import win, music  # noqa: F401


@pytest.mark.parametrize("stream, want", [
    ({"name": "Torrentio\n4k DV", "title": "Film.2160p.WEB"}, "4K"),
    ({"title": "Film 4K remaster 1080p BluRay"}, "1080p"),
    ({"behaviorHints": {"filename": "Show.S01E01.720p.mkv"}}, "720p"),
    ({"name": "Source UHD"}, "4K"),
    ({"title": "Film.480p.DVDRip"}, "SD"),
    ({"title": "Film.HDRip.DTS-HD"}, "Other"),
])
def test_resolution(stream, want):
    assert quality.resolution(stream) == want


def test_wanted_size_else_everything():
    rows = [("a", {"title": "x 1080p"}), ("a", {"title": "x 720p"})]
    assert quality.preferred(rows, "720p") == rows[1:]
    assert quality.preferred(rows, "4K") == rows and quality.preferred(rows, "all") == rows


def test_within_a_size_the_most_shared_comes_first():
    rows = [("a", {"title": "x 1080p\n👤 3 💾 2 GB"}), ("a", {"title": "y 1080p"}), ("a", {"title": "z 1080p\n👤 158 💾 7 GB"}),
            ("a", {"title": "w 720p\n👤 900"})]
    assert [quality.seeders(s) for _, s in rows] == [3, -1, 158, 900]
    assert quality.preferred(rows, "1080p") == [rows[2], rows[0], rows[1]]
    assert quality.preferred(rows, "all") == rows


def test_switching_quality_keeps_the_place_in_the_sources(win, monkeypatch):  # noqa: F811
    page = win.pages["streaming"]
    sources = [("A", {"url": "https://x/720.mkv", "title": "720p"}), ("A", {"url": "https://x/1080.mkv", "title": "1080p"}),
               ("A", {"infoHash": "a" * 40, "title": "2160p"})]
    assert page._choose(sources, "all") == 0 and page._choose(sources, "1080p") == 1 and page._choose(sources, "4K") == 2
    started = []
    monkeypatch.setattr(page, "start", started.append)
    info = {"url": "old", "torrent": True, "torrent_file": "f", "ident": "tt1", "subtitles": ["s"], "sources": sources, "source": 0}
    page.switch_source(info, 1)
    assert started == [{"url": "https://x/1080.mkv", "ident": "tt1", "subtitles": [], "sources": sources, "source": 1}]


def test_many_subtitles_do_not_fill_the_menu(win):  # noqa: F811
    from player.ui.playing import MENU_TRACKS, tracks_menu
    c = win.control
    c.tracks = [{"id": 1, "type": "video"}] + [{"id": n, "type": "sub", "lang": "eng" if n < 3 else "fre"} for n in range(1, 43)]
    c.active, c.sid = True, 7
    texts = [a.text() for a in tracks_menu(win).actions()]
    assert "All subtitles (42)…" in texts and len(texts) < MENU_TRACKS + 12
    assert sum(t.startswith("English") for t in texts) == 2 and sum(t.startswith("French") for t in texts) == 1
    c.active = False
