"""Films and shows from the PC's own folders, and the place where each one stopped."""

import os

from PySide6.QtCore import QAbstractListModel, QModelIndex, QRect, QSize, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath
from PySide6.QtWidgets import (QButtonGroup, QListView, QListWidget, QListWidgetItem, QMenu, QPushButton, QStackedWidget, QStyle,
                               QStyledItemDelegate, QVBoxLayout, QWidget)

from ..media import clock
from .core import button, label, plural, row, tool
from .theme import P, icon_pixmap
from .tracks import explore

ROLE = Qt.ItemDataRole.UserRole


def progress(v):
    return 1 if v.done else v.pos / v.duration if v.duration else 0


def state(v):
    return "watched" if v.done else f"{clock(v.pos)} of {clock(v.duration)}" if v.pos else ""


class Tiles(QAbstractListModel):
    """Films (one video each) or shows (a list of episodes each)."""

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
        r = self.rows[i.row()]
        v = r[0] if isinstance(r, list) else r
        if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.AccessibleTextRole):
            return v.name
        if role == Qt.ItemDataRole.ToolTipRole:
            return v.name if isinstance(r, list) else v.path
        if role == ROLE:
            return r


class TilePainter(QStyledItemDelegate):
    W, H, PAD = 168, 238, 10

    def __init__(self, covers):
        super().__init__()
        self.covers = covers

    def sizeHint(self, *_):
        return QSize(self.W + 2 * self.PAD, self.H + 2 * self.PAD + 44)

    def paint(self, p, opt, i):
        r = i.data(ROLE)
        show = isinstance(r, list)
        v = r[0] if show else r
        if show:
            seen = sum(1 for e in r if e.done)
            part = seen / len(r)
            line2 = plural(len(r), "episode") if not seen else f"{seen} of {len(r)} watched"
        else:
            part = progress(v)
            line2 = " · ".join(x for x in (str(v.year or ""), state(v)) if x)
        p.save()
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        on, over = opt.state & QStyle.StateFlag.State_Selected, opt.state & QStyle.StateFlag.State_MouseOver
        if on or over:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(P["select" if on else "card"]))
            p.drawRoundedRect(opt.rect.adjusted(2, 2, -2, -2), 14, 14)
        box = QRect(opt.rect.x() + self.PAD, opt.rect.y() + self.PAD, self.W, self.H)
        self._picture(p, box, self.covers.get(v.path, "show" if show else "film"), part)
        bold = QFont(opt.font)
        bold.setWeight(QFont.Weight.DemiBold)
        for text, font, color, y in ((v.name, bold, "text", 6), (line2, opt.font, "muted", 25)):
            p.setFont(font)
            p.setPen(QColor(P[color]))
            line = QRect(box.x() + 2, box.bottom() + y, self.W - 4, 20)
            p.drawText(line, Qt.AlignmentFlag.AlignVCenter, p.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, line.width()))
        p.restore()

    @staticmethod
    def _picture(p, box, pm, part):
        """A poster fills the tile; a frame of the video is wide, so it lies across the middle."""
        path = QPainterPath()
        path.addRoundedRect(box, 10, 10)
        p.save()
        p.setClipPath(path)
        p.fillRect(box, QColor(P["card_hi"]))
        if not pm:
            p.drawPixmap(box.center().x() - 28, box.center().y() - 28, icon_pixmap("video", 56, P["muted"]))
        elif pm.width() < pm.height():
            h = min(pm.height(), pm.width() * box.height() // box.width())
            w = h * box.width() // box.height()
            p.drawPixmap(box, pm, QRect((pm.width() - w) // 2, (pm.height() - h) // 2, w, h))
        else:
            h = box.width() * pm.height() // pm.width()
            p.drawPixmap(QRect(box.x(), box.center().y() - h // 2, box.width(), h), pm)
        if part:
            p.fillRect(QRect(box.x(), box.bottom() - 4, box.width(), 5), QColor(0, 0, 0, 120))
            p.fillRect(QRect(box.x(), box.bottom() - 4, round(box.width() * part), 5), QColor(P["accent"]))
        p.restore()


class VideosPage(QWidget):
    TABS = (("films", "Films"), ("shows", "Shows"), ("recent", "Continue watching"))

    def __init__(self, ctx):
        super().__init__(objectName="page")
        self.ctx, self.lib = ctx, ctx.lib
        self.tab = self.lib.get("video_tab", "films")
        self.key = None                         # the show that is open
        self.tabs, self.group = {}, QButtonGroup(self)
        for key, name in self.TABS:
            b = QPushButton(name, checkable=True, objectName="tab", cursor=Qt.CursorShape.PointingHandCursor)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.clicked.connect(lambda _=0, k=key: self.go(k))
            self.group.addButton(b)
            self.tabs[key] = b
        self.back = tool("back", "Back (Alt+Left)", self.go_back, flat=True)
        self.title, self.detail = label(name="title"), label(muted=True)
        self.next = button("Play", self._play_next, icon_name="play", primary=True)
        self.grid = QListView(viewMode=QListView.ViewMode.IconMode, resizeMode=QListView.ResizeMode.Adjust, uniformItemSizes=True,
                              movement=QListView.Movement.Static, verticalScrollMode=QListView.ScrollMode.ScrollPerPixel, mouseTracking=True)
        self.tiles = Tiles()
        self.grid.setModel(self.tiles)
        self.painter = TilePainter(ctx.covers)
        self.grid.setItemDelegate(self.painter)
        self.grid.activated.connect(lambda i: self._open_tile(self.tiles.rows[i.row()]))
        self.list = QListWidget(objectName="names")
        self.list.itemActivated.connect(lambda i: i.data(ROLE) and self.play(i.data(ROLE)))
        for w, menu in ((self.grid, self._grid_menu), (self.list, self._list_menu)):
            w.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            w.customContextMenuRequested.connect(menu)
        self.empty = label(muted=True)
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.add = button("Choose video folders", lambda: ctx.go("settings"), icon_name="folder")
        self.nothing = QWidget()
        lay = QVBoxLayout(self.nothing)
        lay.addStretch()
        lay.addWidget(self.empty)
        lay.addWidget(row(None, self.add, None))
        lay.addStretch()
        self.stack = QStackedWidget()
        for w in (self.grid, self.list, self.nothing):
            self.stack.addWidget(w)
        ctx.covers.ready.connect(self._cover_ready)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 18, 12, 0)
        lay.setSpacing(10)
        lay.addWidget(row(*self.tabs.values(), None, button("Open file…", ctx.open_files, icon_name="open"),
                          button("Open folder…", ctx.open_folder, icon_name="folder"), spacing=4))
        lay.addWidget(row(self.back, self.title, self.detail, None, self.next, spacing=10))
        lay.addWidget(self.stack, 1)
        self.refresh()

    def _cover_ready(self, _path):
        if self.grid.isVisible():
            self.grid.viewport().update()

    def showEvent(self, e):
        super().showEvent(e)
        self.refresh()

    # ---- showing
    def go(self, tab):
        self.tab, self.key = tab, None
        self.lib.set("video_tab", tab)
        self.refresh()

    def go_back(self):
        if self.key:
            self.key = None
            self.refresh()

    def refresh(self):
        self.tabs[self.tab].setChecked(True)
        at = self.list.verticalScrollBar().value()
        self.list.clear()
        self.upcoming = None
        view, title, detail = self.list, "", ""
        if self.tab == "recent":
            title = "Continue watching"
            self._show_recent()
            hint = "Videos you play appear here, with the place where you stopped."
        else:
            shows = self.lib.shows()
            eps = next((s for s in shows if s[0].key == self.key), None) if self.key else None
            hint = "No films or shows yet. Choose the folders where you keep them." if not self.lib.get("video_folders") else \
                "Reading your folders…" if self.ctx.scanning else f"No {self.tab} in your video folders."
            if eps:
                title, detail = eps[0].name, plural(len(eps), "episode")
                self._show_episodes(eps)
            else:
                self.key, view = None, self.grid
                rows = shows if self.tab == "shows" else self.lib.films()
                self.tiles.show(rows)
                title, detail = self.tab.capitalize(), plural(len(rows), self.tab[:-1]) if rows else ""
        self.list.verticalScrollBar().setValue(at)
        some = self.tiles.rows if view is self.grid else self.list.count()
        self.empty.setText(hint)
        self.add.setVisible(self.tab != "recent" and not self.lib.get("video_folders"))
        self.stack.setCurrentWidget(view if some else self.nothing)
        self.title.setText(title)
        self.detail.setText(detail)
        self.back.setVisible(bool(self.key))
        self.next.setVisible(bool(self.upcoming))
        if self.upcoming:
            v = self.upcoming
            self.next.setText(f" {'Continue' if v.pos else 'Play'} S{v.season:02}E{v.episode:02}")

    def _line(self, text, path, tip=None):
        i = QListWidgetItem(text)
        i.setData(ROLE, path)
        i.setToolTip(tip or path or "")
        self.list.addItem(i)
        return i

    def _show_recent(self):
        """What is unfinished, the next episode of each show, and then what was watched."""
        shows = {e.path: eps for eps in self.lib.shows() for e in eps}
        used, open_, seen = set(), [], []
        for path, pos, duration, _, done in self.lib.recent_videos():
            eps = shows.get(path)
            if eps:
                if eps[0].key in used:
                    continue
                used.add(eps[0].key)
                v = self.lib.up_next(eps)
                if v:
                    where = state(v) or "next episode"
                    open_.append((f"{v.name} · {v.label}\n{where}", v.path))
                else:
                    seen.append((f"{eps[0].name}\nall episodes watched", eps[0].path))
                continue
            name = os.path.splitext(os.path.basename(path))[0]
            where = "watched" if done else f"{clock(pos)} of {clock(duration)}"
            (seen if done else open_).append((f"{name}\n{where} · {os.path.dirname(path)}", path))
        for text, path in open_ + seen:
            self._line(text, path)

    def _show_episodes(self, eps):
        self.upcoming, season = self.lib.up_next(eps), None
        for v in eps:
            if v.season != season:
                season = v.season
                h = self._line(f"Season {season}" if season else "Specials", None)
                h.setFlags(Qt.ItemFlag.NoItemFlags)
                f = QFont(self.list.font())
                f.setBold(True)
                h.setFont(f)
            i = self._line(v.label + (f"\n{state(v)}" if state(v) else ""), v.path)
            if v.done:
                i.setForeground(QColor(P["muted"]))

    # ---- playing
    def play(self, path):
        """An episode brings the rest of its show along, so Next and the end of the episode lead to the next one."""
        if not os.path.isfile(path):
            return self.ctx.toast("This file is not there right now")
        paths = [e.path for e in self.lib.show_of(path)] or [path]
        self.ctx.control.play_in_order(paths, paths.index(path))

    def _play_next(self):
        if self.upcoming:
            self.play(self.upcoming.path)

    def _open_tile(self, r):
        if isinstance(r, list):
            self.key = r[0].key
            self.refresh()
            self.list.setFocus()
        else:
            self.play(r.path)

    # ---- menus
    def _grid_menu(self, pos):
        i = self.grid.indexAt(pos)
        if i.isValid():
            r = self.tiles.rows[i.row()]
            m = QMenu(self)
            m.addAction("Open" if isinstance(r, list) else "Play", lambda: self._open_tile(r))
            self._common(m, r if isinstance(r, list) else [r])
            m.exec(self.grid.viewport().mapToGlobal(pos))

    def _list_menu(self, pos):
        i = self.list.itemAt(pos)
        if not i or not i.data(ROLE):
            return
        path, m = i.data(ROLE), QMenu(self)
        m.addAction("Play", lambda: self.play(path))
        m.addAction("Play from the beginning", lambda: (self.lib.forget(path), self.play(path)))
        if self.tab == "recent":
            m.addAction("Add to queue", lambda: self.ctx.control.enqueue([path]))
            m.addAction("Remove from this list", lambda: self._forget(path))
            m.addSeparator()
            m.addAction("Show in Explorer", lambda: explore(path))
        else:
            self._common(m, [v for v in self.lib.show_of(path) if v.path == path])
        m.exec(self.list.viewport().mapToGlobal(pos))

    def _common(self, m, videos):
        m.addAction("Add to queue", lambda: self.ctx.control.enqueue([v.path for v in videos]))
        m.addSeparator()
        if not all(v.done for v in videos):
            m.addAction("Mark as watched", lambda: (self.lib.mark(videos, True), self.refresh()))
        if any(v.done or v.pos for v in videos):
            m.addAction("Mark as not watched", lambda: (self.lib.mark(videos, False), self.refresh()))
        m.addSeparator()
        m.addAction("Show in Explorer", lambda: explore(videos[0].path))

    def _forget(self, path):
        for p in [e.path for e in self.lib.show_of(path)] or [path]:
            self.lib.forget(p)
        self.refresh()
