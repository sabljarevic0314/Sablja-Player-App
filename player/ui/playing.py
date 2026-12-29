"""What plays now: the picture of a video, or a song's cover. And the player bar."""

import os

from PySide6.QtCore import QPoint, QRect, Qt, QTimer, Signal
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import (QApplication, QComboBox, QFileDialog, QGridLayout, QHBoxLayout, QMenu, QStackedWidget, QToolButton,
                               QVBoxLayout, QWidget)

from .. import addons
from ..config import DATA
from ..control import LANGUAGES, track_name
from ..media import SUBS, clock
from .core import Elided, Slider, button, label, row, set_icon, tool
from .music import draw_cover
from .theme import P, icon
from .tracks import describe


class Screen(QWidget):
    """The native window mpv draws in. mpv's own window lies inside and lets the mouse through."""
    moved, clicked, twice, wheel = Signal(), Signal(), Signal(), Signal(int)

    def __init__(self):
        super().__init__()
        self.setAttribute(Qt.WidgetAttribute.WA_DontCreateNativeAncestors)
        self.setAttribute(Qt.WidgetAttribute.WA_NativeWindow)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.setMouseTracking(True)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.once = QTimer(self, singleShot=True, timeout=self.clicked.emit)
        self.at = None

    def paintEvent(self, _):
        QPainter(self).fillRect(self.rect(), Qt.GlobalColor.black)

    def mouseMoveEvent(self, e):
        if e.globalPosition().toPoint() != self.at:         # Windows repeats the last position when windows change
            self.at = e.globalPosition().toPoint()
            self.moved.emit()

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and not self.once.property("skip"):
            self.once.start(QApplication.doubleClickInterval())
        self.once.setProperty("skip", False)

    def mouseDoubleClickEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self.once.stop()
            self.once.setProperty("skip", True)
            self.twice.emit()

    def wheelEvent(self, e):
        self.wheel.emit(1 if e.angleDelta().y() > 0 else -1)


class Art(QWidget):
    def __init__(self, covers, size, big=False):
        super().__init__()
        self.covers, self.big, self.path, self.icon = covers, big, None, "song"
        if not big:
            self.setFixedSize(size, size)
        covers.ready.connect(self._ready)

    def _ready(self, path):
        if path == self.path:
            self.update()

    def put(self, path, icon_name="song"):
        self.path, self.icon = path, icon_name
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        side = min(self.width(), self.height(), 520)
        box = QRect((self.width() - side) // 2, (self.height() - side) // 2, side, side)
        pm = None
        if self.path:
            pm = self.covers.get(self.path, self.covers.BIG if self.big else self.covers.SMALL)
            if not pm and self.big:
                pm = self.covers.mem.get((self.path, self.covers.SMALL))
        draw_cover(p, box, pm, self.icon, 18 if self.big else 8)


class PlayingPage(QWidget):
    def __init__(self, ctx):
        super().__init__(objectName="page")
        self.ctx = ctx
        self.stack = QStackedWidget()
        self.screen = Screen()
        self.art = Art(ctx.covers, 0, big=True)
        self.title, self.line = label(name="title", wrap=True), label(muted=True, wrap=True)
        for w in (self.title, self.line):
            w.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.song = QWidget()
        lay = QVBoxLayout(self.song)
        lay.setContentsMargins(40, 40, 40, 30)
        lay.addWidget(self.art, 1)
        lay.addSpacing(14)
        lay.addWidget(self.title)
        lay.addWidget(self.line)
        self.stack.addWidget(self.song)
        self.stack.addWidget(self.screen)
        self.episodes = QComboBox()
        self.episodes.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.episodes.setMinimumWidth(320)
        self.episodes.activated.connect(self._pick)
        self.play_episode = None
        self.subtitles = button("Subtitles", self._subtitles, icon_name="tracks")
        self.browse = button("Back to title", lambda: ctx.go("streaming"), icon_name="back")
        self.strip = row(self.browse, None, self.episodes, self.subtitles, spacing=8)
        self.strip.layout().setContentsMargins(16, 8, 16, 8)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self.stack, 1)
        lay.addWidget(self.strip)

    def _pick(self, i):
        if self.play_episode:
            self.play_episode(i)

    def _subtitles(self):
        m = tracks_menu(self.ctx)
        m.exec(self.subtitles.mapToGlobal(QPoint(0, -m.sizeHint().height())))

    def refresh(self):
        c = self.ctx.control
        self.stack.setCurrentWidget(self.screen if c.video else self.song)
        found = self.ctx.episodes()
        self.play_episode = found[2] if found else None
        if found:
            labels, index, _ = found
            if labels != [self.episodes.itemText(i) for i in range(self.episodes.count())]:
                self.episodes.clear()
                self.episodes.addItems(labels)
            self.episodes.setCurrentIndex(index)
        self.episodes.setVisible(bool(found))
        self.subtitles.setVisible(c.video)
        self.browse.setVisible(bool(self.ctx.streamed()))
        self.strip.setVisible(not self.ctx.isFullScreen() and (c.video or bool(self.ctx.streamed())))
        if not c.video:
            t = self.ctx.current()
            title, line = describe(t) if t else ("Nothing is playing", "Play something from Music, or drop a file on the window.")
            self.title.setText(title)
            self.line.setText(line)
            self.art.put(t.path if t else None)


