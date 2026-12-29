"""Ties the queue, the engine and the library together. The UI calls these methods and listens to the signals."""

import os
from urllib.parse import urlsplit

from PySide6.QtCore import QObject, QTimer, Signal

from .media import is_video
from .playqueue import Queue

EQ_BANDS = (31, 62, 125, 250, 500, 1000, 2000, 4000, 8000, 16000)
LONG = {True: 60, False: 20 * 60}       # seconds from which a video / an audio file remembers where it stopped


class Control(QObject):
    track_changed = Signal()            # another file, or nothing, is current
    queue_changed = Signal()
    state_changed = Signal()            # paused, length, tracks, modes, volume
    notice = Signal(str)                # something to tell the user
    finished = Signal()                 # the last file of the queue played to its end
    gave_up = Signal(str)               # a stream that broke off and could not be taken up again
    RETRIES = 2

    def __init__(self, engine, library):
        super().__init__()
        self.engine, self.lib = engine, library
        self.songs = Queue()            # the queue of the Music page: what is watched never touches it
        self.songs.shuffle, self.songs.repeat = library.get("shuffle"), library.get("repeat")
        self.watched = Queue()          # the videos or the stream that play, played or were added to be watched
        self.queue = self.songs         # the one in use: what plays, and what Play, Next and Previous mean
        self.waiting = False            # videos were added while music is in use: they follow after it
        self.entry = 0                  # the engine's id of the file that is playing
        self.entries = {}               # engine id -> uid in the queue
        self.active = False             # a file is open (playing or paused)
        self.paused, self.duration, self.tracks = True, 0.0, []
        self.aid = self.sid = False
        self.speed, self.pitch = 1.0, 0.0           # pitch in semitones; music only
        self.sound = {}                 # what the engine was last told about filters, speed and pitch
        self.buffering = None           # percent, while a stream waits for data
        self.stop_after = False         # stop at the end of this file
        self.headers = {}               # address -> what its server wants to be sent along
        self.failures = 0
        self.reopen = None              # asked by Play when nothing is open: True when a stream took it (its old address may be dead)
        self.retries, self.broke_at = 0, 0.0
        self.boost = 0                  # dB on top of the volume, for quiet films
        engine.started.connect(self._started)
        engine.loaded.connect(self._loaded)
        engine.ended.connect(self._ended)
        engine.changed.connect(self._property)
        self.set_volume(library.get("volume"), save=False)
        engine.set("mute", library.get("muted"))
        self.apply_settings()
        self.pitch_follows = library.get("pitch_follows")
        self.eq = ten_bands(library.get("eq"))
        self.apply_sound()
        self.eq_saver = QTimer(self, singleShot=True, interval=400, timeout=lambda: library.set("eq", self.eq))
        self.sound_timer = QTimer(self, singleShot=True, interval=90, timeout=self.apply_sound)
        self.saver = QTimer(self, interval=5000, timeout=self.save_position)
        self.saver.start()

    def apply_settings(self):
        self.engine.set("replaygain", self.lib.get("replaygain"))
        self.engine.set("hwdec", "auto-safe" if self.lib.get("hwdec") else "no")
        self.engine.set("sub-codepage", self.lib.get("sub_codepage"))
        self.engine.set("sub-scale", self.lib.get("sub_size") / 100)
        self.engine.set("alang", ",".join(codes_of(self.lib.get("audio_lang"))))
        self.engine.set("slang", ",".join(codes_of(self.lib.get("sub_lang"))))

    # ---- facts
    @property
    def path(self):
        return self.queue.current.path if self.queue.current else None

    @property
    def time(self):
        return self.engine.time

    @property
    def remote(self):
        return is_remote(self.path)

    @property
    def video(self):
        """Is a picture playing (cover art does not count)?"""
        return self.active and any(t["type"] == "video" and not t.get("albumart") for t in self.tracks)

    def tracks_of(self, kind):
        return [t for t in self.tracks if t["type"] == kind]

    # ---- opening
    def play_paths(self, paths, start=0):
        """Replace the queue of their kind and play. start: which of them first (with shuffle and no choice, any)."""
        self.save_position()
        paths = list(paths)
        if not paths:
            return
        q = self._queue_for(paths[start or 0])
        if q is self.watched and self.queue is not q:
            q.shuffle, q.repeat = False, "off"
        kept = [n for n, p in enumerate(paths) if self._queue_for(p) is q]      # a mixed folder: what the first one is
        if start is not None:
            start = kept.index(start)
        paths, self.queue = [paths[n] for n in kept], q
        if q is self.watched:
            self.waiting = False
        if start is None:
            start = self.queue.rng.randrange(len(paths)) if self.queue.shuffle else 0
        self.queue.replace(paths, start)
        self.queue_changed.emit()
        self._open()

    def play_in_order(self, paths, start):
        """Episodes of a show: never shuffled."""
        self.watched.shuffle = False
        self.play_paths(paths, start)

    def enqueue(self, paths, next_=False):
        paths = list(paths)
        if not paths:
            return
        videos = [p for p in paths if self._queue_for(p) is self.watched]
        songs = [p for p in paths if self._queue_for(p) is self.songs]
        if songs:
            (self.songs.add_next if next_ else self.songs.add)(songs)
        if videos:
            if self.queue is not self.watched and not self.waiting:
                self.watched.clear()                        # what was watched before is over
                self.waiting = True
            (self.watched.add_next if next_ else self.watched.add)(videos)
        if not self.active:
            self._use(self.songs if songs or not videos else self.watched)
        self._prepare()                 # adding never starts anything: that is what Play is for
        self.queue_changed.emit()

    def _queue_for(self, path):
        return self.watched if is_remote(path) or is_video(path) else self.songs

    def is_song(self, path):
        return self._queue_for(path) is self.songs

    def use_songs(self):
        self._use(self.songs)

    def _use(self, q):
        self.queue = q
        if q is self.watched:
            self.waiting = False

    def play_uid(self, uid):
        self.save_position()
        if q := self._holding(uid):
            self._use(q)
            q.goto(uid)
            self._open()

    def _open(self, paused=False, start=None, again=False):
        it = self.queue.current
        if not it:
            return self.stop()
        if not again:
            self.retries = 0
        if start is None:
            start = self.lib.position(it.path) if self.lib.get("resume") else 0
        self.tracks, self.duration = [], 0.0
        try:
            self.entry = self.engine.play_url(it.path, start, paused, self.headers.get(it.path)) if is_remote(it.path) \
                else self.engine.play(it.path, start, paused)
        except (OSError, ValueError, RuntimeError):
            return self._failed()
        self.entries = {self.entry: it.uid}
        # mpv tells only changes: after a stop its "pause" is what it was, and nothing would correct ours
        self.active, self.paused, self.buffering = True, paused, None
        self._prepare()
        self.track_changed.emit()

    def _prepare(self):
        """Hand the engine the next song, for playback without a gap. Videos are opened when their turn comes."""
        it, now = self.queue.peek(), self.queue.current
        if not self.active or not now:
            return
        current_remote, next_remote = is_remote(now.path), bool(it and is_remote(it.path))
        # Keep the network allow-list unchanged while any file in the queue is playing.
        path = it.path if it and not self.stop_after and not current_remote and not next_remote and not is_video(it.path) and not is_video(now.path) else None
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
        # mpv tells only changes: the same song again (repeat one) has the same length and tracks, and is never reported
        self.duration = self.engine.value("duration", self.duration)
        self.tracks = self.engine.value("track-list", self.tracks)
        self.apply_sound()              # a video has no pitch of its own
        self.state_changed.emit()

    def _ended(self, entry, reason):
        if entry != self.entry or reason == "stop":
            return
        if self.remote and (reason == "error" or self.duration and self.time < self.duration - max(30, self.duration * 0.03)):
            return self._broken_off()
        if reason == "error":
            return self._failed()
        if self.path:
            self._store(0, done=True)
        if self.stop_after:
            self.stop_after = False
            return self.stop()
        if len(self.entries) < 2:                       # else the engine goes on by itself
            self._advance()

    def _advance(self):
        if self.queue.next(auto=True):
            self._open()
        elif self.waiting and self.watched.items:
            self._use(self.watched)
            self.watched.current = self.watched.order[0]
            self._open()
        else:
            self.stop()
            self.finished.emit()

    def _broken_off(self):
        """A stream ended long before its end, or did not open: taken up again where it was, then given up."""
        at = max(self.time, self.broke_at if self.retries else 0)
        if at > self.broke_at + 30:                     # it went on well after the last time
            self.retries = 0
        self.broke_at = at
        if self.retries >= self.RETRIES:
            self.stop()
            return self.gave_up.emit("This source stopped sending." if at else "This source could not be opened.")
        self.retries += 1
        entry = self.entry
        self.buffering = 0
        self.state_changed.emit()
        QTimer.singleShot(700 * self.retries, lambda: self.active and self.entry == entry and self._open(start=at, again=True, paused=self.paused))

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
        elif name == "cache-buffering-state":
            self.fill = value
            if self.buffering is not None:
                self._buffer(value or 0)
        elif name == "paused-for-cache":
            self._buffer(getattr(self, "fill", 0) or 0 if value else None)
        self.state_changed.emit()

    def _buffer(self, percent):
        if percent is None and self.buffering is not None:
            self.engine.osd("")
        self.buffering = percent if self.active else None

    # ---- transport
    def toggle(self):
        if self.active and self.buffering is not None and not self.paused:
            return self.state_changed.emit()            # it waits for data and goes on by itself; pausing here looked like "stuck"
        if not self.active and self.reopen and self.reopen():
            return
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

    def seek(self, seconds, relative=False, exact=True):
        if self.active:
            self.engine.seek(seconds, relative, exact)

    def set_volume(self, v, save=True):
        self.volume = max(0, min(100, round(v)))
        self.engine.set("volume", self.volume * 10 ** (self.boost / 60))      # mpv's volume is cubic
        if save:
            self.lib.set("volume", self.volume)
            if self.muted and v:
                self.set_muted(False)
            self.state_changed.emit()

    def set_boost(self, db):
        self.boost = db
        self.set_volume(self.volume, save=False)
        self.engine.osd(f"Volume boost: {db:+d} dB" if db else "Volume boost: off")

    @property
    def muted(self):
        return self.lib.get("muted")

    def set_muted(self, on):
        self.lib.set("muted", on)
        self.engine.set("mute", on)
        self.state_changed.emit()

    def set_shuffle(self, on):
        self.queue.set_shuffle(on)
        if self.queue is self.songs:
            self.lib.set("shuffle", on)
        self._prepare()
        self.state_changed.emit()

    def cycle_repeat(self):
        self.queue.repeat = {"off": "all", "all": "one", "one": "off"}[self.queue.repeat]
        if self.queue is self.songs:
            self.lib.set("repeat", self.queue.repeat)
        self._prepare()
        self.state_changed.emit()

    # ---- queue edits
    def _holding(self, uid):
        return next((q for q in (self.songs, self.watched) if q.by_uid(uid)), None)

    def remove(self, uids):
        was, q = self.active, uids and self._holding(uids[0])
        if not q:
            return
        if q.remove(uids) and q is self.queue:
            if was and not self.paused and self.queue.current:
                self._open()
            else:
                self.stop()
        else:
            self._prepare()
        self.queue_changed.emit()

    def move(self, uids, row):
        self.songs.move(uids, row)
        self._prepare()
        self.queue_changed.emit()

    def clear(self):
        """Empty the queue of songs. What is being watched goes on."""
        self.save_position()
        self.songs.clear()
        if self.queue is self.songs:
            self.stop()
        self.queue_changed.emit()

    # ---- sound
    def set_eq(self, gains):
        self.eq = [max(-12, min(12, int(g))) for g in gains]
        self._sound_soon()
        self.eq_saver.start()

    def set_pitch_follows(self, on):
        self.pitch_follows = bool(on)
        self.lib.set("pitch_follows", self.pitch_follows)
        self._sound_soon()

    def set_pitch(self, semitones):
        self.pitch = max(-12.0, min(12.0, round(semitones * 2) / 2))
        self._sound_soon()

    def _sound_soon(self):
        """A slider sends many values; the filters are rebuilt at most eleven times a second."""
        if not self.sound_timer.isActive():
            self.sound_timer.start()

    def apply_sound(self):
        """Speed, pitch and equaliser as mpv has them. Without pitch correction, playing faster also sounds higher; that
        gives the pitch, and a tempo filter behind it brings the speed to what was asked for."""
        own = self.pitch if not self.video else 0
        follows = self.pitch_follows and not self.video
        factor = 2 ** (own / 12) * (self.speed if follows else 1)
        shifted = follows or bool(own)
        filters = []
        if chain := ",".join(f"equalizer=f={hz}:t=o:w=1.2:g={g}" for hz, g in zip(EQ_BANDS, self.eq) if g):
            filters.append(f"lavfi=[{chain}]")
        if shifted and abs(self.speed / factor - 1) > 0.001:
            filters.append(f"scaletempo=scale={self.speed / factor:.5f}:speed=none")
        want = {"audio-pitch-correction": not shifted, "af": ",".join(filters), "speed": factor if shifted else self.speed}
        for name, value in want.items():
            if self.sound.get(name) != value:       # setting the same filters again would click
                self.engine.set(name, value)
        self.sound = want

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
        q = self.songs
        on = self.active and self.queue is q
        self.lib.set("session", {"paths": [i.path for i in q.items], "index": q.items.index(q.current) if q.current in q.items else -1,
                                 "time": self.time if on else self.lib.position(q.current.path) if q.current else 0})

    def restore_session(self):
        """Bring back the last queue, paused where it was."""
        s = self.lib.get("session") or {}
        at = s.get("index", -1)
        kept = [(n, p) for n, p in enumerate(s.get("paths") or ()) if self._queue_for(p) is self.songs]    # older versions kept videos too
        if kept:
            now = next((i for i, (n, _) in enumerate(kept) if n == at), -1)
            self.songs.replace([p for _, p in kept], now)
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
        self.speed = round(max(0.25, min(4, v)), 2)
        self._sound_soon()
        self.engine.osd(f"Speed: {self.speed:g}x")
        self.state_changed.emit()

    def set_stop_after(self, on):
        self.stop_after = on
        self._prepare()


