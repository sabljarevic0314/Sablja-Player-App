"""What plays now: the picture of a video, or a song's cover. And the player bar."""

import os
import time
from collections import Counter

from PySide6.QtCore import QPoint, QRect, Qt, QTimer, Signal
from PySide6.QtGui import QCursor, QPainter
from PySide6.QtWidgets import (QApplication, QComboBox, QFileDialog, QGridLayout, QHBoxLayout, QLineEdit, QListWidget, QListWidgetItem,
                               QMenu, QProgressBar, QPushButton, QStackedWidget, QToolButton, QVBoxLayout, QWidget)

from .. import addons, quality
from ..config import DATA
from ..control import FAMILIAR, LANGUAGES, language, track_name
from ..media import SUBS, clock
from .core import Elided, Slider, button, label, popup, row, seeders_box, set_icon, tab, tool
from .theme import P, icon
from .tiles import draw_picture
from .tracks import describe
from .videotools import check
from .visual import Spectrum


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
        draw_picture(p, box, pm, self.icon, 18 if self.big else 8)


class Loading(QWidget):
    """What a stream is doing until its picture is there, and what can be done when it does not come."""

    def __init__(self, ctx):
        super().__init__()
        self.ctx, self.since, self.source = ctx, time.monotonic(), None
        self.name = label(name="title", wrap=True)
        self.what, self.facts, self.hint = label(name="section", wrap=True), label(muted=True), label(muted=True, wrap=True)
        self.which = label(muted=True)
        for w in (self.name, self.which, self.what, self.facts, self.hint):
            w.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.line = QProgressBar(textVisible=False, objectName="loading")
        self.line.setFixedSize(360, 6)
        self.another = button("Try another source", lambda: ctx.pages["streaming"].try_another(self.info()), icon_name="next", primary=True)
        self.again = button("Try again", lambda: ctx.pages["streaming"].play_again(self.info()), icon_name="refresh")
        self.back = button("Back", ctx.close_opening, name="back", icon_name="back")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(40, 24, 40, 24)
        lay.setSpacing(12)
        lay.addStretch()
        for w in (self.name, self.which, self.what, row(None, self.line, None), self.facts, self.hint, row(None, self.another, self.again, self.back, None)):
            lay.addWidget(w)
        lay.addStretch()
        self.clock = QTimer(self, interval=400, timeout=self.refresh)

    def showEvent(self, e):
        super().showEvent(e)
        self.since = time.monotonic()
        self.clock.start()

    def hideEvent(self, e):
        super().hideEvent(e)
        self.clock.stop()

    def info(self):
        return (self.ctx.opening or {}).get("info") or self.ctx.streamed()

    def refresh(self):
        ctx, c = self.ctx, self.ctx.control
        o, s = ctx.opening, self.info()
        source = (s.get("ident"), s.get("source")) if s else None
        if source != self.source:                                   # each source gets its own time to start
            self.source, self.since = source, time.monotonic()
        failed, waited = bool(o and o["error"]), time.monotonic() - self.since
        self.which.setText(ctx.pages["streaming"].source_text(s) if s else "")
        self.name.setText(o["name"] if o else ctx.track_name(s))
        self.what.setText(ctx.loading_text() or "Starting…")
        self.line.setVisible(not failed)
        self.line.setRange(0, 100 if c.buffering else 0)            # a range of 0 runs back and forth
        self.line.setValue(c.buffering or 0)
        self.facts.setText("" if failed else ctx.pages["streaming"].torrent_facts() if s and (o or s.get("torrent")) else "")
        more = bool(s and ctx.pages["streaming"].next_source(s) is not None)
        self.hint.setText("" if failed or waited < 12 else "This source is slow to start. Another one with more peers may be faster." if more
                          else "This source is slow to start.")
        self.another.setVisible(more and (failed or waited >= 12 or bool(s.get("tried"))))
        self.again.setVisible(failed and bool(s))


