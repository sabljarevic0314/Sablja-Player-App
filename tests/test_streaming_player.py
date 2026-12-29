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

        win.step(1)
        assert wait(lambda: c.path == server + "/two.mkv" and c.video, 10)
        assert player.episodes.currentIndex() == 1
        win.step(-1)
        assert wait(lambda: c.path == server + "/one.mkv" and c.video, 10)
        assert wait(lambda: c.path == server + "/two.mkv", 30)       # the end of an episode leads to the next
    finally:
        win.close()
