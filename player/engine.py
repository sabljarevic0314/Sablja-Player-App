"""The playback engine: local files by default, with explicit HTTP(S) playback for selected add-on streams. Its events
arrive on mpv's thread, wait in a deque, and leave as Qt signals once a bare "wake" signal reaches the UI thread."""

import os
from urllib.parse import urlsplit
from collections import deque

from PySide6.QtCore import QObject, Qt, Signal

from . import collector
from .config import ENGINE

os.environ["PATH"] = str(ENGINE) + os.pathsep + os.environ["PATH"]      # where python-mpv looks for libmpv-2.dll
import mpv  # noqa: E402

LOCAL_ONLY = {
    "config": False, "load_scripts": False,     # libmpv has its internet helper (ytdl) off by itself
    # what a file may point to (HLS and similar lists) must be on this PC as well
    "demuxer_lavf_o": "protocol_whitelist=[file,crypto,data,subfile,concat]",
    "stream_lavf_o": "protocol_whitelist=[file,crypto,data,subfile,concat]",
}
REMOTE_PROTOCOLS = "protocol_whitelist=[file,http,https,tcp,tls,crypto,data,subfile,concat]"


class Engine(QObject):
    started = Signal(int)               # entry id: this file is being opened
    loaded = Signal()                   # its tracks and length are known
    ended = Signal(int, str)            # entry id, "eof" / "error" / "stop"
    changed = Signal(str, object)       # pause, duration, track-list, aid, sid, speed
    _wake = Signal()

    WATCH = ("pause", "duration", "track-list", "aid", "sid", "speed")

    def __init__(self, wid=None, **options):
        super().__init__()
        collector.start()
        opts = dict(vo="gpu", gpu_context="d3d11", hwdec="auto-safe", audio_display="no", force_window="no", keep_open="no", idle="yes",
                    osd_bar=False, gapless_audio="weak", prefetch_playlist="yes", input_default_bindings=False, input_vo_keyboard=False,
                    input_cursor=False, input_media_keys=False, osd_level=1, osd_font_size=34, osd_duration=1200,
                    sub_auto="fuzzy", sub_codepage="cp1250", volume_max=100, cursor_autohide="no", audio_client_name="Sablja Player",
                    reset_on_next_file="aid,vid,sid,sub-delay,audio-delay,speed")
        opts |= LOCAL_ONLY | options
        if wid:
            opts["wid"] = str(int(wid))
        self.mpv = mpv.MPV(**opts)
        self.time = 0.0
        self.events = deque()
        self._wake.connect(self._deliver, Qt.ConnectionType.QueuedConnection)
        self.mpv.observe_property("time-pos", self._on_time)
        for name in self.WATCH:
            self.mpv.observe_property(name, self._on_property)
        self.mpv.event_callback("start-file", "file-loaded", "end-file")(self._on_event)

    # ---- mpv's thread
    def _on_time(self, _name, value):
        if value is not None:
            self.time = value

    def _post(self, *event):
        self.events.append(event)
        self._wake.emit()

    def _on_property(self, name, value):
        self._post("changed", name, value)

    def _on_event(self, event):
        kind, data = event.event_id.value, event.data
        if kind == mpv.MpvEventID.START_FILE:
            self.time = 0.0
            self._post("started", data.playlist_entry_id)
        elif kind == mpv.MpvEventID.FILE_LOADED:
            self._post("loaded")
        elif kind == mpv.MpvEventID.END_FILE:
            self._post("ended", data.playlist_entry_id, {data.EOF: "eof", data.ERROR: "error"}.get(data.reason, "stop"))

    # ---- the UI's thread
    def _deliver(self):
        while self.events:
            name, *args = self.events.popleft()
            getattr(self, name).emit(*args)

    def _load(self, path, mode, start=0, remote=False):
        if remote:
            # Remote playback is entered only through an explicit HTTP(S) stream result.
            self.mpv._set_property("demuxer-lavf-o", REMOTE_PROTOCOLS)
            self.mpv._set_property("stream-lavf-o", REMOTE_PROTOCOLS)
        else:
            if not os.path.isfile(path):
                raise FileNotFoundError(path)
            self.mpv._set_property("demuxer-lavf-o", LOCAL_ONLY["demuxer_lavf_o"])
            self.mpv._set_property("stream-lavf-o", LOCAL_ONLY["stream_lavf_o"])
        opts = f"start={start:.2f}" if start else ""
        args = ["loadfile", path, mode, *([-1] if self.mpv.mpv_version_tuple >= (0, 38, 0) else []), opts]
        return self.mpv.command(*args)["playlist_entry_id"]

    def play(self, path, start=0, paused=False):
        """Open a file at once. Returns its entry id."""
        self.mpv.pause = paused
        return self._load(path, "replace", start)

    def play_url(self, url, start=0, paused=False):
        """Open a direct HTTP(S) stream returned by an installed add-on."""
        parsed = urlsplit(str(url))
        if parsed.scheme not in ("http", "https") or not parsed.netloc or parsed.username or parsed.password:
            raise ValueError("Only direct HTTP and HTTPS streams can be opened")
        self.mpv.pause = paused
        return self._load(url, "replace", start, remote=True)

    def set_next(self, path):
        """The file that follows the current one without a gap; None for nothing. Returns its entry id."""
        self.mpv.command("playlist-clear")          # keeps the playing one
        return self._load(path, "append") if path else 0

    def stop(self):
        self.mpv.command("stop")
        self.time = 0.0

    def set(self, name, value):
        try:
            self.mpv._set_property(name, value)
        except (AttributeError, ValueError, TypeError, RuntimeError, SystemError) as e:
            print(f"mpv: {name}={value}: {e}")

    def value(self, name, default=None):
        try:
            v = self.mpv._get_property(name)
        except Exception:                           # nothing is open
            return default
        return default if v is None else v

    def do(self, *command):
        """A command that may fail harmlessly, e.g. seeking when nothing plays. False when it did."""
        try:
            self.mpv.command(*command)
            return True
        except Exception:
            return False

    def seek(self, seconds, relative=False):
        if self.do("seek", seconds, "relative+exact" if relative else "absolute+exact"):
            self.time = max(0.0, self.time + seconds if relative else seconds)

    def osd(self, text):
        self.do("show-text", text)

    def close(self):
        self.mpv.terminate()
        self.events.clear()
