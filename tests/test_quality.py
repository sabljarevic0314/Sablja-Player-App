import threading

import pytest

from conftest import wait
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


def torrent(size, seeds, key):
    return "Torrentio", {"infoHash": key * 40, "name": f"Torrentio {size}", "title": f"Film {size} {key}\n👤 {seeds} 💾 2 GB"}


def film(sources):
    return {"id": "tt1", "kind": "movie", "name": "Film", "ident": "tt1", "episodes": [], "index": -1, "subtitles": [], "sources": sources, "source": 0}


class Backend:
    """Torrents by the first letter of their hash: those in dead have nobody."""
    facts = {}

    def __init__(self, dead):
        self.dead, self.asked = dead, []

    def prepare(self, stream, timeout=90, dropped=None):
        key = stream["infoHash"][0]
        self.asked.append((key, timeout))
        if key in self.dead:
            raise TimeoutError("Nobody who shares this torrent could be reached.")
        threading.Event().wait(0.1)
        raise RuntimeError("reached " + key)

    def close(self):
        pass

    pause_current = kick = close


def test_one_click_goes_past_dead_and_repeated_sources(win):  # noqa: F811
    page = win.pages["streaming"]
    page.torrent_backend = backend = Backend("abc")
    info = film([torrent("4K", 9, "a"), torrent("4K", 9, "a"), torrent("4K", 8, "a"), torrent("4K", 7, "b"), torrent("4K", 1, "c"), torrent("1080p", 50, "d")])
    page.open_torrent(info["sources"][0][1], info)
    loading = win.pages["playing"].loading
    assert wait(lambda: win.opening["error"])                       # without a click it stays and says so
    loading.refresh()
    assert loading.another.isVisibleTo(loading) and [k for k, _ in backend.asked] == ["a"]
    loading.another.click()
    assert wait(lambda: "reached d" in win.opening["error"])
    assert [k for k, _ in backend.asked] == ["a", "b", "c", "d"]    # the same torrent is not tried again under another name
    assert [t for _, t in backend.asked] == [90, 25, 25, 90]        # the last one gets all the time it needs
    loading.refresh()
    assert loading.which.text() == "Source 4 of 4  ·  1080p  ·  👤 50" and not loading.another.isVisibleTo(loading)


def test_few_seeders_are_hidden_and_not_tried(win):  # noqa: F811
    page, player = win.pages["streaming"], win.pages["playing"]
    info = film([torrent("4K", 1, "a"), torrent("4K", 2, "b"), torrent("1080p", 30, "c"), ("Direct", {"url": "https://x/1080.mkv", "title": "1080p"})])
    values = lambda: [r[1] for r in player._side_rows()[3]]
    win.streamed = lambda: info | {"url": "x"}
    assert values() == [1, 0, 2, 3] and page.next_source(info) == 1       # the most shared first
    player.side_seeders.setCurrentIndex(player.side_seeders.findData(10))
    player.side_seeders.activated.emit(0)
    assert win.lib.get("stream_seeders") == 10
    assert values() == [0, 2, 3]                                    # what plays stays, and what does not tell its seeders
    assert page.next_source(info) == 3 and page._choose(info["sources"], "4K") == 3
    assert page._choose(info["sources"][:2], "all") == 0            # better a weak one than none
    win.lib.set("stream_quality", "1080p")
    assert values() == [0, 2, 3] and player.side_size.currentText() == "1080p (2)"
    del win.streamed


def test_a_click_beside_a_running_stream_and_hunting_ends_when_it_plays(win):  # noqa: F811
    page = win.pages["streaming"]
    win.stream = win.last_stream = {**film([]), "url": "x", "hunting": True}
    win.opening = None
    win._watch()
    assert "hunting" not in win.stream
    win.stream = None
    assert page.source_text(film([])) == ""


def test_a_source_that_gets_better_is_left_in_peace(win, monkeypatch):  # noqa: F811
    from player.ui import streaming
    page, now = win.pages["streaming"], [1000.0]
    page.torrent_backend = backend = Backend("")
    info = film([torrent("4K", 9, "a"), torrent("4K", 8, "b")])
    win.open_stream({"name": "Film", "note": "Finding people…", "info": info, "error": ""})
    loading = win.pages["playing"].loading
    page.best = None
    with monkeypatch.context() as m:
        m.setattr(streaming.time, "monotonic", lambda: now[0])
        for step in range(8):                                       # 80 seconds: more people, then more speed
            backend.facts = {"peers": step, "rate": 0, "done": 0} if step < 4 else {"peers": 3, "rate": step * 100_000, "done": 0}
            loading.refresh()
            assert not loading.hint.text() and not loading.another.isVisibleTo(loading), step
            now[0] += 10
        now[0] += 20                                                # and then nothing gets better any more
        loading.refresh()
        assert "slow" in loading.hint.text() and loading.another.isVisibleTo(loading)
    win.close_opening()