class PlayingPage(QWidget):
    """The player of each section. They share the picture (mpv draws in one window) but not what is around it:
    music has the cover, the spectrum and what comes next. A video opens inside its section: the tabs stay above it and the
    list it was started from stays beside it. Streaming has its episodes and qualities there."""
    HOME = {"music": ("music", "Music library"), "video": ("videos", "Videos"), "stream": ("streaming", "Back to title")}

    def __init__(self, ctx):
        super().__init__(objectName="page")
        self.ctx = ctx
        self.kind, self.listed = "music", None
        self.show_side = {"music": True, "video": True, "stream": True}
        self.stack = QStackedWidget()
        self.screen = Screen()
        self.art = Art(ctx.covers, 0, big=True)
        self.title, self.line = label(name="title", wrap=True), label(muted=True, wrap=True)
        for w in (self.title, self.line):
            w.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.song = QWidget()
        lay = QVBoxLayout(self.song)
        lay.setContentsMargins(40, 24, 40, 24)
        lay.addWidget(self.art, 1)
        lay.addSpacing(14)
        lay.addWidget(self.title)
        lay.addWidget(self.line)
        self.spectrum = Spectrum(ctx, 110)
        self.spectrum.setMaximumHeight(130)
        lay.addSpacing(10)
        lay.addWidget(self.spectrum)
        self.stack.addWidget(self.song)
        self.stack.addWidget(self.screen)
        self.loading = Loading(ctx)
        self.stack.addWidget(self.loading)

        self.browse = button("Music library", lambda: ctx.go(self.HOME[self.kind][0]), name="back", icon_name="back")
        self.heading = Elided()
        self.heading.setObjectName("section")
        self.episodes = QComboBox()
        self.episodes.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.episodes.setMinimumWidth(260)
        self.episodes.setMaximumWidth(340)              # long episode names are cut short, not the strip stretched
        self.episodes.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.episodes.setMaxVisibleItems(12)
        self.episodes.activated.connect(self._pick)
        self.play_episode = None
        self.effects = button("Equaliser", self._effects, icon_name="effects")
        self.subtitles = button("Subtitles", self._subtitles, icon_name="tracks")
        self.audio = button("Audio", self._audio, icon_name="volume")
        self.audio.setToolTip("Language and sound track (A: the next one)")
        self.save = button("Download", lambda: ctx.pages["streaming"].download_playing(), icon_name="download")
        self.save.setToolTip("Save this film or episode as a file on your PC")
        self.toggle_side = button("Up next", self.toggle_list, icon_name="queue")
        self.maximize = button("Full screen", ctx.toggle_full, icon_name="full", primary=True)
        self.maximize.setToolTip("F, or double click the picture")
        self.strip = row(self.browse, self.heading, self.episodes, self.effects, self.audio, self.subtitles, self.save, self.toggle_side, self.maximize, spacing=8)
        self.strip.layout().setStretch(1, 1)
        self.strip.layout().setContentsMargins(16, 6, 16, 8)
        self.sections = QWidget()               # the tabs of Videos, in their usual place
        self.section_row = QHBoxLayout(self.sections)
        self.section_row.setContentsMargins(24, 18, 12, 0)
        self.section_row.setSpacing(4)
        # over the picture for a few seconds, when a video starts and when the mouse moves
        self.prompt = QPushButton("⛶  Full screen", self, objectName="overlay", cursor=Qt.CursorShape.PointingHandCursor)
        self.prompt.setAttribute(Qt.WidgetAttribute.WA_DontCreateNativeAncestors)
        self.prompt.setAttribute(Qt.WidgetAttribute.WA_NativeWindow)
        self.prompt.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.prompt.clicked.connect(ctx.toggle_full)
        self.prompt.hide()
        self.prompt_timer = QTimer(self, singleShot=True, interval=4000, timeout=self.prompt.hide)
        self.screen.moved.connect(self.offer_full)

        self.side = QWidget(objectName="card")
        self.side.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.side.setFixedWidth(280)
        self.side_title = label(name="section")
        self.side_note = label(muted=True, wrap=True)
        self.side_list = QListWidget(objectName="names", wordWrap=True, textElideMode=Qt.TextElideMode.ElideRight,
                                     horizontalScrollBarPolicy=Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.side_list.setFocusPolicy(Qt.FocusPolicy.NoFocus)           # keys stay with the player
        self.side_list.itemClicked.connect(self._side_clicked)
        lay = QVBoxLayout(self.side)
        lay.setContentsMargins(12, 12, 8, 8)
        lay.addWidget(self.side_title)
        lay.addWidget(self.side_note)
        self.side_size = QComboBox()
        self.side_size.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.side_size.setAccessibleName("Picture size")
        self.side_size.activated.connect(lambda _: (ctx.lib.set("stream_quality", self.side_size.currentData()), self._fill_side()))
        self.side_seeders = seeders_box(ctx.lib, self._fill_side)
        for box in (self.side_size, self.side_seeders):
            box.setStyleSheet("min-width: 70px;")           # both fit beside each other
        self.side_filters = row(self.side_size, self.side_seeders, spacing=6)
        lay.addWidget(self.side_filters)
        lay.addWidget(self.side_list, 1)

        body = QHBoxLayout()
        body.setSpacing(0)
        body.addWidget(self.stack, 1)
        body.addWidget(self.side)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self.sections)
        lay.addWidget(self.strip)
        lay.addLayout(body, 1)

    def offer_full(self):
        if self.ctx.isFullScreen() or not self.ctx.control.video or not self.isVisible():
            return self.prompt.hide()
        self.prompt.adjustSize()
        at = self.screen.mapTo(self, QPoint(self.screen.width() - self.prompt.width() - 18, 18))
        self.prompt.move(at)
        self.prompt.show()
        self.prompt.raise_()
        self.prompt_timer.start()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.prompt.hide()

    def fill_sections(self):
        """The buttons are made anew after a change of theme, with the Videos page they belong to."""
        while self.section_row.count():
            if w := self.section_row.takeAt(0).widget():
                w.deleteLater()
        page = self.ctx.pages["videos"]
        for key, name in page.TABS:
            b = tab(name, lambda k=key: (page.go(k), self.ctx.go("videos")), page.ICONS[key])
            b.key = key
            self.section_row.addWidget(b)
        self.section_row.addStretch()

    def _pick(self, i):
        if self.play_episode:
            self.play_episode(i)

    def _effects(self):
        from .effects import Effects
        Effects(self.ctx, self.ctx).open_at(self.effects)

    def _subtitles(self):
        popup(tracks_menu(self.ctx, sound=False), self.subtitles.mapToGlobal(QPoint(0, self.subtitles.height())))

    def _audio(self):
        popup(tracks_menu(self.ctx, subs=False), self.audio.mapToGlobal(QPoint(0, self.audio.height())))

    def toggle_list(self):
        self.show_side[self.kind] = not self.show_side[self.kind]
        self.refresh()

    # ---- the list beside the player
    def _side_rows(self):
        """(title, note, what the lines are, [(text, value)], the current value) for the kind that plays."""
        c, s = self.ctx.control, self.ctx.streamed()
        if s:
            lines, want = [], self._side_sizes(s)
            for n, (name, stream) in enumerate(s.get("sources") or []):
                size = quality.resolution(stream)
                if n != s.get("source") and (want not in ("all", size) or not quality.shared(stream, self.ctx.lib.get("stream_seeders"))):
                    continue                                    # the one that plays is always there
                about = str(stream.get("title") or stream.get("description") or "").strip()
                about = about.splitlines()[0][:60] if about else ""
                seeds = quality.seeders(stream)
                shared = f"  ·  👤 {seeds}" if seeds >= 0 else ""
                lines.append(((quality.ORDER.index(size), -seeds, n),
                              f"{size}  ·  {' '.join(str(stream.get('name') or name).split())}{shared}\n{about}", n))
            lines.sort(key=lambda x: x[0])
            return "Sources", "Click one to switch to it. The film goes on where it is.", "source", [x[1:] for x in lines], s.get("source")
        items = c.queue.items
        if self.kind == "video" and len(items) < 2:         # a film: the others of its tab
            v = self.ctx.lib.video(c.path) if c.path else None
            films = self.ctx.pages["videos"].films(v.kind) if v else []
            if len(films) < 2:
                return "", "", "", [], None
            return dict(self.ctx.pages["videos"].TABS)[v.kind], "", "film", [(f.name, f.path) for f in films], c.path
        if not items:
            return "", "", "", [], None
        now = c.queue.current
        at = items.index(now) if now in items else 0
        near = items[max(0, at - 20):at + 180]         # a queue of thousands is not listed whole
        if self.kind == "video":
            episodes = {v.path: v for v in self.ctx.lib.show_of(c.path)} if c.path else {}
            if episodes:
                return (episodes[c.path].name, "", "queue",
                        [(episodes[x.path].label if x.path in episodes else os.path.basename(x.path), x.uid) for x in near], now.uid)
            names = [os.path.splitext(os.path.basename(x.path))[0] for x in near]
        else:
            names = [describe(t)[0] for t in self.ctx.lib.tracks([x.path for x in near])]
        return ("Playlist" if self.kind == "video" else "Up next"), "", "queue", \
            [(name, x.uid) for name, x in zip(names, near)], now.uid if now else None

    def _side_sizes(self, s):
        """Fill the choice of picture sizes for this title. Returns the one in use: the wanted one if there is any of it."""
        lib = self.ctx.lib
        least, want = lib.get("stream_seeders"), lib.get("stream_quality")
        found = Counter(quality.resolution(x) for _, x in s.get("sources") or [] if quality.shared(x, least))
        self.side_size.clear()
        self.side_size.addItem("All sizes", "all")
        for size in quality.ORDER:
            if found[size]:
                self.side_size.addItem(f"{size} ({found[size]})", size)
        self.side_size.setCurrentIndex(max(0, self.side_size.findData(want)))
        self.side_seeders.setCurrentIndex(max(0, self.side_seeders.findData(least)))
        return self.side_size.currentData()

    def _fill_side(self):
        s, c = self.ctx.streamed(), self.ctx.control
        if self.ctx.opening and not s:                      # nothing to list yet
            self.side.hide()
            return self.toggle_side.hide()
        key = (self.kind, (s["url"], self.ctx.lib.get("stream_quality"), self.ctx.lib.get("stream_seeders")) if s else (tuple(x.uid for x in c.queue.items), c.queue.current.uid if c.queue.current else None))
        if key != self.listed:          # refresh comes with every change of the player: the list is made only when it differs
            self.listed = key
            title, note, what, rows, current = self._side_rows()
            self.side_title.setText(title)
            self.side_note.setText(note)
            self.side_note.setVisible(bool(note))
            self.side_filters.setVisible(bool(s))
            self.side_list.clear()
            for text, value in rows:
                item = QListWidgetItem(text)
                item.setData(Qt.ItemDataRole.UserRole, (what, value))
                self.side_list.addItem(item)
                if value == current:
                    self.side_list.setCurrentItem(item)
                    self.side_list.scrollToItem(item)
        has = self.side_list.count() > 0
        self.toggle_side.setVisible(has)
        self.toggle_side.setText(" " + ("Sources" if self.kind == "stream" else "List" if self.kind == "video" else "Up next"))
        self.side.setVisible(has and self.show_side[self.kind] and not self.ctx.isFullScreen())

    def _side_clicked(self, item):
        what, value = item.data(Qt.ItemDataRole.UserRole)
        if what == "queue":
            return self.ctx.control.play_uid(value)
        if what == "film":
            return self.ctx.pages["videos"].play(value)
        s = self.ctx.streamed()
        if s and value != s.get("source"):
            self.ctx.note_progress()            # the other source starts where this one is
            self.ctx.pages["streaming"].switch_source({k: v for k, v in s.items() if k not in ("hunting", "tried")}, value)

    def refresh(self):
        c = self.ctx.control
        self.kind = self.ctx.kind()
        waiting = bool(self.ctx.opening or self.ctx.streamed() and not c.tracks)
        self.stack.setCurrentWidget(self.loading if waiting else self.screen if c.video else self.song)
        if waiting:
            self.loading.refresh()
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
        self.save.setVisible(bool(self.ctx.streamed()))
        self.audio.setVisible(c.video)
        now = next((t for t in c.tracks_of("audio") if t["id"] == c.aid), None)
        self.audio.setText(f" Audio: {language(now['lang'])}" if now and now.get("lang") else " Audio")
        self.maximize.setVisible(c.video)
        full = self.ctx.isFullScreen()
        self.sections.setVisible(self.kind == "video" and not full)
        if self.kind == "video":
            v = self.ctx.lib.video(c.path) if c.path else None
            for n in range(self.section_row.count()):
                if b := self.section_row.itemAt(n).widget():
                    b.setChecked(bool(v) and b.key == v.kind)
        if full or not c.video:
            self.prompt.hide()
        self.effects.setVisible(self.kind == "music")
        self.browse.setText(" " + self.HOME[self.kind][1])
        t = self.ctx.current()
        self.heading.put("" if self.kind == "music" else t.title if t else "")
        self.strip.setVisible(not full)
        self._fill_side()
        if not c.video:
            title, line = describe(t) if t else ("Nothing is playing", "Play something from Music, or drop a file on the window.")
            self.title.setText(title)
            self.line.setText(line)
            self.art.put(t.path if t else None)
        self.ctx.mark_nav()


