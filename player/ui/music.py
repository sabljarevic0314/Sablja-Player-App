"""The music library: folders, artists, albums, songs and search."""

import os

from PySide6.QtCore import QAbstractListModel, QModelIndex, QRect, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath
from PySide6.QtWidgets import (QButtonGroup, QLineEdit, QListView, QMenu, QPushButton, QStackedWidget, QStyle, QStyledItemDelegate,
                               QVBoxLayout, QWidget)

from .core import button, label, plural, row, tool
from .theme import P, icon, icon_pixmap
from .tracks import Group, TrackList, group_paths, paths_menu


class Albums(QAbstractListModel):
    def __init__(self):
        super().__init__()
        self.rows = []

    def show(self, rows):
        self.beginResetModel()
        self.rows = rows
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def data(self, i, role=Qt.ItemDataRole.DisplayRole):
        a = self.rows[i.row()]
        if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.AccessibleTextRole):
            return a[1] or "No album"
        if role == Qt.ItemDataRole.ToolTipRole:
            return f"{a[1] or 'No album'}\n{a[0]}{f' · {a[2]}' if a[2] else ''} · {plural(a[3], 'song')}"
        if role == Qt.ItemDataRole.UserRole:
            return a


class AlbumPainter(QStyledItemDelegate):
    SIZE, PAD = 168, 10

    def __init__(self, covers):
        super().__init__()
        self.covers = covers

    def sizeHint(self, *_):
        return QSize(self.SIZE + 2 * self.PAD, self.SIZE + 2 * self.PAD + 44)

    def paint(self, p, opt, i):
        a = i.data(Qt.ItemDataRole.UserRole)
        p.save()
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        on, over = opt.state & QStyle.StateFlag.State_Selected, opt.state & QStyle.StateFlag.State_MouseOver
        if on or over:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(P["select" if on else "card"]))
            p.drawRoundedRect(opt.rect.adjusted(2, 2, -2, -2), 14, 14)
        box = QRect(opt.rect.x() + self.PAD, opt.rect.y() + self.PAD, self.SIZE, self.SIZE)
        draw_cover(p, box, self.covers.get(a[4]), "album", 10)
        f = QFont(opt.font)
        f.setWeight(QFont.Weight.DemiBold)
        for text, font, color, y in ((a[1] or "No album", f, "text", 6), (a[0] or "Unknown artist", opt.font, "muted", 25)):
            p.setFont(font)
            p.setPen(QColor(P[color]))
            line = QRect(box.x() + 2, box.bottom() + y, self.SIZE - 4, 20)
            p.drawText(line, Qt.AlignmentFlag.AlignVCenter, p.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, line.width()))
        p.restore()


