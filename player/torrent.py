"""Native BitTorrent buffering and a loopback HTTP reader for libmpv."""

import ctypes
import hashlib
import mimetypes
import msvcrt
import os
import re
import select
import shutil
import socket
import threading
import time
from contextlib import suppress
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

AHEAD = 8 * 1024 * 1024         # asked for with a deadline, in front of the place being read
# Never 7, the top one: libtorrent takes those pieces from anywhere in the film, whatever it is told about their order.
WATCHED = 4
UNTIL_CHOSEN = 4 * 1024 * 1024      # bytes a second, before it is known which file is meant
WINDOW = 256 * 1024 * 1024      # fetched at most in front of that place: a stream is not a download
BEHIND = 64 * 1024 * 1024       # stays for a short jump back
SPARE = 512 * 1024 * 1024       # what else may gather (watched, or left by a jump) before it is taken off the drive
MARGIN = 32 * 1024 * 1024       # wanted beyond that, but only at a trickle: whoever wants nothing more is sent away by the others
TRICKLE = 16 * 1024             # bytes a second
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
    handle: object                  # another one after every trim
    info: object
    root: Path
    files: tuple[TorrentFile, ...]
    magnet: str
    busy: object                    # held while the handle is exchanged
    at: int = 0                     # the piece being played
    known: float = 0.0              # when its files became known
    window: tuple | None = None     # the pieces that may be fetched now: (first, last, first of the file's end, its last)


def clear_out(root, keep=()):
    """Delete what streams left behind. Only folders named by an info hash, which is how this backend names its own;
    anything else in there is left alone."""
    if root.is_dir():
        for folder in root.iterdir():
            if folder.name not in keep and re.fullmatch(r"[a-z0-9]{32,40}", folder.name) and folder.is_dir() and not folder.is_symlink():
                shutil.rmtree(folder, ignore_errors=True)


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


