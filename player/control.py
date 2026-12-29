"""Ties the queue, the engine and the library together. The UI calls these methods and listens to the signals."""

import os
from urllib.parse import urlsplit

from PySide6.QtCore import QObject, QTimer, Signal

from .media import is_video
from .playqueue import Queue

LONG = {True: 60, False: 20 * 60}       # seconds from which a video / an audio file remembers where it stopped


class Control(QObject):
    track_changed = Signal()            # another file, or nothing, is current
    queue_changed = Signal()
    state_changed = Signal()            # paused, length, tracks, modes, volume
    notice = Signal(str)                # something to tell the user
    finished = Signal()                 # the last file of the queue played to its end

    def __init__(self, engine, library):
        super().__init__()
        self.engine, self.lib = engine, library
        self.queue = Queue()
        self.queue.shuffle, self.queue.repeat = library.get("shuffle"), library.get("repeat")
        self.entry = 0                  # the engine's id of the file that is playing
        self.entries = {}               # engine id -> uid in the queue
        self.active = False             # a file is open (playing or paused)
        self.paused, self.duration, self.tracks = True, 0.0, []
        self.aid = self.sid = False
        self.speed = 1.0
        self.failures = 0
        engine.started.connect(self._started)
        engine.loaded.connect(self._loaded)
        engine.ended.connect(self._ended)
        engine.changed.connect(self._property)
        self.set_volume(library.get("volume"), save=False)
        engine.set("mute", library.get("muted"))
        self.apply_settings()
        self.saver = QTimer(self, interval=5000, timeout=self.save_position)
        self.saver.start()

    def apply_settings(self):
        self.engine.set("replaygain", self.lib.get("replaygain"))
        self.engine.set("hwdec", "auto-safe" if self.lib.get("hwdec") else "no")
        self.engine.set("sub-codepage", self.lib.get("sub_codepage"))
        self.engine.set("sub-scale", self.lib.get("sub_size") / 100)

    # ---- facts
    @property
    def path(self):
        return self.queue.current.path if self.queue.current else None

    @property
    def time(self):
        return self.engine.time

    @property
    def video(self):
        """Is a picture playing (cover art does not count)?"""
        return self.active and any(t["type"] == "video" and not t.get("albumart") for t in self.tracks)

    def tracks_of(self, kind):
        return [t for t in self.tracks if t["type"] == kind]

    # ---- opening
    def play_paths(self, paths, start=0):
        """Replace the queue and play. start: which of them first (with shuffle and no choice, any)."""
        self.save_position()
        paths = list(paths)
        if not paths:
            return
        if start is None:
            start = self.queue.rng.randrange(len(paths)) if self.queue.shuffle else 0
        self.queue.replace(paths, start)
        self.queue_changed.emit()
        self._open()

    def play_in_order(self, paths, start):
        """Episodes of a show: never shuffled."""
        if self.queue.shuffle:
            self.set_shuffle(False)
        self.play_paths(paths, start)

    def enqueue(self, paths, next_=False):
        paths = list(paths)
        if not paths:
            return
        new = (self.queue.add_next if next_ else self.queue.add)(paths)
        if not self.queue.current:
            self.queue.current = new[0]
            self._open()
        else:
            self._prepare()
        self.queue_changed.emit()

    def play_uid(self, uid):
        self.save_position()
        if self.queue.goto(uid):
            self._open()

    def _open(self, paused=False, start=None):
        it = self.queue.current
        if not it:
            return self.stop()
        if start is None:
            start = self.lib.position(it.path) if self.lib.get("resume") else 0
        self.tracks, self.duration = [], 0.0
        try:
            p = urlsplit(str(it.path))
            self.entry = self.engine.play_url(it.path, start, paused) if p.scheme in ("http", "https") else self.engine.play(it.path, start, paused)
        except (OSError, ValueError, RuntimeError):
            return self._failed()
        self.entries = {self.entry: it.uid}
        self.active = True
        self._prepare()
        self.track_changed.emit()

    def _prepare(self):
        """Hand the engine the next song, for playback without a gap. Videos are opened when their turn comes."""
        it, now = self.queue.peek(), self.queue.current
        if not self.active or not now:
            return
        current_remote = urlsplit(str(now.path)).scheme in ("http", "https")
        next_remote = bool(it and urlsplit(str(it.path)).scheme in ("http", "https"))
        # Keep the network allow-list unchanged while any file in the queue is playing.
        path = it.path if it and not current_remote and not next_remote and not is_video(it.path) and not is_video(now.path) else None
        if path and self.lib.get("resume") and self.lib.position(path):
            path = None                 # it has to start in the middle: opened when its turn comes
        try:
            n = self.engine.set_next(path)
        except (OSError, ValueError):
            n = self.engine.set_next(None)
        self.entries = {self.entry: now.uid} | ({n: it.uid} if n else {})

    # ---- from the engine
    def _started(self, entry):
        if entry == self.entry or entry not in self.entries:
            return
        if self.queue.goto(self.entries[entry]):        # the prepared song took over
            self.entry = entry
            self.tracks, self.duration = [], 0.0
            self._prepare()
            self.track_changed.emit()
        else:                                           # it was removed from the queue at the last moment
            self._advance()

    def _loaded(self):
        self.failures = 0
        self.state_changed.emit()

    def _ended(self, entry, reason):
        if entry != self.entry or reason == "stop":
            return
        if reason == "error":
            return self._failed()
        if self.path:
            self._store(0, done=True)
        if len(self.entries) < 2:                       # else the engine goes on by itself
            self._advance()

    def _advance(self):
        if self.queue.next(auto=True):
            self._open()
        else:
            self.stop()
            self.finished.emit()

    def _failed(self):
        self.failures += 1
        name = os.path.basename(self.path or "")
        self.notice.emit(f"Could not play {name}")
        more = self.queue.peek(auto=False)
        if self.failures > min(5, len(self.queue.items)) or not more or more is self.queue.current:
            self.failures = 0
            return self.stop()
        self.queue.next()
        QTimer.singleShot(0, self._open)

    def _property(self, name, value):
        if name == "pause":
            self.paused = bool(value)
        elif name == "duration":
            self.duration = value or 0.0
        elif name == "track-list":
            self.tracks = value or []
        elif name in ("aid", "sid"):
            setattr(self, name, value)
        elif name == "speed":
            self.speed = value or 1.0
        self.state_changed.emit()

    # ---- transport
    def toggle(self):
        if self.active:
            self.engine.set("pause", not self.paused)
        elif self.queue.items:
            self.queue.current = self.queue.current or self.queue.order[0]
            self._open()

    def next(self):
        self.save_position()
        if self.queue.next():
            self._open()

    def prev(self):
        if self.active and self.time > 4:
            return self.seek(0)
        self.save_position()
        if self.queue.prev():
            self._open()
        elif self.active:
            self.seek(0)

    def stop(self):
        self.save_position()
        self.active, self.entry, self.entries = False, 0, {}
        self.tracks, self.duration, self.paused = [], 0.0, True
        self.engine.stop()
        self.track_changed.emit()

    def seek(self, seconds, relative=False):
        if self.active:
            self.engine.seek(seconds, relative)

    def set_volume(self, v, save=True):
        self.volume = max(0, min(100, round(v)))
        self.engine.set("volume", self.volume)
        if save:
            self.lib.set("volume", self.volume)
            if self.muted and v:
                self.set_muted(False)
            self.state_changed.emit()

    @property
    def muted(self):
        return self.lib.get("muted")

    def set_muted(self, on):
        self.lib.set("muted", on)
        self.engine.set("mute", on)
        self.state_changed.emit()

    def set_shuffle(self, on):
        self.queue.set_shuffle(on)
        self.lib.set("shuffle", on)
        self._prepare()
        self.state_changed.emit()

    def cycle_repeat(self):
        self.queue.repeat = {"off": "all", "all": "one", "one": "off"}[self.queue.repeat]
        self.lib.set("repeat", self.queue.repeat)
        self._prepare()
        self.state_changed.emit()

    # ---- queue edits
    def remove(self, uids):
        was = self.active
        if self.queue.remove(uids):
            if was and not self.paused and self.queue.current:
                self._open()
            else:
                self.stop()
        else:
            self._prepare()
        self.queue_changed.emit()

    def move(self, uids, row):
        self.queue.move(uids, row)
        self._prepare()
        self.queue_changed.emit()

    def clear(self):
        self.save_position()
        self.queue.clear()
        self.stop()
        self.queue_changed.emit()

    # ---- where files stopped
    def _store(self, pos, done=False):
        video = self.video or is_video(self.path)
        if self.duration >= LONG[video]:
            self.lib.save_position(self.path, pos, self.duration, video, done)

    def save_position(self):
        """Remember the place in a long file. The last 3 percent (at most 2 minutes) count as finished."""
        if not self.active or not self.path or not self.duration or not self.tracks:
            return
        t = self.time
        done = self.duration - t < min(120, self.duration * 0.03)
        if t > 5 or done:
            self._store(0 if done else t, done)

    def save_session(self):
        self.save_position()
        q = self.queue
        self.lib.set("session", {"paths": [i.path for i in q.items], "index": q.items.index(q.current) if q.current in q.items else -1,
                                 "time": self.time if self.active else 0})

    def restore_session(self):
        """Bring back the last queue, paused where it was."""
        s = self.lib.get("session") or {}
        if s.get("paths"):
            self.queue.replace(s["paths"], s["index"])
            self.queue_changed.emit()
            if self.queue.current and os.path.isfile(self.queue.current.path):
                self._open(paused=True, start=s["time"])

    # ---- subtitles and audio tracks
    def select(self, kind, track_id):
        """kind: "aid" or "sid"; False turns it off."""
        self.engine.set(kind, track_id if track_id else "no")

    def cycle(self, kind):
        ids = [t["id"] for t in self.tracks_of("audio" if kind == "aid" else "sub")]
        if kind == "sid":
            ids.append(False)
        if not ids:
            return
        now = getattr(self, kind) or False
        new = ids[(ids.index(now) + 1) % len(ids)] if now in ids else ids[0]
        self.select(kind, new)
        track = next((t for t in self.tracks if t["id"] == new and t["type"] == ("audio" if kind == "aid" else "sub")), None)
        self.engine.osd(("Audio: " if kind == "aid" else "Subtitles: ") + (track_name(track) if track else "off"))

    def add_subtitles(self, path):
        if self.active and self.engine.do("sub-add", path, "select"):
            self.engine.osd("Subtitles: " + os.path.basename(path))

    def nudge(self, name, step, label):
        """Subtitle or audio delay, in seconds."""
        v = round(self.engine.value(name, 0.0) + step, 2)
        self.engine.set(name, v)
        self.engine.osd(f"{label}: {v * 1000:+.0f} ms")

    def set_speed(self, v):
        v = round(max(0.25, min(4, v)), 2)
        self.engine.set("speed", v)
        self.engine.osd(f"Speed: {v:g}x")


