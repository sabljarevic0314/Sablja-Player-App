"""Saving streams as files: from a server that misbehaves, and out of a real torrent shared on this PC."""

import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from conftest import CLIPS, wait
from player import downloads
from test_ui import music, win  # noqa: F401

FILM = (CLIPS / "clip.mkv").read_bytes()


@pytest.fixture
def server():
    """mode: ok; cut, every answer ends after a third; dead, nothing after the first third; slow; hls."""
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            s, at = self.server, int((re.match(r"bytes=(\d+)", self.headers.get("Range", "")) or [0, 0])[1])
            s.asked.append((at, self.headers.get("Referer")))
            data = b"#EXTM3U\n" if s.mode == "hls" else FILM
            if s.mode == "dead" and at:
                return self.send_error(503)
            self.send_response(206 if at else 200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(len(data) - at))
            self.end_headers()
            try:
                if s.mode in ("cut", "dead"):
                    self.wfile.write(data[at:at + len(FILM) // 3 + 1])
                    self.close_connection = True
                elif s.mode == "slow":
                    for i in range(at, len(data), 2000):
                        self.wfile.write(data[i:i + 2000])
                        time.sleep(0.2)
                else:
                    self.wfile.write(data[at:])
            except OSError:
                pass

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    httpd.daemon_threads = True
    httpd.mode, httpd.asked = "ok", []
    httpd.url = f"http://127.0.0.1:{httpd.server_port}/a%20film.mkv?key=1"
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield httpd
    httpd.shutdown()


def save(server, folder, name="Show  ·  S01E01  ·  Who: me?"):
    box = downloads.Downloads(lambda: None)
    d = box.add(name, str(folder), downloads.from_url(server.url, {"Referer": "https://x/"}))
    return box, d


def until(cond, seconds=20):
    end = time.monotonic() + seconds
    while not cond() and time.monotonic() < end:
        time.sleep(0.02)
    return cond()


def test_a_film_is_saved_whole_even_when_the_line_drops(server, tmp_path):
    server.mode = "cut"
    _, d = save(server, tmp_path)
    assert until(lambda: not d.active) and d.state == "done", d.error
    assert d.path.name == "Show - S01E01 - Who me.mkv" and d.path.read_bytes() == FILM
    assert len(server.asked) == 3 and server.asked[1][0] > 0 and server.asked[0][1] == "https://x/"
    server.mode = "ok"
    _, again = save(server, tmp_path)
    assert until(lambda: not again.active) and again.path.name == "Show - S01E01 - Who me (2).mkv"      # nothing is written over
    assert len(list(tmp_path.iterdir())) == 2


@pytest.mark.parametrize("mode, says", [("hls", "small pieces"), ("dead", "error 503")])
def test_what_cannot_be_saved_says_so_and_leaves_nothing(server, tmp_path, monkeypatch, mode, says):
    monkeypatch.setattr(downloads, "TRIES", 1)
    server.mode = mode
    _, d = save(server, tmp_path)
    assert until(lambda: not d.active) and d.state == "failed" and says in d.error
    assert not list(tmp_path.iterdir())


def test_cancel_and_close_leave_nothing(server, tmp_path):
    server.mode = "slow"
    box, d = save(server, tmp_path)
    more = [box.add(f"Film {n}", str(tmp_path), d.work) for n in range(2)]
    assert until(lambda: d.got > 0) and until(lambda: sum(x.state == "running" for x in box.items) == 2)
    assert sum(x.state == "waiting" for x in [d, *more]) == 1                                           # two at a time
    box.remove(d)
    assert until(lambda: d.state == "cancelled")
    box.close()
    assert not box.active and not list(tmp_path.iterdir())


def test_download_button_and_window(win, server, tmp_path, monkeypatch):  # noqa: F811
    from PySide6.QtWidgets import QFileDialog, QMessageBox, QPushButton
    asked = []
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a, **k: asked.append(1) or str(tmp_path / "Saved"))
    (tmp_path / "Saved").mkdir()
    page, player = win.pages["streaming"], win.pages["playing"]
    page.start({"id": "x", "kind": "movie", "name": "Film", "subtitles": [], "ident": "x", "index": -1, "episodes": [],
                "sources": [("A", {"url": server.url})], "source": 0, "url": server.url})
    assert wait(lambda: win.control.video, 10) and player.save.isVisible()
    server.mode = "slow"
    player.save.click()
    player.save.click()
    assert len(asked) == 1 and wait(lambda: len(win.saving.list.active) == 2)                           # the folder is asked for once
    page.saves.click()
    view = win.saving.view
    texts = lambda: [b.text().strip() for b in view.findChildren(QPushButton) if b.isVisible()]
    assert wait(lambda: texts().count("Cancel") == 2)
    page._show_saves()
    assert page.saves.text().startswith(" 2 downloads")
    monkeypatch.setattr(QMessageBox, "question", lambda *a: QMessageBox.StandardButton.No)
    win.close()
    assert win.isVisible() and not win.closed                                                           # closing asks first
    server.mode = "ok"
    first, second = win.saving.list.items
    win.saving.list.remove(second)
    assert wait(lambda: first.state == "done" and second.state == "cancelled", 30), (first.state, first.error)
    assert (tmp_path / "Saved" / "Film.mkv").read_bytes() == FILM
    assert wait(lambda: "Show in folder" in texts() and "Try again" in texts())
    view.close()


def test_out_of_a_torrent_while_another_file_of_it_plays(tmp_path, monkeypatch):
    lt = pytest.importorskip("libtorrent")
    from urllib.request import urlopen
    from player import torrent
    monkeypatch.setattr(torrent, "TRACKERS", ())
    quiet = {"enable_dht": False, "enable_lsd": False, "enable_upnp": False, "enable_natpmp": False}
    pack = tmp_path / "seed" / "Show"
    pack.mkdir(parents=True)
    (pack / "Show.S01E01.mkv").write_bytes(FILM)
    (pack / "Show.S01E02.mkv").write_bytes(FILM[::-1])
    (pack / "Show.S01E03.mkv").write_bytes(FILM * 2)
    store = lt.file_storage()
    lt.add_files(store, str(pack))
    made = lt.create_torrent(store, 16 * 1024)
    lt.set_piece_hashes(made, str(pack.parent))
    info = lt.torrent_info(made.generate())
    seed = lt.session({"listen_interfaces": "127.0.0.1:0", **quiet})
    p = lt.add_torrent_params()
    p.ti, p.save_path = info, str(pack.parent)
    seed.add_torrent(p)
    backend = torrent.TorrentBackend(folder=tmp_path / "cache")
    backend.session.apply_settings({**quiet, "listen_interfaces": "127.0.0.1:0"})
    stream = {"infoHash": str(info.info_hash())}

    def meet():
        while not backend.closed:
            for t in list(backend.torrents.values()):
                if t.handle.is_valid() and not t.handle.status().num_peers:
                    t.handle.connect_peer(("127.0.0.1", seed.listen_port()))
            time.sleep(0.2)
    threading.Thread(target=meet, daemon=True).start()
    box = downloads.Downloads(lambda: None)
    pick = lambda name: lambda videos: next(f for f in videos if name in f.path)
    job = lambda name: lambda d: backend.save(stream, pick(name), d.open, d.tell, d.stop.is_set)
    try:
        offer = backend.prepare(stream, timeout=30)
        url = backend.stream_url(offer, pick("E01")(offer.files).index)
        d = box.add("Two", str(tmp_path / "out"), job("E02"))
        assert urlopen(url, timeout=30).read() == FILM                          # watching goes on
        backend.pause_current()                                                 # and its end does not end the download
        assert until(lambda: not d.active, 40) and d.state == "done", (d.state, d.error)
        assert d.path.read_bytes() == FILM[::-1] and d.path.name == "Two.mkv"
        assert not backend.reads and not backend.saving                         # nothing stays in memory
        backend.opening = None
        assert until(lambda: not any((tmp_path / "cache").iterdir()))           # nobody watches or saves it any more: gone
        d = box.add("Three", str(tmp_path / "out"), job("E03"))
        assert until(lambda: not d.active, 40) and d.path.read_bytes() == FILM * 2, d.error
        assert until(lambda: not any((tmp_path / "cache").iterdir()))           # only for the download: not kept twice
    finally:
        box.close()
        backend.close()


def test_a_stream_is_not_a_download(tmp_path, monkeypatch):
    """A film is played to its end from a torrent: little of it is ever on the drive, a jump back works, nothing stays."""
    lt = pytest.importorskip("libtorrent")
    import os
    from urllib.request import Request, urlopen
    from player import torrent
    monkeypatch.setattr(torrent, "TRACKERS", ())
    monkeypatch.setattr(torrent, "TAIL", 512 * 1024)
    MB = 1024 * 1024
    quiet = {"enable_dht": False, "enable_lsd": False, "enable_upnp": False, "enable_natpmp": False}
    pack = tmp_path / "seed" / "Film"
    pack.mkdir(parents=True)
    film = os.urandom(120 * MB + 12345)
    (pack / "a.nfo").write_bytes(b"x" * 1000)           # so that the film does not begin with a piece
    (pack / "film.mkv").write_bytes(film)
    store = lt.file_storage()
    lt.add_files(store, str(pack))
    made = lt.create_torrent(store, 256 * 1024, lt.create_torrent.v1_only)
    lt.set_piece_hashes(made, str(pack.parent))
    info = lt.torrent_info(made.generate())
    seed = lt.session({"listen_interfaces": "127.0.0.1:0", **quiet})
    p = lt.add_torrent_params()
    p.ti, p.save_path = info, str(pack.parent)
    seed.add_torrent(p)
    cache = tmp_path / "cache"
    backend = torrent.TorrentBackend(folder=cache)
    backend.ahead, backend.margin, backend.behind, backend.spare = 8 * MB, 2 * MB, 2 * MB, 10 * MB
    backend.session.apply_settings({**quiet, "listen_interfaces": "127.0.0.1:0"})
    stream, kept = {"infoHash": str(info.info_hash())}, []
    add = backend._add

    def counted(*a):
        if len(a) > 3:
            kept.append(sum(a[3]))                      # pieces that stayed through a trim
        return add(*a)
    monkeypatch.setattr(backend, "_add", counted)
    look, refused = backend._look, []

    def watch_state():
        for t in list(backend.torrents.values()):
            try:
                if "checking" in str(t.handle.status().state) and kept:
                    refused.append(1)
            except RuntimeError:
                pass
        look()
    monkeypatch.setattr(backend, "_look", watch_state)

    def meet():
        while not backend.closed:
            for t in list(backend.torrents.values()):
                try:
                    if not t.handle.status().num_peers:
                        t.handle.connect_peer(("127.0.0.1", seed.listen_port()))
                except RuntimeError:
                    pass
            time.sleep(0.1)
    threading.Thread(target=meet, daemon=True).start()
    try:
        offer = backend.prepare(stream, timeout=30)
        url = backend.stream_url(offer, next(f.index for f in offer.files if f.video))
        time.sleep(3)
        paused = torrent.on_drive(cache)
        got, most = 0, 0
        with urlopen(url, timeout=60) as r:
            while data := r.read(MB):
                assert data == film[got:got + len(data)], got
                got += len(data)
                most = max(most, torrent.on_drive(cache))
                time.sleep(0.05)
        print(f"paused {paused / MB:.1f} MB, most {most / MB:.1f} MB of {len(film) / MB:.1f}, pieces kept {kept}")
        assert paused < 20 * MB                         # a paused player does not fetch the film
        assert got == len(film) and most < 45 * MB
        assert not refused                              # what stayed was taken as it is, the film not read through
        assert len(kept) > 2 and max(kept) > 0          # and what lay ahead was not fetched twice
        with urlopen(Request(url, headers={"Range": f"bytes={MB}-{3 * MB - 1}"}), timeout=60) as r:
            assert r.read() == film[MB:3 * MB]          # back to what was taken off the drive
        backend.pause_current()
        assert until(lambda: not any(cache.iterdir()))
    finally:
        backend.close()
    assert not any(cache.iterdir())
