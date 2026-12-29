"""Films and episodes from Streaming saved as ordinary files (no UI here; ui/saving.py shows it)."""

import os
import re
import shutil
import threading
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import unquote, urlsplit
from urllib.request import Request

from . import addons
from .media import VIDEO

AT_ONCE = 2
TRIES = 6                       # a server that drops the line is asked again for the rest, unless nothing more comes
TYPES = {"video/x-matroska": ".mkv", "video/webm": ".webm", "video/x-msvideo": ".avi", "video/quicktime": ".mov", "video/mp2t": ".ts"}


class Dropped(Exception):
    """The user does not want it any more."""


class Download:
    def __init__(self, name, folder, work):
        self.name, self.folder, self.work = name, folder, work
        self.state = "waiting"          # waiting, running, done, failed, cancelled
        self.got = self.size = 0
        self.rate, self.error, self.path, self.part = 0.0, "", None, None
        self.stop = threading.Event()
        self.seen = []                  # (when, bytes) of the last seconds, for the rate

    @property
    def active(self):
        return self.state in ("waiting", "running")

    # ---- called by the work, on its own thread
    def open(self, suffix, size):
        """The size is known and it can begin: an open file that gets its real name only when it is complete."""
        os.makedirs(self.folder, exist_ok=True)
        if size and shutil.disk_usage(self.folder).free < size + 50 * 1024 ** 2:
            raise OSError(f"Not enough room in {self.folder}: {size / 1024 ** 3:.1f} GB are needed.")
        self.size = size
        self.path, self.part = free_name(self.folder, self.name, suffix)
        return open(self.part, "wb")

    def tell(self, got):
        if self.stop.is_set():
            raise Dropped
        self.got, now = got, time.monotonic()
        if not self.seen or now - self.seen[-1][0] > 0.5:
            self.seen = [x for x in self.seen if now - x[0] < 8] + [(now, got)]
            (t0, a), (t1, b) = self.seen[0], self.seen[-1]
            self.rate = max(0, b - a) / (t1 - t0) if t1 > t0 else 0.0

    def text(self):
        gb = lambda n: f"{n / 1e9:.2f} GB" if n >= 1e9 else f"{n / 1e6:.0f} MB"
        if self.state == "waiting":
            return "Waiting for the others"
        if self.state != "running":
            return {"done": f"Saved  ·  {gb(self.got)}", "cancelled": "Cancelled"}.get(self.state, self.error)
        if not self.part:
            return "Looking for the file…"
        rate = self.rate if self.seen and time.monotonic() - self.seen[-1][0] < 6 else 0
        out = [f"{gb(self.got)} of {gb(self.size)}" if self.size else gb(self.got), f"{rate / 1e6:.1f} MB/s" if rate else "waiting for data"]
        if rate and self.size:
            left = (self.size - self.got) / rate
            out.append(f"{left / 3600:.1f} hours left" if left > 5400 else f"{left / 60:.0f} minutes left" if left > 90 else "almost done")
        return "  ·  ".join(out)


class Downloads:
    """changed() is called from any thread when one begins or ends."""

    def __init__(self, changed):
        self.items, self.changed = [], changed
        self.turn, self.closed = threading.Semaphore(AT_ONCE), False

    @property
    def active(self):
        return [d for d in self.items if d.active]

    def add(self, name, folder, work):
        """work(download) saves it, through open() and tell()."""
        d = Download(safe_name(name), folder, work)
        self.items.append(d)
        self._start(d)
        return d

    def _start(self, d):
        d.thread = threading.Thread(target=self._run, args=(d,), name="sablja-download", daemon=True)
        d.thread.start()

    def again(self, d):
        if not d.active:
            i = self.items.index(d)
            self.items[i] = new = Download(d.name, d.folder, d.work)
            self._start(new)

    def remove(self, d):
        d.stop.set()
        if not d.active and d in self.items:
            self.items.remove(d)

    def _run(self, d):
        while not self.turn.acquire(timeout=0.2):
            if d.stop.is_set():
                d.state = "cancelled"
                return self.changed()
        try:
            if d.stop.is_set():
                raise Dropped
            d.state = "running"
            self.changed()
            d.work(d)
            if d.stop.is_set():
                raise Dropped
            os.replace(d.part, d.path)
            d.state = "done"
        except Exception as e:
            d.state, d.error = ("cancelled", "") if d.stop.is_set() or isinstance(e, Dropped) else ("failed", str(e) or type(e).__name__)
            self._tidy(d)
        finally:
            self.turn.release()
        self.changed()

    @staticmethod
    def _tidy(d):
        try:
            if d.part:
                os.remove(d.part)
        except OSError:
            pass

    def close(self):
        """Unfinished files are not left behind."""
        self.changed = lambda: None
        running = self.active
        for d in running:
            d.stop.set()
        end = time.monotonic() + 3
        for d in running:
            d.thread.join(max(0, end - time.monotonic()))