def draw_cover(p, box, pm, icon_name, radius):
    """A square cover with round corners, or a plain tile with an icon when there is none."""
    path = QPainterPath()
    path.addRoundedRect(box, radius, radius)
    p.save()
    p.setClipPath(path)
    if pm:
        side = min(pm.width(), pm.height())
        p.drawPixmap(box, pm, QRect((pm.width() - side) // 2, (pm.height() - side) // 2, side, side))
    else:
        p.fillRect(box, QColor(P["card_hi"]))
        s = box.width() // 3
        p.drawPixmap(box.center().x() - s // 2, box.center().y() - s // 2, icon_pixmap(icon_name, s, P["muted"]))
    p.restore()


class MusicPage(QWidget):
    TABS = (("folder", "Folders"), ("artists", "Artists"), ("albums", "Albums"), ("songs", "Songs"))

    def __init__(self, ctx):
        super().__init__(objectName="page")
        self.ctx, self.lib = ctx, ctx.lib
        self.state, self.past = ("folder", None), []
        self.places = {}                # state -> scroll position, for going back
        self.back = tool("back", "Back (Alt+Left)", self.go_back, flat=True)
        self.title, self.detail = label(name="title"), label(muted=True)
        self.search = QLineEdit(placeholderText="Search (Ctrl+F)", clearButtonEnabled=True, maximumWidth=300, minimumWidth=200)
        self.search.addAction(icon("search", 16, P["muted"]), QLineEdit.ActionPosition.LeadingPosition)
        self.typing = QTimer(self, singleShot=True, interval=150, timeout=self._search)
        self.search.textChanged.connect(lambda: self.typing.start())
        self.tabs, self.group = {}, QButtonGroup(self)
        for key, name in self.TABS:
            b = QPushButton(name, checkable=True, objectName="tab", cursor=Qt.CursorShape.PointingHandCursor)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.clicked.connect(lambda _=0, k=key: self.tab(k))
            self.group.addButton(b)
            self.tabs[key] = b
        self.play = button("Play", lambda: ctx.control.play_paths(self.all_paths(), None), icon_name="play", primary=True)
        self.queue = button("Add to queue", lambda: ctx.control.enqueue(self.all_paths()), icon_name="add")
        self.list = TrackList(ctx)
        self.list.opened.connect(self._open_row)
        self.grid = QListView(viewMode=QListView.ViewMode.IconMode, resizeMode=QListView.ResizeMode.Adjust, uniformItemSizes=True,
                              movement=QListView.Movement.Static, verticalScrollMode=QListView.ScrollMode.ScrollPerPixel, mouseTracking=True)
        self.albums = Albums()
        self.grid.setModel(self.albums)
        self.painter = AlbumPainter(ctx.covers)
        self.grid.setItemDelegate(self.painter)
        self.grid.activated.connect(lambda i: self.go(("album", *self.albums.rows[i.row()][:2])))
        self.grid.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.grid.customContextMenuRequested.connect(self._grid_menu)
        ctx.covers.ready.connect(self._cover_ready)
        self.nothing = QWidget()
        lay = QVBoxLayout(self.nothing)
        self.hint = label(muted=True, wrap=True)
        self.hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addStretch()
        lay.addWidget(self.hint)
        lay.addStretch()
        self.stack = QStackedWidget()
        for w in (self.list, self.grid, self.nothing):
            self.stack.addWidget(w)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 18, 12, 0)
        lay.setSpacing(10)
        lay.addWidget(row(*self.tabs.values(), None, self.search, spacing=4))
        lay.addWidget(row(self.back, self.title, self.detail, None, self.play, self.queue, spacing=10))
        lay.addWidget(self.stack, 1)
        self.refresh()

    def _cover_ready(self, _path):
        if self.grid.isVisible():
            self.grid.viewport().update()

    # ---- moving around
    def tab(self, key):
        self.go(("folder", None) if key == "folder" else (key,))

    def go(self, state):
        if state != self.state:
            if not (state[0] == "search" and self.state[0] == "search"):
                self.past.append(self.state)
                self.places[self.state] = self._bar().value()
            self.state = state
            if state[0] != "search":
                self._clear_search()
        self.refresh()
        self._bar().setValue(0)

    def go_back(self):
        if self.past:
            self.state = self.past.pop()
            if self.state[0] == "search":
                self.search.blockSignals(True)
                self.search.setText(self.state[1])
                self.search.blockSignals(False)
            else:
                self._clear_search()
            self.refresh()
            self._bar().setValue(self.places.get(self.state, 0))

    def _bar(self):
        return (self.grid if self.stack.currentWidget() is self.grid else self.list).verticalScrollBar()

    def _clear_search(self):
        self.search.blockSignals(True)
        self.search.clear()
        self.search.blockSignals(False)

    def _search(self):
        text = self.search.text().strip()
        if text:
            self.go(("search", text))
        elif self.state[0] == "search":
            self.go_back()

    # ---- showing
    def refresh(self):
        kind, *arg = self.state
        lib, title, detail, rows, numbers = self.lib, "", "", [], "position"
        view = self.list
        if kind == "folder":
            roots = lib.get("folders")
            path = arg[0] or (os.path.normpath(roots[0]) if len(roots) == 1 else None)
            subs, here = lib.folder(path)
            rows = [Group("folder", p, os.path.basename(p) if path else p, "", n) for p, n in subs] + here
            title = os.path.basename(path) or path if path else "Folders"
            total = sum(n for _, n in subs) + len(here)
            detail = plural(total, "song")
        elif kind == "artists":
            found = lib.artists()
            rows = [Group("artist", a, a or "Unknown artist", plural(n_al, "album"), n) for a, n, n_al in found]
            title, detail = "Artists", plural(len(rows), "artist")
        elif kind == "artist":
            albums, songs = lib.albums(arg[0]), lib.by_artist(arg[0])
            rows = [Group("album", (a[0], a[1]), a[1] or "No album", str(a[2] or ""), a[3]) for a in albums] if len(albums) > 1 else []
            rows += songs
            title, detail = arg[0] or "Unknown artist", plural(len(songs), "song")
        elif kind == "albums":
            view = self.grid
            self.albums.show(lib.albums())
            title, detail = "Albums", plural(len(self.albums.rows), "album")
        elif kind == "album":
            rows, numbers = lib.album(*arg), "track"
            year = max((t.year for t in rows), default=0)
            title = arg[1] or "No album"
            detail = " · ".join(x for x in (arg[0], str(year or ""), plural(len(rows), "song")) if x)
        elif kind == "songs":
            rows = lib.songs()
            title, detail = "Songs", plural(len(rows), "song")
        elif kind == "search":
            artists, albums, songs = lib.search(arg[0])
            rows = [Group("artist", a, a, "", n) for a, n, _ in artists] + \
                   [Group("album", (a[0], a[1]), a[1], a[0], a[3]) for a in albums] + songs
            title, detail = f"“{arg[0]}”", plural(len(songs), "song") if len(songs) < 500 else "first 500 songs"
        if view is self.list:
            self.list.show_rows(rows, numbers=numbers)
        some = bool(rows or view is self.grid and self.albums.rows)
        if not some:
            self.hint.setText("Nothing found." if kind == "search" else "No music here yet.\nChoose your music folders in Settings."
                              if not self.ctx.scanning else "Reading your music…")
        self.stack.setCurrentWidget(view if some else self.nothing)
        self.title.setText(title)
        self.detail.setText(detail)
        self.back.setVisible(bool(self.past))
        self.play.setVisible(some)
        self.queue.setVisible(some and kind in ("folder", "artist", "album", "search"))
        home = {"artist": "artists", "album": "albums"}.get(kind, kind)
        self.group.setExclusive(False)
        for key, b in self.tabs.items():
            b.setChecked(key == home)
        self.group.setExclusive(True)

    def all_paths(self):
        """Every song shown, for the Play button."""
        kind, *arg = self.state
        if kind == "folder":
            roots = [arg[0]] if arg[0] else self.lib.get("folders")
            return [t.path for r in roots for t in self.lib.under(os.path.normpath(r))]
        if kind in ("artists", "albums", "songs"):
            return [t.path for t in self.lib.songs()]
        return [r.path for r in self.list.rows.rows if not isinstance(r, Group)] or self.list.paths(range(len(self.list.rows.rows)))

    def _open_row(self, n):
        r = self.list.rows.rows[n]
        if isinstance(r, Group):
            self.go((r.kind, *(r.key if r.kind == "album" else (r.key,))))
        else:
            songs = [x.path for x in self.list.rows.rows if not isinstance(x, Group)]
            self.ctx.control.play_paths(songs, n - self.list.rows.groups)

    def _grid_menu(self, pos):
        i = self.grid.indexAt(pos)
        if i.isValid():
            a = self.albums.rows[i.row()]
            m = QMenu(self)
            m.addAction("Open", lambda: self.go(("album", a[0], a[1])))
            paths_menu(m, self.ctx, lambda: group_paths(self.lib, "album", (a[0], a[1])))
            m.exec(self.grid.viewport().mapToGlobal(pos))