LANGUAGES = {"eng": "English", "en": "English", "srp": "Serbian", "scc": "Serbian", "sr": "Serbian", "hrv": "Croatian", "scr": "Croatian",
             "hr": "Croatian", "bos": "Bosnian", "bs": "Bosnian", "ger": "German", "deu": "German", "de": "German", "fre": "French",
             "fra": "French", "fr": "French", "spa": "Spanish", "es": "Spanish", "ita": "Italian", "it": "Italian", "rus": "Russian",
             "ru": "Russian", "jpn": "Japanese", "ja": "Japanese", "por": "Portuguese", "pt": "Portuguese", "slv": "Slovenian",
             "mac": "Macedonian", "mkd": "Macedonian", "gre": "Greek", "ell": "Greek", "tur": "Turkish", "hun": "Hungarian",
             "kor": "Korean", "chi": "Chinese", "zho": "Chinese"}


def track_name(t):
    lang = t.get("lang") or ""
    parts = [LANGUAGES.get(lang, lang), t.get("title") or ""]
    detail = [t.get("codec") or ""]
    if n := t.get("demux-channel-count"):
        detail.append({1: "mono", 2: "stereo", 6: "5.1", 8: "7.1"}.get(n, f"{n} ch"))
    name = " · ".join(p for p in parts if p) or f"Track {t['id']}"
    return f"{name} ({', '.join(d for d in detail if d)})" if any(detail) else name
