"""A stream from a made-up add-on on this PC: the player takes over, episodes follow, subtitles arrive."""

import json
import shutil
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

import pytest

from conftest import CLIPS, wait
from player.library import Library


class Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *_):
        pass


@pytest.fixture
def server(tmp_path):
    web = tmp_path / "web"
    web.mkdir()
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), partial(Quiet, directory=str(web)))
    base = f"http://127.0.0.1:{httpd.server_port}"

    def put(path, value):
        f = web / path
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(value), encoding="utf-8")

    shutil.copy(CLIPS / "clip.mkv", web / "one.mkv")
    shutil.copy(CLIPS / "clip.mkv", web / "two.mkv")
    shutil.copy(CLIPS / "clip.en.srt", web / "en.srt")
    put("manifest.json", {"id": "test", "name": "Test", "types": ["series"], "resources": ["meta", "stream", "subtitles"],
                          "catalogs": [{"type": "series", "id": "all"}]})
    put("catalog/series/all.json", {"metas": [{"id": "tt1", "type": "series", "name": "Show"}]})
    put("meta/series/tt1.json", {"meta": {"id": "tt1", "type": "series", "name": "Show", "videos": [
        {"id": "e1", "season": 1, "episode": 1, "title": "First"}, {"id": "e2", "season": 1, "episode": 2, "title": "Second"}]}})
    for ident, clip in (("e1", "one"), ("e2", "two")):
        put(f"stream/series/{ident}.json", {"streams": [{"infoHash": "0"}, {"url": f"{base}/{clip}.mkv"}]})
        put(f"subtitles/series/{ident}.json", {"subtitles": [{"lang": "eng", "url": f"{base}/en.srt"}]})
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield base
    httpd.shutdown()


def test_stream_opens_the_player_and_steps_through_episodes(app, tmp_path, server):
    from player.ui import theme
    from player.ui.playing import fetch_subtitles
    from player.ui.window import Window
    lib = Library(tmp_path / "s.db")
    lib.set("folders", [])
    lib.set("media_keys", False)
    lib.set("addon_urls", [server + "/manifest.json"])
    theme.apply(app, "Black")
    win = Window(lib, vo="null", ao="null", gpu_context="auto")
    try:
        win.show()
        page, player, c = win.pages["streaming"], win.pages["playing"], win.control
        win.go("streaming")
        page.go("series")
        assert wait(lambda: page.posters.rows, 10)
        page.open(page.posters.rows[0])
        assert wait(lambda: page.videos, 10)
        page.find_streams("e1")
        assert wait(lambda: page.streams.count() == 2, 10)
        page.play_stream(page.streams.item(1))
        assert win.stack.currentWidget() is player
        assert wait(lambda: c.video, 10)
        assert player.stack.currentWidget() is player.screen
        assert player.episodes.count() == 2 and player.episodes.currentIndex() == 0
        assert win.current().title == "Show  ·  S01E01  ·  First"

        assert wait(lambda: win.stream["subtitles"], 10)
        before = len(c.tracks_of("sub"))
        fetch_subtitles(win, win.stream["subtitles"][0]["url"])
        assert wait(lambda: len(c.tracks_of("sub")) > before, 10)

        page.toggle_kept()
        assert [m["id"] for m in page.kept()] == ["tt1"]
        page.note_progress(win.stream, 4.0, 8.0)
        page.go("mylist")
        assert page.posters.rows and page.progress_text("tt1") == "S01E01  ·  50%"
        c.stop()
        page.play_list()
        assert wait(lambda: c.path == server + "/one.mkv" and c.video, 10) and win.stream["from_list"]

        win.step(1)
        assert wait(lambda: c.path == server + "/two.mkv" and c.video, 10)
        assert player.episodes.currentIndex() == 1
        win.step(-1)
        assert wait(lambda: c.path == server + "/one.mkv" and c.video, 10)
        assert wait(lambda: c.path == server + "/two.mkv", 30)       # the end of an episode leads to the next
    finally:
        win.close()


def test_addons_can_be_seen_and_removed(app, tmp_path, server, monkeypatch):
    from PySide6.QtWidgets import QLabel, QMessageBox, QPushButton
    from player.ui import theme
    from player.ui.window import Window
    lib = Library(tmp_path / "a.db")
    lib.set("folders", [])
    lib.set("media_keys", False)
    theme.apply(app, "Black")
    win = Window(lib, vo="null", ao="null", gpu_context="auto")
    try:
        win.show()
        page = win.pages["streaming"]
        win.go("streaming")
        page.go("addons")
        page.install(server + "/manifest.json")
        assert wait(lambda: page.installed, 10)
        shown = lambda: [w.text() for w in page.addon_scroll.findChildren(QLabel) if not w.isHidden()]
        assert wait(lambda: any(t.startswith("Test ") for t in shown()) and "Installed (1)" in shown(), 5), shown()
        monkeypatch.setattr(QMessageBox, "question", lambda *a: QMessageBox.StandardButton.Yes)
        remove = [b for b in page.addon_scroll.findChildren(QPushButton) if b.text().strip() == "Remove"]
        assert len(remove) == 1
        remove[0].click()
        assert wait(lambda: not page.installed, 10) and lib.get("addon_urls") == []
    finally:
        win.close()


