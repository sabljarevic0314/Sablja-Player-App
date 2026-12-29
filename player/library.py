"""The music library and everything the app remembers, in one SQLite file. The music folders are only read."""

import json
import os
import sqlite3
import threading
import time
import unicodedata
from functools import lru_cache
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from . import tags, titles
from .config import DB_FILE, DEFAULTS
from .media import AUDIO, VIDEO, ext, inside, natural

_CYR = dict(zip("абвгдђежзијклљмнњопрстћуфхцчџш",
                "a b v g d dj e z z i j k l lj m n nj o p r s t c u f h c c dz s".split()))
_FOLD = str.maketrans({**_CYR, "đ": "dj", "ø": "o", "ł": "l", "ß": "ss", "æ": "ae", "’": "'"})


@lru_cache(60_000)               # sorting and searching ask for the same names again and again
def fold(text):
    """For searching: lower case, no accents, Cyrillic as Latin. "Đorđe" and "Ђорђе" both become "djordje"."""
    s = unicodedata.normalize("NFC", text.casefold()).translate(_FOLD)
    return "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))


@dataclass(slots=True)
class Track:
    path: str
    title: str
    artist: str = ""
    albumartist: str = ""
    album: str = ""
    track: int = 0
    disc: int = 0
    year: int = 0
    genre: str = ""
    duration: float = 0.0


@dataclass(slots=True)
class Video:
    path: str
    name: str                   # the film, or the show
    year: int
    season: int
    episode: int
    detail: str
    key: str                    # the name folded: "The Office" and "the.office" are one show
    kind: str = "films"         # films / shows / anime
    pos: float = 0.0
    duration: float = 0.0
    done: int = 0
    at: float = 0.0             # when it was last played, 0 for never

    @property
    def film(self):
        """Stands for itself; anything else is an episode of a show."""
        return self.kind != "shows" and not self.season and not self.episode

    @property
    def label(self):
        if not self.season and not self.episode:
            return self.name if self.film else self.detail or self.name
        return f"S{self.season:02}E{self.episode:02}" + (f" · {self.detail}" if self.detail else "")


COLS = "path,title,artist,albumartist,album,track,disc,year,genre,duration"
ALBUM_ORDER = "ORDER BY disc, track, path"
SCHEMA = """
CREATE TABLE IF NOT EXISTS tracks(path TEXT PRIMARY KEY, title TEXT, artist TEXT, albumartist TEXT, album TEXT, track INT, disc INT,
    year INT, genre TEXT, duration REAL, folder TEXT, search TEXT, mtime REAL, size INT);
CREATE INDEX IF NOT EXISTS t_album ON tracks(albumartist, album);
CREATE INDEX IF NOT EXISTS t_folder ON tracks(folder);
CREATE TABLE IF NOT EXISTS videos(path TEXT PRIMARY KEY, name TEXT, year INT, season INT, episode INT, detail TEXT, key TEXT,
    kind TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS resume(path TEXT PRIMARY KEY, pos REAL, duration REAL, at REAL, video INT, done INT);
CREATE TABLE IF NOT EXISTS playlists(id INTEGER PRIMARY KEY, name TEXT);
CREATE TABLE IF NOT EXISTS playlist_items(playlist INT, pos INT, path TEXT);
CREATE INDEX IF NOT EXISTS pi ON playlist_items(playlist, pos);
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
"""


