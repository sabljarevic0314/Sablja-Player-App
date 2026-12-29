"""The main window: nav rail, pages, player bar, keys, drag and drop, full screen."""

import base64
import os
import sys
import threading
import time

from PySide6.QtCore import QByteArray, QEvent, QSize, Qt, QTimer
from PySide6.QtGui import QCursor, QIcon
from PySide6.QtWidgets import (QAbstractButton, QApplication, QButtonGroup, QComboBox, QFileDialog, QHBoxLayout, QLabel, QLineEdit, QMessageBox,
                               QListView, QMainWindow, QStackedWidget, QToolButton, QVBoxLayout, QWidget)

from .. import media, updater, winapi
from ..config import APP_NAME, ASSETS
from ..control import Control
from ..engine import Engine
from ..library import Track
from . import theme
from .core import Bridge, Covers, plural, popup, retheme
from .lists import PlaylistsPage, QueuePage
from .mini import MiniPlayer
from .music import MusicPage
from .people import People
from .playing import Bar, PlayingPage, Rail
from .saving import Saving
from .settings import SettingsPage
from .shortcuts import Shortcuts
from .streaming import StreamingPage
from .topbar import TopBar
from .updates import Updates
from .tracks import new_playlist
from .videos import VideosPage
from .videotools import Tools
from .visual import Waves

PAGES = (("music", "Music", "music"), ("videos", "Videos", "video"),
         ("streaming", "Streaming", "globe"), ("settings", "Settings", "settings"))
HOMES = {"music": "music", "video": "videos", "stream": "streaming"}       # whose player belongs to which section
K, MOD = Qt.Key, Qt.KeyboardModifier


