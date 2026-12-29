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
RECONNECT = ",reconnect=1,reconnect_streamed=1,reconnect_delay_max=8"       # a dropped connection is taken up again
MB = 1024 * 1024
# How much is read before it is needed. A file on this PC only has to outlast a drive that wakes up or is busy elsewhere.
READ_LOCAL = {"cache": "auto", "demuxer-readahead-secs": 20, "demuxer-max-bytes": 128 * MB, "demuxer-max-back-bytes": 32 * MB,
              "cache-pause-initial": False, "http-header-fields": []}
READ_REMOTE = {"cache": "yes", "demuxer-readahead-secs": 20, "demuxer-max-bytes": 256 * MB, "demuxer-max-back-bytes": 64 * MB,
               "cache-pause-initial": True, "cache-pause-wait": 3}
READ_TORRENT = READ_REMOTE | {"demuxer-max-bytes": 96 * MB, "demuxer-max-back-bytes": 32 * MB,      # already on the drive: no second copy in memory
                               "cache-pause-wait": 1}


class Engine(QObject):
    started = Signal(int)               # entry id: this file is being opened
    loaded = Signal()                   # its tracks and length are known
    ended = Signal(int, str)            # entry id, "eof" / "error" / "stop"
    changed = Signal(str, object)       # one of WATCH
    _wake = Signal()

    WATCH = ("pause", "duration", "track-list", "aid", "sid", "paused-for-cache", "cache-buffering-state")

    def __init__(self, wid=None, **options):
        super().__init__()
        collector.start()
        opts = dict(vo="gpu", gpu_context="d3d11", hwdec="auto-safe", audio_display="no", force_window="no", keep_open="no", idle="yes",
                    osd_bar=False, gapless_audio="weak", prefetch_playlist="yes", input_default_bindings=False, input_vo_keyboard=False,
                    input_cursor=False, input_media_keys=False, osd_level=1, osd_font_size=34, osd_duration=1200,
                    sub_auto="fuzzy", stream_buffer_size="1MiB", screenshot_format="png", sub_codepage="cp1250", volume_max=200, cursor_autohide="no", audio_client_name="Sablja Player",
                    reset_on_next_file="aid,vid,sid,sub-delay,audio-delay")
        # mpv's usual two-step scaler mixes up the colours of a picture from the graphics card that is turned by 90 or 270 degrees
        opts["cscale"] = "bicubic_fast"
        opts |= LOCAL_ONLY | options
        if wid:
            opts["wid"] = str(int(wid))
        self.mpv = mpv.MPV(**opts)
        self.time = 0.0
        self.ready = 0.0                # up to where a stream is loaded, in seconds
        self.remote = False
        self.events = deque()
        self._wake.connect(self._deliver, Qt.ConnectionType.QueuedConnection)
        self.mpv.observe_property("time-pos", self._on_time)
        self.mpv.observe_property("demuxer-cache-time", self._on_ready)
        for name in self.WATCH:
            self.mpv.observe_property(name, self._on_property)
        self.mpv.event_callback("start-file", "file-loaded", "end-file")(self._on_event)

    # ---- mpv's thread
    def _on_time(self, _name, value):
        if value is not None:
            self.time = value

    def _on_ready(self, _name, value):
        self.ready = value or 0.0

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

    def _load(self, path, mode, start=0, remote=False, headers=None):
        if remote:
            # Remote playback is entered only through an explicit HTTP(S) stream result.
            self.mpv._set_property("demuxer-lavf-o", REMOTE_PROTOCOLS)
            self.mpv._set_property("stream-lavf-o", REMOTE_PROTOCOLS + RECONNECT)
            # The app's own torrent server may keep a request waiting for long; any other server is given up sooner.
            own = urlsplit(path).hostname == "127.0.0.1"
            self.mpv._set_property("network-timeout", 300 if own else 30)
            # A few seconds are gathered at the start and after running dry, instead of stuttering from piece to piece.
            self._tune((READ_TORRENT if own else READ_REMOTE) | {"http-header-fields": [f"{k}: {v}" for k, v in (headers or {}).items()]})
        else:
            if not os.path.isfile(path):
                raise FileNotFoundError(path)
            self.mpv._set_property("demuxer-lavf-o", LOCAL_ONLY["demuxer_lavf_o"])
            self.mpv._set_property("stream-lavf-o", LOCAL_ONLY["stream_lavf_o"])
            self._tune(READ_LOCAL)
        self.remote = remote
        opts = f"start={start:.2f}" if start else ""
        args = ["loadfile", path, mode, *([-1] if self.mpv.mpv_version_tuple >= (0, 38, 0) else []), opts]
        return self.mpv.command(*args)["playlist_entry_id"]

    def _tune(self, options):
        for name, value in options.items():
            self.set(name, value)

    def play(self, path, start=0, paused=False):
        """Open a file at once. Returns its entry id."""
        self.mpv.pause = paused
        return self._load(path, "replace", start)

    def play_url(self, url, start=0, paused=False, headers=None):
        """Open a direct HTTP(S) stream returned by an installed add-on."""
        parsed = urlsplit(str(url))
        if parsed.scheme not in ("http", "https") or not parsed.netloc or parsed.username or parsed.password:
            raise ValueError("Only direct HTTP and HTTPS streams can be opened")
        self.mpv.pause = paused
        return self._load(url, "replace", start, remote=True, headers=headers)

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

    def seek(self, seconds, relative=False, exact=True):
        """exact=False goes to the nearest whole picture: at once, for dragging and for streams."""
        if self.do("seek", seconds, ("relative" if relative else "absolute") + ("+exact" if exact and not self.remote else "+keyframes")):
            self.time = max(0.0, self.time + seconds if relative else seconds)

    def osd(self, text, ms=-1):
        self.do("show-text", text, ms)

    def close(self):
        self.mpv.terminate()
        self.events.clear()