def jump(control, seconds):
    b = QToolButton(text=f"{seconds:+d}s", toolTip=f"{'Forward' if seconds > 0 else 'Back'} {abs(seconds)} seconds")
    b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    b.clicked.connect(lambda: control.seek(seconds, True))
    return b


class Bar(QWidget):
    """Buttons, place and volume, under the section that plays. Over the picture in full screen."""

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
        self.stop = tool("stop", "Stop and close what plays", self.stop_now, 15)
        buttons = row(None, self.shuffle, tool("prev", "Previous (Ctrl+Left)", lambda: ctx.step(-1)), jump(c, -10), self.play,
                      jump(c, 10), tool("next", "Next (Ctrl+Right)", lambda: ctx.step(1)), self.stop, self.repeat, None, spacing=6)
        self.now, self.end = label("0:00", muted=True), label("0:00", muted=True)
        for w, side in ((self.now, Qt.AlignmentFlag.AlignRight), (self.end, Qt.AlignmentFlag.AlignLeft)):
            w.setMinimumWidth(56)
            w.setAlignment(side | Qt.AlignmentFlag.AlignVCenter)
        self.seek = Slider(0, show_time=True)
        self.seek.setAccessibleName("Position")
        self.rough = None                                           # where dragging went, by whole pictures only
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

        def pill(text, name, tip, slot):
            b = button(text, slot, name="pill")
            b.icon_name, b.primary, b.color = name, False, "accent2"
            b.setIcon(icon(name, 14, P["accent2"]))
            b.setToolTip(tip)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            return b

        self.effects = pill(" Sound", "effects", "Equaliser, speed and pitch", self.open_effects)
        self.tracks = pill(" Tracks", "tracks", "Audio tracks and subtitles", self._tracks_menu)
        self.tools = pill(" Tools", "more", "Picture, sound, loop, chapters, timer… (also: right click)", self._tools_menu)
        self.mini = pill(" Mini player", "pip", "A small window that stays on top", ctx.enter_mini)
        self.mute = tool("volume", "Mute (M)", lambda: c.set_muted(not c.muted))
        self.volume = Slider(100)
        self.volume.setAccessibleName("Volume")
        self.volume.setFixedWidth(130)
        self.volume.moved.connect(c.set_volume)
        self.full = tool("full", "Full screen (F)", ctx.toggle_full)
        right = QWidget()
        lay = QVBoxLayout(right)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(row(None, self.effects, self.tracks, self.tools, self.mini, spacing=6))
        lay.addWidget(row(None, self.mute, self.volume, self.full, spacing=2))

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
        title, line = describe(t) if t else ("Nothing is playing", "")
        o, waits = self.ctx.opening, self.ctx.loading_text()
        if o:
            title = o["name"]
        if o or self.ctx.streamed():
            line = waits or f"Loaded {clock(max(0, c.engine.ready - c.time))} ahead"
        self.title.put(title)
        self.line.put(line)
        picture = c.video or bool(o or self.ctx.streamed())
        self.art.put(t.path if t and not picture else None, "video" if picture else "song")
        self.stop.setEnabled(bool(o) or c.active)
        self.play.setIcon(icon("play" if c.paused or not c.active else "pause", 20, P["on_accent"]))
        set_icon(self.shuffle, "shuffle", P["accent"] if c.queue.shuffle else P["muted"])
        set_icon(self.repeat, "repeat_one" if c.queue.repeat == "one" else "repeat", P["muted"] if c.queue.repeat == "off" else P["accent"])
        self.repeat.setToolTip({"off": "Repeat: off (R)", "all": "Repeat: all (R)", "one": "Repeat: one (R)"}[c.queue.repeat])
        set_icon(self.mute, "mute" if c.muted or not c.volume else "volume")
        if not self.volume.isSliderDown():
            self.volume.setValue(c.volume)
        self.volume.setToolTip(f"Volume {c.volume}%")
        self.tracks.setVisible(c.video or len(c.tracks_of("audio")) > 1)
        self.tools.setVisible(c.video)
        self.mini.setVisible(not c.video)
        for b in (self.shuffle, self.repeat):
            b.setVisible(not self.ctx.streamed())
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
        self.seek.set_ready(int(c.engine.ready * 1000) if c.active and c.engine.remote else 0)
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
            if self.seek.isSliderDown():
                return
            self.seeker.stop()
            if self.rough is not None:          # let go: now to the exact place
                self.c.seek(self.rough)
                self.rough = None
        else:
            held = self.seek.isSliderDown() and self.c.video
            self.c.seek(self.wanted / 1000, exact=not held)
            self.rough, self.wanted = self.wanted / 1000 if held else None, None

    def stop_now(self):
        self.ctx.note_progress()
        self.ctx.close_opening() if self.ctx.opening else self.c.stop()

    def open_effects(self):
        from .effects import Effects
        Effects(self.ctx, self.ctx).open_at(self.effects)

    def _above(self, menu, b):
        popup(menu, b.mapToGlobal(QPoint(0, 0)) - QPoint(0, menu.sizeHint().height() + 6))

    def _tracks_menu(self):
        self._above(tracks_menu(self.ctx), self.tracks)

    def _tools_menu(self):
        self._above(self.ctx.tools.menu(), self.tools)