class Library:
    def __init__(self, file=DB_FILE):
        if str(file) != ":memory:":
            os.makedirs(os.path.dirname(file), exist_ok=True)
        self.lock = threading.RLock()
        self.db = sqlite3.connect(file, check_same_thread=False)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=NORMAL")
        self.db.executescript(SCHEMA)
        if "kind" not in [c[1] for c in self.db.execute("PRAGMA table_info(videos)")]:         # made before version 1.3
            with self.db:
                self.db.execute("ALTER TABLE videos ADD COLUMN kind TEXT DEFAULT ''")
                self.db.execute("UPDATE videos SET kind = CASE WHEN season=0 AND episode=0 THEN 'films' ELSE 'shows' END")
        self.missing = set()            # videos that are remembered but cannot be played now, as of the last look
        self.cache = {k: json.loads(v) for k, v in self.db.execute("SELECT key, value FROM settings")}
        self.stop = False

    def q(self, sql, args=()):
        with self.lock:
            return self.db.execute(sql, args).fetchall()

    def run(self, sql, args=()):
        with self.lock, self.db:
            return self.db.execute(sql, args)

    def close(self):
        self.stop = True
        with self.lock:
            self.db.close()

    # ---- settings
    def get(self, key, default=None):
        return self.cache.get(key, DEFAULTS.get(key, default))

    def set(self, key, value):
        self.cache[key] = value
        self.run("INSERT OR REPLACE INTO settings VALUES(?,?)", (key, json.dumps(value)))

    # ---- scanning
    def scan(self, progress=None):
        """Bring the library up to date with its folders. Returns (new or changed, gone, folders that could not be read)."""
        roots = [os.path.normpath(r) for r in self.get("folders")]
        known = {p: (m, s) for p, m, s in self.q("SELECT path, mtime, size FROM tracks")}
        found, todo, away = set(), [], []
        for root in roots:
            if not os.path.isdir(root):         # a drive that is unplugged keeps its songs in the library
                away.append(root)
                continue
            broken = []
            for folder, _, files in os.walk(root, onerror=broken.append):
                for f in files:
                    if ext(f) in AUDIO:
                        p = os.path.join(folder, f)
                        try:
                            st = os.stat(p)
                        except OSError:
                            broken.append(p)
                            continue
                        found.add(p)
                        if known.get(p) != (st.st_mtime, st.st_size):
                            todo.append((p, st.st_mtime, st.st_size))
                if self.stop:
                    return 0, 0, away
            if broken:
                away.append(root)
        gone = [p for p in known if p not in found and not any(self._under(p, r) for r in away)]
        rows, done = [], 0
        with ThreadPoolExecutor(8) as pool:
            for row in pool.map(self._read, todo):
                if row:
                    rows.append(row)
                done += 1
                if len(rows) >= 200:
                    self._save(rows)
                    rows = []
                if progress and (done % 25 == 0 or done == len(todo)):
                    progress(done, len(todo))
        self._save(rows)
        if not self.stop:
            with self.lock, self.db:
                self.db.executemany("DELETE FROM tracks WHERE path=?", [(p,) for p in gone])
        return done, len(gone), away

    @staticmethod
    def _under(path, root):
        return os.path.normcase(path).startswith(os.path.normcase(root).rstrip("\\") + "\\")

    def _read(self, job):
        if self.stop:
            return None
        p, mtime, size = job
        t = tags.read(p)
        name = os.path.splitext(os.path.basename(p))[0]
        search = fold(" ".join((t["title"], t["artist"], t["albumartist"], t["album"], name)))
        return (p, *(t[c] for c in COLS.split(",")[1:]), os.path.dirname(p), search, mtime, size)

    def _save(self, rows):
        if rows and not self.stop:
            with self.lock, self.db:
                self.db.executemany(f"INSERT OR REPLACE INTO tracks VALUES({','.join('?' * 14)})", rows)

    # ---- browsing
    def _tracks(self, where="", args=(), order=ALBUM_ORDER):
        return [Track(*r) for r in self.q(f"SELECT {COLS} FROM tracks {where} {order}", args)]

    def count(self):
        return self.q("SELECT count(*), coalesce(sum(duration),0) FROM tracks")[0]

    def songs(self):
        return sorted(self._tracks(order=""), key=lambda t: (fold(t.title), fold(t.artist)))

    def artists(self):
        """[(name, songs, albums)]"""
        rows = self.q("SELECT albumartist, count(*), count(DISTINCT album) FROM tracks GROUP BY albumartist")
        return sorted(rows, key=lambda r: (not r[0], fold(r[0])))

    def artist_files(self):
        """{name: a song of theirs, from the album with the most songs}"""
        rows = self.q("SELECT albumartist, count(*), min(path) FROM tracks GROUP BY albumartist, album ORDER BY count(*)")
        return {a: path for a, _, path in rows}

    def albums(self, artist=None):
        """[(artist, album, year, songs, a file of it)]"""
        where, args = ("WHERE albumartist=?", (artist,)) if artist is not None else ("", ())
        rows = self.q(f"SELECT albumartist, album, max(year), count(*), min(path) FROM tracks {where} GROUP BY albumartist, album", args)
        if artist is not None:
            return sorted(rows, key=lambda r: (not r[1], r[2] or 9999, fold(r[1])))
        return sorted(rows, key=lambda r: (not r[1], fold(r[0]), r[2] or 9999, fold(r[1])))

    def album(self, artist, album):
        return self._tracks("WHERE albumartist=? AND album=?", (artist, album))

    def by_artist(self, artist):
        years = {a[1]: i for i, a in enumerate(self.albums(artist))}
        return sorted(self._tracks("WHERE albumartist=?", (artist,)), key=lambda t: years[t.album])

    def folder(self, path=None):
        """([(subfolder, songs below it)], [tracks in it]). Without a path: the library's own folders."""
        if path is None:
            return [(r, self._below(r)) for r in map(os.path.normpath, self.get("folders"))], []
        counts, prefix = {}, path.rstrip("\\") + "\\"
        for f, n in self.q("SELECT folder, count(*) FROM tracks WHERE substr(folder, 1, ?)=? GROUP BY folder", (len(prefix), prefix)):
            sub = prefix + f[len(prefix):].split("\\")[0]
            counts[sub] = counts.get(sub, 0) + n
        here = self._tracks("WHERE folder=?", (path,), "")
        return sorted(counts.items(), key=lambda s: natural(s[0])), sorted(here, key=lambda t: natural(t.path))

    def _below(self, path):
        prefix = path.rstrip("\\") + "\\"
        return self.q("SELECT count(*) FROM tracks WHERE substr(path, 1, ?)=?", (len(prefix), prefix))[0][0]

    def under(self, path):
        """Every track in a folder and below it, folder by folder."""
        prefix = path.rstrip("\\") + "\\"
        ts = self._tracks("WHERE substr(path, 1, ?)=?", (len(prefix), prefix), "")
        return sorted(ts, key=lambda t: natural(t.path))

    def search(self, text, limit=500):
        """(artists, albums, tracks) that contain every word."""
        words = fold(text).split()
        if not words:
            return [], [], []

        def has(*names):
            s = fold(" ".join(names))
            return all(w in s for w in words)
        ts = self._tracks("WHERE " + " AND ".join("instr(search, ?)" for _ in words), words, "")
        whole = " ".join(words)
        ts.sort(key=lambda t: (not fold(t.title).startswith(whole), fold(t.title), fold(t.artist)))
        return ([a for a in self.artists() if a[0] and has(a[0])][:30],
                [a for a in self.albums() if a[1] and has(a[1])][:30], ts[:limit])

    def tracks(self, paths):
        """Track for each path, in the same order. Files outside the library get their name as title."""
        want, have = list(paths), {}
        uniq = list(dict.fromkeys(want))
        for i in range(0, len(uniq), 500):
            part = uniq[i:i + 500]
            for t in self._tracks(f"WHERE path IN ({','.join('?' * len(part))})", part, ""):
                have[t.path] = t
        return [have.get(p) or Track(p, os.path.splitext(os.path.basename(p))[0]) for p in want]

    # ---- films and shows
    def scan_videos(self):
        """Bring the video library up to date; only names are looked at. Returns (changed, folders that could not be read)."""
        known = {r[0]: r[1:] for r in self.q("SELECT path, name, kind FROM videos")}
        found, away = {}, []
        kinds = {os.path.normcase(os.path.normpath(p)): k for p, k in self.get("video_kinds").items()}

        hidden = {os.path.normcase(p) for p in self.get("video_hidden")}

        def keep(p, root):
            if os.path.normcase(p) in hidden:
                return
            kind = kinds.get(os.path.normcase(p)) or kinds.get(os.path.normcase(root), "")
            t = titles.read_as(p, root, kind) if kind else titles.read(p, root)
            found[p] = (p, t.name, t.year, t.season, t.episode, t.detail, fold(t.name),
                        kind or ("shows" if t.season or t.episode else "films"))
        for root in map(os.path.normpath, self.get("video_folders")):
            broken = [] if os.path.isdir(root) else [root]
            for folder, _, files in os.walk(root, onerror=broken.append):
                for f in files:
                    if ext(f) in VIDEO:
                        keep(os.path.join(folder, f), root)
                if self.stop:
                    return False, away
            if broken:
                away.append(root)
        for p in self.get("video_files"):
            if os.path.normcase(p) not in hidden and p not in found and os.path.isfile(p):
                keep(p, os.path.dirname(os.path.dirname(p)))    # so that its folder may name the show
        single = {os.path.normcase(p) for p in self.get("video_files")}
        gone = [p for p in known if p not in found and os.path.normcase(p) not in single
                and not any(self._under(p, r) for r in away)]
        missing = known.keys() - found.keys() - set(gone)
        moved = missing != self.missing
        self.missing = missing
        with self.lock, self.db:
            self.db.executemany("INSERT OR REPLACE INTO videos VALUES(?,?,?,?,?,?,?,?)", found.values())
            self.db.executemany("DELETE FROM videos WHERE path=?", [(p,) for p in gone])
        return bool(gone or moved or any(known.get(p) != (r[1], r[7]) for p, r in found.items())), away

    def _videos(self, where, args=()):
        return [Video(*r) for r in self.q(
            "SELECT v.path, name, year, season, episode, detail, key, kind, coalesce(pos,0), coalesce(duration,0), coalesce(done,0), coalesce(at,0) "
            f"FROM videos v LEFT JOIN resume r ON r.path=v.path WHERE {where}", args)]

    def films(self, kind="films"):
        return sorted((v for v in self._videos("kind=?", (kind,)) if v.film), key=lambda v: (natural(v.key), v.year))

    def shows(self, kind="shows"):
        """[[episodes in order], ...], one list for each show."""
        by = {}
        for v in self._videos("kind=?", (kind,)):
            if v.film:
                continue
            by.setdefault(v.key, []).append(v)
        for eps in by.values():
            eps.sort(key=lambda v: (v.season or 999, v.episode, natural(v.path)))         # specials (season 0) last
        return [by[k] for k in sorted(by, key=natural)]

    def show_of(self, path):
        """The episodes of the show this file belongs to; empty for anything else."""
        v = self.video(path)
        return next((eps for eps in self.shows(v.kind) if eps[0].key == v.key), []) if v and not v.film else []

    def video(self, path):
        return next(iter(self._videos("v.path=?", (path,))), None)

    def add_videos(self, paths, kind):
        """Files or folders, put under films, shows or anime. Folders inside the library already only change their kind."""
        folders, files = list(self.get("video_folders")), list(self.get("video_files"))
        for p in paths:
            if os.path.isdir(p):
                folders = [f for f in folders if not inside(f, [p])] + [p]
                files = [f for f in files if not inside(f, [p])]
            elif not inside(p, folders) and p not in files:
                files.append(p)
        paths = [os.path.normpath(p) for p in paths]
        self.set("video_kinds", self.get("video_kinds") | dict.fromkeys(paths, kind))
        self.set("video_hidden", [h for h in self.get("video_hidden") if not inside(h, paths) and h not in paths])      # wanted again
        self.set("video_folders", folders)
        self.set("video_files", files)

    def drop_videos(self, paths):
        """Out of the library, for what was added by hand or by folder. The files themselves stay."""
        gone = {os.path.normcase(p) for p in paths}
        for key in ("video_folders", "video_files"):
            self.set(key, [p for p in self.get(key) if os.path.normcase(p) not in gone])
        self.set("video_kinds", {p: k for p, k in self.get("video_kinds").items() if os.path.normcase(p) not in gone})

    def remove_videos(self, paths):
        """Out of the library, whatever way they got in. What lies in a library folder is remembered as not wanted, or the
        next scan would bring it back. The files themselves stay."""
        self.drop_videos(paths)
        left = [p for p in paths if inside(p, self.get("video_folders"))]
        self.set("video_hidden", list(dict.fromkeys(self.get("video_hidden") + left)))
        with self.lock, self.db:
            self.db.executemany("DELETE FROM videos WHERE path=?", [(p,) for p in paths])

    @staticmethod
    def up_next(episodes):
        """Where to go on: the episode last played if it is unfinished, else the one after it. None when all is watched."""
        last = max(range(len(episodes)), key=lambda n: episodes[n].at)
        if not episodes[last].at:
            return episodes[0]
        if not episodes[last].done:
            return episodes[last]
        return next((e for e in episodes[last + 1:] if not e.done), None)

    def mark(self, videos, done):
        """Mark as watched or not watched."""
        for v in videos:
            if done:
                self.save_position(v.path, 0, v.duration, True, True)
            else:
                self.forget(v.path)

    # ---- where a file stopped
    def save_position(self, path, pos, duration, video, done=False):
        self.run("INSERT OR REPLACE INTO resume VALUES(?,?,?,?,?,?)", (path, pos, duration, time.time(), int(video), int(done)))

    def position(self, path):
        r = self.q("SELECT pos FROM resume WHERE path=? AND done=0", (path,))
        return r[0][0] if r else 0

    def recent_videos(self, limit=100):
        """[(path, position, duration, when, done)]"""
        return self.q("SELECT path, pos, duration, at, done FROM resume WHERE video=1 ORDER BY at DESC LIMIT ?", (limit,))

    def forget(self, path=None):
        self.run(*(("DELETE FROM resume WHERE path=?", (path,)) if path else ("DELETE FROM resume",)))

    # ---- playlists
    def playlists(self):
        """[(id, name, songs)]"""
        rows = self.q("SELECT id, name, (SELECT count(*) FROM playlist_items WHERE playlist=id) FROM playlists")
        return sorted(rows, key=lambda r: fold(r[1]))

    def new_playlist(self, name, paths=()):
        pid = self.run("INSERT INTO playlists(name) VALUES(?)", (name,)).lastrowid
        self.set_playlist(pid, paths)
        return pid

    def rename_playlist(self, pid, name):
        self.run("UPDATE playlists SET name=? WHERE id=?", (name, pid))

    def delete_playlist(self, pid):
        with self.lock, self.db:
            self.db.execute("DELETE FROM playlist_items WHERE playlist=?", (pid,))
            self.db.execute("DELETE FROM playlists WHERE id=?", (pid,))

    def playlist(self, pid):
        return [r[0] for r in self.q("SELECT path FROM playlist_items WHERE playlist=? ORDER BY pos", (pid,))]

    def set_playlist(self, pid, paths):
        with self.lock, self.db:
            self.db.execute("DELETE FROM playlist_items WHERE playlist=?", (pid,))
            self.db.executemany("INSERT INTO playlist_items VALUES(?,?,?)", [(pid, i, p) for i, p in enumerate(paths)])

    def add_to_playlist(self, pid, paths):
        self.set_playlist(pid, self.playlist(pid) + list(paths))