def is_remote(path):
    return urlsplit(str(path or "")).scheme in ("http", "https")


def ten_bands(gains):
    """An equaliser saved with fewer bands (versions before 1.3 had five), spread over today's."""
    gains, n = list(gains), len(EQ_BANDS)
    if len(gains) == n:
        return gains
    if len(gains) < 2:
        return [0] * n
    out = []
    for i in range(n):
        at = i * (len(gains) - 1) / (n - 1)
        k = min(int(at), len(gains) - 2)
        out.append(round(gains[k] + (gains[k + 1] - gains[k]) * (at - k)))
    return out


LANGUAGES = {"eng": "English", "en": "English", "srp": "Serbian", "scc": "Serbian", "sr": "Serbian", "hrv": "Croatian", "scr": "Croatian",
             "hr": "Croatian", "bos": "Bosnian", "bs": "Bosnian", "ger": "German", "deu": "German", "de": "German", "fre": "French",
             "fra": "French", "fr": "French", "spa": "Spanish", "es": "Spanish", "ita": "Italian", "it": "Italian", "rus": "Russian",
             "ru": "Russian", "jpn": "Japanese", "ja": "Japanese", "por": "Portuguese", "pt": "Portuguese", "slv": "Slovenian",
             "mac": "Macedonian", "mkd": "Macedonian", "gre": "Greek", "ell": "Greek", "tur": "Turkish", "hun": "Hungarian",
             "kor": "Korean", "ko": "Korean", "chi": "Chinese", "zho": "Chinese", "zh": "Chinese", "pol": "Polish", "pl": "Polish",
             "cze": "Czech", "ces": "Czech", "cs": "Czech", "slo": "Slovak", "slk": "Slovak", "sk": "Slovak", "rum": "Romanian",
             "ron": "Romanian", "ro": "Romanian", "bul": "Bulgarian", "bg": "Bulgarian", "ukr": "Ukrainian", "uk": "Ukrainian",
             "dut": "Dutch", "nld": "Dutch", "nl": "Dutch", "swe": "Swedish", "sv": "Swedish", "dan": "Danish", "da": "Danish",
             "nor": "Norwegian", "nob": "Norwegian", "no": "Norwegian", "fin": "Finnish", "fi": "Finnish", "ara": "Arabic", "ar": "Arabic",
             "heb": "Hebrew", "he": "Hebrew", "hin": "Hindi", "hi": "Hindi", "tam": "Tamil", "ta": "Tamil", "tel": "Telugu", "te": "Telugu",
             "tha": "Thai", "th": "Thai", "vie": "Vietnamese", "vi": "Vietnamese", "ind": "Indonesian", "id": "Indonesian",
             "tr": "Turkish", "el": "Greek", "hu": "Hungarian", "sl": "Slovenian", "mk": "Macedonian", "lat": "Latin", "cat": "Catalan"}
FAMILIAR = ("English", "Serbian", "Croatian", "Bosnian", "German", "French", "Italian", "Spanish", "Portuguese", "Russian", "Polish",
            "Turkish", "Hungarian", "Greek", "Hindi", "Japanese", "Korean", "Chinese")


def language(code):
    """"sr-Latn" and "srp" are both Serbian."""
    code = str(code or "")
    return LANGUAGES.get(code.lower()) or LANGUAGES.get(code.lower().split("-")[0], code)


def codes_of(name):
    return [code for code, n in LANGUAGES.items() if n == name]


def track_name(t):
    parts = [language(t.get("lang")), t.get("title") or ""]
    detail = [t.get("codec") or ""]
    if n := t.get("demux-channel-count"):
        detail.append({1: "mono", 2: "stereo", 6: "5.1", 8: "7.1"}.get(n, f"{n} ch"))
    name = " · ".join(p for p in parts if p) or f"Track {t['id']}"
    return f"{name} ({', '.join(d for d in detail if d)})" if any(detail) else name
