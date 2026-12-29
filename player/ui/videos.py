"""Films and shows from the PC's own folders, and the place where each one stopped."""

import os

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QCursor, QFont
from PySide6.QtWidgets import (QButtonGroup, QFileDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMenu, QMessageBox,
                               QStackedWidget, QVBoxLayout, QWidget)

from ..media import VIDEO, clock
from .core import button, label, plural, popup, row, tab, tool
from .theme import P, icon
from .tiles import Card, Cards, Grid
from .tracks import explore

ROLE = Qt.ItemDataRole.UserRole


def progress(v):
    return 1 if v.done else v.pos / v.duration if v.duration else 0


def state(v):
    return "watched" if v.done else f"{clock(v.pos)} of {clock(v.duration)}" if v.pos else ""


class VideosPage(QWidget):
    TABS = (("films", "Movies"), ("shows", "Series"), ("anime", "Anime"), ("recent", "Continue watching"))
    ICONS = {"films": "film", "shows": "tv", "anime": "star_off", "recent": "history"}

    def __init__(self, ctx):
        super().__init__(objectName="page")
        self.ctx, self.lib = ctx, ctx.lib
        self.tab = self.lib.get("video_tab", "films")
        self.show_key = None                         # the show that is open
        self.listed = []
        self.tabs, self.group = {}, QButtonGroup(self)
        for key, name in self.TABS:
            b = tab(name, lambda k=key: self.go(k), self.ICONS[key])
            self.group.addButton(b)
            self.tabs[key] = b
        self.back = tool("back", "Back (Alt+Left)", self.go_back, flat=True)
        self.title, self.detail = label(name="title"), label(muted=True)
        self.next = button("Play", self._play_next, icon_name="play", primary=True)
        self.tiles = Cards(lambda r: (r[0] if isinstance(r, list) else r).name, lambda r: r[0].name if isinstance(r, list) else r.path)
        self.grid = Grid(self.tiles, self._card, 168, 238, actions=self._tile_buttons)
        self.grid.activated.connect(lambda i: self._open_tile(self.tiles.rows[i.row()]))
        self.list = QListWidget(objectName="names")
        self.list.itemActivated.connect(lambda i: i.data(ROLE) and self.play(i.data(ROLE)))
        for w, menu in ((self.grid, self._grid_menu), (self.list, self._list_menu)):
            w.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            w.customContextMenuRequested.connect(menu)
        self.search = QLineEdit(placeholderText="Search your videos", clearButtonEnabled=True, maximumWidth=300, minimumWidth=200)
        self.search.addAction(icon("search", 16, P["muted"]), QLineEdit.ActionPosition.LeadingPosition)
        self.search.textChanged.connect(self._searched)
        self.poster = QLabel(alignment=Qt.AlignmentFlag.AlignCenter)
        self.poster.setFixedSize(200, 296)
        self.show_page = QWidget()
        inner = QHBoxLayout(self.show_page)
        inner.setContentsMargins(0, 0, 0, 0)
        inner.setSpacing(20)
        inner.addWidget(self.poster, 0, Qt.AlignmentFlag.AlignTop)
        self.list_box = QStackedWidget()
        self.list_box.addWidget(self.list)
        inner.addWidget(self.list_box, 1)
        self.empty = label(muted=True)
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.add = row(None, button("Add files", self.add_files, icon_name="add", primary=True),
                       button("Add a folder", self.add_folder, icon_name="folder"), None)
        self.nothing = QWidget()
        lay = QVBoxLayout(self.nothing)
        lay.addStretch()
        lay.addWidget(self.empty)
        lay.addWidget(self.add)
        lay.addStretch()
        self.stack = QStackedWidget()
        for w in (self.grid, self.show_page, self.nothing):
            self.stack.addWidget(w)
        ctx.covers.ready.connect(self._cover_ready)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 18, 12, 0)
        lay.setSpacing(10)
        self.add_files_button = button("Add files", self.add_files, icon_name="add")
        self.add_folder_button = button("Add folder", self.add_folder, icon_name="folder")
        self.folders_button = tool("more", "Folders in the library, open a file", self._folders_menu, flat=True)
        lay.addWidget(row(*self.tabs.values(), None, self.search, self.add_files_button, self.add_folder_button,
                          self.folders_button, spacing=4))
        lay.addWidget(row(self.back, self.title, self.detail, None, self.next, spacing=10))
        lay.addWidget(self.stack, 1)
        self.refresh()

    # ---- adding and removing
    def _kind(self):
        return self.tab if self.tab != "recent" else "films"

    def add_files(self):
        """Into the tab that is open: films, series or anime."""
        kinds = " ".join("*" + e for e in sorted(VIDEO))
        files, _ = QFileDialog.getOpenFileNames(self, f"Add to {dict(self.TABS)[self._kind()]}", self.lib.get("last_dir") or "", f"Video ({kinds})")
        if files:
            self.lib.set("last_dir", os.path.dirname(files[0]))
            self.add_paths(files)

    def add_folder(self):
        f = QFileDialog.getExistingDirectory(self, f"Add a folder to {dict(self.TABS)[self._kind()]}", self.lib.get("last_dir") or "")
        if f:
            self.lib.set("last_dir", f)
            self.add_paths([f])

    def add_paths(self, paths, kind=None, show=True):
        kind = kind or self._kind()
        self.lib.add_videos(paths, kind)
        if show:
            self.go(kind)
        self.ctx.pages["settings"].show_folders()
        self.ctx.scan()
        what = os.path.basename(os.path.normpath(paths[0])) if len(paths) == 1 else plural(len(paths), "file")
        self.ctx.toast(f"{what} added to {dict(self.TABS)[kind]}")

    def folders_menu(self):
        m = QMenu(self)
        m.addAction("Play a file without adding it…", self.ctx.open_files)
        m.addAction("Play a folder without adding it…", self.ctx.open_folder)
        folders = self.lib.get("video_folders")
        if folders:
            sub = m.addMenu("Remove a folder from the library")
            for f in folders:
                sub.addAction(f.replace("&", "&&"), lambda f=f: self.remove_folder(f))
        if hidden := self.lib.get("video_hidden"):
            m.addAction(f"Bring back what was removed ({len(hidden)})", self.bring_back)
        return m

    def _folders_menu(self):
        b = self.folders_button
        popup(self.folders_menu(), b.mapToGlobal(b.rect().bottomLeft()))

    def remove_folder(self, folder):
        self.lib.drop_videos([folder])
        self.show_key = None
        self.ctx.pages["settings"].show_folders()
        self.ctx.scan()
        self.ctx.toast(f"Removed {folder} from the library. The files stay.")

    # The library remembers files on a drive that is unplugged; only what can be played now is listed. What is missing was
    # found out by the last scan, on its own thread: asking a sleeping drive here would freeze the window.
    def films(self, kind="films"):
        return [v for v in self.lib.films(kind) if v.path not in self.lib.missing]

    def shows(self, kind="shows"):
        return [there for eps in self.lib.shows(kind) if (there := [e for e in eps if e.path not in self.lib.missing])]

    def titles(self, kind):
        """What a tab lists. Anime has both: series, and films among them by name."""
        if kind == "films":
            return self.films()
        found = self.shows(kind)
        return sorted(found + self.films(kind), key=lambda r: (r[0] if isinstance(r, list) else r).key) if kind == "anime" else found

    def lost(self):
        """Whether something on screen is gone, as far as the last scan knows."""
        return any(p in self.lib.missing for p in self.listed)

    # ---- tiles
    def _card(self, r):
        if isinstance(r, list):
            seen = sum(1 for e in r if e.done)
            return Card(r[0].name, plural(len(r), "episode") if not seen else f"{seen} of {len(r)} watched",
                        self.ctx.covers.get(r[0].path, "show"), "video", seen / len(r))
        return Card(r.name, " · ".join(x for x in (str(r.year or ""), state(r)) if x), self.ctx.covers.get(r.path, "film"), "video", progress(r))

    def _tile_buttons(self, r):
        if isinstance(r, list):
            v = self.lib.up_next(r) or r[0]
            return [("play", f"Play {v.label}", lambda: self.play(v.path)), ("more", "More: watched, move, remove…", lambda: self._tile_menu(r))]
        return [("play", "Play", lambda: self.play(r.path)), ("more", "More: watched, move, remove…", lambda: self._tile_menu(r))]

    def _cover_ready(self, _path):
        if self.grid.isVisible():
            self.grid.viewport().update()
        elif self.show_key and self.poster.isVisible():
            self._show_poster()

    def _show_poster(self):
        pm = self.ctx.covers.get(self.poster_of, "show") if self.poster_of else None
        if pm:
            self.poster.setPixmap(pm.scaled(self.poster.size(), Qt.AspectRatioMode.KeepAspectRatio,
                                            Qt.TransformationMode.SmoothTransformation))
        else:
            self.poster.clear()

    def _searched(self, text):
        if text and (self.show_key or self.tab == "recent"):
            self.tab, self.show_key = "films" if self.tab == "recent" else self.tab, None
        self.refresh()

    def showEvent(self, e):
        super().showEvent(e)
        self.refresh()

    # ---- showing
    def go(self, tab):
        self.tab, self.show_key = tab, None
        self.search.blockSignals(True)
        self.search.clear()
        self.search.blockSignals(False)
        self.lib.set("video_tab", tab)
        self.refresh()

    def go_back(self):
        if self.show_key:
            self.show_key = None
            self.refresh()

    def refresh(self):
        self.tabs[self.tab].setChecked(True)
        at = self.list.verticalScrollBar().value()
        self.list.clear()
        self.upcoming = None
        view, title, detail = self.show_page, "", ""
        self.poster_of = None
        if self.tab == "recent":
            title = "Continue watching"
            self._show_recent()
            hint = "Videos you play appear here, with the place where you stopped."
        else:
            found, name = self.titles(self.tab), dict(self.TABS)[self.tab]
            eps = next((s for s in found if isinstance(s, list) and s[0].key == self.show_key), None) if self.show_key else None
            hint = "Reading your folders…" if self.ctx.scanning else f"Nothing in {name} yet. Add files or a whole folder: they stay where they are."
            if eps:
                seasons = len({v.season for v in eps if v.season})
                title = eps[0].name
                detail = " · ".join(x for x in (plural(seasons, "season") if seasons else "", plural(len(eps), "episode"),
                                                f"{sum(1 for v in eps if v.done)} watched") if x)
                self.poster_of = eps[0].path
                self._show_episodes(eps)
            else:
                self.show_key, view = None, self.grid
                rows = found
                term = self.search.text().strip().casefold()
                if term:
                    rows = [r for r in rows if term in (r[0] if isinstance(r, list) else r).name.casefold()]
                    hint = f"Nothing found for “{self.search.text().strip()}”."
                self.tiles.show(rows)
                title, detail = name, plural(len(rows), "title") if rows else ""
        self.list.verticalScrollBar().setValue(at)
        some = self.tiles.rows if view is self.grid else self.list.count()
        if view is self.grid and self.tab != "recent":
            self.listed = [v.path for r in self.tiles.rows for v in (r if isinstance(r, list) else [r])]
        else:
            self.listed = [p for n in range(self.list.count()) if (p := self.list.item(n).data(ROLE))]
        self.poster.setVisible(bool(self.poster_of))
        if self.poster_of:
            self._show_poster()
        self.empty.setText(hint)
        self.add.setVisible(self.tab != "recent" and not self.search.text().strip())
        self.stack.setCurrentWidget(view if some else self.nothing)
        self.title.setText(title)
        self.detail.setText(detail)
        self.back.setVisible(bool(self.show_key))
        self.next.setVisible(bool(self.upcoming))
        if self.upcoming:
            v = self.upcoming
            self.next.setText(f" {'Continue' if v.pos else 'Play'} " + (f"S{v.season:02}E{v.episode:02}" if v.season or v.episode else v.label))

    def _line(self, text, path, tip=None):
        i = QListWidgetItem(text)
        i.setData(ROLE, path)
        i.setToolTip(tip or path or "")
        self.list.addItem(i)
        return i

    def _show_recent(self):
        """What is unfinished, the next episode of each show, and then what was watched."""
        shows = {e.path: eps for kind in ("shows", "anime") for eps in self.shows(kind) for e in eps}
        used, open_, seen = set(), [], []
        for path, pos, duration, _, done in self.lib.recent_videos():
            if "://" in path or not os.path.isfile(path):   # streams continue in Streaming; deleted files are not offered
                continue
            eps = shows.get(path)
            if eps:
                if (eps[0].kind, eps[0].key) in used:
                    continue
                used.add((eps[0].kind, eps[0].key))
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
                h = self._line(f"Season {season}" if season else "Specials" if any(e.season for e in eps) else "Episodes", None)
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
        paths = [e.path for e in self.lib.show_of(path) if e.path not in self.lib.missing] or [path]
        self.ctx.control.play_in_order(paths, paths.index(path))

    def _play_next(self):
        if self.upcoming:
            self.play(self.upcoming.path)

    def _open_tile(self, r):
        if isinstance(r, list):
            self.show_key = r[0].key
            self.refresh()
            self.list.setFocus()
        else:
            self.play(r.path)

    # ---- menus
    def _grid_menu(self, pos):
        i = self.grid.indexAt(pos)
        if i.isValid():
            self._tile_menu(self.tiles.rows[i.row()], self.grid.viewport().mapToGlobal(pos))

    def _tile_menu(self, r, at=None):
        m = QMenu(self)
        m.addAction("Open" if isinstance(r, list) else "Play", lambda: self._open_tile(r))
        self._common(m, r if isinstance(r, list) else [r])
        popup(m, at or QCursor.pos())

    def _list_menu(self, pos):
        i = self.list.itemAt(pos)
        if not i or not i.data(ROLE):
            return
        path, m = i.data(ROLE), QMenu(self)
        m.addAction("Play", lambda: self.play(path))
        m.addAction("Play from the beginning", lambda: (self.lib.forget(path), self.play(path)))
        if self.tab == "recent":
            m.addAction("Add to queue", lambda: self.ctx.add_to_queue([path]))
            m.addAction("Remove from this list", lambda: self._forget(path))
            m.addSeparator()
            m.addAction("Show in Explorer", lambda: explore(path))
            if v := self.lib.video(path):
                m.addAction("Remove from the library", lambda: self.remove([v]))
        else:
            self._common(m, [v for v in self.lib.show_of(path) if v.path == path])
        popup(m, self.list.viewport().mapToGlobal(pos))

    def _common(self, m, videos):
        m.addAction("Add to queue", lambda: self.ctx.add_to_queue([v.path for v in videos], videos[0].name))
        m.addSeparator()
        if not all(v.done for v in videos):
            m.addAction("Mark as watched\tW", lambda: (self.lib.mark(videos, True), self.refresh()))
        if any(v.done or v.pos for v in videos):
            m.addAction("Mark as not watched", lambda: (self.lib.mark(videos, False), self.refresh()))
        sub = m.addMenu("Move to")
        for kind, name in self.TABS[:3]:
            if kind != videos[0].kind:
                sub.addAction(name, lambda kind=kind: self.add_paths([v.path for v in videos], kind))
        m.addSeparator()
        m.addAction("Show in Explorer", lambda: explore(videos[0].path))
        m.addAction("Remove from the library\tDel", lambda: self.remove(videos))

    def remove(self, videos):
        """The files stay where they are; the ••• menu brings them back."""
        self.lib.remove_videos([v.path for v in videos])
        self.refresh()
        self.ctx.toast(f"{videos[0].name if len(videos) == 1 else videos[0].name + ': ' + plural(len(videos), 'episode')} removed from the library. "
                       + ("The file stays." if len(videos) == 1 else "The files stay."))

    def bring_back(self):
        self.lib.set("video_hidden", [])
        self.ctx.scan()

    def pointed_at(self):
        i = self.grid.at_mouse()
        return self.tiles.rows[i] if 0 <= i < len(self.tiles.rows) and self.grid.isVisible() else None

    def key_here(self, k):
        """W: watched or not, Delete: out of the library; for what is under the mouse, or the selected episode."""
        if k == Qt.Key.Key_Escape and self.show_key:
            self.go_back()
            return True
        if k not in (Qt.Key.Key_W, Qt.Key.Key_Delete):
            return False
        r = self.pointed_at()
        if r is None and self.list.isVisible() and self.list.currentItem() and (path := self.list.currentItem().data(ROLE)):
            r = self.lib.video(path)
        if r is None:
            return False
        videos = r if isinstance(r, list) else [r]
        if k == Qt.Key.Key_Delete:
            name = videos[0].name + (f" ({plural(len(videos), 'episode')})" if len(videos) > 1 else "")
            if QMessageBox.question(self.ctx, "Remove from the library", f"Remove “{name}” from the library?\nThe files stay where they are.") \
                    == QMessageBox.StandardButton.Yes:
                self.remove(videos)
            return True
        self.lib.mark(videos, not all(v.done for v in videos))
        self.refresh()
        return True

    def _forget(self, path):
        for p in [e.path for e in self.lib.show_of(path)] or [path]:
            self.lib.forget(p)
        self.refresh()