def jump(control, seconds):
    b = QToolButton(text=f"{seconds:+d}s", toolTip=f"{'Forward' if seconds > 0 else 'Back'} {abs(seconds)} seconds")
    b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    b.clicked.connect(lambda: control.seek(seconds, True))
    return b


class Bar(QWidget):
    """Buttons, place and volume, under every page. Over the picture in full screen."""

    def __init__(self, ctx):
        super().__init__(objectName="bar")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.ctx = ctx
        c = self.c = ctx.control
        self.art = Art(ctx.covers, 56)
        self.art.setCursor(Qt.CursorShape.PointingHandCursor)
        self.art.mouseReleaseEvent = lambda _: ctx.go("playing")
        self.title, self.line = Elided(), Elided(muted=True)
        words = QWidget()
        lay = QVBoxLayout(words)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(1)
        lay.addStretch()
        lay.addWidget(self.title)
        lay.addWidget(self.line)
        lay.addStretch()
        left = QWidget()
        lay = QHBoxLayout(left)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)
        lay.addWidget(self.art)
        lay.addWidget(words, 1)

        self.shuffle = tool("shuffle", "Shuffle (S)", lambda: c.set_shuffle(not c.queue.shuffle), 16)
        self.repeat = tool("repeat", "Repeat (R)", c.cycle_repeat, 16)
        self.play = tool("play", "Play / pause (Space)", c.toggle, 20)
        self.play.setObjectName("play")
        buttons = row(None, self.shuffle, tool("prev", "Previous (Ctrl+Left)", lambda: ctx.step(-1)), jump(c, -10), self.play,
                      jump(c, 10), tool("next", "Next (Ctrl+Right)", lambda: ctx.step(1)), self.repeat, None, spacing=6)
        self.now, self.end = label("0:00", muted=True), label("0:00", muted=True)
        for w, side in ((self.now, Qt.AlignmentFlag.AlignRight), (self.end, Qt.AlignmentFlag.AlignLeft)):
            w.setMinimumWidth(56)
            w.setAlignment(side | Qt.AlignmentFlag.AlignVCenter)
        self.seek = Slider(0, show_time=True)
        self.seek.setAccessibleName("Position")
        self.wanted = None                                          # while dragging: seek at most every 80 ms
        self.seeker = QTimer(self, interval=80, timeout=self._seek)
        self.seek.moved.connect(self._want)
        middle = QWidget()
        lay = QVBoxLayout(middle)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(buttons)
        line = row(self.now, self.seek, self.end, spacing=8)
        line.layout().setStretch(1, 1)
        lay.addWidget(line)

        self.tracks = tool("tracks", "Audio, subtitles and speed", self._tracks_menu)
        self.mute = tool("volume", "Mute (M)", lambda: c.set_muted(not c.muted))
        self.volume = Slider(100)
        self.volume.setAccessibleName("Volume")
        self.volume.setFixedWidth(110)
        self.volume.moved.connect(c.set_volume)
        self.full = tool("full", "Full screen (F)", ctx.toggle_full)
        right = row(None, self.tracks, self.mute, self.volume, self.full, spacing=4)

        grid = QGridLayout(self)
        grid.setContentsMargins(16, 10, 16, 10)
        grid.setHorizontalSpacing(20)
        for col, (w, stretch) in enumerate(((left, 3), (middle, 5), (right, 3))):
            w.setMinimumWidth(230)
            grid.addWidget(w, 0, col)
            grid.setColumnStretch(col, stretch)
        self.setFixedHeight(96)
        self.clock = QTimer(self, interval=200, timeout=self.tick)
        self.clock.start()
        self.refresh()

    def refresh(self):
        c, t = self.c, self.ctx.current()
        title, line = describe(t) if t else ("Sablja Player", "")
        self.title.put(title)
        self.line.put(line)
        self.art.put(t.path if t else None, "video" if c.video else "song")
        self.play.setIcon(icon("play" if c.paused or not c.active else "pause", 20, P["on_accent"]))
        set_icon(self.shuffle, "shuffle", P["accent"] if c.queue.shuffle else P["muted"])
        set_icon(self.repeat, "repeat_one" if c.queue.repeat == "one" else "repeat", P["muted"] if c.queue.repeat == "off" else P["accent"])
        self.repeat.setToolTip({"off": "Repeat: off (R)", "all": "Repeat: all (R)", "one": "Repeat: one (R)"}[c.queue.repeat])
        set_icon(self.mute, "mute" if c.muted or not c.volume else "volume")
        if not self.volume.isSliderDown():
            self.volume.setValue(c.volume)
        self.volume.setToolTip(f"Volume {c.volume}%")
        self.tracks.setEnabled(c.active)
        self.full.setVisible(c.video or self.ctx.isFullScreen())
        set_icon(self.full, "window" if self.ctx.isFullScreen() else "full")
        self.tick()

    def tick(self):
        c = self.c
        self.seek.setEnabled(c.active and c.duration > 0)
        self.seek.setMaximum(int(c.duration * 1000))
        now = self.wanted / 1000 if self.wanted is not None else c.time if c.active else 0
        if not self.seek.isSliderDown():
            self.seek.setValue(int(now * 1000))
        self.now.setText(clock(now))
        self.end.setText(clock(c.duration))

    def _want(self, ms):
        self.wanted = ms
        if not self.seeker.isActive():
            self._seek()
            self.wanted = ms
            self.seeker.start()

    def _seek(self):
        if self.wanted is None:
            self.seeker.stop()
        else:
            self.c.seek(self.wanted / 1000)
            self.wanted = None

    def _tracks_menu(self):
        m = tracks_menu(self.ctx)
        m.exec(self.tracks.mapToGlobal(self.tracks.rect().topLeft()) - QPoint(0, m.sizeHint().height()))




