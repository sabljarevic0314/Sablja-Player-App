"""Downloads of streams: the window that lists them, and where they go."""

import os

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtWidgets import QDialog, QFileDialog, QProgressBar, QScrollArea, QVBoxLayout, QWidget

from ..downloads import Downloads
from ..media import inside
from .core import Elided, button, label, plural, row
from .tracks import explore


class Saving(QObject):
    """One for the window: the downloads of this session."""
    changed = Signal()
    moved = Signal(str)                 # another folder

    def __init__(self, ctx):
        super().__init__(ctx)
        self.ctx, self.view = ctx, None
        self.list = Downloads(lambda: ctx.bridge.post(self._changed))
        self.told = set()

    def _changed(self):
        if self.ctx.closed:
            return
        for d in self.list.items:
            if d.state in ("done", "failed") and d not in self.told:
                self.told.add(d)
                self.ctx.toast(f"Saved: {d.name}" if d.state == "done" else f"Could not save {d.name}")
                if d.state == "done" and inside(str(d.path), self.ctx.lib.get("video_folders")):
                    self.ctx.scan()                             # it appears under Videos
        self.changed.emit()

    def folder(self):
        """Where to save; asked for once, and again when it is gone. "" when the user does not choose."""
        f = self.ctx.lib.get("download_folder")
        return f if f and os.path.isdir(f) else self.choose()

    def choose(self):
        f = QFileDialog.getExistingDirectory(self.ctx, "Save films and episodes in", self.ctx.lib.get("download_folder") or os.path.expanduser("~"))
        if f:
            self.ctx.lib.set("download_folder", os.path.normpath(f))
            self.moved.emit(os.path.normpath(f))
            self.changed.emit()
        return os.path.normpath(f) if f else ""

    def add(self, name, work):
        if not (folder := self.folder()):
            return None
        d = self.list.add(name, folder, work)
        self.changed.emit()
        self.ctx.toast(f"Downloading: {d.name}")
        return d

    def show(self):
        if self.view:
            return self.view.raise_()
        self.view = DownloadsWindow(self)
        self.view.finished.connect(lambda _: setattr(self, "view", None))
        self.view.show()


class Line(QWidget):
    def __init__(self, saving, d):
        super().__init__(objectName="card")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.d = d
        name = Elided()
        name.put(d.name)
        self.facts = label(muted=True, wrap=True)
        self.bar = QProgressBar(textVisible=False, objectName="loading")
        self.bar.setFixedHeight(6)
        self.bar.setVisible(d.active)
        redraw = saving.changed.emit
        buttons = [button("Cancel", lambda: (saving.list.remove(d), redraw()), icon_name="delete")] if d.active else []
        if d.state == "done":
            buttons = [button("Play", lambda: saving.ctx.open_paths([str(d.path)], add=False), icon_name="play", primary=True),
                       button("Show in folder", lambda: explore(str(d.path)))]
        elif not d.active:
            buttons = [button("Try again", lambda: (saving.list.again(d), redraw()), icon_name="refresh")]
        if not d.active:
            buttons.append(button("Clear", lambda: (saving.list.remove(d), redraw())))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 10, 12, 12)
        head = row(name, *buttons)
        head.layout().setStretch(0, 1)
        for w in (head, self.bar, self.facts):
            lay.addWidget(w)
        self.refresh()

    def refresh(self):
        self.bar.setRange(0, 1000 if self.d.size else 0)
        self.bar.setValue(min(1000, int(1000 * self.d.got / self.d.size)) if self.d.size else 0)
        self.facts.setText(self.d.text())


class DownloadsWindow(QDialog):
    def __init__(self, saving):
        super().__init__(saving.ctx)
        self.setWindowTitle("Downloads")
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.saving, self.shown = saving, None
        self.where = Elided(muted=True)
        top = row(self.where, button("Open folder", self._open), button("Change folder…", saving.choose))
        top.layout().setStretch(0, 1)
        scroll = QScrollArea(widgetResizable=True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        body = QWidget()
        self.lines = QVBoxLayout(body)
        self.lines.setContentsMargins(0, 0, 8, 0)
        self.lines.setSpacing(10)
        scroll.setWidget(body)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 16, 14, 16)
        lay.setSpacing(12)
        lay.addWidget(top)
        lay.addWidget(scroll, 1)
        lay.addWidget(label("Downloads stop when the app is closed.", muted=True))
        self.clock = QTimer(self, interval=500, timeout=self.refresh)
        self.clock.start()
        saving.changed.connect(self.refresh)
        self.resize(680, 440)
        self.refresh()

    def _open(self):
        if (f := self.saving.ctx.lib.get("download_folder")) and os.path.isdir(f):
            explore(f)

    def refresh(self):
        folder = self.saving.ctx.lib.get("download_folder")
        self.where.put(f"Saved in {folder}" if folder else "No folder chosen yet")
        now = [(d, d.state) for d in reversed(self.saving.list.items)]
        if now != self.shown:                       # made anew only when one begins, ends or goes
            self.shown = now
            while self.lines.count():
                if w := self.lines.takeAt(0).widget():
                    w.hide()
                    w.deleteLater()
            for d, _ in now:
                self.lines.addWidget(Line(self.saving, d))
            if not now:
                self.lines.addWidget(label("Nothing is being downloaded. Use Download while a stream plays, or right-click a source.", muted=True, wrap=True))
            self.lines.addStretch()
        for n in range(self.lines.count()):
            if isinstance(w := self.lines.itemAt(n).widget(), Line):
                w.refresh()


def summary(downloads):
    """For the button that opens the window."""
    active = downloads.active
    known = [d for d in active if d.size]
    part = f"  {round(100 * sum(d.got for d in known) / sum(d.size for d in known))}%" if known else ""
    return f" {plural(len(active), 'download')}{part}" if active else " Downloads"