class Rail(QWidget):
    """What plays while another section is open: a card at the foot of the rail, which is wider then. A click leads to its player."""
    WIDTH = 184

    def __init__(self, ctx):
        super().__init__(objectName="rail")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.ctx, c = ctx, ctx.control
        self.art = Art(ctx.covers, 148)
        self.title, self.line = Elided(), Elided(muted=True)
        for w in (self.art, self.title, self.line):
            w.setCursor(Qt.CursorShape.PointingHandCursor)
            w.mouseReleaseEvent = lambda _: ctx.go("playing")
        self.play = tool("play", "Play / pause (Space)", c.toggle, 24)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(9, 9, 9, 7)
        lay.setSpacing(4)
        lay.addWidget(self.art, 0, Qt.AlignmentFlag.AlignHCenter)
        lay.addWidget(self.title)
        lay.addWidget(self.line)
        lay.addWidget(row(None, tool("prev", "Previous (Ctrl+Left)", lambda: ctx.step(-1), 18), self.play,
                          tool("next", "Next (Ctrl+Right)", lambda: ctx.step(1), 18), tool("stop", "Stop", c.stop, 16), None, spacing=2))

    def fit(self, height):
        """A low window has no room for a large picture beside the sections."""
        side = 148 if height >= 660 else 84
        if self.art.width() != side:
            self.art.setFixedSize(side, side)

    def refresh(self):
        c, t = self.ctx.control, self.ctx.current()
        title, line = describe(t) if t else ("", "")
        self.title.put(title)
        self.line.put(line)
        self.line.setVisible(bool(line))
        self.art.put(t.path if t and not c.video else None, "video" if c.video else "song")
        set_icon(self.play, "play" if c.paused else "pause", P["accent"])