def test_lists_go_on_and_addons_get_their_section(app, tmp_path, server):
    """A list comes in pages; an add-on with its own kind of titles has its own tab and stays out of Movies."""
    from PySide6.QtWidgets import QPushButton
    from player.ui import theme
    from player.ui.window import Window
    web = tmp_path / "web"

    def put(path, value):
        f = web / path
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(value), encoding="utf-8")

    def titles(kind, first, n=50):
        return {"metas": [{"id": f"doc:{i}", "type": kind, "name": f"Title {i}"} for i in range(first, first + n)]}
    put("docs/manifest.json", {"id": "docs", "name": "Docs", "types": ["documentary"], "idPrefixes": ["doc:"], "resources": ["catalog", "meta", "stream"],
                               "catalogs": [{"type": "documentary", "id": "top", "name": "Top", "extra": [{"name": "skip"}]},
                                            {"type": "movie", "id": "m", "name": "Top"}]})
    put("docs/catalog/documentary/top.json", titles("documentary", 0))
    put("docs/catalog/documentary/top/skip=50.json", titles("documentary", 50))
    put("docs/catalog/documentary/top/skip=100.json", titles("documentary", 100, 20))
    put("docs/catalog/movie/m.json", titles("movie", 500, 3))
    put("docs/meta/documentary/doc:1.json".replace(":", "%3A"), {})
    put("docs/stream/documentary/x.json", {"streams": []})
    lib = Library(tmp_path / "d.db")
    lib.set("folders", [])
    lib.set("media_keys", False)
    lib.set("addon_urls", [server + "/manifest.json", server + "/docs/manifest.json"])
    theme.apply(app, "Black")
    win = Window(lib, vo="null", ao="null", gpu_context="auto")
    try:
        win.show()
        page = win.pages["streaming"]
        win.go("streaming")
        assert wait(lambda: page.loaded, 10)
        key = "addon:" + server + "/docs/manifest.json"
        assert key in page.tabs and page.own_row.isVisible()
        assert not page.posters.rows and page.catalog.count() == 0            # Movies: nothing of the add-on's own kind
        page.go(key)
        assert [page.catalog.itemText(i) for i in range(2)] == ["Top  ·  Documentary", "Top  ·  Movies"]
        assert wait(lambda: len(page.posters.rows) >= 50, 10)
        for _ in range(3):
            page.grid.verticalScrollBar().setValue(page.grid.verticalScrollBar().maximum())
            wait(lambda: not page.fetching, 5)
        assert wait(lambda: len(page.posters.rows) == 120, 10) and "more" not in page.status.text()
        assert len({m["id"] for m in page.posters.rows}) == 120 and page.posters.rows[0]["_addon"].endswith("/docs/manifest.json")
        meta = page.posters.rows[3]
        page._card_buttons(meta)[1][2]()                                      # the star on the card
        assert page.is_kept(meta) and lib.get("my_list")[0]["_addon"] == meta["_addon"]
        page.go("mylist")
        assert [m["id"] for m in page.posters.rows] == [meta["id"]]
        page.toggle_kept(meta)
        assert not page.kept()
        page.go("addons")
        assert any(b.text() == "Open" for b in page.addon_scroll.findChildren(QPushButton))
    finally:
        win.close()


def test_an_addon_that_only_finds_sources_has_its_tab(app, tmp_path, server):
    from player.ui import theme
    from player.ui.window import Window
    web = tmp_path / "web"
    urls = [server + "/manifest.json"]
    for n in range(8):
        (web / f"f{n}/stream/series").mkdir(parents=True)
        (web / f"f{n}/manifest.json").write_text(json.dumps({"id": f"f{n}", "name": f"Finder {n}", "types": ["series"], "resources": ["stream"]}))
        (web / f"f{n}/stream/series/e1.json").write_text(json.dumps({"streams": [{"url": f"{server}/two.mkv?{n}"}]}))
        urls.append(f"{server}/f{n}/manifest.json")
    (web / "subs").mkdir()
    (web / "subs/manifest.json").write_text(json.dumps({"id": "subs", "name": "Subs", "resources": ["subtitles"]}))
    lib = Library(tmp_path / "f.db")
    lib.set("folders", [])
    lib.set("media_keys", False)
    lib.set("addon_urls", urls[:-1] + [server + "/subs/manifest.json"])
    theme.apply(app, "Black")
    win = Window(lib, vo="null", ao="null", gpu_context="auto")
    try:
        win.show()
        page = win.pages["streaming"]
        win.go("streaming")
        assert wait(lambda: page.loaded, 10)
        page.go("addons")
        page.install(urls[-1])                                          # a new one is there at once, beside the others
        key = "addon:" + urls[-1]
        assert wait(lambda: key in page.tabs, 10)
        assert wait(lambda: all(page.tabs["addon:" + u].isVisible() for u in urls), 2) and not any("subs" in k for k in page.tabs)
        page.tabs[key].click()
        assert wait(lambda: [m["name"] for m in page.posters.rows] == ["Show"], 10)
        page.open(page.posters.rows[0])
        assert wait(lambda: page.videos, 10)
        page.find_streams("e1")
        assert wait(lambda: not page.waiting, 10)
        assert page.provider.currentText() == "Finder 7" and page.streams.count() == 1
        page.provider.setCurrentIndex(0)                                # and the others are one click away
        page._fill_streams()
        assert page.streams.count() == 10
        page.go_back()
        page.play_entry(page.posters.rows[0])
        assert wait(lambda: win.control.path == server + "/two.mkv?7", 10)
    finally:
        win.close()