def open_alone(path):
    """The file, once nobody else has it open; OSError until then."""
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateFileW.restype = wintypes.HANDLE
    k.CreateFileW.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE)
    handle = k.CreateFileW(str(path), 0xC0000000, 0, None, 3, 0x80, None)      # read and write, shared with nobody, must exist
    if handle == wintypes.HANDLE(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    return os.fdopen(msvcrt.open_osfhandle(handle, os.O_RDWR | os.O_BINARY), "r+b")


def punch(f, start, end):
    """Give the drive back what lies between two places of a file, whose size stays."""
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.DeviceIoControl.argtypes = (wintypes.HANDLE, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD,
                                  wintypes.LPVOID, wintypes.LPVOID)
    handle, got = msvcrt.get_osfhandle(f.fileno()), wintypes.DWORD()
    where = (ctypes.c_longlong * 2)(start, end)
    for code, data, size in ((0x900C4, None, 0), (0x980C8, where, 16)):         # FSCTL_SET_SPARSE, FSCTL_SET_ZERO_DATA
        if not k.DeviceIoControl(handle, code, data, size, None, 0, ctypes.byref(got), None):
            raise ctypes.WinError(ctypes.get_last_error())


class _LocalServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


class TorrentBackend:
    """Resolve an add-on torrent result and expose one selected file as a local byte-range URL."""

    def __init__(self, folder=None):
        if lt is None:
            raise RuntimeError("Native torrent support is missing from this build")
        self.root = Path(folder or DATA / "torrents")
        self.root.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        clear_out(self.root)            # before the session opens any of them
        self.ahead, self.margin, self.behind, self.spare = WINDOW, MARGIN, BEHIND, SPARE
        self.going = {}                 # key -> event: torrents whose files are being deleted
        self.removed = {}               # info hash -> event: set when libtorrent has let go of it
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
            "min_reconnect_time": 10,
            "smooth_connects": False,
            "request_queue_time": 1,            # little is asked of each at a time: a slow one cannot hold up the first piece
            "enable_outgoing_utp": False,       # it stalls at times, also with the last blocks of a piece; see _look
            "close_redundant_connections": False,
        })
        self.facts = {}                 # about the torrent in use: peers, seeds, rate (bytes a second), done (0-1)
        self.lonely = self.asked = time.monotonic()
        self.reads = {}                 # (info hash, piece) -> [[event, bytes]]: who waits for a piece on its way out of libtorrent
        self.alerts = threading.Thread(target=self._alerts, name="sablja-torrent-alerts", daemon=True)
        self.alerts.start()
        self.keeper = threading.Thread(target=self._keep_small, name="sablja-torrent-keeper", daemon=True)
        self.keeper.start()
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

    def _get_torrent(self, stream, watch=False):
        magnet = self._magnet(stream)
        key = self._key(stream, magnet)
        with self.lock:
            if watch:
                if self.opening != key:
                    self.session.apply_settings({"enable_outgoing_utp": False})
                    self.lonely = time.monotonic()
                self.opening = key                          # from here on it is not tidied away
            going = self.going.get(key)
        if going:
            going.wait(15)
        with self.lock:
            if self.closed:
                raise RuntimeError("Not wanted any more")
            if key not in self.torrents:
                root = self.root / re.sub(r"[^a-zA-Z0-9_-]", "_", key)
                self.torrents[key] = _Torrent(self._add(magnet, root), None, root, (), magnet, threading.RLock())
                return key, self.torrents[key]
            item = self.torrents[key]
        with item.busy:
            item.handle.resume()
        return key, item

    def _add(self, magnet, root, info=None, have=None, peers=(), index=0, wanted=()):
        params = lt.parse_magnet_uri(magnet)
        params.trackers = list(dict.fromkeys([*params.trackers, *TRACKERS]))
        # From the first moment, or the first requests go to pieces anywhere in the film.
        params.flags |= lt.torrent_flags.sequential_download
        # Not auto-managed: libtorrent would resume a paused torrent by itself, and everything watched earlier would go on
        # taking the bandwidth.
        params.flags &= ~(lt.torrent_flags.auto_managed | lt.torrent_flags.paused)
        root.mkdir(parents=True, exist_ok=True)
        params.save_path = str(root)
        params.storage_mode = lt.storage_mode_t.storage_mode_sparse
        if info:
            params.ti = info
            params.peers = list(peers)
            params.file_priorities = [WATCHED if i == index else 0 for i in range(info.num_files())]
            params.piece_priorities = wanted                # from the first moment: seeders send away who wants nothing
        if have:
            params.have_pieces = have       # never with the flag no_verify_files: libtorrent 2.1.3 crashes the app then
        handle = self.session.add_torrent(params)
        if not info:
            # Until a file is chosen everything is wanted, slowly: who wants nothing is sent away by all complete peers,
            # and has lost the best ones when the film is to start.
            handle.set_download_limit(UNTIL_CHOSEN)
        return handle

    def prepare(self, stream, timeout=90, dropped=lambda: False, watch=True):
        """Fetch metadata and return torrent files while pieces begin buffering. dropped: tells that nobody waits any more."""
        key, item = self._get_torrent(stream, watch)
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.closed or dropped():
                if watch and not self.closed and not (self.current and self.current[0] == key) and self.opening == key and key not in self.saving:
                    item.handle.pause()
                raise RuntimeError("Not wanted any more")
            try:
                with item.busy:
                    if item.handle.status().has_metadata:
                        info = item.handle.get_torrent_info()
                        break
            except RuntimeError as e:
                raise RuntimeError(f"Torrent stopped: {e}") from e
            time.sleep(0.2)
        else:
            raise TimeoutError("Nobody who shares this torrent could be reached.")

        storage = info.files()
        files = []
        for i in range(storage.num_files()):
            path = storage.file_path(i).replace("\\", "/")
            if storage.file_size(i) > 0:
                files.append(TorrentFile(i, path, storage.file_size(i)))
        item.info, item.files, item.known = info, tuple(files), time.monotonic()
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
        offset, piece_size = storage.file_offset(file.index), item.info.piece_length()
        first, last = offset // piece_size, (offset + file.size - 1) // piece_size
        with item.busy:
            item.at, item.window = first, None
            self._prioritize(offer.key, item)
            item.handle.set_download_limit(0)
            item.handle.resume()
            item.handle.clear_piece_deadlines()
            self._aim(offer.key, item)
            self._want(item, first, last)
            for piece in range((offset + max(0, file.size - TAIL)) // piece_size, last + 1):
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
                wanted[self.current[1]] = 7 if key in self.saving else WATCHED
            item.handle.prioritize_files(wanted)
            item.window = None

    def _span(self, item, before, after):
        """The pieces of the watched file around the place being played, and those of its end:
        (first, last, first of the end, last of the file)."""
        file = next(f for f in item.files if f.index == self.current[1])
        offset, size = item.info.files().file_offset(file.index), item.info.piece_length()
        first, last = offset // size, (offset + file.size - 1) // size
        return max(first, item.at - before // size), min(last, item.at + after // size), (offset + max(0, file.size - TAIL)) // size, last

    def _aim(self, key, item):
        """Let only the stretch in front of the player be fetched. A download from the same torrent needs all of its file."""
        with self.lock:
            if not self.current or self.current[0] != key or key in self.saving:
                return
            a, b, c, d = self._span(item, 0, self.ahead)
            held = item.handle.status().pieces or [False] * item.info.num_pieces()
            missing = next((p for p in range(a, d + 1) if not held[p]), d)
            item.handle.set_download_limit(TRICKLE if missing > b else 0)
            b = min(d, max(b, missing) + max(2, self.margin // item.info.piece_length()))
            item.window = (a, b, c, d)
            wanted = self._wanted(item)
            # libtorrent carries out file priorities later, and they undo this: looked at again each time
            if any(bool(x) != bool(y) for x, y in zip(item.handle.get_piece_priorities(), wanted)):
                item.handle.prioritize_pieces(wanted)

    @staticmethod
    def _wanted(item):
        a, b, c, d = item.window
        return [WATCHED if a <= p <= b or c <= p <= d else 0 for p in range(item.info.num_pieces())]

    def _keep_small(self):
        """In the background: what is no longer watched goes at once, what was watched goes while the film plays."""
        while not self.closed:
            time.sleep(0.25)
            with self.lock:
                used = {self.opening, self.current and self.current[0], *self.saving}
                idle = [k for k in self.torrents if k not in used]
                key = self.current[0] if self.current else None
                item = self.torrents.get(key)
                chosen = self.torrents.get(self.opening)
            for k in idle:
                self._forget(k)
            if chosen and chosen is not item and chosen.known and time.monotonic() - chosen.known > 10 and self.opening not in self.saving:
                with suppress(RuntimeError):
                    chosen.handle.pause()                   # its files are known, and yet none was chosen
            if item and item.info:
                try:
                    self._aim(key, item)
                    self._trim(key, item)
                except (RuntimeError, OSError, StopIteration, TypeError):       # it was just stopped or exchanged
                    pass

    def _forget(self, key):
        """Take a torrent out, with everything it has on the drive."""
        with self.lock:
            if self.closed or key in self.saving or key in (self.opening, self.current and self.current[0]) or key not in self.torrents:
                return
            item = self.torrents.pop(key)
            done = self.going[key] = threading.Event()
        try:
            self._remove(item.handle, lt.session.delete_files)
            end = time.monotonic() + 10
            while item.root.exists() and time.monotonic() < end:        # libtorrent closes its files a moment later
                shutil.rmtree(item.root, ignore_errors=True)
                time.sleep(0.05)
        finally:
            with self.lock:
                self.going.pop(key, None)
            done.set()

    def _remove(self, handle, how=0):
        if not handle.is_valid():
            return
        name = str(handle.info_hash())
        gone = self.removed[name] = threading.Event()
        self.session.remove_torrent(handle, how)
        gone.wait(5)
        self.removed.pop(name, None)

    def _trim(self, key, item):
        """Give back the parts already watched. libtorrent cannot forget a piece it has, and must not offer to others what
        is no longer there: so the torrent is taken out and put in again with only the pieces that stay."""
        with self.lock:
            if not self.current or self.current[0] != key or key in self.saving or not item.window:
                return
            index = self.current[1]
            a, b, c, d = self._span(item, self.behind, self.ahead)
            b = max(b, item.window[1])
        size = item.info.piece_length()
        held = item.handle.status().pieces
        stay = lambda p: a <= p <= b or c <= p <= d
        if sum(1 for p, there in enumerate(held) if there and not stay(p)) * size <= self.spare:
            return
        storage = item.info.files()
        offset, length = storage.file_offset(index), storage.file_size(index)
        path = item.root / storage.file_path(index)
        with item.busy:
            peers = [p.ip for p in item.handle.get_peer_info()]
            self._remove(item.handle)
            have = [False] * item.info.num_pieces()
            try:
                end = time.monotonic() + 5
                while True:
                    try:
                        f = open_alone(path)
                        break
                    except OSError:
                        if time.monotonic() > end:
                            raise
                        time.sleep(0.02)
                with f:
                    at = 0
                    for p, there in enumerate(held):
                        start = p * size - offset
                        # whole pieces of this file only, and only when really written: a wrong one would show as green blocks
                        if there and stay(p) and start >= 0 and start + size <= length:
                            f.seek(start)
                            if hashlib.sha1(f.read(size)).digest() == item.info.hash_for_piece(p):
                                have[p] = True
                                if start > at:
                                    punch(f, at, start)
                                at = start + size
                    f.truncate(length)                      # a shorter one than expected would be read through as a whole
                    if at < length:
                        punch(f, at, length)
                for other in item.root.rglob("*"):          # an episode watched before, and libtorrent's odds and ends
                    if other.is_file() and other != path:
                        other.unlink(missing_ok=True)
            except OSError:
                pass                                        # tried again when more has gathered
            finally:
                with self.lock:
                    if not self.closed:
                        item.handle = self._add(item.magnet, item.root, item.info, have, peers, index, self._wanted(item))

    def save(self, stream, pick, begin, tell, dropped):
        """Copy a whole video out of a torrent while it arrives. pick(videos) chooses it; begin(suffix, size) opens the file;
        tell(bytes) hears how far it is, and raises to end it."""
        key = self._key(stream, self._magnet(stream))
        me = {"index": None}
        with self.lock:
            self.saving.setdefault(key, []).append(me)
        try:
            offer = self.prepare(stream, dropped=dropped, watch=False)
            videos = [f for f in offer.files if f.video]
            if not videos:
                raise ValueError("There is no video in this torrent.")
            file, item = pick(videos), self.torrents[key]
            with item.busy:                                 # a trim that had begun ends first; none begins during a download
                have = item.handle.file_progress()[file.index]
            if shutil.disk_usage(self.root).free < file.size - have + 50 * 1024 ** 2:
                raise OSError("Not enough room on the drive with the app's data, where a torrent is gathered first.")
            me["index"] = file.index
            self._prioritize(key, item)
            item.handle.set_download_limit(0)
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
                item = self.torrents.get(key)
                if item and item.info and item.handle.is_valid() and not self.closed:
                    self._prioritize(key, item)             # what nobody watches either is soon deleted by the keeper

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
                elif isinstance(alert, lt.torrent_removed_alert) and (gone := self.removed.get(str(alert.info_hash))):
                    gone.set()

    def _look(self):
        """How the torrent in use is doing. When nobody sends anything for a while, trackers and DHT are asked again."""
        with self.lock:
            key = self.opening or self.current and self.current[0]
            item = self.torrents.get(key)
        if not item:
            self.facts = {}
            return
        try:
            s = item.handle.status()
            done = s.progress
            if self.current and self.current[0] == key and item.info:                  # of the whole film, not of the stretch wanted now
                file = next(f for f in item.files if f.index == self.current[1])
                done = item.handle.file_progress()[file.index] / file.size
            self.facts = {"peers": s.num_peers, "seeds": s.num_seeds, "rate": s.download_payload_rate, "done": done}
            now = time.monotonic()
            if s.num_peers or s.progress >= 1 or s.is_finished:
                self.lonely = now
            elif now - self.lonely > 12:
                self.lonely = now
                self.session.apply_settings({"enable_outgoing_utp": True})      # some can be reached only in this way
                self._call(item)
        except (RuntimeError, StopIteration, TypeError):     # it was just removed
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
        item.at = piece
        ahead = max(2, min(AHEAD, self.ahead) // item.info.piece_length())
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
        key = (str(item.info.info_hash()), piece)
        end, asked = time.monotonic() + timeout, 0.0 if last is not None else time.monotonic()
        read, sent = None, 0.0
        while time.monotonic() < end and not self.closed and not gone():
            try:
                if not item.handle.have_piece(piece):
                    read = None
                    item.handle.set_download_limit(0)
                    if last is None:
                        if time.monotonic() - asked > 60:   # nothing for a minute: look for more people
                            self._call(item)
                            asked = time.monotonic()
                        time.sleep(0.1)
                        continue
                    if time.monotonic() - asked > 1:        # again and again: a seek elsewhere clears the deadlines
                        self._want(item, piece, last)
                        asked = time.monotonic()
                    time.sleep(0.03)
                    continue
                if read is None or time.monotonic() - sent > 5:     # an answer is lost when the torrent is trimmed meanwhile
                    read, sent = [threading.Event(), None], time.monotonic()
                    with self.lock:
                        self.reads.setdefault(key, []).append(read)
                    item.handle.read_piece(piece)
            except RuntimeError:                            # the handle is being exchanged
                read = None
                time.sleep(0.05)
                continue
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
            item.at = at // piece_size
            with suppress(RuntimeError):
                item.handle.clear_piece_deadlines()         # what was wanted before a seek can wait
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
                with suppress(RuntimeError):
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
        self.keeper.join(6)
        with self.lock:
            for item in self.torrents.values():
                if item.handle.is_valid():
                    self.session.remove_torrent(item.handle, lt.session.delete_files)
            self.torrents.clear()
        self.alerts.join(1)
        self.session.pause()
        end = time.monotonic() + 3
        while time.monotonic() < end:                       # until libtorrent has closed its files
            clear_out(self.root)
            if not any(self.root.iterdir()):
                break
            time.sleep(0.05)

