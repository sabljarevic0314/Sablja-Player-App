"""The list used everywhere: songs, and above them folders, artists or albums."""

import os
import subprocess
from dataclasses import dataclass

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QSize, Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QAbstractItemView, QHeaderView, QInputDialog, QMenu, QTableView

from ..media import clock, is_video
from .core import plural
from .theme import P, icon


@dataclass
class Group:
    kind: str                   # folder / artist / album
    key: object                 # path, name, or (artist, album)
    title: str
    detail: str = ""
    count: int = 0


COLUMNS = ("", "Title", "Artist", "Album", "Length")


class Rows(QAbstractTableModel):
    def __init__(self, control):
        super().__init__()
        self.control = control
        self.rows, self.uids, self.numbers = [], None, "position"

    def show(self, rows, uids=None, numbers="position"):
        """uids: the queue's entry ids, when this is the queue. numbers: what the first column shows, "position" or "track"."""
        self.beginResetModel()
        self.rows, self.uids, self.numbers = rows, uids, numbers
        self.groups = sum(isinstance(r, Group) for r in rows)
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(COLUMNS)

    def headerData(self, n, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal:
            if role == Qt.ItemDataRole.DisplayRole:
                return COLUMNS[n]
            if role == Qt.ItemDataRole.TextAlignmentRole:
                return Qt.AlignmentFlag.AlignVCenter | (Qt.AlignmentFlag.AlignRight if n == 4 else Qt.AlignmentFlag.AlignLeft)

    def playing(self, n):
        c = self.control
        if not c.active or isinstance(self.rows[n], Group):
            return False
        return self.uids[n] == c.queue.current.uid if self.uids else self.rows[n].path == c.path

    def data(self, i, role=Qt.ItemDataRole.DisplayRole):
        r, col = self.rows[i.row()], i.column()
        if role == Qt.ItemDataRole.DisplayRole:
            if isinstance(r, Group):
                return ("", r.title, r.detail, "", plural(r.count, "song") if r.count else "")[col]
            if col == 0:
                return "" if self.playing(i.row()) else (str(r.track or "") if self.numbers == "track" else str(i.row() - self.groups + 1))
            return (None, r.title, r.artist, r.album, clock(r.duration) if r.duration else "")[col]
        if role == Qt.ItemDataRole.DecorationRole and col == 0:
            if isinstance(r, Group):
                return icon(r.kind, 18, P["accent"])
            return icon("volume", 16, P["accent"]) if self.playing(i.row()) else None
        if role == Qt.ItemDataRole.ForegroundRole:
            if col != 1:
                return QColor(P["muted"])
            return QColor(P["accent"]) if self.playing(i.row()) else None
        if role == Qt.ItemDataRole.TextAlignmentRole and col in (0, 4):
            return Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight
        if role == Qt.ItemDataRole.ToolTipRole and not isinstance(r, Group) and col == 1:
            return r.path

    def flags(self, i):
        f = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsDropEnabled
        return f | Qt.ItemFlag.ItemIsDragEnabled if i.isValid() else f

    def refresh(self):
        if self.rows:
            self.dataChanged.emit(self.index(0, 0), self.index(len(self.rows) - 1, len(COLUMNS) - 1))


class TrackList(QTableView):
    opened = Signal(int)                # row: double click or Enter
    delete = Signal(list)               # rows (queue and playlists only)
    reorder = Signal(list, int)         # rows, before which row

    def __init__(self, ctx, editable=False):
        super().__init__()
        self.ctx, self.editable = ctx, editable
        self.rows = Rows(ctx.control)
        self.setModel(self.rows)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setShowGrid(False)
        self.setWordWrap(False)
        self.setTabKeyNavigation(False)
        self.setIconSize(QSize(18, 18))
        self.verticalHeader().hide()
        self.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        self.verticalHeader().setDefaultSectionSize(38)
        h = self.horizontalHeader()
        h.setHighlightSections(False)
        h.setSectionsClickable(False)
        h.setMinimumSectionSize(40)
        for col, mode in enumerate((QHeaderView.ResizeMode.Fixed, *[QHeaderView.ResizeMode.Stretch] * 3, QHeaderView.ResizeMode.Fixed)):
            h.setSectionResizeMode(col, mode)
        h.resizeSection(0, 62)
        h.resizeSection(4, 96)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._menu)
        self.doubleClicked.connect(lambda i: self.opened.emit(i.row()))
        if editable:
            self.setDragDropMode(QAbstractItemView.DragDropMode.DragDrop)
            self.setDragDropOverwriteMode(False)
            self.setDropIndicatorShown(True)
        ctx.control.track_changed.connect(self.rows.refresh)

    def show_rows(self, rows, uids=None, numbers="position", keep=False):
        at = self.verticalScrollBar().value()
        self.rows.show(rows, uids, numbers)
        self.verticalScrollBar().setValue(at if keep else 0)

    def selected(self):
        return sorted(i.row() for i in self.selectionModel().selectedRows())

    def paths(self, rows=None):
        """The files behind the rows; a folder, artist or album stands for all its songs."""
        out = []
        for n in self.selected() if rows is None else rows:
            r = self.rows.rows[n]
            out += group_paths(self.ctx.lib, r.kind, r.key) if isinstance(r, Group) else [r.path]
        return out

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self.currentIndex().isValid():
            self.opened.emit(self.currentIndex().row())
        elif e.key() == Qt.Key.Key_Delete and self.editable and self.selected():
            self.delete.emit(self.selected())
        else:
            super().keyPressEvent(e)

    def keyboardSearch(self, _text):
        """Letters are the player's shortcuts."""

    # ---- moving entries with the mouse; files from Explorer go on to the window
    def dragEnterEvent(self, e):
        e.acceptProposedAction() if e.source() is self else e.ignore()

    def dragMoveEvent(self, e):
        if e.source() is self:
            super().dragMoveEvent(e)
            e.acceptProposedAction()
        else:
            e.ignore()

    def dropEvent(self, e):
        if e.source() is not self:
            return e.ignore()
        i = self.indexAt(e.position().toPoint())
        row = i.row() if i.isValid() else len(self.rows.rows)
        if i.isValid() and e.position().y() > self.visualRect(i).center().y():
            row += 1
        e.setDropAction(Qt.DropAction.IgnoreAction)
        e.accept()
        self.reorder.emit(self.selected(), row)

    def _menu(self, pos):
        i = self.indexAt(pos)
        if not i.isValid():
            return
        rows = self.selected()
        first = self.rows.rows[rows[0]] if rows else None
        if first is None:
            return
        m = QMenu(self)
        if len(rows) == 1:
            m.addAction("Open" if isinstance(first, Group) else "Play", lambda: self.opened.emit(rows[0]))
        paths_menu(m, self.ctx, lambda: self.paths(rows))
        if self.editable:
            m.addAction("Remove from this list", lambda: self.delete.emit(rows))
        if len(rows) == 1:
            path = first.path if not isinstance(first, Group) else first.key if first.kind == "folder" else None
            if path:
                m.addSeparator()
                m.addAction("Show in Explorer", lambda: explore(path))
        m.exec(self.viewport().mapToGlobal(pos))