MENU_TRACKS = 8         # more subtitle tracks than this go into a searchable list instead of the menu
FIRST_CODES = {code for code, name in LANGUAGES.items() if name in ("English", "Serbian", "Croatian", "Bosnian")}


class Picker(QWidget):
    """A small scrolling list with a search box, where a menu would be as long as the screen."""

    def __init__(self, ctx, rows, current, pick):
        """rows: [(text, value)]"""
        super().__init__(ctx, Qt.WindowType.Popup)
        self.pick = pick
        self.setObjectName("card")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.search = QLineEdit(placeholderText="Search language or number", clearButtonEnabled=True)
        self.list = QListWidget(objectName="names")
        for text, value in rows:
            item = QListWidgetItem(text)
            item.setData(Qt.ItemDataRole.UserRole, value)
            self.list.addItem(item)
            if value == current:
                self.list.setCurrentItem(item)
        self.search.textChanged.connect(self._filter)
        self.search.returnPressed.connect(self._first)
        self.list.itemClicked.connect(self._pick)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.addWidget(self.search)
        lay.addWidget(self.list)
        self.setFixedSize(320, 380)

    def _filter(self, text):
        for n in range(self.list.count()):
            item = self.list.item(n)
            item.setHidden(text.strip().casefold() not in item.text().casefold())

    def _first(self):
        for n in range(self.list.count()):
            if not self.list.item(n).isHidden():
                return self._pick(self.list.item(n))

    def _pick(self, item):
        self.pick(item.data(Qt.ItemDataRole.UserRole))
        self.close()

    def open_at(self, at):
        screen = self.parentWidget().screen().availableGeometry()
        self.move(max(screen.left(), min(at.x(), screen.right() - self.width())),
                  max(screen.top(), min(at.y(), screen.bottom() - self.height())))
        self.show()
        self.search.setFocus()


