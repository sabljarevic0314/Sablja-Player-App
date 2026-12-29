"""The main window: nav rail, pages, player bar, keys, drag and drop, full screen."""

import base64
import os
import sys
import threading
import time

from PySide6.QtCore import QByteArray, QEvent, QSize, Qt, QTimer
from PySide6.QtGui import QCursor, QIcon
from PySide6.QtWidgets import (QAbstractButton, QApplication, QButtonGroup, QComboBox, QFileDialog, QHBoxLayout, QLabel, QLineEdit,
                               QMainWindow, QStackedWidget, QToolButton, QVBoxLayout, QWidget)

from .. import media, winapi
from ..config import APP_NAME, ASSETS
from ..control import Control
from ..engine import Engine
from ..library import Track
from . import theme
from .core import Bridge, Covers, plural
from .lists import PlaylistsPage, QueuePage
from .music import MusicPage
from .playing import Bar, PlayingPage, tracks_menu
from .settings import SettingsPage
from .streaming import StreamingPage
from .updates import Updates
from .videos import VideosPage

PAGES = (("music", "Music", "music"), ("playing", "Playing", "now"), ("queue", "Queue", "queue"), ("playlists", "Playlists", "playlist"),
         ("videos", "Videos", "video"), ("streaming", "Streaming", "globe"), ("settings", "Settings", "settings"))
K, MOD = Qt.Key, Qt.KeyboardModifier