def safe_name(name):
    name = re.sub(r"\s*·\s*", " - ", str(name))
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', " ", name)
    name = re.sub(r"\s+", " ", name)[:150].strip(" .")
    return f"_{name}" if re.fullmatch(r"(?i)(con|prn|aux|nul|com\d|lpt\d)(\..*)?", name) else name or "Video"


def free_name(folder, name, suffix):
    """(the file, its name while it is not complete). Nothing that is there already is written over."""
    n = 1
    while True:
        path = Path(folder) / f"{name}{f' ({n})' if n > 1 else ''}{suffix}"
        part = Path(f"{path}.part")
        if not path.exists():
            try:
                open(part, "xb").close()
                return path, part
            except FileExistsError:
                pass
        n += 1


def from_url(url, headers=None, filename=""):
    """The work for a direct link."""
    def suffix_of(answer):
        for name in (filename, unquote(urlsplit(url).path), unquote(urlsplit(answer.url).path)):
            if (ext := os.path.splitext(str(name))[1].lower()) in VIDEO:
                return ext
        return TYPES.get(answer.headers.get_content_type(), ".mp4")

    def work(d):
        got, size, out, failed = 0, 0, None, 0
        try:
            while True:
                before = got
                try:
                    ask = {"User-Agent": addons.AGENT, **(headers or {})} | ({"Range": f"bytes={got}-"} if got else {})
                    with addons._open(Request(url, headers=ask), 20) as r:
                        length = int(r.headers.get("Content-Length") or 0)
                        if got and r.status != 206:                 # it cannot go on in the middle: from the start
                            got = 0
                            out.seek(0)
                            out.truncate()
                        chunk = r.read(512)
                        if out is None:
                            kind = r.headers.get_content_type()
                            if chunk.lstrip()[:7] == b"#EXTM3U" or "mpegurl" in kind or "dash+xml" in kind:
                                raise ValueError("This source is sent in small pieces and cannot be saved. Choose another one.")
                            if kind.startswith("text/") or kind == "application/json" or not chunk:
                                raise ValueError("This source did not send a video. Choose another one.")
                            size = length
                            out = d.open(suffix_of(r), size)
                        while chunk:
                            out.write(chunk)
                            got += len(chunk)
                            d.tell(got)
                            chunk = r.read1(1 << 18)      # what is there: Cancel must not wait for a slow line
                    if not size or got >= size:
                        break
                except HTTPError as e:
                    if e.code < 500 or failed >= TRIES:
                        raise OSError(f"The server answered with error {e.code}.") from e
                except (ValueError, Dropped):
                    raise
                except OSError as e:
                    if failed >= TRIES or out is None and failed >= 2 or getattr(e, "errno", None) == 28 or str(e).startswith("Not enough room"):
                        raise
                failed = failed + 1 if got <= before else 0
                if failed > TRIES:
                    raise OSError("The server stopped sending.")
                if d.stop.wait(min(8, failed + 0.5)):
                    raise Dropped
        finally:
            if out:
                out.close()
    return work
