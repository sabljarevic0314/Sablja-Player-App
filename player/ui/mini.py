"""The mini player: a small window that stays on top, in the manner of the old Winamp: the player, and under it the queue or
a playlist. Drag it anywhere by its surface; the corner changes its size."""

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtWidgets import QComboBox, QFileDialog, QHBoxLayout, QLabel, QSizeGrip, QStackedWidget, QVBoxLayout, QWidget

from .. import media
from ..media import clock
from .core import Elided, Slider, button, label, plural, row, set_icon, tool
from .effects import Effects
from .playing import Art, jump
from .theme import P, icon
from .tracks import TrackList, describe
from .visual import Spectrum


class MiniPlayer(QWidget):
    WIDTH, MOST = 400, 16_000

    def __init__(self, ctx):
        super().__init__(None, Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint)
        self.setObjectName("mini")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setWindowTitle("Sablja Player mini")
        self.setWindowIcon(ctx.windowIcon())
        self.setAcceptDrops(True)
        self.ctx = ctx
        c = self.c = ctx.control

        self.art = Art(ctx.covers, 64)
        self.title, self.line = Elided(), Elided(muted=True)
        words = QWidget()
        lay = QVBoxLayout(words)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.title)
        lay.addWidget(self.line)
        corner = QWidget()
        lay = QVBoxLayout(corner)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(row(tool("minimize", "Minimise", self.showMinimized, 12), tool("shut", "Back to the full player (Esc)", self.close, 12), spacing=0))
        lay.addStretch()
        top = row(self.art, words, corner, spacing=10)
        top.layout().setStretch(1, 1)

        self.spectrum = Spectrum(ctx, 44)
        self.spectrum.setFixedHeight(48)
        self.seek = Slider(0, show_time=True)
        self.seek.moved.connect(lambda ms: c.seek(ms / 1000))
        self.now, self.end = label("0:00", muted=True), label("0:00", muted=True)
        place = row(self.now, self.seek, self.end, spacing=8)
        place.layout().setStretch(1, 1)

        self.play = tool("play", "Play / pause (Space)", c.toggle, 20)
        self.play.setObjectName("play")
        self.shuffle = tool("shuffle", "Shuffle (S)", lambda: c.set_shuffle(not c.queue.shuffle), 15)
        self.repeat = tool("repeat", "Repeat (R)", c.cycle_repeat, 15)
        buttons = row(None, self.shuffle, tool("prev", "Previous", lambda: ctx.step(-1)), jump(c, -10), self.play, jump(c, 10),
                      tool("next", "Next", lambda: ctx.step(1)), tool("stop", "Stop", c.stop, 14), self.repeat, None, spacing=1)
        self.mute = tool("volume", "Mute (M)", lambda: c.set_muted(not c.muted))
        self.volume = Slider(100)
        self.volume.moved.connect(c.set_volume)
        self.effects = tool("effects", "Equaliser, speed and pitch (E)", self.sound)
        self.fold = tool("queue", "Show or hide the list (L)", self.flip_list)
        back = button("Full player", self.close, name="pill")
        back.setToolTip("Back to the big window (Esc)")
        bottom = row(self.mute, self.volume, self.effects, self.fold, back, spacing=4)
        bottom.layout().setStretch(1, 1)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(6)
        for w in (top, self.spectrum, place, buttons, bottom, self._list_box()):
            lay.addWidget(w)
        lay.setStretch(5, 1)
        self.setMinimumWidth(self.WIDTH)
        for signal in (c.track_changed, c.state_changed):
            signal.connect(self.refresh)
        c.queue_changed.connect(self.fill)
        self.clock = QTimer(self, interval=200, timeout=self.tick)
        self.clock.start()
        self.refresh()
        self.fill_names()
        self.show_list(ctx.lib.get("mini_list"))

    # ---- the list
    def _list_box(self):
        self.box = QWidget()
        self.which = QComboBox()
        self.which.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.which.setAccessibleName("Queue or playlist")
        self.which.activated.connect(lambda _: self.fill())
        self.queue, self.names = TrackList(self.ctx, editable=True, leaves=True), TrackList(self.ctx, editable=True)
        for x in (self.queue, self.names):
            x.slim()
        q, n, c = self.queue, self.names, self.c
        q.opened.connect(lambda i: c.play_uid(q.rows.uids[i]))
        q.delete.connect(lambda rows: c.remove([q.rows.uids[i] for i in rows]))
        q.reorder.connect(lambda rows, at: c.move([q.rows.uids[i] for i in rows], at))
        n.opened.connect(lambda i: c.play_paths(self.ctx.lib.playlist(self.pid), i))
        n.delete.connect(lambda rows: self._put(lambda lists: lists.take_out(self.pid, rows)))
        n.reorder.connect(lambda rows, at: self._put(lambda lists: lists.put_order(self.pid, rows, at)))
        self.pages = QStackedWidget()
        self.pages.addWidget(q)
        self.pages.addWidget(n)
        self.empty = QLabel("The queue is empty.\nDrop files here, or choose a playlist above.", alignment=Qt.AlignmentFlag.AlignCenter)
        self.empty.setProperty("muted", True)
        self.pages.addWidget(self.empty)
        self.count = label(muted=True)
        head = row(self.which, tool("add", "Add files", self.add_files, 15), spacing=4)
        head.layout().setStretch(0, 1)
        foot = QHBoxLayout()
        foot.addWidget(self.count, 1)
        foot.addWidget(QSizeGrip(self), 0, Qt.AlignmentFlag.AlignBottom)
        lay = QVBoxLayout(self.box)
        lay.setContentsMargins(0, 4, 0, 0)
        lay.setSpacing(4)
        lay.addWidget(head)
        lay.addWidget(self.pages, 1)
        lay.addLayout(foot)
        return self.box

    def _put(self, change):
        change(self.ctx.pages["playlists"])
        self.fill()

    @property
    def pid(self):
        return self.which.currentData()

    def fill_names(self):
        now = self.pid
        self.which.clear()
        self.which.addItem("Queue", None)
        for pid, name, _ in self.ctx.lib.playlists():
            self.which.addItem("Playlist: " + name, pid)
        self.which.setCurrentIndex(max(0, self.which.findData(now)) if now else 0)
        self.fill()

    def fill(self):
        if self.box.isHidden():
            return
        c, lib = self.c, self.ctx.lib
        if self.pid is None:
            items = c.queue.items
            tracks, view = lib.tracks(i.path for i in items), self.queue
            view.show_rows(tracks, [i.uid for i in items], keep=True)
        else:
            tracks, view = lib.tracks(lib.playlist(self.pid)), self.names
            view.show_rows(tracks, keep=True)
        self.pages.setCurrentWidget(view if tracks or self.pid else self.empty)
        self.count.setText(f"{plural(len(tracks), 'song')}  ·  {clock(sum(t.duration for t in tracks))}")
        self.follow()

    def follow(self):
        q = self.c.queue
        if self.pid is None and q.current in q.items and not self.queue.underMouse():
            self.queue.scrollTo(self.queue.rows.index(q.items.index(q.current), 1))

    def flip_list(self):
        self.keep_size()
        on = self.box.isHidden()
        self.ctx.lib.set("mini_list", on)
        self.show_list(on)

    def show_list(self, on):
        self.box.setVisible(on)
        set_icon(self.fold, "queue", P["accent"] if on else None)
        w, h = self.ctx.lib.get("mini_size")
        self.setMaximumHeight(self.MOST)
        if on:
            self.setMinimumHeight(430)
            self.resize(max(self.WIDTH, w), max(430, h))
            self.fill()
        else:
            self.setMinimumHeight(0)
            self.layout().activate()
            h = self.layout().sizeHint().height()
            self.resize(max(self.WIDTH, w), h)
            self.setFixedHeight(h)

    def keep_size(self):
        if not self.box.isHidden():
            self.ctx.lib.set("mini_size", [self.width(), self.height()])

    def add_files(self):
        kinds = " ".join("*" + e for e in sorted(media.AUDIO | media.PLAYLISTS))
        files, _ = QFileDialog.getOpenFileNames(self, "Add songs", self.ctx.lib.get("last_dir") or "", f"Music ({kinds})")
        self.take(files)

    def take(self, paths):
        paths = media.expand(paths)
        if paths and self.pid is None:
            self.c.enqueue(paths)
        elif paths:
            self._put(lambda lists: lists.put_in(self.pid, paths))

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        self.take([u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()])
        e.acceptProposedAction()

    # ---- the player
    def sound(self):
        Effects(self.ctx, self).open_at(self.effects)

    def refresh(self):
        c, t = self.c, self.ctx.current()
        title, line = describe(t) if t else ("Nothing is playing", "")
        if self.title.full != title or self.line.full != line:
            self.title.put(title)
            self.line.put(line)
            self.art.put(t.path if t else None)
            self.follow()
        self.play.setIcon(icon("play" if c.paused or not c.active else "pause", 20, P["on_accent"]))
        set_icon(self.shuffle, "shuffle", P["accent"] if c.queue.shuffle else P["muted"])
        set_icon(self.repeat, "repeat_one" if c.queue.repeat == "one" else "repeat", P["muted"] if c.queue.repeat == "off" else P["accent"])
        set_icon(self.mute, "mute" if c.muted or not c.volume else "volume")
        if not self.volume.isSliderDown():
            self.volume.setValue(c.volume)
        self.tick()

    def tick(self):
        c = self.c
        self.seek.setMaximum(int(c.duration * 1000))
        now = c.time if c.active else 0
        if not self.seek.isSliderDown():
            self.seek.setValue(int(now * 1000))
        self.now.setText(clock(now))
        self.end.setText(clock(c.duration))

    def sizeHint(self):
        return QSize(*self.ctx.lib.get("mini_size"))

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self.windowHandle():
            self.windowHandle().startSystemMove()

    def keyPressEvent(self, e):
        c, k = self.c, e.key()
        ctrl = e.modifiers() & Qt.KeyboardModifier.ControlModifier
        act = {Qt.Key.Key_Space: c.toggle, Qt.Key.Key_Left: (lambda: self.ctx.step(-1)) if ctrl else lambda: c.seek(-5, True),
               Qt.Key.Key_Right: (lambda: self.ctx.step(1)) if ctrl else lambda: c.seek(5, True),
               Qt.Key.Key_M: lambda: c.set_muted(not c.muted), Qt.Key.Key_S: lambda: c.set_shuffle(not c.queue.shuffle),
               Qt.Key.Key_R: c.cycle_repeat, Qt.Key.Key_L: self.flip_list, Qt.Key.Key_E: self.sound, Qt.Key.Key_Escape: self.close}.get(k)
        act() if act else super().keyPressEvent(e)

    def closeEvent(self, e):
        self.clock.stop()
        self.keep_size()
        for signal, slot in ((self.c.track_changed, self.refresh), (self.c.state_changed, self.refresh), (self.c.queue_changed, self.fill)):
            signal.disconnect(slot)
        e.accept()
        self.ctx.leave_mini()