def _check(m, text, on, slot):
    a = m.addAction(text.replace("&", "&&"), slot)
    a.setCheckable(True)
    a.setChecked(bool(on))
    return a


def tracks_menu(ctx):
    """Audio track, subtitles, speed."""
    c, m = ctx.control, QMenu(ctx)
    sounds, subs = c.tracks_of("audio"), c.tracks_of("sub")
    if len(sounds) > 1 or c.video:
        m.addSection("Audio")
        for t in sounds:
            _check(m, track_name(t), t["id"] == c.aid, lambda i=t["id"]: c.select("aid", i))
        if not sounds:
            m.addAction("No sound in this file").setEnabled(False)
    if c.video:
        m.addSection("Subtitles")
        _check(m, "Off", not c.sid, lambda: c.select("sid", False))
        for t in subs:
            _check(m, track_name(t), t["id"] == c.sid, lambda i=t["id"]: c.select("sid", i))
        m.addAction("Load a subtitle file…", lambda: load_subtitles(ctx))
        online_subtitles(ctx, m)
        m.addSeparator()
    sp = m.addMenu(f"Speed: {c.speed:g}x")
    for v in (0.5, 0.75, 1, 1.25, 1.5, 1.75, 2):
        _check(sp, f"{v:g}x", abs(c.speed - v) < 0.01, lambda v=v: c.set_speed(v))
    if c.video:
        m.addAction("Leave full screen" if ctx.isFullScreen() else "Full screen", ctx.toggle_full)
    return m


def online_subtitles(ctx, m):
    """What the subtitle add-ons have for the stream that plays, by language; English and the local languages first."""
    s = ctx.streamed()
    found = s["subtitles"] if s else []
    if not found:
        return
    groups = {}
    for x in found:
        code = str(x.get("lang") or "")
        groups.setdefault(LANGUAGES.get(code, code or "Unknown"), []).append(x["url"])
    first = ("English", "Serbian", "Croatian", "Bosnian")
    top = m.addMenu("Online subtitles")
    for name in sorted(groups, key=lambda n: (first.index(n) if n in first else len(first), n)):
        lang = top.addMenu(name.replace("&", "&&"))
        for n, url in enumerate(groups[name][:8], 1):
            lang.addAction(f"Version {n}", lambda url=url: fetch_subtitles(ctx, url))


def fetch_subtitles(ctx, url):
    """Downloaded to a file first, so that the player never has to open a subtitle from the internet itself."""
    def work():
        data = addons.fetch_bytes(url)
        folder = DATA / "subs"
        folder.mkdir(parents=True, exist_ok=True)
        file = folder / "online.srt"
        file.write_bytes(data)
        return str(file)

    def done(file, error):
        if error:
            return ctx.toast("The subtitles could not be downloaded")
        ctx.control.add_subtitles(file)

    ctx.pages["streaming"].submit(work, done)


def load_subtitles(ctx):
    file, _ = QFileDialog.getOpenFileName(ctx, "Load subtitles", os.path.dirname(ctx.control.path or ""),
                                          "Subtitles (" + " ".join("*" + s for s in sorted(SUBS)) + ")")
    if file:
        ctx.control.add_subtitles(file)