def group_paths(lib, kind, key):
    ts = lib.under(key) if kind == "folder" else lib.by_artist(key) if kind == "artist" else lib.album(*key)
    return [t.path for t in ts]


def paths_menu(m, ctx, paths):
    """The entries every list shares. paths is a function, so that large folders are looked up only when needed."""
    c = ctx.control
    m.addAction("Play now", lambda: c.play_paths(paths(), None))
    m.addAction("Play next", lambda: c.enqueue(paths(), next_=True))
    m.addAction("Add to queue", lambda: c.enqueue(paths()))
    sub = m.addMenu("Add to playlist")
    sub.addAction("New playlist…", lambda: new_playlist(ctx, paths()))
    lists = ctx.lib.playlists()
    if lists:
        sub.addSeparator()
    for pid, name, _ in lists:
        sub.addAction(name.replace("&", "&&"), lambda pid=pid, name=name: add_to(ctx, pid, name, paths()))


def add_to(ctx, pid, name, paths):
    ctx.lib.add_to_playlist(pid, paths)
    ctx.playlists_changed()
    ctx.toast(f"{plural(len(paths), 'song')} added to {name}")


def new_playlist(ctx, paths=()):
    name, ok = QInputDialog.getText(ctx, "New playlist", "Name:")
    if ok and name.strip():
        pid = ctx.lib.new_playlist(name.strip(), paths)
        ctx.playlists_changed(pid)
        ctx.toast(f"Playlist {name.strip()} created")


def explore(path):
    if os.path.isdir(path):
        os.startfile(path)
    else:
        subprocess.Popen(f'explorer /select,"{path}"')


def describe(track):
    """(title, second line) for the player bar."""
    if is_video(track.path) and not track.artist:
        return track.title, os.path.basename(os.path.dirname(track.path))
    return track.title, " · ".join(x for x in (track.artist, track.album) if x) or os.path.basename(os.path.dirname(track.path))
