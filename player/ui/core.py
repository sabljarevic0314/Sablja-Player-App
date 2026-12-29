"""Small shared pieces: work from other threads, covers, sliders, buttons."""

import hashlib
import os
import threading
import time
from collections import OrderedDict, deque
from concurrent.futures import ThreadPoolExecutor

from PySide6.QtCore import QObject, QSize, Qt, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPixmap
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QLabel, QPushButton, QSlider, QStyle, QStyleOptionSlider, QToolButton, QToolTip, QWidget

from .. import frames, tags
from ..config import COVERS
from ..media import clock
from ..quality import SEEDERS
from .theme import P, icon


class Bridge(QObject):
    """post(fn, ...) from any thread runs fn on the UI's thread."""
    _wake = Signal()

    def __init__(self):
        super().__init__()
        self.jobs = deque()
        self._wake.connect(self._run, Qt.ConnectionType.QueuedConnection)

    def post(self, fn, *args):
        self.jobs.append((fn, args))
        self._wake.emit()

    def _run(self):
        while self.jobs:
            fn, args = self.jobs.popleft()
            fn(*args)


class Covers(QObject):
    """Cover art, read by worker threads. Small ones are kept in the data folder, so the music drive can rest."""
    ready = Signal(str)                 # path
    SMALL, BIG = 320, 900

    def __init__(self, bridge):
        super().__init__()
        self.bridge = bridge
        self.pool = ThreadPoolExecutor(4)
        self.film_pool = ThreadPoolExecutor(2)  # apart, so that slow videos never hold up album covers
        self.one_frame = threading.Lock()
        self.mem = OrderedDict()        # (path, size) -> QPixmap, or None for "has no cover"
        self.asked = set()
        self.closed = False
        self.video_plays = False        # decoding other videos for their pictures waits until it is over
        COVERS.mkdir(parents=True, exist_ok=True)

    def get(self, path, size=SMALL):
        """The cover now, or None; when it is on its way, ready follows. size "film" or "show": a video's poster."""
        key = (path, size)
        if key in self.mem:
            self.mem.move_to_end(key)
            return self.mem[key]
        if key not in self.asked and not self.closed:
            self.asked.add(key)
            (self.film_pool if size in ("film", "show") else self.pool).submit(self._work, key)
        return None

    def _work(self, key):
        path, size = key
        image = None
        try:
            if not self.closed:
                image = self._load(path, size)
        except Exception:               # an unreadable picture is no picture
            pass
        self.bridge.post(self._done, key, image)

    def _load(self, path, size):
        st = os.stat(path)
        file = COVERS / (hashlib.sha1(f"{path}|{st.st_mtime_ns}".encode()).hexdigest() + ".jpg")
        if size in ("film", "show"):
            file = file.with_suffix(f".{size}.jpg")
        if size != self.BIG and file.exists():
            return QImage(str(file)) if file.stat().st_size else None
        if size in ("film", "show"):
            pic = frames.beside(path, 2 if size == "show" else 0)
            image = QImage(pic) if pic else QImage()
            if image.isNull():
                with self.one_frame:                # decoding is heavy: one video at a time, and none while one is watched
                    while self.video_plays and not self.closed:
                        time.sleep(0.25)
                    image = (None if self.closed else frames.grab(path)) or QImage()
        else:
            data = tags.cover(path)
            image = QImage.fromData(data) if data else QImage()
        if not image.isNull():
            side = size if size == self.BIG else self.SMALL
            image = image.scaled(side, side, Qt.AspectRatioMode.KeepAspectRatio if size == self.BIG
                                 else Qt.AspectRatioMode.KeepAspectRatioByExpanding, Qt.TransformationMode.SmoothTransformation)
        if size != self.BIG and not self.closed:
            tmp = file.with_suffix(f".{threading.get_ident()}.tmp")
            if image.isNull():
                tmp.write_bytes(b"")
            else:
                image.save(str(tmp), "JPG", 88)
            tmp.replace(file)
        return None if image.isNull() else image

    def _done(self, key, image):
        self.asked.discard(key)
        self.mem[key] = QPixmap.fromImage(image) if image is not None else None
        while len(self.mem) > 600:
            self.mem.popitem(last=False)
        self.ready.emit(key[0])

    def close(self):
        self.closed = True
        for p in (self.pool, self.film_pool):
            p.shutdown(wait=True, cancel_futures=True)


