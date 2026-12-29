"""Native BitTorrent buffering and a loopback HTTP reader for libmpv."""

import ctypes
import mimetypes
import re
import select
import shutil
import socket
import threading
import time
from ctypes import wintypes
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlencode, urlsplit

from .config import DATA
from .media import VIDEO

try:
    import libtorrent as lt
except ImportError:                             # source app can still run without the optional torrent build
    lt = None

AHEAD = 48 * 1024 * 1024        # asked for in order, in front of the place being read
TAIL = 4 * 1024 * 1024          # mkv and mp4 keep their seek index at the end: fetched with the start
# Many add-on results name no tracker; with these a torrent finds peers in seconds instead of waiting on the DHT.
TRACKERS = ("udp://tracker.opentrackr.org:1337/announce", "udp://open.demonii.com:1337/announce",
            "udp://open.stealth.si:80/announce", "udp://tracker.torrent.eu.org:451/announce",
            "udp://exodus.desync.com:6969/announce")


@dataclass(frozen=True)
class TorrentFile:
    index: int
    path: str
    size: int

    @property
    def video(self):
        return Path(self.path).suffix.casefold() in VIDEO

    @property
    def display(self):
        return f"{self.path}  ·  {self.size / (1024 ** 3):.2f} GB" if self.size >= 1024 ** 3 else \
            f"{self.path}  ·  {self.size / (1024 ** 2):.0f} MB"


@dataclass(frozen=True)
class TorrentOffer:
    key: str
    name: str
    files: tuple[TorrentFile, ...]


@dataclass
class _Torrent:
    handle: object
    info: object
    root: Path
    files: tuple[TorrentFile, ...]


def make_room(root, limit):
    """Delete what was streamed longest ago until the rest is within the limit. Only folders named by an info hash, which
    is how this backend names its own; anything else in there is left alone."""
    kept = []
    for folder in root.iterdir():
        if folder.is_dir() and not folder.is_symlink() and re.fullmatch(r"[a-z0-9]{32,40}", folder.name):
            files = [f.stat() for f in folder.rglob("*") if f.is_file()]
            kept.append((max((s.st_mtime for s in files), default=0), on_drive(folder), folder))
    total = sum(size for _, size, _ in kept)
    for _, size, folder in sorted(kept, key=lambda k: k[0]):
        if total <= limit:
            break
        shutil.rmtree(folder, ignore_errors=True)
        total -= size


def on_drive(folder):
    """What the files really take: a torrent's files are sparse, with room set aside for parts never fetched."""
    size = ctypes.windll.kernel32.GetCompressedFileSizeW
    size.restype = wintypes.DWORD
    total = 0
    for f in folder.rglob("*"):
        if f.is_file():
            high = wintypes.DWORD()
            total += size(str(f), ctypes.byref(high)) + (high.value << 32)
    return total


class _LocalServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


