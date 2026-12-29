"""Streams that misbehave: cut off, silent for a while, dead. The player has to say so and to go on when it can."""

import io
import re
import threading
import time
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from conftest import wait
from test_ui import music, win  # noqa: F401

RATE = 96000                    # two bytes each, two channels: 384,000 bytes are a second
BAD = 384000 * 8


@pytest.fixture
def server():
    """Two minutes of silence. After eight seconds there is a bad place. mode: ok; cut, the line drops there
    but goes on when asked again; dead, nothing comes from there on; stall, nothing comes until go."""
    f = io.BytesIO()
    with wave.open(f, "wb") as w:
        w.setnchannels(2), w.setsampwidth(2), w.setframerate(RATE)
        w.writeframes(bytes(RATE * 4 * 120))
    data = f.getvalue()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            s = self.server
            s.asked += 1
            at = int((re.match(r"bytes=(\d+)", self.headers.get("Range", "")) or [0, 0])[1])
            tail = at > len(data) - 1000                            # players look at the end first
            if s.mode == "dead" and BAD - 400000 < at and not tail:
                return self.send_error(503)
            self.send_response(206 if "Range" in self.headers else 200)
            self.send_header("Content-Type", "audio/wav")
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(len(data) - at))
            if "Range" in self.headers:
                self.send_header("Content-Range", f"bytes {at}-{len(data) - 1}/{len(data)}")
            self.end_headers()
            try:
                if s.mode != "ok" and at < BAD:
                    self.wfile.write(data[at:BAD])
                    self.wfile.flush()
                    if s.mode != "stall":
                        self.close_connection = True
                        return
                    s.go.wait(30)
                    at = BAD
                self.wfile.write(data[at:])
            except OSError:
                pass

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    httpd.daemon_threads = True
    httpd.mode, httpd.asked, httpd.go = "ok", 0, threading.Event()
    httpd.url = f"http://127.0.0.1:{httpd.server_port}/film.wav"
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield httpd
    httpd.go.set()
    httpd.shutdown()


def play(win, server):  # noqa: F811
    win.pages["streaming"].start({"id": "x", "kind": "movie", "name": "Film", "title": "Film", "subtitles": [], "ident": "x", "index": -1,
                                  "episodes": [], "sources": [], "source": 0, "meta": {}, "url": server.url})


def test_a_dropped_connection_is_taken_up_again(win, server):  # noqa: F811
    server.mode = "cut"
    play(win, server)
    assert wait(lambda: win.control.time > 9, 20)                  # eight seconds were all it had
    assert server.asked > 1 and win.control.active and not win.opening


def test_a_dead_source_is_said_and_play_opens_it_again(win, server):  # noqa: F811
    server.mode = "dead"
    play(win, server)
    assert wait(lambda: win.control.time > 1, 10)
    assert wait(lambda: win.control.retries == 1 and win.control.tracks and win.loading_text(), 25)   # never still without a word
    assert "Trying again (1 of 2)" in win.loading_text()
    assert wait(lambda: win.opening and win.opening["error"], 40)
    page = win.pages["playing"]
    page.loading.refresh()
    assert not win.control.active and page.loading.again.isVisibleTo(page.loading)
    server.mode = "ok"
    win.bar.play.click()                                            # the same as Try again
    assert wait(lambda: win.control.active and win.control.duration > 100 and win.control.time > 0.3, 10) and not win.opening
    win.control.stop()
    win.control.toggle()                                            # Play after Stop
    assert wait(lambda: win.control.active and not win.control.paused and win.control.time > 0.3, 10)


def test_play_while_waiting_does_not_pause(win, server):  # noqa: F811
    c = win.control
    server.mode = "stall"
    play(win, server)
    assert wait(lambda: c.buffering is not None and c.time > 5, 20)
    assert "Loading" in win.loading_text()
    c.toggle()                                                      # what one does when it hangs
    assert not c.paused
    server.go.set()
    assert wait(lambda: c.buffering is None and c.time > 9, 15)
    c.toggle()
    assert wait(lambda: c.paused)
    at = c.time
    c.toggle()
    assert wait(lambda: not c.paused and c.time > at + 0.3)


def test_the_loading_page_of_a_torrent(win):  # noqa: F811
    info = {"id": "x", "kind": "movie", "name": "Film", "title": "Film", "subtitles": [], "ident": "x", "index": -1, "episodes": [], "sources": [],
            "source": 0, "meta": {}, "torrent": True}
    win.open_stream({"name": "Film", "note": "Looking for people who have it…", "info": info, "error": ""})
    page = win.pages["playing"].loading
    page.refresh()
    assert page.what.text().startswith("Looking for") and page.isVisible()
    win.control.queue.replace(["song.mp3"], 0)
    win.bar.play.click()                                            # Play is about the stream, not the song from before
    assert not win.control.active and win.opening
    assert isinstance(win.pages["streaming"].torrent_facts(), str)
    win.close_opening()
    assert win.stack.currentWidget() is win.pages["streaming"]