class Window(QMainWindow):
    def __init__(self, library, **engine_options):
        super().__init__()
        self.lib = library
        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(QIcon(str(ASSETS / "icon.ico")))
        self.setMinimumSize(900, 560)
        self.frame = None                # set where the window draws its own title bar
        if QApplication.platformName() == "windows":
            self.setWindowFlags(Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint)
        self.setAcceptDrops(True)
        self.bridge = Bridge()
        self.covers = Covers(self.bridge)
        self.people = People(self)
        self.sub_pos = 100               # height of the subtitles, percent from the top
        self.scanning = self.scan_again = self.closed = False
        self.scanner, self.videos_away = None, []
        self.last_open = 0.0
        self.was_video = False
        self.was_max = False             # before full screen
        self.track = None
        self.stream = None               # what was started from the Streaming page
        self.last_stream = None          # the same, also after it stopped: Play opens it again
        self.frozen, self.was_at = False, -1.0      # a stream that should play and stands still
        self.opening = None              # a stream on its way: name, note, info, error
        self.mini = None
        self.waves = Waves(self)
        self.saving = Saving(self)

        self.root = QWidget()
        self.setCentralWidget(self.root)
        self.outer = QVBoxLayout(self.root)
        self.outer.setContentsMargins(0, 0, 0, 0)
        self.outer.setSpacing(0)
        self.engine = Engine(None, **engine_options)        # its window is set once the page exists
        self.control = Control(self.engine, library)
        self.updates = Updates(self)
        self.tools = Tools(self)
        self._build()
        self._frame()

        c = self.control
        c.track_changed.connect(self._track)
        c.state_changed.connect(self._state)
        c.notice.connect(self.toast)
        c.finished.connect(self._finished)
        c.gave_up.connect(self._gave_up)
        c.reopen = self.reopen_stream
        self.stalled = 0                 # seconds the stream has been waiting for data
        self.watch = QTimer(self, interval=1000, timeout=self._watch)
        self.watch.start()
        self.progress = QTimer(self, interval=5000, timeout=self.note_progress)
        self.progress.start()
        self.keys = winapi.MediaKeys(self.bridge, self._media_key)
        self.media_keys()
        QApplication.instance().installEventFilter(self)
        self.hider = QTimer(self, singleShot=True, interval=2500, timeout=self._hide_bar)
        self.resize(1180, 760)
        if g := library.get("geometry"):
            self.restoreGeometry(QByteArray(base64.b64decode(g)))
            if self.isFullScreen():     # full screen belongs to a video that plays, never to the start
                self.setWindowState(Qt.WindowState.WindowMaximized)
        if library.get("scan_on_start"):
            QTimer.singleShot(300, self.scan)
        if getattr(sys, "frozen", False):
            QTimer.singleShot(4000, self.updates.check)
            if updater.running_installed():
                QTimer.singleShot(30_000, self, updater.clean)      # by then the installer that started this version has ended

    # ---- layout
    def _build(self):
        self.nav = QWidget(objectName="nav")
        self.nav.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.nav.setFixedWidth(96)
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
            b.clicked.connect(lambda _=0, k=key: self.rail_clicked(k))
            group.addButton(b)
            if key == "settings":
                side.addStretch()
                self.rail = Rail(self)
                self.rail.hide()
                side.addWidget(self.rail)
                side.addSpacing(4)
            side.addWidget(b, 0, Qt.AlignmentFlag.AlignHCenter)
            self.nav_buttons[key] = b
        self.top = TopBar(self)
        self.outer.addWidget(self.top)
        self.pages = {"music": MusicPage(self), "playing": PlayingPage(self), "queue": QueuePage(self), "playlists": PlaylistsPage(self),
                      "videos": VideosPage(self), "streaming": StreamingPage(self), "settings": SettingsPage(self)}
        self.stack = QStackedWidget()
        for key, p in self.pages.items():
            if key not in ("queue", "playlists", "playing"):
                self.stack.addWidget(p)
        self.pages["music"].embed(queue=self.pages["queue"], playlists=self.pages["playlists"])
        self.stack.addWidget(self.pages["playing"])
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
        s.customContextMenuRequested.connect(lambda pos: popup(self.tools.menu(), s.mapToGlobal(pos)))
        self.pages["playing"].fill_sections()
        self.control.queue_changed.connect(self.pages["playing"].refresh)
        self.go("music")

    def _frame(self):
        if QApplication.platformName() == "windows":
            if self.frame:
                self.frame.dress()
            else:
                self.frame = winapi.Frame(self)
        winapi.paint_frame(int(self.winId()), theme.P["surface"], theme.P["accent"], theme.P["text"])

    def nativeEvent(self, kind, message):
        if self.frame and (answer := self.frame.handle(int(message))) is not None:
            return True, answer
        return False, 0

    def show_keys(self):
        Shortcuts(self).open()

    def rail_clicked(self, key):
        """Music always leads to the library. Where a video plays, the first click leads to it and the next to the list."""
        here = self.stack.currentWidget()
        if key != "music" and self.control.active and HOMES[self.kind()] == key and here not in (self.pages["playing"], self.pages[key]):
            return self.go("playing")
        self.go(key)
        if key == "music":
            self.pages["music"].open_section(None)

    def go(self, key):
        if self.isFullScreen() and key != "playing":
            self.toggle_full()
        if key in ("queue", "playlists"):               # tabs of the Music page
            self.pages["music"].open_section(key)
            key = "music"
        page = self.pages[key]
        self.stack.setCurrentWidget(page)
        if key != "playing":
            self.nav_buttons[key].setChecked(True)
        if key == "playing":
            page.refresh()
        if key == "videos":
            self.check_videos()
        # not a text box or button: keys are for the player
        target = page.focus_target() if key == "music" else page.stack.currentWidget() if hasattr(page, "stack") else self.stack
        target.setFocus()
        self.mark_nav()

    def kind(self):
        """Whose player is in use: "music", "video" or "stream"."""
        return "stream" if self.streamed() or self.opening else "video" if self.control.video else "music"

    def mark_nav(self):
        """In a player the rail shows the section it belongs to. The bar is there with its player, and in Music for music;
        in every other section what plays is only the small card on the rail."""
        shown, kind = self.stack.currentWidget(), self.kind()
        here = shown is self.pages["playing"]
        if here:
            self.nav_buttons[HOMES[kind]].setChecked(True)
        if not self.isFullScreen():
            bar = here or (shown is self.pages["music"] and kind == "music")
            self.bar.setVisible(bar)
            card = self.control.active and not bar
            self.rail.fit(self.height())
            self.rail.setVisible(card)
            self.nav.setFixedWidth(Rail.WIDTH if card else 96)

    def add_to_queue(self, paths, name=None):
        paths = list(paths)
        if paths:
            self.control.enqueue(paths)
            what = name if name and len(paths) == 1 else (name + ": " if name else "") + plural(len(paths), "item")
            where = "the queue" if any(self.control.is_song(p) for p in paths) else "what to watch"
            then = ". Press play to start it" if not self.control.active else ", after the music" if self.control.waiting else ""
            self.toast(f"{what} added to {where}{then}")

    def flip_theme(self):
        self.lib.set("theme", "Black" if self.lib.get("theme") == "White" else "White")
        self.set_theme()

    def set_theme(self):
        """Icons are drawn in the theme's colours, so the pages are made again. A playing video keeps its window."""
        shown = self.stack.currentWidget()
        here = next((k for k, p in self.pages.items() if p is shown), "settings")
        # A new look brings thousands of events, and this window need not see each of them
        app = QApplication.instance()
        app.removeEventFilter(self)
        theme.apply(app, self.lib.get("theme"))
        for key, _, icon_name in PAGES:
            self.nav_buttons[key].setIcon(theme.icon(icon_name, 22, theme.P["muted"], theme.P["accent"]))
        old = {k: self.pages[k] for k in ("music", "videos", "settings")}     # queue and playlists go with music
        for k, make in (("music", MusicPage), ("videos", VideosPage), ("settings", SettingsPage)):
            self.pages[k] = make(self)
            self.stack.insertWidget(self.stack.indexOf(old[k]), self.pages[k])
        self.pages["queue"], self.pages["playlists"] = QueuePage(self), PlaylistsPage(self)
        self.pages["music"].embed(queue=self.pages["queue"], playlists=self.pages["playlists"])
        bar, self.bar = self.bar, Bar(self)
        self.outer.replaceWidget(bar, self.bar)
        self.pages["playing"].fill_sections()
        for w in (self.nav, self.rail):
            retheme(w)
        self.rail.refresh()
        self.top.refresh()
        self._frame()
        for k in ("streaming", "playing"):              # these keep their state: only their icons are drawn again
            retheme(self.pages[k])
        self.pages["playing"].listed = None
        self.go(here)
        for w in (bar, *old.values()):
            w.hide()
            w.setParent(None)
            w.deleteLater()
        app.installEventFilter(self)

    def toast(self, text):
        self.note.setText(text)
        self.note.adjustSize()
        self.note.move((self.root.width() - self.note.width()) // 2, self.root.height() - (96 if self.bar.isVisible() else 0) - self.note.height() - 16)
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
                self.track = Track(p, self.track_name(s))
            else:
                self.track = self.lib.tracks([p])[0] if p else None
        return self.track

    # ---- streams and episodes
    def streamed(self):
        """The story of the stream that plays, or None."""
        s = self.stream
        return s if s and self.control.active and self.control.path == s["url"] else None

    def open_stream(self, about):
        """The player with its loading page, before there is anything to play."""
        first, self.opening = self.opening is None, about
        if first:
            if self.control.active:
                self.note_progress()
                self.control.stop()                     # what played before must not go on behind the loading page
            self.go("playing")
        self._state()

    def close_opening(self):
        self.pages["streaming"].cancel()
        if self.control.active:
            self.control.stop()
        self.go("streaming")
        self._state()

    def reopen_stream(self):
        """Play while no file is open. True when a stream is what it was for."""
        c = self.control
        if not self.opening and c.songs.items and self.stack.currentWidget() is self.pages["music"]:
            c.use_songs()                               # Play on the Music page means the music, whatever was watched before
            return False
        if self.opening:
            if self.opening["error"]:
                if info := self.opening["info"] or self.last_stream:
                    self.pages["streaming"].play_again(info)
            return True                                 # else it is on its way
        if self.last_stream and self.control.remote:
            self.pages["streaming"].play_again(self.last_stream)
            return True
        return False

    def _gave_up(self, text):
        s, page = self.last_stream, self.pages["streaming"]
        if s and s.get("hunting") and page.next_source(s) is not None:
            return page.try_another(s)
        self.open_stream({"name": self.track_name(self.last_stream), "note": "", "info": self.last_stream, "error": text})

    @staticmethod
    def track_name(s):
        if not s:
            return ""
        episode = s["episodes"][s["index"]]["label"] if s["index"] >= 0 else ""
        return f"{s['name']}  ·  {episode}" if episode else s["name"]

    def loading_text(self):
        """What a stream is waiting for, in words; "" when it plays."""
        c = self.control
        if self.opening:
            return self.opening["error"] or self.opening["note"]
        frozen = self.frozen and c.time == self.was_at
        if not self.streamed() or c.buffering is None and c.tracks and not frozen:
            return ""
        if c.retries and (frozen or not c.tracks):
            return f"The connection broke. Trying again ({c.retries} of {c.RETRIES})…"
        return f"Loading… {c.buffering}%" if c.buffering else "Loading…"

    def _watch(self):
        """Once a second: says on the picture why a stream waits, and looks for more people when a torrent runs dry."""
        c = self.control
        # the player does not call it waiting while it opens a place anew, so look at whether it moves
        self.frozen = bool(self.streamed() and c.active and not c.paused and c.time == self.was_at)
        self.was_at = c.time
        text = self.loading_text()
        if not text:
            if self.stalled:
                self.engine.osd("", 1)                  # it moves again: the note goes from the picture
                self.bar.refresh()
            self.stalled, self.pages["streaming"].best = 0, None
            if self.stream:
                self.stream.pop("hunting", None)        # it plays: from here on the source is changed only by the user
            return
        if self.opening is None and not c.paused:
            self.stalled += 1
            facts = self.pages["streaming"].torrent_facts() if self.stream and self.stream.get("torrent") else ""
            slow = "\nThis source is slow. Another one is under Sources." if self.pages["streaming"].struggling() else ""
            if c.video:
                self.engine.osd("  ·  ".join(x for x in (text, facts) if x) + slow, 1400)
            page, s = self.pages["streaming"], self.stream
            if self.stalled > 25 and s and s.get("hunting") and not c.tracks and page.struggling() and page.next_source(s) is not None:
                return page.try_another(s)
            if self.stalled % 10 == 5 and facts:
                self.pages["streaming"].kick()
        self.bar.refresh()

    def play_stream(self, info):
        # a new torrent has already paused the old one; pausing "the current one" here would stop the new one
        if self.stream and self.stream.get("torrent") and not info.get("torrent"):
            self.pages["streaming"].stop_torrent()
        self.stream = self.last_stream = info
        self.track = None
        if not info.get("torrent"):                     # for a torrent the loading page was opened long ago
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

    def note_progress(self):
        s = self.streamed()
        if s and self.control.time > 5:
            self.pages["streaming"].note_progress(s, self.control.time, self.control.duration)

    def _finished(self):
        s = self.last_stream            # a torrent's story is gone from self.stream by now
        if not s or self.control.path != s["url"]:
            return
        page = self.pages["streaming"]
        if 0 <= s["index"] < len(s["episodes"]) - 1:
            page.play_episode(s, s["index"] + 1)
        elif s.get("from_list"):
            page.play_next_in_list(s.get("id"))

    def _track(self):
        if self.stream and self.stream.get("torrent") and (not self.control.active or self.control.path != self.stream["url"]):
            self.pages["streaming"].stop_torrent()
            self.stream = None
        t = self.current()
        self.setWindowTitle(f"{t.artist + ' - ' if t.artist else ''}{t.title} · {APP_NAME}" if t else APP_NAME)
        self._state()

    def _state(self):
        self.bar.refresh()
        self.pages["playing"].refresh()
        self.rail.refresh()
        v = self.control.video
        self.covers.video_plays = v and not self.control.paused
        if v and not self.was_video:
            if self.stack.currentWidget() is self.pages["playing"] or not self.streamed():
                self.go("playing")
            QTimer.singleShot(300, self.pages["playing"].offer_full)
        elif not v and self.was_video and self.stack.currentWidget() is self.pages["playing"] and not self.isFullScreen():
            QTimer.singleShot(500, self._back_to_list)
        elif not v and self.was_video and self.isFullScreen():
            QTimer.singleShot(400, self._leave_when_done)       # the next video of the queue may be opening
        self.was_video = v

    def _back_to_list(self):
        """A video that ended by itself or was stopped leaves its section on screen, not an empty player."""
        if not self.closed and not self.control.active and not self.opening and self.stack.currentWidget() is self.pages["playing"]:
            self.go("streaming" if self.control.remote else "videos")

    def _leave_when_done(self):
        if self.isFullScreen() and not self.control.video and not (self.control.active and media.is_video(self.control.path)):
            self.toggle_full()
        self._back_to_list()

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
        if self.mini:
            self.mini.close()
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
        music, lists = self.pages["music"], self.pages["playlists"]
        section = music.section if self.stack.currentWidget() is music else None
        if section == "playlists" and lists.pid:
            lists.add_files(media.expand(paths))
        else:
            self.open_paths(paths, add=section == "queue")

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

    def check_videos(self):
        """Read the video folders again, quietly: only names are looked at."""
        if self.scanning or self.closed:
            return
        self.scanning, self.scan_again = True, False

        def work():
            try:
                changed = self.lib.scan_videos()[0]
            except Exception:
                changed = False
            self.bridge.post(self._videos_checked, changed)
        self.scanner = threading.Thread(target=work, daemon=True)
        self.scanner.start()

    def _videos_checked(self, changed):
        self.scanning = False
        if self.closed:
            return
        if self.scan_again:
            return self.scan()
        if changed or self.pages["videos"].lost():
            self.pages["videos"].refresh()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if hasattr(self, "rail"):
            self.rail.fit(self.height())

    def changeEvent(self, e):
        super().changeEvent(e)
        if e.type() == QEvent.Type.WindowStateChange and hasattr(self, "top"):
            self.top.framed()
        if (e.type() == QEvent.Type.ActivationChange and self.isActiveWindow()
                and getattr(self, "pages", None) and self.stack.currentWidget() is self.pages.get("videos")):
            self.check_videos()

    def _scan_status(self, text):
        self.pages["settings"].say(text)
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
            self.search_here()
            return True
        if ctrl and K.Key_1 <= k <= K.Key_4:
            self.rail_clicked(PAGES[k - K.Key_1][0])
            return True
        if ctrl and k == K.Key_M:
            self.enter_mini()
            return True
        if ctrl and k == K.Key_S and self.control.songs.items:
            new_playlist(self, [i.path for i in self.control.songs.items])
            return True
        if k == K.Key_N and self.stack.currentWidget() is self.pages["videos"] and (ctrl or mod == MOD.ControlModifier | MOD.ShiftModifier):
            self.pages["videos"].add_files() if ctrl else self.pages["videos"].add_folder()
            return True
        if k == K.Key_F1:
            self.show_keys()
            return True
        if ctrl and k == K.Key_O:
            self.open_files()
            return True
        if k == K.Key_F11 and plain:
            self.toggle_full()
            return True
        if isinstance(w, QLineEdit):
            if k == K.Key_Escape:
                w.clear()
                self.stack.setFocus()
                return True
            return False
        if ctrl:
            act = {K.Key_Right: lambda: self.step(1), K.Key_Left: lambda: self.step(-1), K.Key_Up: lambda: self._volume(5), K.Key_Down: lambda: self._volume(-5)}.get(k)
            if self.stack.currentWidget() is self.pages["streaming"]:
                size = self.pages["streaming"].card_size
                act = act or {K.Key_Plus: lambda: size(1), K.Key_Equal: lambda: size(1), K.Key_Minus: lambda: size(-1), K.Key_0: lambda: size(0)}.get(k)
        elif mod == MOD.ShiftModifier:
            act = {K.Key_Right: lambda: c.seek(60, True), K.Key_Left: lambda: c.seek(-60, True)}.get(k)
        elif mod == MOD.AltModifier and k == K.Key_Left:
            act = getattr(self.stack.currentWidget(), "go_back", None)
        elif plain:
            if k == K.Key_Space and isinstance(w, QAbstractButton):
                return False                                # reached with Tab: the space bar presses it
            page = self.stack.currentWidget()
            if k == K.Key_Escape and page is self.pages["playing"] and not self.isFullScreen():
                self.close_opening() if self.opening else self.go(HOMES[self.kind()])
                return True
            if (self.tools if page is self.pages["playing"] and c.video else page if hasattr(page, "key_here") else self).key_here(k):
                return True
            grid = isinstance(w, QListView) or isinstance(w, QComboBox)
            act = {
                K.Key_Space: c.toggle, K.Key_M: lambda: c.set_muted(not c.muted), K.Key_S: lambda: c.set_shuffle(not c.queue.shuffle),
                K.Key_R: c.cycle_repeat, K.Key_F: self.toggle_full, K.Key_Escape: self.toggle_full if self.isFullScreen() else None,
                K.Key_Right: None if grid else lambda: c.seek(5, True), K.Key_Left: None if grid else lambda: c.seek(-5, True),
                K.Key_BracketLeft: lambda: c.set_speed(c.speed - 0.1), K.Key_BracketRight: lambda: c.set_speed(c.speed + 0.1),
                K.Key_Backspace: lambda: c.set_speed(1), K.Key_E: self.open_sound}.get(k)
            if act is None and K.Key_0 <= k <= K.Key_9 and c.active and c.duration:
                act = lambda: c.seek(c.duration * (k - K.Key_0) / 10)
            if act is None and page is self.pages["playing"]:
                act = {K.Key_U: page.toggle_list, K.Key_O: self.other_source}.get(k)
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

    def key_here(self, _k):
        return False

    def search_here(self):
        """The search box of the section that is open; from a player, of its section."""
        page = self.stack.currentWidget()
        if not hasattr(page, "search"):
            self.go(HOMES[self.kind()] if page is self.pages["playing"] else "music")
            page = self.stack.currentWidget()
        if page is self.pages["music"]:
            page.open_section(None)
        elif page is self.pages["streaming"]:
            page.go_back()
            if page.section == "addons":
                page.go("movie")
        page.search.setFocus()
        page.search.selectAll()

    def open_sound(self):
        from .effects import Effects
        Effects(self, self).open_at(self.bar.effects if self.bar.isVisible() else self.top.keys)

    def other_source(self):
        if s := (self.opening or {}).get("info") or self.streamed():
            self.pages["streaming"].try_another(s)

    # ---- full screen
    def toggle_full(self):
        if self.isFullScreen():
            self.hider.stop()
            self.engine.set("sub-pos", self.sub_pos)
            self.unsetCursor()
            self.pages["playing"].screen.unsetCursor()
            self.nav.show()
            self.top.show()
            self.outer.addWidget(self.bar)
            self.bar.show()
            self.showNormal()
            if self.was_max:                # not straight from full screen: Qt would keep the wrong size and state
                self.showMaximized()
            self._frame()
        elif self.control.video:
            self.go("playing")
            self.was_max = self.isMaximized()
            self.nav.hide()
            self.top.hide()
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
            self.engine.set("sub-pos", min(self.sub_pos, 100 - round(100 * self.bar.height() / self.root.height())))      # subtitles above the bar
            self.hider.start()

    def _hide_bar(self):
        if not self.isFullScreen():
            return
        if self.bar.geometry().contains(self.root.mapFromGlobal(QCursor.pos())) or QApplication.activePopupWidget():
            return self.hider.start()
        self.bar.hide()
        self.engine.set("sub-pos", self.sub_pos)
        self.pages["playing"].screen.setCursor(Qt.CursorShape.BlankCursor)

    def _place_bar(self):
        w = min(self.root.width(), 1400)
        self.bar.setGeometry((self.root.width() - w) // 2, self.root.height() - self.bar.height(), w, self.bar.height())

    # ---- the mini player
    def enter_mini(self):
        if self.mini:
            return
        if self.isFullScreen():
            self.toggle_full()
        self.mini = MiniPlayer(self)
        screen = self.screen().availableGeometry()
        self.mini.move(screen.right() - self.mini.width() - 20, screen.bottom() - self.mini.height() - 40)
        self.hide()
        self.mini.show()

    def leave_mini(self):
        if not self.mini:
            return
        mini, self.mini = self.mini, None
        mini.deleteLater()
        if not self.closed:
            self.show()
            self.activateWindow()

    # ---- leaving
    def closeEvent(self, e):
        if (n := len(self.saving.list.active)) and QMessageBox.question(
                self, "Downloads are running", f"{plural(n, 'download')} will be stopped and the unfinished part deleted. Close anyway?") \
                != QMessageBox.StandardButton.Yes:
            return e.ignore()
        self.closed = True
        if self.isFullScreen():
            self.toggle_full()
        self.hide()
        if self.mini:
            mini, self.mini = self.mini, None
            mini.clock.stop()
            mini.hide()
        self.note_progress()
        self.progress.stop()
        self.watch.stop()
        self.control.save_session()
        self.lib.set("geometry", base64.b64encode(bytes(self.saveGeometry())).decode())
        self.keys.stop()
        self.control.saver.stop()
        self.bar.clock.stop()
        self.lib.stop = True
        if self.scanner:
            self.scanner.join(10)
        self.engine.close()
        self.saving.list.close()
        self.pages["streaming"].close()
        self.people.close()
        self.covers.close()
        self.lib.close()
        QApplication.instance().removeEventFilter(self)
        e.accept()
