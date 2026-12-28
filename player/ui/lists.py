"""Three pages of lists: the queue, the playlists and recently played videos."""

import os

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFileDialog, QHBoxLayout, QInputDialog, QListWidget, QListWidgetItem, QMenu, QMessageBox, QVBoxLayout, QWidget

from .. import media
from ..library import Track
from .core import button, label, plural, row
from .tracks import TrackList, explore, new_playlist


def total(tracks):
    s = sum(t.duration for t in tracks)
    return plural(len(tracks), "item") + (f" · {media.clock(s)}" if s else "")


class QueuePage(QWidget):
    def __init__(self, ctx):
        super().__init__(objectName="page")
        self.ctx, self.control = ctx, ctx.control
        self.detail = label(muted=True)
        self.save = button("Save as playlist", lambda: new_playlist(ctx, [i.path for i in self.control.queue.items]), icon_name="playlist")
        self.clear = button("Clear", self.control.clear, icon_name="delete")
        self.list = TrackList(ctx, editable=True)
        self.list.opened.connect(lambda n: self.control.play_uid(self.list.rows.uids[n]))
        self.list.delete.connect(lambda rows: self.control.remove([self.list.rows.uids[n] for n in rows]))
        self.list.reorder.connect(lambda rows, at: self.control.move([self.list.rows.uids[n] for n in rows], at))
        self.empty = label("The queue is empty. Play something from Music, or drop files here.", muted=True)
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 18, 12, 0)
        lay.setSpacing(10)
        lay.addWidget(row(label("Queue", "title"), self.detail, None, self.save, self.clear, spacing=10))
        lay.addWidget(self.list, 1)
        lay.addWidget(self.empty, 1)
        self.control.queue_changed.connect(self.refresh)
        self.refresh()

    def refresh(self):
        items = self.control.queue.items
        tracks = self.ctx.lib.tracks(i.path for i in items)
        self.list.show_rows(tracks, [i.uid for i in items], keep=True)
        self.detail.setText(total(tracks))
        for w in (self.list, self.save, self.clear):
            w.setVisible(bool(items))
        self.empty.setVisible(not items)

    def showEvent(self, e):
        super().showEvent(e)
        q = self.control.queue
        if q.current in q.items:
            self.list.scrollTo(self.list.rows.index(q.items.index(q.current), 1), TrackList.ScrollHint.PositionAtCenter)