def languages_menu(ctx, m, key, title):
    """Which language is taken by itself, now and from here on."""
    now, sub = ctx.lib.get(key), m.addMenu(title)

    def choose(name):
        ctx.lib.set(key, name)
        ctx.control.apply_settings()
        ctx.toast(f"{name} is chosen whenever a video has it" if name else "The video decides")
    check(sub, "The video's own choice", not now, lambda: choose(""))
    for name in FAMILIAR:
        check(sub, name, name == now, lambda name=name: choose(name))


def tracks_menu(ctx, sound=True, subs=True):
    """Audio track and subtitles."""
    c, m = ctx.control, QMenu(ctx)
    want_subs, sounds, subs = subs, c.tracks_of("audio"), c.tracks_of("sub")
    if sound and (len(sounds) > 1 or c.video):
        m.addSection("Audio")
        for t in sounds:
            check(m, track_name(t), t["id"] == c.aid, lambda i=t["id"]: c.select("aid", i))
        if not sounds:
            m.addAction("No sound in this file").setEnabled(False)
        elif len(sounds) == 1:
            m.addAction("This source has no other language").setEnabled(False)
        languages_menu(ctx, m, "audio_lang", "Preferred language")
    if want_subs and c.video:
        m.addSection("Subtitles")
        check(m, "Off", not c.sid, lambda: c.select("sid", False))
        short = subs if len(subs) <= MENU_TRACKS else [t for t in subs if t["id"] == c.sid or t.get("lang") in FIRST_CODES]
        for t in short[:MENU_TRACKS]:
            check(m, track_name(t), t["id"] == c.sid, lambda i=t["id"]: c.select("sid", i))
        if len(subs) > MENU_TRACKS:
            m.addAction(f"All subtitles ({len(subs)})…", lambda: Picker(     # two tracks may carry the same language
                ctx, [(f"{t['id']}.  {track_name(t)}", t["id"]) for t in subs], c.sid, lambda i: c.select("sid", i)).open_at(QCursor.pos()))
        m.addAction("Load a subtitle file…", lambda: load_subtitles(ctx))
        s = ctx.streamed()
        if s and s["subtitles"]:
            m.addAction(f"Online subtitles ({len(s['subtitles'])})…", lambda: online_subtitles(ctx, s["subtitles"]))
        languages_menu(ctx, m, "sub_lang", "Preferred language")
    return m


def online_subtitles(ctx, found):
    """What the subtitle add-ons have for the stream that plays, by language; English and the local languages first."""
    first = ("English", "Serbian", "Croatian", "Bosnian")
    counts, rows = {}, []
    for x in found:
        code = str(x.get("lang") or "")
        name = LANGUAGES.get(code, code or "Unknown")
        counts[name] = counts.get(name, 0) + 1
        rows.append((first.index(name) if name in first else len(first), name, counts[name], x["url"]))
    rows.sort(key=lambda x: x[:3])
    Picker(ctx, [(f"{name}  {n}" if counts[name] > 1 else name, url) for _, name, n, url in rows], None,
           lambda url: fetch_subtitles(ctx, url)).open_at(QCursor.pos())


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