class Window(QMainWindow):
    def __init__(self, library, **engine_options):
        super().__init__()
        self.lib = library
        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(QIcon(str(ASSETS / "icon.ico")))
        self.setMinimumSize(900, 560)
        self.setAcceptDrops(True)
        self.bridge = Bridge()
        self.covers = Covers(self.bridge)
        self.scanning = self.scan_again = self.closed = False
        self.scanner, self.videos_away = None, []
        self.last_open = 0.0
        self.was_video = False
        self.track = None
        self.stream = None               # what was started from the Streaming page

        self.root = QWidget()
        self.setCentralWidget(self.root)
        self.outer = QVBoxLayout(self.root)
        self.outer.setContentsMargins(0, 0, 0, 0)
        self.outer.setSpacing(0)
        self.engine = Engine(None, **engine_options)        # its window is set once the page exists
        self.control = Control(self.engine, library)
        self.updates = Updates(self)
        self._build()

        c = self.control
        c.track_changed.connect(self._track)
        c.state_changed.connect(self._state)
        c.notice.connect(self.toast)
        c.finished.connect(self._finished)
        self.keys = winapi.MediaKeys(self.bridge, self._media_key)
        self.media_keys()
        QApplication.instance().installEventFilter(self)
        self.hider = QTimer(self, singleShot=True, interval=2500, timeout=self._hide_bar)
        self.resize(1180, 760)
        if g := library.get("geometry"):
            self.restoreGeometry(QByteArray(base64.b64decode(g)))
        if library.get("scan_on_start"):
            QTimer.singleShot(300, self.scan)
        if getattr(sys, "frozen", False):
            QTimer.singleShot(4000, self.updates.check)

    # ---- layout
    def _build(self):
        self.nav = QWidget(objectName="nav")
        self.nav.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.nav.setFixedWidth(92)
        side = QVBoxLayout(self.nav)
        side.setContentsMargins(8, 14, 8, 10)
        side.setSpacing(6)
        self.nav_buttons, group = {}, QButtonGroup(self)
        for key, name, icon_name in PAGES:
            b = QToolButton(text=name, checkable=True, toolButtonStyle=Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
            b.setIcon(theme.icon(icon_name, 22, theme.P["muted"], theme.P["accent"]))
            b.setIconSize(QSize(22, 22))
            b.setFixedSize(76, 60)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _=0, k=key: self.go(k))
            group.addButton(b)
            if key == "settings":
                side.addStretch()
            side.addWidget(b)
            self.nav_buttons[key] = b
        self.pages = {"music": MusicPage(self), "playing": PlayingPage(self), "queue": QueuePage(self), "playlists": PlaylistsPage(self),
                      "videos": VideosPage(self), "streaming": StreamingPage(self), "settings": SettingsPage(self)}
        self.stack = QStackedWidget()
        for p in self.pages.values():
            self.stack.addWidget(p)
        middle = QHBoxLayout()
        middle.setSpacing(0)
        middle.addWidget(self.nav)
        middle.addWidget(self.stack, 1)
        self.outer.addLayout(middle, 1)
        self.bar = Bar(self)
        self.outer.addWidget(self.bar)
        self.note = QLabel(self.root, objectName="toast")
        self.note.setTextFormat(Qt.TextFormat.PlainText)
        self.note.hide()
        self.note_timer = QTimer(self, singleShot=True, interval=3500, timeout=self.note.hide)
        s = self.pages["playing"].screen
        self.engine.set("wid", int(s.winId()))
        s.moved.connect(self._mouse_moved)
        s.twice.connect(self.toggle_full)
        s.clicked.connect(self.control.toggle)
        s.wheel.connect(lambda d: self._volume(5 * d))
        s.customContextMenuRequested.connect(lambda pos: tracks_menu(self).exec(s.mapToGlobal(pos)))
        self.go("music")

    def go(self, key):
        if self.isFullScreen() and key != "playing":
            self.toggle_full()
        self.stack.setCurrentWidget(self.pages[key])
        self.nav_buttons[key].setChecked(True)
        if key == "playing":
            self.pages[key].refresh()
        page = self.pages[key]
        (page.stack.currentWidget() if hasattr(page, "stack") else getattr(page, "list", self.stack)).setFocus()     # not a text box or button: keys are for the player

    def set_theme(self):
        """Icons are drawn in the theme's colours, so the pages are made again. A playing video keeps its window."""
        theme.apply(QApplication.instance(), self.lib.get("theme"))
        for key, _, icon_name in PAGES:
            self.nav_buttons[key].setIcon(theme.icon(icon_name, 22, theme.P["muted"], theme.P["accent"]))
        old = {k: self.pages[k] for k in ("music", "queue", "playlists", "videos", "settings")}
        for k, make in (("music", MusicPage), ("queue", QueuePage), ("playlists", PlaylistsPage), ("videos", VideosPage),
                        ("settings", SettingsPage)):
            self.pages[k] = make(self)
            self.stack.insertWidget(self.stack.indexOf(old[k]), self.pages[k])
        bar, self.bar = self.bar, Bar(self)
        self.outer.replaceWidget(bar, self.bar)
        self.go("settings")
        for w in (bar, *old.values()):
            w.hide()
            w.setParent(None)
            w.deleteLater()

    def toast(self, text):
        self.note.setText(text)
        self.note.adjustSize()
        self.note.move((self.root.width() - self.note.width()) // 2, self.root.height() - 96 - self.note.height() - 16)
        self.note.show()
        self.note.raise_()
        self.note_timer.start()
        if self.control.video:
            self.engine.osd(text)           # a video lies above the window's own widgets

    # ---- what plays
    def current(self):
        """The Track that plays, or None."""
        p = self.control.path if self.control.active else None
        if p != (self.track.path if self.track else None):
            s = self.streamed()
            if s:
                episode = s["episodes"][s["index"]]["label"] if s["index"] >= 0 else ""
                self.track = Track(p, f"{s['name']}  ·  {episode}" if episode else s["name"])
            else:
                self.track = self.lib.tracks([p])[0] if p else None
        return self.track

    # ---- streams and episodes
    def streamed(self):
        """The story of the stream that plays, or None."""
        s = self.stream
        return s if s and self.control.active and self.control.path == s["url"] else None

    def play_stream(self, info):
        self.stream, self.track = info, None
        self.go("playing")
        self.control.play_paths([info["url"]])

    def episodes(self):
        """(labels, the one that plays, play another) for a series on screen, else None."""
        s, c = self.streamed(), self.control
        if s:
            if s["index"] < 0:
                return None
            return [e["label"] for e in s["episodes"]], s["index"], lambda i: self.pages["streaming"].play_episode(s, i)
        items = c.queue.items
        if c.video and len(items) > 1 and c.queue.current in items:
            return ([os.path.splitext(os.path.basename(x.path))[0] for x in items], items.index(c.queue.current),
                    lambda i: c.play_uid(items[i].uid))
        return None

    def step(self, by):
        """Previous and Next: the episode of a streamed series, else the queue."""
        s = self.streamed()
        if s and s["index"] >= 0:
            return self.pages["streaming"].play_episode(s, s["index"] + by)
        (self.control.next if by > 0 else self.control.prev)()

    def _finished(self):
        s = self.stream
        if s and 0 <= s["index"] < len(s["episodes"]) - 1 and self.control.path == s["url"]:
            self.pages["streaming"].play_episode(s, s["index"] + 1)

    def _track(self):
        t = self.current()
        self.setWindowTitle(f"{t.artist + ' - ' if t.artist else ''}{t.title} · {APP_NAME}" if t else APP_NAME)
        self._state()

    def _state(self):
        self.bar.refresh()
        self.pages["playing"].refresh()
        v = self.control.video
        if v and not self.was_video:
            self.go("playing")
        elif not v and self.was_video and self.isFullScreen():
            QTimer.singleShot(400, self._leave_when_done)       # the next video of the queue may be opening
        self.was_video = v

    def _leave_when_done(self):
        if self.isFullScreen() and not self.control.video and not (self.control.active and media.is_video(self.control.path)):
            self.toggle_full()

    # ---- opening files
    def open_paths(self, paths, add=None):
        """add: None decides by itself. Explorer starts the app once per selected file, so quick followers join the queue."""
        subs = [p for p in paths if media.ext(p) in media.SUBS]
        if subs and self.control.video and len(subs) == len(paths):
            return self.control.add_subtitles(subs[0])
        files = media.expand(paths)
        if not files:
            return self.toast("Nothing here that the app can play") if paths else None
        if add is None:
            add = time.monotonic() - self.last_open < 1.5
        self.last_open = time.monotonic()
        if add:
            self.control.enqueue(files)
        else:
            self.control.play_paths(files, None if len(files) > 1 else 0)

    def from_outside(self, paths):
        """Another start of the app handed over its files."""
        self.open_paths(paths)
        if self.isMinimized():
            self.showNormal()
        self.show()
        self.raise_()
        self.activateWindow()

    def open_files(self):
        kinds = " ".join("*" + e for e in sorted(media.AUDIO | media.VIDEO | media.PLAYLISTS))
        files, _ = QFileDialog.getOpenFileNames(self, "Open files", self.lib.get("last_dir") or "", f"Music and video ({kinds});;All files (*)")
        if files:
            self.lib.set("last_dir", os.path.dirname(files[0]))
            self.open_paths([os.path.normpath(f) for f in files], add=False)

    def open_folder(self):
        f = QFileDialog.getExistingDirectory(self, "Open folder", self.lib.get("last_dir") or "")
        if f:
            self.lib.set("last_dir", f)
            self.open_paths([os.path.normpath(f)], add=False)

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls() and any(u.isLocalFile() for u in e.mimeData().urls()):
            e.setDropAction(Qt.DropAction.CopyAction)
            e.accept()

    def dropEvent(self, e):
        paths = [os.path.normpath(u.toLocalFile()) for u in e.mimeData().urls() if u.isLocalFile()]
        e.setDropAction(Qt.DropAction.CopyAction)
        e.accept()
        QTimer.singleShot(0, lambda: self.dropped(paths))       # let Explorer go first

    def dropped(self, paths):
        """On the queue or an open playlist files are added; anywhere else they play."""
        page = self.stack.currentWidget()
        if page is self.pages["playlists"] and page.pid:
            page.add_files(media.expand(paths))
        else:
            self.open_paths(paths, add=page is self.pages["queue"])

    # ---- library
    def scan(self):
        if self.scanning:
            self.scan_again = True
            return
        self.scanning, self.scan_again = True, False
        self._scan_status("Looking for music…")

        def work():
            try:
                self.bridge.post(self._videos_scanned, *self.lib.scan_videos())
                found = self.lib.scan(lambda n, total: self.bridge.post(self._scan_status, f"Reading {n:,} of {total:,}"))
            except Exception as e:
                found = e
            self.bridge.post(self._scanned, found)
        self.scanner = threading.Thread(target=work, daemon=True)
        self.scanner.start()

    def _scan_status(self, text):
        self.pages["settings"].status.setText(text)
        m = self.pages["music"]
        if self.scanning and not self.lib.count()[0]:
            m.hint.setText(text)

    def _videos_scanned(self, changed, away):
        if changed and not self.closed:
            self.pages["videos"].refresh()
        self.videos_away = away

    def _scanned(self, found):
        self.scanning = False
        if self.closed:
            return
        if self.scan_again:
            return self.scan()
        if isinstance(found, Exception):
            self._scan_status(f"The scan stopped: {found}")
            return
        new, gone, away = found
        away = away + self.videos_away
        self.pages["videos"].refresh()
        self._scan_status(plural(self.lib.count()[0], "song") + (f" · not found: {', '.join(away)}" if away else ""))
        self.pages["settings"].show_folders()
        if new or gone:
            self.track = None
            self.pages["music"].refresh()
            self.pages["queue"].refresh()
            self._track()
        elif not self.lib.count()[0]:
            self.pages["music"].refresh()

    def playlists_changed(self, pid=None):
        self.pages["playlists"].refresh(pid)

    # ---- keys
    def media_keys(self):
        self.keys.start() if self.lib.get("media_keys") else self.keys.stop()

    def _media_key(self, what):
        if what in ("next", "prev"):
            return self.step(1 if what == "next" else -1)
        getattr(self.control, what)()

    def _volume(self, step):
        c = self.control
        c.set_volume(c.volume + step)
        if c.video:
            self.engine.osd(f"Volume: {c.volume}%")

    def eventFilter(self, obj, e):
        if e.type() == QEvent.Type.KeyPress and self.isActiveWindow() and not QApplication.activePopupWidget() \
                and not QApplication.activeModalWidget() and obj is self.windowHandle():
            if self.key(e.key(), e.modifiers() & ~MOD.KeypadModifier):
                return True
        elif e.type() == QEvent.Type.MouseMove and self.isFullScreen() and obj is self.bar:
            self._mouse_moved()
        return super().eventFilter(obj, e)

    def key(self, k, mod):
        """True when the key was used."""
        c, w = self.control, QApplication.focusWidget()
        plain, ctrl = mod == MOD.NoModifier, mod == MOD.ControlModifier
        media_key = {K.Key_MediaTogglePlayPause: c.toggle, K.Key_MediaPlay: c.toggle, K.Key_MediaPause: c.toggle, K.Key_MediaNext: lambda: self.step(1),
                     K.Key_MediaPrevious: lambda: self.step(-1), K.Key_MediaStop: c.stop}.get(k)
        if media_key:
            media_key()
            return True
        if ctrl and k == K.Key_F:
            self.go("music")
            self.pages["music"].search.setFocus()
            self.pages["music"].search.selectAll()
            return True
        if ctrl and k == K.Key_O:
            self.open_files()
            return True
        if k == K.Key_F11 and plain:
            self.toggle_full()
            return True
        if isinstance(w, QLineEdit):
            if k == K.Key_Escape:
                self.pages["music"].list.setFocus()
                return True
            return False
        if ctrl:
            act = {K.Key_Right: lambda: self.step(1), K.Key_Left: lambda: self.step(-1), K.Key_Up: lambda: self._volume(5), K.Key_Down: lambda: self._volume(-5)}.get(k)
        elif mod == MOD.ShiftModifier:
            act = {K.Key_Right: lambda: c.seek(60, True), K.Key_Left: lambda: c.seek(-60, True)}.get(k)
        elif mod == MOD.AltModifier and k == K.Key_Left:
            act = getattr(self.stack.currentWidget(), "go_back", None)
        elif plain:
            if k == K.Key_Space and isinstance(w, QAbstractButton):
                return False                                # reached with Tab: the space bar presses it
            grid = w in (self.pages["music"].grid, self.pages["videos"].grid,
                        self.pages["streaming"].grid) or isinstance(w, QComboBox)
            act = {
                K.Key_Space: c.toggle, K.Key_M: lambda: c.set_muted(not c.muted), K.Key_S: lambda: c.set_shuffle(not c.queue.shuffle),
                K.Key_R: c.cycle_repeat, K.Key_F: self.toggle_full, K.Key_Escape: self.toggle_full if self.isFullScreen() else None,
                K.Key_Right: None if grid else lambda: c.seek(5, True), K.Key_Left: None if grid else lambda: c.seek(-5, True),
                K.Key_BracketLeft: lambda: c.set_speed(c.speed - 0.1), K.Key_BracketRight: lambda: c.set_speed(c.speed + 0.1),
                K.Key_Backspace: lambda: c.set_speed(1)}.get(k)
            if c.video and act is None:
                act = {K.Key_A: lambda: c.cycle("aid"), K.Key_C: lambda: c.cycle("sid"),
                       K.Key_G: lambda: c.nudge("sub-delay", -0.1, "Subtitle delay"), K.Key_H: lambda: c.nudge("sub-delay", 0.1, "Subtitle delay"),
                       K.Key_J: lambda: c.nudge("audio-delay", -0.05, "Sound delay"), K.Key_K: lambda: c.nudge("audio-delay", 0.05, "Sound delay"),
                       K.Key_Comma: lambda: self.engine.do("frame-back-step"), K.Key_Period: lambda: self.engine.do("frame-step")}.get(k)
        else:
            act = None
        if act:
            act()
        return bool(act)

    # ---- full screen
    def toggle_full(self):
        if self.isFullScreen():
            self.hider.stop()
            self.engine.set("sub-pos", 100)
            self.unsetCursor()
            self.pages["playing"].screen.unsetCursor()
            self.nav.show()
            self.outer.addWidget(self.bar)
            self.bar.show()
            self.showMaximized() if self.was_max else self.showNormal()
        elif self.control.video:
            self.go("playing")
            self.was_max = self.isMaximized()
            self.nav.hide()
            self.outer.removeWidget(self.bar)               # from now on it floats over the picture
            self.bar.setAttribute(Qt.WidgetAttribute.WA_DontCreateNativeAncestors)
            self.bar.setAttribute(Qt.WidgetAttribute.WA_NativeWindow)
            self.bar.hide()
            self.showFullScreen()
        self.bar.refresh()
        self.pages["playing"].refresh()

    def _mouse_moved(self):
        if self.isFullScreen():
            self.pages["playing"].screen.unsetCursor()
            self._place_bar()
            self.bar.show()
            self.bar.raise_()
            self.engine.set("sub-pos", 100 - round(100 * self.bar.height() / self.root.height()))      # subtitles above the bar
            self.hider.start()

    def _hide_bar(self):
        if not self.isFullScreen():
            return
        if self.bar.geometry().contains(self.root.mapFromGlobal(QCursor.pos())) or QApplication.activePopupWidget():
            return self.hider.start()
        self.bar.hide()
        self.engine.set("sub-pos", 100)
        self.pages["playing"].screen.setCursor(Qt.CursorShape.BlankCursor)

    def _place_bar(self):
        w = min(self.root.width(), 1400)
        self.bar.setGeometry((self.root.width() - w) // 2, self.root.height() - self.bar.height(), w, self.bar.height())

    # ---- leaving
    def closeEvent(self, e):
        self.closed = True
        if self.isFullScreen():
            self.toggle_full()
        self.hide()
        self.control.save_session()
        self.lib.set("geometry", base64.b64encode(bytes(self.saveGeometry())).decode())
        self.keys.stop()
        self.control.saver.stop()
        self.bar.clock.stop()
        self.lib.stop = True
        if self.scanner:
            self.scanner.join(10)
        self.engine.close()
        self.pages["streaming"].close()
        self.covers.close()
        self.lib.close()
        QApplication.instance().removeEventFilter(self)
        e.accept()