class TorrentBackend:
    """Resolve an add-on torrent result and expose one selected file as a local byte-range URL."""

    def __init__(self, folder=None, limit_gb=0):
        if lt is None:
            raise RuntimeError("Native torrent support is missing from this build")
        self.root = Path(folder or DATA / "torrents")
        self.root.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        if limit_gb:
            make_room(self.root, limit_gb * 1024 ** 3)      # before the session opens any of them
        self.torrents = {}
        self.current = self.opening = None
        self.saving = {}                # info hash -> [{"index": file}]: downloads, which go on whatever is watched
        self.closed = False
        self.session = lt.session({
            "listen_interfaces": "0.0.0.0:0",
            "enable_dht": True,
            "enable_lsd": True,
            "enable_upnp": False,
            "enable_natpmp": False,
            "user_agent": "Sablja Player",
            "alert_mask": lt.alert.category_t.storage_notification,
            # start quickly: ask every tracker at once, connect to many peers, give up early on slow ones
            "announce_to_all_trackers": True,
            "announce_to_all_tiers": True,
            "connection_speed": 100,
            "torrent_connect_boost": 100,
            "peer_connect_timeout": 7,
            "request_timeout": 10,
            "strict_end_game_mode": False,
            # Until a file is chosen nothing is wanted, and complete peers would be sent away and not met again for a minute
            "close_redundant_connections": False,
        })
        self.facts = {}                 # about the torrent in use: peers, seeds, rate (bytes a second), done (0-1)
        self.lonely = self.asked = time.monotonic()
        self.reads = {}                 # (info hash, piece) -> [[event, bytes]]: who waits for a piece on its way out of libtorrent
        self.alerts = threading.Thread(target=self._alerts, name="sablja-torrent-alerts", daemon=True)
        self.alerts.start()
        backend = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *_):
                pass

            def do_HEAD(self):
                backend._serve(self, head=True)

            def do_GET(self):
                backend._serve(self, head=False)

        self.server = _LocalServer(("127.0.0.1", 0), Handler)
        self.server_thread = threading.Thread(target=self.server.serve_forever, name="sablja-torrent-http", daemon=True)
        self.server_thread.start()

    @staticmethod
    def _magnet(stream):
        external = stream.get("externalUrl") or ""
        if isinstance(external, str) and external.casefold().startswith("magnet:"):
            return external
        url = stream.get("url") or ""
        if isinstance(url, str) and url.casefold().startswith("magnet:"):
            return url
        infohash = str(stream.get("infoHash") or "").strip()
        if not re.fullmatch(r"[a-fA-F0-9]{40}|[a-zA-Z2-7]{32}", infohash):
            raise ValueError("The add-on did not provide a valid torrent info hash or magnet link")
        params = [("xt", "urn:btih:" + infohash), ("dn", str(stream.get("title") or stream.get("name") or "Sablja stream"))]
        for source in stream.get("sources") or []:
            if isinstance(source, str) and source.startswith("tracker:"):
                tracker = source[len("tracker:"):]
                if tracker.startswith(("udp://", "http://", "https://")):
                    params.append(("tr", tracker))
        return "magnet:?" + urlencode(params)

    @staticmethod
    def _key(stream, magnet):
        if stream.get("infoHash"):
            return str(stream["infoHash"]).casefold()
        for xt in parse_qs(urlsplit(magnet).query).get("xt", []):
            if xt.casefold().startswith("urn:btih:"):
                return xt[len("urn:btih:"):].casefold()
        return str(hash(magnet))

    def _get_torrent(self, stream):
        magnet = self._magnet(stream)
        key = self._key(stream, magnet)
        with self.lock:
            if key in self.torrents and self.torrents[key].handle.is_valid():
                item = self.torrents[key]
                item.handle.resume()
                return key, item
            params = lt.parse_magnet_uri(magnet)
            params.trackers = list(dict.fromkeys([*params.trackers, *TRACKERS]))
            # Only the chosen file is downloaded. Not auto-managed: libtorrent would resume a paused torrent by itself,
            # and everything watched earlier would go on taking the bandwidth.
            params.flags |= lt.torrent_flags.default_dont_download
            params.flags &= ~(lt.torrent_flags.auto_managed | lt.torrent_flags.paused)
            root = self.root / re.sub(r"[^a-zA-Z0-9_-]", "_", key)
            root.mkdir(parents=True, exist_ok=True)
            params.save_path = str(root)
            params.storage_mode = lt.storage_mode_t.storage_mode_sparse
            handle = self.session.add_torrent(params)
            self.torrents[key] = _Torrent(handle, None, root, ())
            return key, self.torrents[key]

    def prepare(self, stream, timeout=90, dropped=lambda: False, watch=True):
        """Fetch metadata and return torrent files while pieces begin buffering. dropped: tells that nobody waits any more."""
        key, item = self._get_torrent(stream)
        if watch:
            self.opening = key
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.closed or dropped():
                if watch and not self.closed and not (self.current and self.current[0] == key) and self.opening == key and key not in self.saving:
                    item.handle.pause()
                raise RuntimeError("Not wanted any more")
            try:
                status = item.handle.status()
                if status.has_metadata:
                    break
            except RuntimeError as e:
                raise RuntimeError(f"Torrent stopped: {e}") from e
            time.sleep(0.2)
        else:
            raise TimeoutError("Nobody who shares this torrent could be reached.")

        info = item.handle.get_torrent_info()
        storage = info.files()
        files = []
        for i in range(storage.num_files()):
            path = storage.file_path(i).replace("\\", "/")
            if storage.file_size(i) > 0:
                files.append(TorrentFile(i, path, storage.file_size(i)))
        item.info, item.files = info, tuple(files)
        name = info.name()
        return TorrentOffer(key, name, item.files)

    def stream_url(self, offer, index):
        item = self.torrents.get(offer.key)
        if item is None or item.info is None:
            raise RuntimeError("Torrent metadata expired. Choose the source again.")
        file = next((f for f in item.files if f.index == int(index)), None)
        if file is None or not file.video:
            raise ValueError("Choose a video file from this torrent")
        if self.current and self.current != (offer.key, file.index):
            self.pause_current()
        storage = item.info.files()
        self.current = (offer.key, file.index)
        if self.opening == offer.key:
            self.opening = None
        self._prioritize(offer.key, item)
        item.handle.set_sequential_download(True)
        item.handle.resume()
        item.handle.clear_piece_deadlines()
        offset, piece_size = storage.file_offset(file.index), item.info.piece_length()
        self._want(item, offset // piece_size, (offset + file.size - 1) // piece_size)
        for piece in range((offset + max(0, file.size - TAIL)) // piece_size, (offset + file.size - 1) // piece_size + 1):
            item.handle.set_piece_deadline(piece, 2000)
        path = quote(Path(file.path).name)
        return f"http://127.0.0.1:{self.server.server_port}/{offer.key}/{file.index}/{path}"

    def _prioritize(self, key, item):
        """Only what is watched and what is being saved is fetched, the first before the second."""
        with self.lock:
            wanted = [0] * item.info.files().num_files()
            for save in self.saving.get(key, ()):
                if save["index"] is not None:
                    wanted[save["index"]] = 4
            if self.current and self.current[0] == key:
                wanted[self.current[1]] = 7
            item.handle.prioritize_files(wanted)

    def save(self, stream, pick, begin, tell, dropped):
        """Copy a whole video out of a torrent while it arrives. pick(videos) chooses it; begin(suffix, size) opens the file;
        tell(bytes) hears how far it is, and raises to end it."""
        key = self._key(stream, self._magnet(stream))
        me = {"index": None}
        with self.lock:
            fresh = key not in self.torrents and not (self.root / re.sub(r"[^a-zA-Z0-9_-]", "_", key)).exists()
            self.saving.setdefault(key, []).append(me)
        try:
            offer = self.prepare(stream, dropped=dropped, watch=False)
            videos = [f for f in offer.files if f.video]
            if not videos:
                raise ValueError("There is no video in this torrent.")
            file, item = pick(videos), self.torrents[key]
            have = item.handle.file_progress()[file.index]
            if shutil.disk_usage(self.root).free < file.size - have + 50 * 1024 ** 2:
                raise OSError("Not enough room on the drive with the app's data, where a torrent is gathered first.")
            me["index"] = file.index
            self._prioritize(key, item)
            item.handle.set_sequential_download(True)
            item.handle.resume()
            offset, piece_size = item.info.files().file_offset(file.index), item.info.piece_length()
            at, stop = offset, offset + file.size
            with begin(Path(file.path).suffix.lower(), file.size) as out:
                target = Path(out.name).resolve()
                if target.drive == self.root.resolve().drive and shutil.disk_usage(self.root).free < 2 * file.size - have:
                    raise OSError("Not enough room: until it is complete, the video lies on this drive twice.")
                while at < stop:
                    data = self._piece(item, at // piece_size, None, dropped, timeout=float("inf"))
                    if data is None:
                        raise RuntimeError("Not wanted any more")
                    skip = at % piece_size
                    out.write(chunk := memoryview(data)[skip:skip + stop - at])
                    at += len(chunk)
                    tell(at - offset)
        finally:
            with self.lock:
                self.saving[key].remove(me)
                if not self.saving[key]:
                    del self.saving[key]
                self._let_go(key, fresh)

    def _let_go(self, key, fresh):
        """A download ended. fresh: the torrent was here only for it, and what it gathered would lie on the drive twice."""
        item = self.torrents.get(key)
        if self.closed or not item or not item.handle.is_valid():
            return
        if item.info:
            self._prioritize(key, item)
        if key in self.saving or key in (self.opening, self.current and self.current[0]):
            return
        if fresh:
            del self.torrents[key]
            self.session.remove_torrent(item.handle, lt.session.delete_files)
        else:
            item.handle.pause()

    @staticmethod
    def _range(handler, size):
        raw = handler.headers.get("Range")
        if not raw:
            return 0, max(0, size - 1), False
        match = re.fullmatch(r"bytes=(\d*)-(\d*)", raw.strip())
        if not match or not (match.group(1) or match.group(2)):
            raise ValueError("Unsupported byte range")
        if not match.group(1):
            length = int(match.group(2))
            start = max(0, size - length)
            end = size - 1
        else:
            start = int(match.group(1))
            end = int(match.group(2)) if match.group(2) else size - 1
        if start >= size or end < start:
            raise ValueError("Byte range is outside the file")
        return start, min(end, size - 1), True

    def _alerts(self):
        while not self.closed:
            self.session.wait_for_alert(200)
            if time.monotonic() - self.asked > 0.5:
                self.asked = time.monotonic()
                self._look()
            for alert in self.session.pop_alerts():
                if isinstance(alert, lt.read_piece_alert):
                    with self.lock:                         # taken out: kept here, a whole film would stay in memory
                        waiting = self.reads.pop((str(alert.handle.info_hash()), int(alert.piece)), ())
                    data = None if alert.error.value() or not waiting else bytes(alert.buffer)
                    for read in waiting:
                        read[1] = data
                        read[0].set()

    def _look(self):
        """How the torrent in use is doing. When nobody sends anything for a while, trackers and DHT are asked again."""
        with self.lock:
            key = self.current[0] if self.current else self.opening
            item = self.torrents.get(key)
        if not item:
            self.facts = {}
            return
        try:
            s = item.handle.status()
            self.facts = {"peers": s.num_peers, "seeds": s.num_seeds, "rate": s.download_payload_rate, "done": s.progress}
            now = time.monotonic()
            if s.num_peers or s.progress >= 1 or s.is_finished:
                self.lonely = now
            elif now - self.lonely > 12:
                self.lonely = now
                self._call(item)
        except RuntimeError:                                # it was just removed
            self.facts = {}

    @staticmethod
    def _call(item):
        item.handle.resume()
        item.handle.force_reannounce()
        item.handle.force_dht_announce()

    def kick(self):
        """The player waits for data: look for more people now."""
        item = self.torrents.get(self.current[0]) if self.current else None
        if item and item.handle.is_valid():
            self._call(item)

    def _want(self, item, piece, last):
        """This piece first, then the ones after it in playing order."""
        ahead = max(4, AHEAD // item.info.piece_length())
        for n, p in enumerate(range(piece, min(last, piece + ahead) + 1)):
            if not item.handle.have_piece(p):
                item.handle.set_piece_deadline(p, 500 + 250 * n)

    @staticmethod
    def _gone(connection):
        """Has the player dropped this request? It does so at every seek."""
        try:
            return bool(select.select([connection], [], [], 0)[0]) and not connection.recv(1, socket.MSG_PEEK)
        except OSError:
            return True

    def _piece(self, item, piece, last, gone, timeout=240):
        """The piece's bytes from libtorrent itself. Not read from the file: a piece counts as had before it is
        written there, and reading too early gives zeros, which the player shows as green blocks.
        gone() tells that nobody waits any more. last: the file's last piece, to ask for it and the next ones at once; None
        for a download, which takes them as they come."""
        key = (str(item.handle.info_hash()), piece)
        end, asked = time.monotonic() + timeout, 0.0 if last is not None else time.monotonic()
        read = None
        while time.monotonic() < end and not self.closed and not gone():
            if not item.handle.have_piece(piece):
                if last is None:
                    if time.monotonic() - asked > 60:       # nothing for a minute: look for more people
                        self._call(item)
                        asked = time.monotonic()
                    time.sleep(0.1)
                    continue
                if time.monotonic() - asked > 1:            # again and again: a seek elsewhere clears the deadlines
                    self._want(item, piece, last)
                    asked = time.monotonic()
                time.sleep(0.03)
                continue
            if read is None:
                read = [threading.Event(), None]
                with self.lock:
                    self.reads.setdefault(key, []).append(read)
                item.handle.read_piece(piece)
            if read[0].wait(0.2):
                if read[1] is not None:
                    return read[1]
                read = None                                 # a failed read is tried again
                time.sleep(0.2)
        return None

    def _serve(self, handler, head=False):
        pieces = handler.path.strip("/").split("/", 3)
        if len(pieces) < 3:
            return handler.send_error(404)
        key, raw_index = pieces[0], pieces[1]
        try:
            index = int(raw_index)
            item = self.torrents[key]
            file = next(f for f in item.files if f.index == index)
        except (KeyError, StopIteration, ValueError):
            return handler.send_error(404)
        size = file.size
        try:
            start, end, partial = self._range(handler, size)
        except ValueError:
            handler.send_response(416)
            handler.send_header("Content-Range", f"bytes */{size}")
            handler.send_header("Connection", "close")
            handler.end_headers()
            return
        length = end - start + 1
        offset = item.info.files().file_offset(index)
        piece_size = item.info.piece_length()
        at, stop = offset + start, offset + end + 1          # places in the torrent as a whole
        last = (offset + size - 1) // piece_size
        data, gone = None, lambda: self._gone(handler.connection)
        if not head:
            item.handle.clear_piece_deadlines()             # what was wanted before a seek can wait
            data = self._piece(item, at // piece_size, last, gone)
            if data is None:
                return handler.send_error(504, "Timed out waiting for torrent data")
        handler.send_response(206 if partial else 200)
        handler.send_header("Content-Type", mimetypes.guess_type(file.path)[0] or "application/octet-stream")
        handler.send_header("Content-Length", str(length))
        handler.send_header("Accept-Ranges", "bytes")
        if partial:
            handler.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        handler.send_header("Connection", "close")
        handler.end_headers()
        if head:
            return
        try:
            while data is not None:
                skip = at % piece_size
                chunk = memoryview(data)[skip:skip + stop - at]
                handler.wfile.write(chunk)
                at += len(chunk)
                if at >= stop or not chunk:
                    return
                self._want(item, at // piece_size, last)
                data = self._piece(item, at // piece_size, last, gone)
        except (BrokenPipeError, ConnectionError, OSError):
            return

    def pause_current(self):
        now, self.current = self.current, None
        item = self.torrents.get(now[0]) if now else None
        if item and item.handle.is_valid():
            if now[0] in self.saving and not self.closed:       # a download from it goes on
                item.handle.clear_piece_deadlines()
                self._prioritize(now[0], item)
            else:
                item.handle.pause()

    def close(self):
        self.closed = True
        self.pause_current()
        self.server.shutdown()
        self.server.server_close()
        self.alerts.join(1)
        self.session.pause()