def test_anime_lists_go_on_and_posters_grow(app, tmp_path, server):
    """Kitsu's first list is short and has no genres: the popular one is shown first. Its tab, and its place among the sources."""
    from PySide6.QtCore import Qt
    from player.ui import theme
    from player.ui.window import Window
    web = tmp_path / "web"

    def put(path, value):
        f = web / path
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(value), encoding="utf-8")

    def titles(first, n=20):
        return {"metas": [{"id": f"kitsu-{i}", "type": "series", "name": f"Anime {i}"} for i in range(first, first + n)]}
    more = [{"name": "genre", "options": ["Action"]}, {"name": "skip"}]
    put("kitsu/manifest.json", {"id": "community.anime.kitsu", "name": "Anime Kitsu", "types": ["anime", "series"], "idPrefixes": ["kitsu"],
                                "resources": ["catalog", "meta"], "catalogs": [
                                    {"type": "anime", "id": "trending", "name": "Trending"},
                                    {"type": "anime", "id": "airing", "name": "Airing", "extra": more},
                                    {"type": "anime", "id": "popular", "name": "Most Popular", "extra": more}]})
    for n in range(4):
        put("kitsu/catalog/anime/popular" + (f"/skip={20 * n}" if n else "") + ".json", titles(20 * n))
    put("kitsu/meta/series/kitsu-0.json", {"meta": {"id": "kitsu-0", "type": "series", "name": "Anime 0", "videos": [
        {"id": "kitsu-e1", "season": 1, "episode": 1}, {"id": "kitsu-e2", "season": 1, "episode": 2}]}})
    for n in (1, 2):
        put(f"f{n}/manifest.json", {"id": f"f{n}", "name": f"Finder {n}", "types": ["series"], "resources": ["stream"]})
        put(f"f{n}/stream/series/kitsu-e1.json", {"streams": [{"url": f"{server}/two.mkv?{n}"}]})
    lib = Library(tmp_path / "k.db")
    lib.set("folders", [])
    lib.set("media_keys", False)
    lib.set("addon_urls", [f"{server}/{x}/manifest.json" for x in ("kitsu", "f1", "f2")])
    theme.apply(app, "Black")
    win = Window(lib, vo="null", ao="null", gpu_context="auto")
    try:
        win.show()
        page = win.pages["streaming"]
        win.go("streaming")
        assert wait(lambda: page.loaded, 10)
        for section in ("anime", f"addon:{server}/kitsu/manifest.json"):
            page.go(section)
            assert page.catalog.currentText() == "Most Popular" and page.genre.isVisible() and page.genre.count() == 2
            assert wait(lambda: page.posters.rows and not page.fetching, 10)
            for _ in range(5):
                page.grid.verticalScrollBar().setValue(page.grid.verticalScrollBar().maximum())
                wait(lambda: not page.fetching, 5)
            assert wait(lambda: len(page.posters.rows) == 80, 10)

        usual = page.grid.visualRect(page.posters.index(0)).size()
        for _ in range(9):
            assert win.key(Qt.Key.Key_Plus, Qt.KeyboardModifier.ControlModifier)
        assert lib.get("stream_card") == 200 and not page.bigger.isEnabled()
        assert page.grid.visualRect(page.posters.index(0)).width() > 1.8 * usual.width()
        page.grid.grab()                                                # painted without trouble
        page.smaller.click()
        assert lib.get("stream_card") == 175
        win.key(Qt.Key.Key_0, Qt.KeyboardModifier.ControlModifier)
        assert page.grid.visualRect(page.posters.index(0)).size() == usual

        page.open(page.posters.rows[0])
        assert wait(lambda: page.videos, 10)
        page.find_streams("kitsu-e1")
        assert wait(lambda: not page.waiting, 10)
        names = [page.provider.itemText(n) for n in range(page.provider.count())]
        assert names == ["All add-ons", "Finder 1", "Finder 2", "Anime Kitsu: no sources"]
        assert not page.provider.model().item(3).isEnabled()
        page.back.click()
        page.open(page.posters.rows[0])                                 # nothing of the last title's sources stays
        assert wait(lambda: page.episode_box.isVisible(), 10)
        assert not page.quality_row.isVisible() and not page.provider.isVisible()
    finally:
        win.close()