class Slider(QSlider):
    """Jumps to where it is clicked; the wheel is left to the owner."""
    moved = Signal(int)

    def __init__(self, maximum, show_time=False):
        super().__init__(Qt.Orientation.Horizontal)
        self.setRange(0, maximum)
        self.show_time = show_time
        self.setMouseTracking(show_time)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.ready = 0                      # how far a stream is loaded already

    def set_ready(self, value):
        if value != self.ready:
            self.ready = value
            self.update()

    def paintEvent(self, e):
        super().paintEvent(e)
        if self.ready > self.value() and self.maximum() > 0:
            a, b = (round(v / self.maximum() * (self.width() - 14)) + 14 for v in (self.value(), min(self.ready, self.maximum())))
            c = QColor(P["accent2"])
            c.setAlpha(110)
            QPainter(self).fillRect(a, self.height() // 2 - 1, max(0, b - a), 3, c)

    def _at(self, x):
        opt = QStyleOptionSlider()
        self.initStyleOption(opt)
        handle = self.style().subControlRect(QStyle.ComplexControl.CC_Slider, opt, QStyle.SubControl.SC_SliderHandle, self).width()
        return QStyle.sliderValueFromPosition(self.minimum(), self.maximum(), int(x - handle / 2), self.width() - handle)

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self.setSliderDown(True)
            self._go(e)

    def mouseMoveEvent(self, e):
        if self.show_time and self.maximum() > 0 and self.isEnabled():
            QToolTip.showText(e.globalPosition().toPoint() - self.rect().bottomLeft() * 2, clock(self._at(e.position().x()) / 1000), self)
        if self.isSliderDown():
            self._go(e)

    def mouseReleaseEvent(self, e):
        self.setSliderDown(False)

    def _go(self, e):
        v = self._at(e.position().x())
        self.setValue(v)
        self.moved.emit(v)

    def wheelEvent(self, e):
        e.ignore()


def tool(name, tip, slot=None, size=18, flat=False):
    """A round icon button. It takes no focus, so the space bar always means play/pause."""
    b = QToolButton(toolTip=tip)
    b.setAccessibleName(tip)
    b.name, b.px = name, size
    b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    if flat:
        b.setObjectName("flat")
    set_icon(b, name)
    if slot:
        b.clicked.connect(lambda: slot())
    return b


def set_icon(b, name, color=None, on=None):
    b.name = name
    b.setIcon(icon(name, b.px, color, on))
    b.setIconSize(QSize(b.px, b.px))


def button(text, slot, name=None, icon_name=None, primary=False):
    b = QPushButton(f" {text}" if icon_name else text)
    if primary or name:
        b.setObjectName("primary" if primary else name)
    if icon_name:
        b.icon_name, b.primary = icon_name, primary
        b.setIcon(icon(icon_name, 16, P["on_accent"] if primary else None))
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    b.setFocusPolicy(Qt.FocusPolicy.TabFocus)           # a click must not take the space bar from play/pause
    b.clicked.connect(lambda: slot())
    return b


def back_button(slot, text="Back"):
    """The way back, easy to see and to hit."""
    b = button(text, slot, name="back", icon_name="back")
    b.setToolTip("Back (Alt+Left)")
    return b


def tab(text, slot, icon_name=None):
    """One of the tabs on top of a section."""
    b = QPushButton(f" {text}" if icon_name else text, checkable=True, objectName="tab", cursor=Qt.CursorShape.PointingHandCursor)
    b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    if icon_name:
        b.tab_icon = icon_name
        b.setIcon(icon(icon_name, 16, P["muted"], P["accent"]))
    b.clicked.connect(lambda: slot())
    return b


def seeders_box(lib, changed):
    """Hides torrents that few people share. The choice is kept, and is the same wherever sources are listed."""
    box = QComboBox()
    box.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    box.setAccessibleName("Least number of seeders")
    box.setToolTip("Seeders (👤) are the people who share a torrent. With few of them it starts slowly or not at all.")
    for n in SEEDERS:
        box.addItem(f"{n}+ seeders" if n else "Any seeders", n)
    box.setCurrentIndex(max(0, box.findData(lib.get("stream_seeders"))))
    box.activated.connect(lambda _: (lib.set("stream_seeders", box.currentData()), changed()))
    return box


def popup(menu, at):
    """Show a menu and let it go afterwards; an empty one does not appear."""
    if menu.actions():
        menu.exec(at)
    menu.deleteLater()


def retheme(widget):
    """Icons are drawn in the theme's colours: draw those of widget's buttons again."""
    for b in widget.findChildren(QToolButton):
        if hasattr(b, "px"):
            set_icon(b, b.name)
    for b in widget.findChildren(QPushButton):
        if hasattr(b, "tab_icon"):
            b.setIcon(icon(b.tab_icon, 16, P["muted"], P["accent"]))
        if hasattr(b, "icon_name"):
            b.setIcon(icon(b.icon_name, 14 if hasattr(b, "color") else 16, P["on_accent"] if b.primary else P[b.color] if hasattr(b, "color") else None))


def label(text="", name=None, muted=False, wrap=False):
    x = QLabel(text)
    x.setTextFormat(Qt.TextFormat.PlainText)
    if name:
        x.setObjectName(name)
    x.setProperty("muted", muted)
    x.setWordWrap(wrap)
    return x


class Elided(QLabel):
    """One line that ends in "..." instead of pushing its neighbours away."""

    def __init__(self, muted=False):
        super().__init__()
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setProperty("muted", muted)
        self.full = ""

    def put(self, text):
        self.full = text
        self.setToolTip(text)
        self._fit()

    def _fit(self):
        self.setText(self.fontMetrics().elidedText(self.full, Qt.TextElideMode.ElideRight, self.width()))

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._fit()

    def minimumSizeHint(self):
        s = super().minimumSizeHint()
        s.setWidth(40)
        return s


def row(*widgets, spacing=8):
    """Widgets side by side; None is a stretch."""
    w = QWidget()
    lay = QHBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(spacing)
    for x in widgets:
        lay.addStretch(1) if x is None else lay.addWidget(x)
    return w


def plural(n, one, many=None):
    return f"{n:,} {one if n == 1 else many or one + 's'}"