class PlaylistsPage(QWidget):
    def __init__(self, ctx):
        super().__init__(objectName="page")
        self.ctx, self.lib = ctx, ctx.lib
        self.names = QListWidget(objectName="names")
        self.names.setMaximumWidth(260)
        self.names.currentItemChanged.connect(lambda *_: self.show_list())
        self.names.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.names.customContextMenuRequested.connect(self._menu)
        self.detail = label(muted=True)
        self.play = button("Play", lambda: ctx.control.play_paths(self.lib.playlist(self.pid), None), icon_name="play", primary=True)
        self.export = button("Export…", self.export_m3u, icon_name="export")
        self.rename = button("Rename", self.rename_list, icon_name="edit")
        self.remove = button("Delete", self.delete_list, icon_name="delete")
        self.list = TrackList(ctx, editable=True)
        self.list.opened.connect(lambda n: ctx.control.play_paths(self.lib.playlist(self.pid), n))
        self.list.delete.connect(self._delete_rows)
        self.list.reorder.connect(self._reorder)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 18, 12, 0)
        lay.setSpacing(10)
        lay.addWidget(row(label("Playlists", "title"), self.detail, None, self.play, self.rename, self.export, self.remove, spacing=10))
        lay.addWidget(row(button("New playlist", lambda: new_playlist(ctx), icon_name="add"),
                          button("Import M3U…", self.import_m3u, icon_name="open"), None))
        body = QHBoxLayout()
        body.addWidget(self.names)
        body.addWidget(self.list, 1)
        lay.addLayout(body, 1)
        self.refresh()

    @property
    def pid(self):
        i = self.names.currentItem()
        return i.data(Qt.ItemDataRole.UserRole) if i else None

    def refresh(self, pid=None):
        pid = pid or self.pid
        self.names.blockSignals(True)
        self.names.clear()
        for p, name, n in self.lib.playlists():
            i = QListWidgetItem(name)
            i.setData(Qt.ItemDataRole.UserRole, p)
            i.setToolTip(plural(n, "song"))
            self.names.addItem(i)
            if p == pid:
                self.names.setCurrentItem(i)
        if not self.names.currentItem() and self.names.count():
            self.names.setCurrentRow(0)
        self.names.blockSignals(False)
        self.show_list(keep=True)

    def show_list(self, keep=False):
        tracks = self.lib.tracks(self.lib.playlist(self.pid)) if self.pid else []
        self.list.show_rows(tracks, keep=keep)
        self.detail.setText(total(tracks) if self.pid else "Collect songs here: right-click any song and choose Add to playlist.")
        for w in (self.export, self.rename, self.remove):
            w.setVisible(bool(self.pid))
        self.play.setVisible(bool(tracks))

    def _menu(self, pos):
        if i := self.names.itemAt(pos):
            self.names.setCurrentItem(i)
            m = QMenu(self)
            m.addAction("Play", lambda: self.ctx.control.play_paths(self.lib.playlist(self.pid), None))
            m.addAction("Add to queue", lambda: self.ctx.control.enqueue(self.lib.playlist(self.pid)))
            m.addSeparator()
            m.addAction("Rename…", self.rename_list)
            m.addAction("Delete…", self.delete_list)
            m.exec(self.names.mapToGlobal(pos))

    def add_files(self, paths):
        self.lib.add_to_playlist(self.pid, paths)
        self.refresh()

    def _delete_rows(self, rows):
        gone = set(rows)
        self.lib.set_playlist(self.pid, [p for n, p in enumerate(self.lib.playlist(self.pid)) if n not in gone])
        self.refresh()

    def _reorder(self, rows, at):
        paths, moving = self.lib.playlist(self.pid), set(rows)
        keep = [[p for n, p in enumerate(paths) if n not in moving and (n < at) == first] for first in (True, False)]
        self.lib.set_playlist(self.pid, keep[0] + [paths[n] for n in rows] + keep[1])
        self.refresh()

    def rename_list(self):
        name, ok = QInputDialog.getText(self.ctx, "Rename playlist", "Name:", text=self.names.currentItem().text())
        if ok and name.strip():
            self.lib.rename_playlist(self.pid, name.strip())
            self.refresh()

    def delete_list(self):
        name = self.names.currentItem().text()
        if QMessageBox.question(self.ctx, "Delete playlist", f"Delete the playlist “{name}”?\nThe songs themselves stay where they are.") \
                == QMessageBox.StandardButton.Yes:
            self.lib.delete_playlist(self.pid)
            self.refresh()

    def import_m3u(self):
        files, _ = QFileDialog.getOpenFileNames(self.ctx, "Import playlists", "", "Playlists (*.m3u *.m3u8)")
        for f in files:
            paths = media.read_m3u(f)
            pid = self.lib.new_playlist(os.path.splitext(os.path.basename(f))[0], paths)
            self.refresh(pid)
            self.ctx.toast(f"Imported {plural(len(paths), 'song')}")

    def export_m3u(self):
        name = "".join("_" if c in '<>:"/\\|?*' else c for c in self.names.currentItem().text())
        file, _ = QFileDialog.getSaveFileName(self.ctx, "Export playlist", os.path.join(os.path.expanduser("~"), "Documents", name + ".m3u8"),
                                              "Playlist (*.m3u8)")
        if not file:
            return
        if media.inside(file, self.lib.get("folders")):
            QMessageBox.information(self.ctx, "Export playlist", "The app never writes to your music folders. Choose another folder.")
            return
        tracks = self.lib.tracks(self.lib.playlist(self.pid))
        try:
            media.write_m3u(file, [(t.path, t.duration, f"{t.artist} - {t.title}" if t.artist else t.title) for t in tracks])
            self.ctx.toast("Playlist exported")
        except OSError as e:
            QMessageBox.warning(self.ctx, "Export playlist", f"Could not write the file.\n{e.strerror}")


class VideosPage(QWidget):
    def __init__(self, ctx):
        super().__init__(objectName="page")
        self.ctx = ctx
        self.list = QListWidget(objectName="names")
        self.list.itemActivated.connect(lambda i: self.play(i.data(Qt.ItemDataRole.UserRole)))
        self.list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self._menu)
        self.empty = label("Videos you play appear here, with the place where you stopped.\nOpen one with the button above, or drop it on the "
                           "window.", muted=True)
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 18, 12, 0)
        lay.setSpacing(10)
        lay.addWidget(row(label("Videos", "title"), None, button("Open file…", ctx.open_files, icon_name="open", primary=True),
                          button("Open folder…", ctx.open_folder, icon_name="folder"), spacing=10))
        lay.addWidget(self.list, 1)
        lay.addWidget(self.empty, 1)

    def showEvent(self, e):
        super().showEvent(e)
        self.refresh()

    def play(self, path):
        if os.path.isfile(path):
            self.ctx.control.play_paths([path])
        else:
            self.ctx.toast("This file is no longer there")

    def refresh(self):
        self.list.clear()
        for path, pos, duration, _, done in self.ctx.lib.recent_videos():
            t = Track(path, os.path.splitext(os.path.basename(path))[0])
            where = "watched" if done else f"{media.clock(pos)} of {media.clock(duration)}"
            i = QListWidgetItem(f"{t.title}\n{where} · {os.path.dirname(path)}")
            i.setData(Qt.ItemDataRole.UserRole, path)
            i.setToolTip(path)
            self.list.addItem(i)
        self.list.setVisible(self.list.count() > 0)
        self.empty.setVisible(not self.list.count())

    def _menu(self, pos):
        if i := self.list.itemAt(pos):
            path = i.data(Qt.ItemDataRole.UserRole)
            m = QMenu(self)
            m.addAction("Play", lambda: self.play(path))
            m.addAction("Play from the beginning", lambda: (self.ctx.lib.forget(path), self.play(path)))
            m.addAction("Add to queue", lambda: self.ctx.control.enqueue([path]))
            m.addSeparator()
            m.addAction("Remove from this list", lambda: (self.ctx.lib.forget(path), self.refresh()))
            m.addAction("Show in Explorer", lambda: explore(path))
            m.exec(self.list.mapToGlobal(pos))
