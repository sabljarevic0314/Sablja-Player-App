"""The Music page: folders, artists, albums, songs and search, and beside them the queue and the playlists."""

import os
import webbrowser

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import QButtonGroup, QLineEdit, QMenu, QStackedWidget, QVBoxLayout, QWidget

from .core import button, label, plural, popup, row, tab, tool
from .theme import P, icon
from .tiles import Card, Cards, Grid, draw_picture
from .tracks import Group, TrackList, group_paths, paths_menu


class Face(QWidget):
    """An artist's picture, round."""

    def __init__(self, size):
        super().__init__()
        self.setFixedSize(size, size)
        self.pm = None

    def put(self, pm):
        self.pm = pm
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        draw_picture(p, self.rect(), self.pm, "artist", self.width() / 2)


class MusicPage(QWidget):
    TABS = (("folder", "Folders"), ("artists", "Artists"), ("albums", "Albums"), ("songs", "Songs"))
    SECTIONS = (("queue", "Queue"), ("playlists", "Playlists"))
    ICONS = {"folder": "folder", "artists": "artist", "albums": "album", "songs": "song", "queue": "queue", "playlists": "playlist"}

    def __init__(self, ctx):
        super().__init__(objectName="page")
        self.ctx, self.lib = ctx, ctx.lib
        self.state, self.past = ("folder", None), []
        self.places = {}                # state -> scroll position, for going back
        self.section = None             # "queue" or "playlists" while one of those is shown
        self.extra = {}                 # their widgets
        self.back = tool("back", "Back (Alt+Left)", self.go_back, flat=True)
        self.title, self.detail = label(name="title"), label(muted=True)
        self.search = QLineEdit(placeholderText="Search (Ctrl+F)", clearButtonEnabled=True, maximumWidth=300, minimumWidth=200)
        self.search.addAction(icon("search", 16, P["muted"]), QLineEdit.ActionPosition.LeadingPosition)
        self.typing = QTimer(self, singleShot=True, interval=150, timeout=self._search)
        self.search.textChanged.connect(lambda: self.typing.start())
        self.tabs, self.group = {}, QButtonGroup(self)
        for key, name in self.TABS:
            b = tab(name, lambda k=key: self.tab(k), self.ICONS[key])
            self.group.addButton(b)
            self.tabs[key] = b
        for key, name in self.SECTIONS:
            b = tab(name, lambda k=key: self.open_section(k), self.ICONS[key])
            self.group.addButton(b)
            self.tabs[key] = b
        self.play = button("Play folder", lambda: ctx.control.play_paths(self.all_paths(), None), icon_name="play")
        self.queue = button("Add folder to queue", lambda: ctx.add_to_queue(self.all_paths(), self.title.text()), icon_name="enqueue")
        self.list = TrackList(ctx)
        self.list.opened.connect(self._open_row)
        self.albums = Cards(lambda a: a[1] or "No album",
                            lambda a: f"{a[1] or 'No album'}\n{a[0]}{f' · {a[2]}' if a[2] else ''} · {plural(a[3], 'song')}")
        self.grid = self._grid(self.albums, "album", lambda a: (a[0], a[1]),
                               lambda a: Card(a[1] or "No album", a[0] or "Unknown artist", ctx.covers.get(a[4]), "album"), 168)
        self.artists = Cards(lambda a: a[0] or "Unknown artist")
        self.faces = self._grid(self.artists, "artist", lambda a: a[0],
                                lambda a: Card(a[0] or "Unknown artist", f"{plural(a[2], 'album')} · {plural(a[1], 'song')}",
                                               self._face(a[0]), "artist"), 150, round_=True)
        self.files = {}                 # artist -> one of their songs, whose cover stands in for a missing picture
        ctx.covers.ready.connect(self._repaint)        # not a lambda: that would outlive the page
        ctx.people.ready.connect(self._met)
        self.face = Face(116)
        self.who, self.bio = label(name="section"), label(muted=True, wrap=True)
        self.source = button("Read more on Wikipedia", lambda: webbrowser.open(self.source_url), icon_name="link")
        self.source_url = ""
        words = QWidget()
        lay = QVBoxLayout(words)
        lay.setContentsMargins(0, 0, 0, 0)
        for w in (self.who, self.bio, row(self.source, None)):
            lay.addWidget(w)
        lay.addStretch()
        self.banner = row(self.face, words, spacing=18)
        self.banner.layout().setStretch(1, 1)
        self.nothing = QWidget()
        lay = QVBoxLayout(self.nothing)
        self.hint = label(muted=True, wrap=True)
        self.hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addStretch()
        lay.addWidget(self.hint)
        lay.addStretch()
        self.stack = QStackedWidget()
        for w in (self.list, self.grid, self.faces, self.nothing):
            self.stack.addWidget(w)
        self.library = QWidget()
        lay = QVBoxLayout(self.library)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)
        lay.addWidget(row(self.back, self.title, self.detail, self.play, self.queue, None, spacing=10))
        lay.addWidget(self.banner)
        lay.addWidget(self.stack, 1)
        self.body = QStackedWidget()
        self.body.addWidget(self.library)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 18, 12, 0)
        lay.setSpacing(10)
        buttons = list(self.tabs.values())
        lay.addWidget(row(*buttons[:len(self.TABS)], label("  "), *buttons[len(self.TABS):], None, self.search, spacing=4))
        lay.addWidget(self.body, 1)
        ctx.control.queue_changed.connect(self.count_queue)
        self.count_queue()
        self.refresh()

    # ---- the queue and the playlists
    def embed(self, **widgets):
        for key, w in widgets.items():
            w.layout().setContentsMargins(0, 0, 0, 0)
            self.extra[key] = w
            self.body.addWidget(w)

    def open_section(self, key):
        """key: "queue", "playlists", or None for the library."""
        self.section = key
        self.body.setCurrentWidget(self.extra[key] if key else self.library)
        self._mark()

    def focus_target(self):
        return self.extra[self.section].list if self.section else self.stack.currentWidget()

    def count_queue(self):
        n = len(self.ctx.control.queue.items)
        self.tabs["queue"].setText(f" Queue ({n:,})" if n else " Queue")

    def _mark(self):
        kind = self.state[0]
        home = self.section or {"artist": "artists", "album": "albums"}.get(kind, kind)
        self.group.setExclusive(False)
        for key, b in self.tabs.items():
            b.setChecked(key == home)
        self.group.setExclusive(True)

    # ---- walls of pictures
    def _grid(self, model, kind, key, card, side, round_=False):
        c = self.ctx.control

        def paths(a):
            return group_paths(self.lib, kind, key(a))

        def open_(a):
            self.go((kind, *key(a)) if kind == "album" else (kind, key(a)))

        def menu(pos):
            if (i := grid.indexAt(pos)).isValid():
                a, m = model.rows[i.row()], QMenu(self)
                m.addAction("Open", lambda: open_(a))
                paths_menu(m, self.ctx, lambda: paths(a))
                popup(m, grid.viewport().mapToGlobal(pos))

        grid = Grid(model, card, side, side, round_, lambda a: [
            ("play", "Play now", lambda: c.play_paths(paths(a), None)),
            ("enqueue", "Add to the end of the queue", lambda: self.ctx.add_to_queue(paths(a), model.name(a)))])
        grid.activated.connect(lambda i: open_(model.rows[i.row()]))
        grid.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        grid.customContextMenuRequested.connect(menu)
        return grid

    def _face(self, artist):
        return self.ctx.people.picture(artist) or (self.ctx.covers.get(self.files[artist]) if artist in self.files else None)

    def _repaint(self, _path=None):
        for g in (self.grid, self.faces):
            if g.isVisible():
                g.viewport().update()

    def _met(self, artist):
        self._repaint()
        if self.state == ("artist", artist):
            self._introduce(artist)

    def _introduce(self, artist):
        """The strip above an artist's songs: picture, what they are, a few sentences."""
        pm, about = self._face(artist), self.ctx.people.about(artist)
        self.face.put(pm)
        self.banner.setVisible(bool(artist and (pm or about)))
        self.who.setText(about["short"].capitalize() if about else "")
        text = about["text"] if about else ""
        self.bio.setText(text if len(text) <= 420 else text[:420].rsplit(" ", 1)[0] + "…")
        self.source_url = about["url"] if about else ""
        for w, on in ((self.who, about and about["short"]), (self.bio, text), (self.source, self.source_url.startswith("https://"))):
            w.setVisible(bool(on))

    # ---- moving around
    def tab(self, key):
        self.go(("folder", None) if key == "folder" else (key,))

    def go(self, state):
        self.open_section(None)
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
        if self.section:
            return self.open_section(None)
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
        w = self.stack.currentWidget()
        return (w if w in (self.grid, self.faces) else self.list).verticalScrollBar()

    def _clear_search(self):
        self.search.blockSignals(True)
        self.search.clear()
        self.search.blockSignals(False)

    def _search(self):
        if self.ctx.closed:
            return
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
            view, self.files = self.faces, lib.artist_files()
            self.artists.show(lib.artists())
            title, detail = "Artists", plural(len(self.artists.rows), "artist")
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
        some = bool(rows or view is self.grid and self.albums.rows or view is self.faces and self.artists.rows)
        if not some:
            self.hint.setText("Nothing found." if kind == "search" else "No music here yet.\nChoose your music folders in Settings."
                              if not self.ctx.scanning else "Reading your music…")
        self.stack.setCurrentWidget(view if some else self.nothing)
        self.title.setText(title)
        self.detail.setText(detail)
        self.back.setVisible(bool(self.past))
        one = {"folder": "folder", "artist": "artist", "album": "album"}.get(kind) if arg and arg[0] is not None else None
        for b, text in ((self.play, f" Play {one}"), (self.queue, f" Add {one} to queue")):
            b.setText(text)
            b.setVisible(some and bool(one))
        self.banner.hide()
        if kind == "artist":
            self._introduce(arg[0])
        self._mark()

    def all_paths(self):
        """Every song that belongs to what is shown."""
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

    def key_here(self, k):
        if k == Qt.Key.Key_J and self.ctx.control.active:       # to the song that plays
            self.open_section("queue")
            return True
        if k == Qt.Key.Key_Escape and (self.section or self.past):
            self.go_back()
            return True
        return self.focus_target() is self.list and self.list.key(k)
