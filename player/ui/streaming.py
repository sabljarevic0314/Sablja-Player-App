"""Streaming from Stremio-compatible add-ons: Movies, Series and Anime as poster walls, a section for every other add-on
that has lists of its own, a page per title, and the add-ons."""

import hashlib
import os
import threading
import time
import webbrowser
from collections import Counter, OrderedDict
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlsplit

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QGuiApplication, QImage, QPixmap
from PySide6.QtWidgets import (QButtonGroup, QComboBox, QFrame, QInputDialog, QLabel, QLineEdit, QListView, QListWidget, QListWidgetItem,
                               QMenu, QMessageBox, QPushButton, QScrollArea, QStackedWidget, QVBoxLayout, QHBoxLayout, QWidget)

from .. import addons, downloads, quality, titles
from ..addons import extras, required
from ..config import DATA
from .core import back_button, button, label, plural, popup, row, seeders_box, tab, tool
from .saving import summary
from .theme import P, icon
from .tiles import Card, Cards, Grid

ROLE = Qt.ItemDataRole.UserRole
SECTIONS = (("movie", "Movies"), ("series", "Series"), ("anime", "Anime"), ("mylist", "My list"), ("addons", "Add-ons"))
KINDS = {"movie": "Movies", "series": "Series", "anime": "Anime", "channel": "Channels", "tv": "Live TV"}
SLIM = ("id", "type", "name", "poster", "releaseInfo", "imdbRating", "description", "genres", "runtime", "_addon")
POSTERS = DATA / "posters"
ICONS = {"movie": "film", "series": "tv", "anime": "star_off", "mylist": "star", "addons": "plug"}
CARD_SIZES = (75, 100, 125, 150, 175, 200)      # percent; posters are kept in twice the usual size
TABS_SHOWN, IN_LINE = 18, 6     # add-ons with a tab, and how many of them side by side; more than that go into a menu
CINEMETA = "https://v3-cinemeta.strem.io/manifest.json"
KITSU = "https://anime-kitsu.strem.fun/manifest.json"
OPENSUBS = "https://opensubtitles-v3.strem.io/manifest.json"
PRESETS = (
    ("com.linvo.cinemeta", "Cinemeta", "Movies and Series: posters, descriptions, episode lists", CINEMETA),
    ("community.anime.kitsu", "Anime Kitsu", "The Anime section", KITSU),
    ("com.stremio.torrentio.addon", "Torrentio", "Lists torrent sources and streams them in Sablja Player",
     "https://torrentio.strem.fun/manifest.json"),
    ("org.stremio.opensubtitlesv3", "OpenSubtitles", "Subtitles for what you stream, in the player's subtitle menu", OPENSUBS),
)


def load_poster(url):
    """The poster in the size it is shown in, from the data folder once it has been fetched. Runs on a worker thread."""
    file = POSTERS / (hashlib.sha1(url.encode()).hexdigest() + ".jpg")
    try:
        if file.stat().st_size:
            os.utime(file)                          # the ones not looked at for long are the first to go
            return QImage(str(file))
    except OSError:
        pass
    image = QImage.fromData(addons.fetch_bytes(url))
    if image.isNull():
        return None
    image = image.scaled(300, 444, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
    POSTERS.mkdir(parents=True, exist_ok=True)
    tmp = file.with_suffix(".tmp")
    if image.save(str(tmp), "JPG", 88):
        tmp.replace(file)
    return image


def tidy_posters(keep=4000):
    try:
        files = sorted(POSTERS.glob("*.jpg"), key=lambda f: f.stat().st_mtime, reverse=True)
        for f in files[keep:]:
            f.unlink()
    except OSError:
        pass


def has_lists(addon):
    return any(usable(c) for _, c in addons.catalogs([addon]))


def own_section(addon):
    """Whether the add-on gets a tab: it has lists or finds sources, and is not Cinemeta, which is Movies and Series already."""
    return addon["id"] != PRESETS[0][0] and (has_lists(addon) or addons.serves(addon, "stream"))


def usable(catalog):
    return required(catalog) <= {"genre", "search"}


def in_order(lists):
    """The lists that go on and can be filtered by genre come first, the popular one before the others: Kitsu's own first
    one, Trending, ends after 50 titles and has no genres."""
    return sorted(lists, key=lambda r: (not {"skip", "genre"} <= set(extras(r[1])), "popular" not in f"{r[1].get('name')} {r[1]['id']}".casefold()))


def purpose(addon):
    """What an add-on brings and where to find it, for its card."""
    out = []
    if own_section(addon) and has_lists(addon):
        out.append(("Fills Anime, and has" if addon["id"] == PRESETS[1][0] else "Has") +
                   f" its own tab above, with {plural(sum(usable(c) for _, c in addons.catalogs([addon])), 'list')}")
    elif addons.catalogs([addon]):
        out.append("Fills Movies and Series")
    if addons.serves(addon, "stream"):
        out.append("Its own titles play from it" if addons.kept_apart(addon) else
                   "Adds sources to the page of each title" + ("" if has_lists(addon) else ", and has its own tab above"))
    if addons.serves(addon, "subtitles"):
        out.append("Adds subtitles in the player")
    return " · ".join(out) or "Brings nothing the player can use"


class StreamingPage(QWidget):
    def __init__(self, ctx):
        super().__init__(objectName="page")
        self.ctx = ctx
        self.closed = self.loaded = self.loading = False
        self.pool = ThreadPoolExecutor(5, thread_name_prefix="stremio-addon")
        self.art_pool = ThreadPoolExecutor(6, thread_name_prefix="stremio-poster")     # posters never hold up the lists
        self.torrent_pool = ThreadPoolExecutor(4, thread_name_prefix="stremio-torrent")   # one without peers takes minutes
        self.attempt = 0                # counts what the user asked to play: anything that arrives for an earlier one is dropped
        self.art, self.asked = OrderedDict(), set()
        self.art_pool.submit(tidy_posters)
        self.repaint = QTimer(self, singleShot=True, interval=40, timeout=lambda: self.grid.viewport().update())
        self.installed, self.unreachable = [], []
        self.section, self.meta, self.videos, self.stream_rows = "movie", None, [], []
        self.torrent_backend, self.making = None, threading.Lock()
        self.torrent_pool.submit(self._clear_torrents)
        self.best = None                # the best that the stream now waited for has done: (source, signs, when)
        self.browse_token = self.stream_token = 0
        self.jobs, self.seen, self.fetching = [], set(), False         # the lists on screen: where each goes on
        self.waiting = 0                # add-ons that have not answered yet about sources
        self.embedded = {}              # sources that came with a title's own page
        self.ident = ""
        self.prefer = None              # the add-on whose sources are shown first, once it has answered

        self.tabs, self.group = {}, QButtonGroup(self)
        for key, name in SECTIONS:
            self._tab(key, name)
        self.own_row = QWidget()                # a tab for every add-on that can be browsed
        self.own_tabs = QVBoxLayout(self.own_row)
        self.own_tabs.setContentsMargins(0, 0, 0, 0)
        self.own_tabs.setSpacing(4)
        self.own_row.hide()
        self.search = QLineEdit(placeholderText="Search (press Enter)", clearButtonEnabled=True, maximumWidth=320, minimumWidth=200)
        self.search.addAction(icon("search", 16, P["muted"]), QLineEdit.ActionPosition.LeadingPosition)
        self.search.returnPressed.connect(self.browse)
        self.search.textChanged.connect(lambda t: t or self.browse())

        self.catalog, self.genre = QComboBox(), QComboBox()
        self.catalog.activated.connect(lambda _: (self._quiet_search(), self._fill_genres(), self.browse()))
        self.genre.activated.connect(lambda _: self.browse())
        self.status = label(muted=True)
        self.play_all = button("Play my list", self.play_list, icon_name="play", primary=True)
        self.smaller = tool("smaller", "Smaller posters (Ctrl + −)", lambda: self.card_size(-1), 22, flat=True)
        self.bigger = tool("bigger", "Bigger posters and text (Ctrl + +)", lambda: self.card_size(1), 22, flat=True)
        self.filters = row(self.catalog, self.genre, self.status, None, self.play_all, self.smaller, self.bigger, spacing=10)

        self.posters = Cards(lambda m: str(m.get("name", "Untitled")))
        self.grid = Grid(self.posters, self._card, 150, 222, actions=self._card_buttons)
        self.grid.setCursor(Qt.CursorShape.PointingHandCursor)
        self.grid.zoomed = self.card_size
        self._show_card_size()
        self.grid.clicked.connect(lambda i: self.open(self.posters.rows[i.row()]))
        self.grid.activated.connect(lambda i: self.open(self.posters.rows[i.row()]))
        self.grid.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.grid.customContextMenuRequested.connect(self._grid_menu)
        bar = self.grid.verticalScrollBar()
        bar.valueChanged.connect(lambda _: self._more())
        bar.rangeChanged.connect(lambda *_: self._more())

        self.stack = QStackedWidget()
        for w in (self.grid, self._message_view(), self._detail_view(), self._addons_view()):
            self.stack.addWidget(w)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 18, 12, 0)
        lay.setSpacing(10)
        self.saves = button("Downloads", self.ctx.saving.show, icon_name="download")
        self.saves.setToolTip("Films and episodes that are being saved, and where they are")
        self.ctx.saving.changed.connect(self._show_saves)
        self.saves_clock = QTimer(self, interval=1000, timeout=self._show_saves)
        self.saves_clock.start()
        lay.addWidget(row(*self.tabs.values(), None, self.saves, self.search, spacing=4))
        lay.addWidget(self.own_row)
        lay.addWidget(self.filters)
        lay.addWidget(self.stack, 1)
        self.go("movie")

    # ---- building
    def _tab(self, key, name):
        b = tab(name.replace("&", "&&"), lambda: self.go(key), ICONS.get(key, "plug"))
        self.group.addButton(b)
        self.tabs[key] = b
        return b

    def _fill_own_tabs(self):
        while self.own_tabs.count():
            if w := self.own_tabs.takeAt(0).widget():
                w.hide()
                w.deleteLater()
        for key in [k for k in self.tabs if k.startswith("addon:")]:
            del self.tabs[key]
        own = [a for a in self.installed if own_section(a)]
        line = [label("From add-ons:", muted=True)] if own else []
        for n, a in enumerate(own[:TABS_SHOWN]):
            if n and n % IN_LINE == 0:
                self.own_tabs.addWidget(row(*line, None, spacing=4))
                line = []
            line.append(b := self._tab("addon:" + a["url"], a["name"][:24]))
            b.setToolTip(a["name"])
        for a in own[TABS_SHOWN:]:              # never shown, but go() looks for them
            b = self._tab("addon:" + a["url"], a["name"][:24])
            b.setParent(self.own_row)
            b.hide()
        if len(own) > TABS_SHOWN:
            def more():
                m = QMenu(self)
                for a in own[TABS_SHOWN:]:
                    m.addAction(a["name"].replace("&", "&&"), lambda key="addon:" + a["url"]: self.go(key))
                popup(m, rest.mapToGlobal(rest.rect().bottomLeft()))
            rest = button(f"{len(own) - TABS_SHOWN} more…", more, name="tab")
            line.append(rest)
        self.own_tabs.addWidget(row(*line, None, spacing=4))
        self.own_row.setVisible(bool(own))
        if self.section not in self.tabs:
            self.section = "movie"

    def _own(self):
        """The add-on whose section is open, or None."""
        return next((a for a in self.installed if "addon:" + a["url"] == self.section), None)

    def _finder(self):
        """The open section's add-on when it only finds sources: the shared lists are shown there. Else None."""
        own = self._own()
        return own if own and not has_lists(own) else None

    def _message_view(self):
        self.message = QWidget()
        self.message_text = label(muted=True, wrap=True)
        self.message_text.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setup = button("Install Cinemeta and Anime Kitsu", lambda: self.install(CINEMETA, KITSU), icon_name="add", primary=True)
        lay = QVBoxLayout(self.message)
        lay.addStretch()
        lay.addWidget(self.message_text)
        lay.addWidget(row(None, self.setup, None))
        lay.addStretch()
        return self.message

    def _detail_view(self):
        self.detail = QWidget()
        self.back = back_button(self.go_back)
        self.poster = QLabel(alignment=Qt.AlignmentFlag.AlignCenter)
        self.poster.setFixedSize(200, 296)
        self.name, self.facts = label(name="title", wrap=True), label(muted=True, wrap=True)
        self.about = label(wrap=True)
        self.about.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.season = QComboBox()
        self.season.activated.connect(lambda _: self._fill_episodes())
        self.episodes = QListWidget(objectName="names", horizontalScrollBarPolicy=Qt.ScrollBarPolicy.ScrollBarAlwaysOff,
                                    textElideMode=Qt.TextElideMode.ElideRight)
        self.episodes.itemClicked.connect(lambda i: self.find_streams(i.data(ROLE)))
        self.episodes.itemActivated.connect(lambda i: self.find_streams(i.data(ROLE)))
        self.episodes.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.episodes.customContextMenuRequested.connect(self._episode_menu)
        self.streams = QListWidget(objectName="names", wordWrap=True, horizontalScrollBarPolicy=Qt.ScrollBarPolicy.ScrollBarAlwaysOff,
                                   verticalScrollMode=QListView.ScrollMode.ScrollPerPixel)
        self.streams.itemActivated.connect(self.play_stream)
        self.streams.itemClicked.connect(self.play_stream)
        self.streams.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.streams.customContextMenuRequested.connect(self._stream_menu)
        self.stream_status = label(muted=True, wrap=True)
        self.quality_tabs, self.quality_group = {}, QButtonGroup(self)
        for key in ("all", *quality.ORDER):
            b = QPushButton(checkable=True, objectName="tab", cursor=Qt.CursorShape.PointingHandCursor)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.clicked.connect(lambda _=0, k=key: (self.ctx.lib.set("stream_quality", k), self._fill_streams()))
            self.quality_group.addButton(b)
            self.quality_tabs[key] = b
        self.quality_row = row(*self.quality_tabs.values(), None, spacing=2)
        self.provider = QComboBox(sizeAdjustPolicy=QComboBox.SizeAdjustPolicy.AdjustToContents)
        self.provider.setAccessibleName("Add-on")
        self.provider.activated.connect(lambda _: self._fill_streams())
        self.seeders = seeders_box(self.ctx.lib, self._fill_streams)

        self.episode_box, self.source_box = QWidget(), QWidget()
        for box, widgets in ((self.episode_box, (row(label("Episodes", "section"), None, self.season), self.episodes)),
                             (self.source_box, (row(label("Sources", "section"), None, self.seeders, self.provider), self.quality_row,
                                               self.stream_status, self.streams))):
            lay = QVBoxLayout(box)
            lay.setContentsMargins(0, 0, 0, 0)
            for w in widgets:
                lay.addWidget(w, 1 if isinstance(w, QListWidget) else 0)
        self.source_box.layout().addStretch(0)

        right = QVBoxLayout()
        right.setSpacing(8)
        right.addWidget(self.name)
        right.addWidget(self.facts)
        right.addWidget(self.about)
        lists = QHBoxLayout()
        lists.setSpacing(16)
        lists.addWidget(self.episode_box, 1)
        lists.addWidget(self.source_box, 1)
        right.addLayout(lists, 1)
        body = QHBoxLayout()
        body.setSpacing(20)
        body.addWidget(self.poster, 0, Qt.AlignmentFlag.AlignTop)
        body.addLayout(right, 1)
        lay = QVBoxLayout(self.detail)
        lay.setContentsMargins(0, 0, 0, 0)
        self.keep = button("Add to My list", self.toggle_kept, icon_name="star_off")
        self.resume = button("Continue", lambda: self.play_entry(self.entry_of(self.meta)), icon_name="play", primary=True)
        lay.addWidget(row(self.back, None, self.resume, self.keep))
        lay.addLayout(body, 1)
        return self.detail

    def _addons_view(self):
        self.addons_page = QWidget()
        outer = QVBoxLayout(self.addons_page)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(10)
        self.add_url = button("Add by link…", self.add_addon, icon_name="add", primary=True)
        self.addon_status = label(muted=True, wrap=True)
        top = row(self.addon_status, self.add_url, spacing=10)
        top.layout().setStretch(0, 1)
        outer.addWidget(top)
        body = QWidget()                        # one list that scrolls as a whole, however many add-ons there are
        self.addon_cards = QVBoxLayout(body)
        self.addon_cards.setContentsMargins(0, 0, 8, 16)
        self.addon_cards.setSpacing(10)
        self.addon_scroll = QScrollArea(widgetResizable=True, frameShape=QFrame.Shape.NoFrame,
                                        horizontalScrollBarPolicy=Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.addon_scroll.setWidget(body)
        outer.addWidget(self.addon_scroll, 1)
        return self.addons_page

    def _addon_card(self, name, text, *actions):
        card = QWidget(objectName="card")
        card.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        line = QHBoxLayout(card)
        line.setContentsMargins(16, 10, 12, 10)
        words = QVBoxLayout()
        words.addWidget(label(name, "section"))
        words.addWidget(label(text, muted=True, wrap=True))
        line.addLayout(words, 1)
        for b in actions:
            line.addWidget(b)
        self.addon_cards.addWidget(card)

    def _fill_addons(self):
        while self.addon_cards.count():
            item = self.addon_cards.takeAt(0)
            if w := item.widget():
                w.hide()
                w.deleteLater()

        def remove(url):
            return button("Remove", lambda: self.remove_addon(url), icon_name="delete")

        self.addon_cards.addWidget(label(f"Installed ({len(self.installed) + len(self.unreachable)})", "section"))
        for a in self.installed:
            about = " ".join(a["description"].split())[:110]
            more = []
            if own_section(a):
                more.append(button("Open", lambda key="addon:" + a["url"]: self.go(key), primary=True))
            if a["hints"].get("configurable"):
                more.append(button("Configure", lambda url=a["url"]: webbrowser.open(url.rsplit("/manifest.json", 1)[0] + "/configure"),
                                   icon_name="settings"))
            self._addon_card(f"{a['name']}   v{a['version']}", "\n".join(x for x in (purpose(a), about, urlsplit(a["url"]).netloc) if x),
                             *more, remove(a["url"]))
        for url in self.unreachable:
            self._addon_card("Could not be reached", url, remove(url))
        if not self.installed and not self.unreachable:
            self.addon_cards.addWidget(label("Nothing installed yet.", muted=True))
        have = {a["id"] for a in self.installed}
        more = [p for p in PRESETS if p[0] not in have]
        if more:
            self.addon_cards.addWidget(label("Suggested", "section"))
        for _ident, name, hint, url in more:
            self._addon_card(name, hint, button("Install", lambda url=url: self.install(url), primary=True))
        self.addon_cards.addStretch()

    # ---- work off the UI's thread
    def submit(self, work, callback, pool=None):
        def done(f):
            if self.closed or f.cancelled():
                return
            try:
                self.ctx.bridge.post(callback, f.result(), None)
            except Exception as e:
                self.ctx.bridge.post(callback, None, str(e))
        (pool or self.pool).submit(work).add_done_callback(done)

    def picture(self, url):
        """The poster now, or None; it is fetched once, and the views repaint when it arrives."""
        if url in self.art:
            self.art.move_to_end(url)
            return self.art[url]
        if isinstance(url, str) and url and url not in self.asked and not self.closed:
            self.asked.add(url)
            self.submit(lambda: load_poster(url), lambda image, _: self._picture_done(url, image), self.art_pool)
        return None

    def _picture_done(self, url, image):
        self.asked.discard(url)
        self.art[url] = None if image is None or image.isNull() else QPixmap.fromImage(image)
        while len(self.art) > 300:                  # about 150 MB; the rest comes back from the drive in a moment
            self.art.popitem(last=False)
        if not self.repaint.isActive():
            self.repaint.start()
        if self.meta and self.meta.get("poster") == url:
            self._show_poster()

    # ---- cards
    def card_size(self, step):
        """One size up or down; 0: the usual one."""
        now = self.ctx.lib.get("stream_card")
        at = min(range(len(CARD_SIZES)), key=lambda n: abs(CARD_SIZES[n] - now))
        self.ctx.lib.set("stream_card", CARD_SIZES[max(0, min(len(CARD_SIZES) - 1, at + step))] if step else 100)
        self._show_card_size()

    def _show_card_size(self):
        percent = self.ctx.lib.get("stream_card")
        self.grid.set_zoom(percent)
        self.smaller.setEnabled(percent > CARD_SIZES[0])
        self.bigger.setEnabled(percent < CARD_SIZES[-1])

    def _card(self, m):
        rating = m.get("imdbRating")
        line = "  ·  ".join(str(x) for x in (m.get("releaseInfo"), f"★ {rating}" if rating else None) if x)
        p = self.ctx.lib.get("stream_progress", {}).get(m.get("id"))
        part = 0 if not p else p["pos"] / p["dur"] if p["pos"] and p["dur"] else 1
        return Card(str(m.get("name", "Untitled")), self.progress_text(m.get("id")) or line, self.picture(m.get("poster")), "video", part,
                    self.is_kept(m))

    def _card_buttons(self, m):
        kept = self.is_kept(m)
        return [("play", "Play the best source now", lambda: self.play_entry(m)),
                ("star" if kept else "star_off", "Remove from My list (L)" if kept else "Add to My list (L)", lambda: self.toggle_kept(m))]

    def _grid_menu(self, pos):
        i = self.grid.indexAt(pos)
        if not i.isValid():
            return
        meta, m = self.posters.rows[i.row()], QMenu(self)
        ident = str(meta.get("id", ""))
        seen = self.ctx.lib.get("stream_progress", {}).get(ident)
        m.addAction("Continue\tP" if seen and seen["pos"] else "Play\tP", lambda: self.play_entry(meta))
        m.addAction("Details and sources", lambda: self.open(meta))
        m.addSeparator()
        m.addAction("Remove from My list\tL" if self.is_kept(meta) else "Add to My list\tL", lambda: self.toggle_kept(meta))
        if seen:
            m.addAction("Forget where it stopped", lambda: self._set_seen(ident, None))
        if not seen or seen["pos"]:
            m.addAction("Mark as watched\tW", lambda: self._set_seen(ident, {"ident": ident, "label": "", "pos": 0, "dur": 1}))
        m.addSeparator()
        m.addAction("Copy the title", lambda: QGuiApplication.clipboard().setText(str(meta.get("name", ""))))
        if ident.startswith("tt") and ident[2:].isdecimal():
            m.addAction("Open on IMDb", lambda: webbrowser.open(f"https://www.imdb.com/title/{ident}/"))
        popup(m, self.grid.viewport().mapToGlobal(pos))

    def _set_seen(self, ident, value):
        seen = dict(self.ctx.lib.get("stream_progress", {}))
        seen.pop(ident, None)
        if value:
            seen[ident] = value
        self.ctx.lib.set("stream_progress", seen)
        self.grid.viewport().update()

    def _episode_menu(self, pos):
        if i := self.episodes.itemAt(pos):
            ident, m = i.data(ROLE), QMenu(self)
            m.addAction("Play the best source", lambda: self.play_entry(self.meta, ident=ident))
            m.addAction("Show sources", lambda: self.find_streams(ident))
            popup(m, self.episodes.viewport().mapToGlobal(pos))

    def _stream_menu(self, pos):
        i = self.streams.itemAt(pos)
        if i and i.data(ROLE) is not None:
            stream, m = self.stream_rows[i.data(ROLE)][1], QMenu(self)
            m.addAction("Play", lambda: self.play_stream(i))
            if self._plays(stream):
                m.addAction("Download", lambda: self.download(stream, self._info_of(i.data(ROLE))))
            link = stream.get("url") or stream.get("externalUrl") or (f"magnet:?xt=urn:btih:{stream['infoHash']}" if stream.get("infoHash") else "")
            if link:
                m.addAction("Copy the link", lambda: QGuiApplication.clipboard().setText(str(link)))
            popup(m, self.streams.viewport().mapToGlobal(pos))

    def key_here(self, k):
        """For the title that is open or under the mouse. L: My list, P: play its best source, W: watched."""
        if k == Qt.Key.Key_Escape and self.meta:
            self.go_back()
            return True
        if k not in (Qt.Key.Key_L, Qt.Key.Key_P, Qt.Key.Key_W):
            return False
        meta = self.meta
        if not meta and self.grid.isVisible() and 0 <= (n := self.grid.at_mouse()) < len(self.posters.rows):
            meta = self.posters.rows[n]
        if not meta:
            return False
        if k == Qt.Key.Key_L:
            self.toggle_kept(meta)
        elif k == Qt.Key.Key_P:
            self.play_entry(meta)
        else:
            ident = str(meta.get("id", ""))
            seen = self.ctx.lib.get("stream_progress", {}).get(ident)
            self._set_seen(ident, None if seen and not seen["pos"] else {"ident": ident, "label": "", "pos": 0, "dur": 1})
        return True

    # ---- the installed add-ons
    def showEvent(self, e):
        super().showEvent(e)
        if not self.loaded and not self.loading:        # nothing goes to the internet until the page is opened
            self.reload()

    def reload(self):
        self.loading = True
        urls = list(self.ctx.lib.get("addon_urls", []))

        def fetch(url):
            try:
                return addons.manifest(url), url
            except addons.AddonError:
                return None, url

        def load():
            with ThreadPoolExecutor(4) as pool:
                return list(pool.map(fetch, urls))

        self.submit(load, self._installed_done)

    def _installed_done(self, result, error):
        self.loading, self.loaded = False, True
        self.installed = [m for m, _ in result or [] if m]
        if any(addons.serves(a, "stream") for a in self.installed):
            self.submit(self._backend, lambda *_: None, self.torrent_pool)      # it finds its way into the network before it is needed
        self.unreachable = [u for m, u in result or [] if not m]
        self._fill_own_tabs()
        self._fill_addons()
        if error:
            self.addon_status.setText(error)
        self.go(self.section)

    def install(self, *urls):
        self.addon_status.setText("Checking the add-on…")
        self.message_text.setText("Installing…")
        self.setup.setEnabled(False)
        self.submit(lambda: [addons.manifest(u) for u in urls], self._install_done)

    def _install_done(self, found, error):
        self.setup.setEnabled(True)
        if error:
            self.addon_status.setText(f"Not added. {error}")
            if self.section != "addons":
                self.message_text.setText(f"Not added. {error}")
            return
        urls = list(self.ctx.lib.get("addon_urls", []))
        urls += [m["url"] for m in found if m["url"] not in urls]
        self.ctx.lib.set("addon_urls", urls)
        self.addon_status.setText("  ".join(f"Added {m['name']}. {purpose(m)}." for m in found))
        self.reload()

    def add_addon(self):
        url, ok = QInputDialog.getText(self, "Add an add-on", "Paste the add-on's link (manifest, configure page or stremio://)")
        if ok and url.strip():
            self.install(url.strip())

    def remove_addon(self, gone):
        name = next((a["name"] for a in self.installed if a["url"] == gone), gone)
        if QMessageBox.question(self, "Remove add-on", f"Remove {name}?") != QMessageBox.StandardButton.Yes:
            return

        def same(url):
            try:
                return url == gone or addons.manifest_url(url) == gone
            except addons.AddonError:
                return False

        self.ctx.lib.set("addon_urls", [u for u in self.ctx.lib.get("addon_urls", []) if not same(u)])
        self.addon_status.setText(f"Removed {name}.")
        self.reload()

    # ---- the sections
    def go(self, section):
        self.section, self.meta = section, None
        self.tabs[section].setChecked(True)
        browsing = section != "addons"
        self.search.setVisible(browsing)
        self._quiet_search()
        self.catalog.clear()
        self.play_all.hide()
        if section == "mylist":
            return self._show_list()
        if not browsing:
            self.filters.hide()
            self.stack.setCurrentWidget(self.addons_page)
            return
        lists = in_order((a, c) for a, c in self._catalogs() if required(c) <= {"genre"})
        names = Counter(str(c.get("name") or c["id"]) for _, c in lists)
        for addon, cat in lists:
            name = str(cat.get("name") or cat["id"])
            if names[name] > 1:
                name += f"  ·  {KINDS.get(cat['type'], cat['type'].capitalize()) if self._own() else addon['name']}"
            self.catalog.addItem(name, (addon, cat))
        self._fill_genres()
        self.browse()

    def _quiet_search(self):
        self.search.blockSignals(True)
        self.search.clear()
        self.search.blockSignals(False)

    def _catalogs(self):
        """The lists of the open section: of one add-on, whatever their type, or of one type from all that belong there."""
        if self.section.startswith("addon:"):
            own = self._own()
            if self._finder():
                return addons.lists_for(own, self.installed)
            return addons.catalogs([own]) if own else []
        return [(a, c) for a, c in addons.catalogs(self.installed) if c["type"] == self.section and not addons.kept_apart(a)]

    def _fill_genres(self):
        self.genre.clear()
        data = self.catalog.currentData()
        spec = extras(data[1]).get("genre") if data else None
        if spec and spec.get("options"):
            if not spec.get("isRequired"):
                self.genre.addItem("All genres", None)
            for g in spec["options"]:
                self.genre.addItem(str(g), str(g))
        self.genre.setVisible(self.genre.count() > 0)

    def _say(self, text, setup=False):
        self.filters.setVisible(self.catalog.count() > 0)
        self.message_text.setText(text)
        self.setup.setVisible(setup)
        self.stack.setCurrentWidget(self.message)

    def browse(self):
        if self.section == "addons":
            return
        if self.section == "mylist":
            return self._show_list()
        self.browse_token += 1
        self.jobs, self.seen, self.fetching = [], set(), False
        term = self.search.text().strip()
        self.meta = None
        self.filters.setVisible(True)
        data = self.catalog.currentData()
        if not self.loaded:
            return self._say("Loading add-ons…")
        if term:        # every list of this section that can be searched, also the ones that are for searching only
            jobs = [(a, c, {"search": term}) for a, c in self._catalogs() if "search" in extras(c) and required(c) <= {"search"}]
            if not jobs and data:
                return self._say(f"{data[0]['name']} cannot be searched.")
        else:
            genre = self.genre.currentData()
            jobs = [(*data, {"genre": genre} if genre else {})] if data else []
        if not jobs:
            if own := self._finder():
                return self._say(f"{own['name']} finds sources but has no lists of titles. Cinemeta and Anime Kitsu bring lists to browse here.",
                                 setup=not {PRESETS[0][0], PRESETS[1][0]} <= {a["id"] for a in self.installed})
            if self._own():
                return self._say("This add-on only has lists for searching. Type a title above and press Enter.")
            name = dict(SECTIONS)[self.section]
            preset = "Anime Kitsu" if self.section == "anime" else "Cinemeta"
            return self._say(f"The {name} section needs an add-on with a catalog, for example {preset}.", setup=True)
        # An add-on gives a list in pages (Cinemeta 50 titles, Kitsu 20). skip: how many were taken; None at the end
        self.jobs = [{"addon": a, "cat": c, "extra": extra, "skip": 0} for a, c, extra in jobs]
        self.status.setText("Loading…")
        self.posters.show([])
        self.stack.setCurrentWidget(self.grid)
        self._fetch_page()

    def _more(self):
        """Called while scrolling: the next page is asked for two screens before the end is reached."""
        bar = self.grid.verticalScrollBar()
        if self.posters.rows and not self.fetching and self.grid.isVisible() and bar.value() > bar.maximum() - 2 * bar.pageStep() \
                and any(j["skip"] is not None for j in self.jobs):
            self._fetch_page()

    def _fetch_page(self):
        self.fetching = True
        token, jobs = self.browse_token, [dict(j) for j in self.jobs if j["skip"] is not None]

        def ask(j):
            extra = j["extra"] | ({"skip": j["skip"]} if j["skip"] else {})
            try:
                found = addons.request(j["addon"], "catalog", j["cat"]["type"], j["cat"]["id"], extra).get("metas") or []
                return [m for m in found if isinstance(m, dict) and m.get("id")], None
            except addons.AddonError as e:
                return [], str(e)

        def load():
            with ThreadPoolExecutor(min(6, len(jobs))) as pool:
                return list(zip(jobs, pool.map(ask, jobs)))

        self.submit(load, lambda pages, error: self._page_done(token, pages or [], error))

    def _page_done(self, token, pages, error):
        if token != self.browse_token or self.section in ("addons", "mylist"):
            return
        self.fetching = False
        first, new, left = not self.posters.rows, [], []
        for job, (metas, trouble) in pages:
            error = error or trouble
            fresh = [m for m in metas if m["id"] not in self.seen]
            self.seen.update(m["id"] for m in fresh)
            new += [{**m, "type": m.get("type") or job["cat"]["type"], "_addon": job["addon"]["url"]} for m in fresh]
            goes_on = bool(fresh) and "skip" in extras(job["cat"])
            left.append(job | {"skip": job["skip"] + len(metas) if goes_on else None})
        self.jobs = left
        if first:
            self.posters.show(new)
            self.grid.scrollToTop()
        else:
            self.posters.append(new)
        term, count = self.search.text().strip(), len(self.posters.rows)
        self.status.setText(f"{count:,} {'found' if term else 'titles'}" + ("  ·  scroll for more" if any(j["skip"] is not None for j in left) else ""))
        if count:
            QTimer.singleShot(0, self._more)            # a large window may show more than one page
        elif not self.meta:
            self._say(f"The list could not be loaded. {error}" if error else f"Nothing found for “{term}”." if term else "This list is empty.")

    # ---- one title
    def open(self, meta):
        if self.meta is meta:           # a double click opens once
            return
        self.meta, self.videos = meta, []
        self.stream_token += 1
        self.filters.hide()
        self.search.hide()
        self.episode_box.hide()
        self.source_box.hide()
        self._show_facts(meta)
        self._mark_kept()
        self.stack.setCurrentWidget(self.detail)
        kind, ident = meta.get("type") or "movie", meta.get("id", "")
        self.submit(lambda: addons.details(self.installed, kind, ident, meta.get("_addon")), lambda found, _: self._details_done(meta, found))

    # ---- My list, and where things stopped
    def kept(self):
        return self.ctx.lib.get("my_list", [])

    def is_kept(self, meta):
        return any(m.get("id") == meta.get("id") for m in self.kept())

    def entry_of(self, meta):
        return {k: meta[k] for k in SLIM if k in meta}

    def _show_list(self):
        self.meta = None
        term = self.search.text().strip().casefold()
        rows = [m for m in self.kept() if term in str(m.get("name", "")).casefold()]
        self.search.show()
        self.catalog.hide()
        self.genre.hide()
        self.filters.show()
        self.play_all.setVisible(bool(rows))
        self.status.setText(f"{len(rows)} saved" if rows else "")
        self.posters.show(rows)
        self.stack.setCurrentWidget(self.grid)
        if not rows:
            self.message_text.setText("Nothing here yet. Open a title and press “Add to My list”.")
            self.setup.hide()
            self.stack.setCurrentWidget(self.message)

    def _mark_kept(self):
        ident = self.meta.get("id")
        on = self.is_kept(self.meta)
        self.keep.setText(" In My list" if on else " Add to My list")
        self.keep.setIcon(icon("star" if on else "star_off", 16, P["accent"] if on else None))
        self.resume.setVisible(ident in self.ctx.lib.get("stream_progress", {}))

    def toggle_kept(self, meta=None):
        meta = meta or self.meta
        have = self.kept()
        rest = [m for m in have if m.get("id") != meta.get("id")]
        added = len(rest) == len(have)
        self.ctx.lib.set("my_list", rest + [self.entry_of(meta)] if added else rest)
        self.ctx.toast(f"{meta.get('name', 'Untitled')} {'added to' if added else 'removed from'} My list")
        if self.meta:
            self._mark_kept()
        elif self.section == "mylist":
            self._show_list()
        else:
            self.grid.viewport().update()

    def note_progress(self, info, position, duration):
        """Where a title stopped: kept by its id, because the address of a stream changes."""
        if not info.get("id") or duration <= 0:
            return
        if duration - position < 240 and "next" not in info and 0 <= info["index"] < len(info["episodes"]) - 1:
            self._look_ahead(info)
        done = duration - position < min(120, duration * 0.03)
        label_ = info["episodes"][info["index"]]["label"] if info["index"] >= 0 else ""
        seen = dict(self.ctx.lib.get("stream_progress", {}))
        seen[info["id"]] = {"ident": info["ident"], "label": label_, "pos": 0 if done else position, "dur": duration}
        self.ctx.lib.set("stream_progress", seen)

    def _look_ahead(self, info):
        """Near the end of an episode the sources of the next one are looked up, so that it starts without that wait."""
        ident = info["episodes"][info["index"] + 1]["id"]
        info["next"] = None

        def found(rows, _):
            info["next"] = (ident, rows) if rows else None
        self.submit(lambda: self._sources(info["kind"], ident, info.get("embedded")), found)

    def _sources(self, kind, ident, embedded=None):
        """[(add-on, stream)] for a film or an episode. Some add-ons deliver them inside the title's own page. Any thread."""
        return list((embedded or {}).get(ident, [])) + addons.streams(self.installed, kind, ident)

    @staticmethod
    def _embedded(found, videos):
        """{episode or film id: [(add-on, stream)]} from a title's page."""
        out = {}
        for v in videos:
            if isinstance(v.get("streams"), list):
                out[v.get("id", "")] = [({"name": str((found or {}).get("name", "Add-on")), "url": ""}, x) for x in v["streams"] if isinstance(x, dict)]
        return out

    @staticmethod
    def _videos_of(found):
        videos = [v for v in (found or {}).get("videos") or [] if isinstance(v, dict)]
        return sorted(videos, key=lambda v: (v.get("season") or 10_000, v.get("episode") or 0))

    @staticmethod
    def _main_id(found, videos, ident):
        """What a title without episodes is asked for by: some add-ons give the one video another id than the title."""
        hint = ((found or {}).get("behaviorHints") or {}).get("defaultVideoId")
        return hint or (videos[0].get("id") if len(videos) == 1 else None) or ident

    def progress_text(self, ident):
        if self.section != "mylist":
            return ""
        p = self.ctx.lib.get("stream_progress", {}).get(ident)
        if not p:
            return ""
        part = f"{round(100 * p['pos'] / p['dur'])}%" if p["pos"] else "watched"
        return "  ·  ".join(x for x in (p["label"].split("  ·  ")[0], part) if x)

    def play_list(self):
        if kept := self.kept():
            self.play_entry(kept[0], from_list=True)

    def play_next_in_list(self, ident):
        ids = [m.get("id") for m in self.kept()]
        if ident in ids and ids.index(ident) + 1 < len(ids):
            self.play_entry(self.kept()[ids.index(ident) + 1], from_list=True)

    def _begin(self, name, note, info=None):
        """The player shows at once what is being opened. Returns the number of this attempt."""
        self.attempt += 1
        self.ctx.open_stream({"name": name, "note": note, "info": info, "error": ""})
        return self.attempt

    def _fail(self, text):
        info = (self.ctx.opening or {}).get("info")
        if info and info.get("hunting") and self.next_source(info) is not None:
            return self.try_another(info)
        self.ctx.open_stream({**(self.ctx.opening or {"name": "", "info": None}), "note": "", "error": text})

    def cancel(self):
        """Nobody waits for the source that is being opened any more."""
        self.attempt += 1
        self.ctx.opening = None

    def play_entry(self, meta, from_list=None, ident=None):
        """Carry on with a title without opening its page: the episode it stopped at, the first source that plays.
        ident: this episode instead."""
        if from_list is None:
            from_list = self.section == "mylist"
        kind, ident, chosen_id = meta.get("type") or "movie", meta.get("id", ""), ident
        last = self.ctx.lib.get("stream_progress", {}).get(ident, {})
        want = self.ctx.lib.get("stream_quality")
        finder = (self._finder() or {}).get("name")         # Play in an add-on's own tab takes a source of that add-on

        def load():
            found = addons.details(self.installed, kind, ident, meta.get("_addon")) or {}
            videos = self._videos_of(found)
            embedded = self._embedded(found, videos)
            main = self._main_id(found, videos, ident)
            episodes = [self._episode(v) for v in videos] if len(videos) > 1 else []
            want_id = chosen_id or last.get("ident")
            index = next((n for n, e in enumerate(episodes) if e["id"] == want_id), 0) if episodes else -1
            if episodes and not chosen_id and last and not last["pos"] and index + 1 < len(episodes) and episodes[index]["id"] == want_id:
                index += 1                              # that one was seen to its end
            video = episodes[index]["id"] if episodes else main
            sources = [(a["name"], x) for a, x in self._sources(kind, video, embedded) if self._plays(x)]
            fit = [x for x in sources if x[0] == finder] or sources
            chosen = sources.index(fit[self._choose(fit, want)]) if sources else -1
            source = sources[chosen][1] if sources else None
            if not source:
                return None
            return {"url": self._direct(source), "torrent_source": source if not self._direct(source) else None,
                    "id": ident, "name": str(meta.get("name", "Untitled")), "kind": kind, "ident": video,
                    "episodes": episodes, "index": index, "subtitles": [], "from_list": from_list, "embedded": embedded,
                    "sources": sources, "source": chosen}

        def done(info, error):
            if token != self.attempt:
                return
            if not info:
                return self._fail(f"Could not look for a source. {error}" if error else "None of your add-ons has a source for this title.")
            if info.get("torrent_source"):
                source = info.pop("torrent_source")
                self.open_torrent(source, info)
            else:
                self.start(info)

        token = self._begin(str(meta.get("name", "Untitled")), "Asking your add-ons for sources…")
        self.submit(load, done)

    def go_back(self):
        if self.meta:
            self.meta = None
            self.stream_token += 1
            self.search.show()
            self.filters.setVisible(True)
            self.stack.setCurrentWidget(self.grid)
            if self.section == "mylist":
                self._show_list()

    def _show_facts(self, meta):
        rating = meta.get("imdbRating") or meta.get("rating")
        facts = (meta.get("releaseInfo") or meta.get("year"), meta.get("runtime"), ", ".join(map(str, meta.get("genres") or [])),
                 f"★ {rating}" if rating else None)
        self.name.setText(str(meta.get("name", "Untitled")))
        self.facts.setText("  ·  ".join(str(x) for x in facts if x))
        text = str(meta.get("description") or meta.get("overview") or "No description.")
        self.about.setText(text if len(text) <= 420 else text[:420].rsplit(" ", 1)[0] + "…")
        self._show_poster()

    def _show_poster(self):
        pm = self.picture(self.meta.get("poster"))
        if pm:
            self.poster.setPixmap(pm.scaled(self.poster.size(), Qt.AspectRatioMode.KeepAspectRatio,
                                            Qt.TransformationMode.SmoothTransformation))
        else:
            self.poster.setText("No poster" if not self.meta.get("poster") else "…")

    def _details_done(self, meta, found):
        if self.meta is not meta:
            return
        if found:
            self._show_facts({**meta, **found})
        self.videos = self._videos_of(found)
        self.embedded = self._embedded(found, self.videos)
        if len(self.videos) < 2 and (meta.get("type") or "movie") != "series":
            main = self._main_id(found, self.videos, meta.get("id", ""))
            self.videos = []
            self.find_streams(main)
            return
        if not self.videos:
            self.find_streams(meta.get("id", ""))
            return
        self.season.clear()
        for s in dict.fromkeys(v.get("season") for v in self.videos):
            self.season.addItem(f"Season {s}" if s else "Specials", s)
        self._fill_episodes()
        self.episode_box.show()
        self.source_box.show()
        self.streams.clear()
        self.streams.hide()
        for w in (self.quality_row, self.provider, self.seeders):       # they still tell about the title before
            w.hide()
        self.stream_status.setText("Choose an episode to see its sources.")

    def _fill_episodes(self):
        self.episodes.clear()
        for v in self.videos:
            if v.get("season") == self.season.currentData():
                title = str(v.get("title") or v.get("name") or "Episode")
                item = QListWidgetItem(f"{v['episode']}.  {title}" if v.get("episode") is not None else title)
                item.setData(ROLE, v.get("id", ""))
                self.episodes.addItem(item)

    # ---- sources
    def find_streams(self, ident):
        self.stream_token += 1
        self.ident = ident
        token, kind = self.stream_token, self.meta.get("type") or "movie"
        self.source_box.show()
        self.streams.clear()
        self.streams.hide()
        self.quality_row.hide()
        self.provider.hide()
        self.seeders.hide()
        self.stream_status.setText("Looking for sources…")
        # every add-on is asked at the same time, and shown as soon as it answers
        self.stream_rows, self.provider_names = [], []
        self.provider.clear()
        self.prefer = (self._finder() or {}).get("name")
        ask = addons.stream_sources(self.installed, kind, ident)
        self.answers = {-1: self.embedded.get(ident, [])}
        self.waiting = len(ask)
        for n, addon in enumerate(ask):
            self.submit(lambda addon=addon: addons.streams_of(addon, kind, ident),
                        lambda found, _, n=n: self._streams_done(token, n, found or []))
        if not ask or self.answers[-1]:
            self._streams_done(token, -1, self.answers[-1])

    def _streams_done(self, token, n, found):
        if token != self.stream_token:
            return
        if n >= 0:
            self.waiting -= 1
        self.answers[n] = found
        self.stream_rows = [r for k in sorted(self.answers) for r in self.answers[k]]
        names = list(dict.fromkeys(addon["name"] for addon, _ in self.stream_rows))
        chosen = self.provider.currentData()
        if self.prefer in names:                            # only once: after that the choice is the user's
            chosen, self.prefer = self.prefer, None
        self.provider.clear()
        self.provider.addItem("All add-ons", None)
        for name in names:
            self.provider.addItem(name, name)
        origin = next((a for a in self.installed if a["url"] == self.meta.get("_addon")), None) if self.meta else None
        if origin and origin["name"] not in names and not addons.serves(origin, "stream"):      # not missing: it has none to give
            self.provider.addItem(f"{origin['name']}: no sources")
            self.provider.model().item(self.provider.count() - 1).setEnabled(False)
        self.provider.setCurrentIndex(max(0, self.provider.findData(chosen)) if chosen else 0)
        self.provider.setVisible(len(names) > 1)
        self._fill_streams()

    def _fill_streams(self):
        """The sources that pass the filters. Each line remembers its place in stream_rows."""
        only = self.provider.currentData()
        least = self.ctx.lib.get("stream_seeders")
        self.seeders.setCurrentIndex(max(0, self.seeders.findData(least)))      # it may have been changed beside the player
        self.seeders.setVisible(any(quality.seeders(s) >= 0 for _, s in self.stream_rows))
        rows = [(n, a, s, quality.resolution(s)) for n, (a, s) in enumerate(self.stream_rows)
                if only in (None, a["name"]) and quality.shared(s, least)]
        counts = Counter(r[3] for r in rows)
        want = self.ctx.lib.get("stream_quality")
        want = want if counts.get(want) else "all"
        for key, b in self.quality_tabs.items():
            b.setText(f"All {len(rows)}" if key == "all" else f"{key} {counts[key]}")
            b.setVisible(key == "all" or bool(counts[key]))
        self.quality_tabs[want].setChecked(True)
        self.quality_row.setVisible(bool(rows))
        at = self.streams.verticalScrollBar().value()
        self.streams.clear()
        shown = 0
        if want != "all":                                   # within one size: the most shared first
            rows.sort(key=lambda r: -quality.seeders(r[2]))
        for n, addon, stream, size in rows:
            if want not in ("all", size):
                continue
            shown += 1
            url = self._direct(stream)
            head = " ".join(str(stream.get("name") or addon["name"]).split())
            text = str(stream.get("title") or stream.get("description") or (stream.get("behaviorHints") or {}).get("filename") or "")
            kind = "Plays here" if url else "Torrent" if self._torrent(stream) else "Opens in your browser" if self._page(stream) else "Cannot be played"
            item = QListWidgetItem(f"{'' if size == 'Other' else size + '   ·   '}{head}   ·   {kind}\n{text.strip()[:160]}")
            item.setData(ROLE, n)
            if not self._plays(stream) and not self._page(stream):
                item.setForeground(QColor(P["muted"]))
            self.streams.addItem(item)
        self.streams.setVisible(bool(shown))
        self.streams.verticalScrollBar().setValue(at)
        if self.waiting:
            self.stream_status.setText((f"{shown} so far, " if shown else "") + f"waiting for {plural(self.waiting, 'add-on')}…")
        elif not self.stream_rows and any(addons.serves(a, "stream") for a in self.installed):
            self.stream_status.setText("None of your add-ons has a source for this title.")
        elif not self.stream_rows:
            self.stream_status.setText("No sources. Install an add-on that provides them on the Add-ons tab.")
        else:
            self.stream_status.setText((f"{shown} of {len(self.stream_rows)} shown" if shown < len(self.stream_rows) else f"{shown} found") +
                                       "  ·  right-click one to download it")

    @staticmethod
    def _direct(stream):
        url = stream.get("url")
        if isinstance(url, str):
            try:
                p = urlsplit(url)
                if p.scheme in ("http", "https") and p.netloc and not p.username and not p.password:
                    return url
            except ValueError:
                pass
        return None

    @staticmethod
    def _torrent(stream):
        return bool(stream.get("infoHash")) or any(str(stream.get(k) or "").casefold().startswith("magnet:") for k in ("url", "externalUrl"))

    def _plays(self, stream):
        return bool(self._direct(stream)) or self._torrent(stream)

    @staticmethod
    def _page(stream):
        """A web page to open in the browser: some add-ons only point to a site or a YouTube video."""
        if yt := stream.get("ytId"):
            return f"https://www.youtube.com/watch?v={yt}" if str(yt).replace("-", "").replace("_", "").isalnum() else None
        url = str(stream.get("externalUrl") or "")
        return url if urlsplit(url).scheme in ("http", "https") else None

    def play_stream(self, item):
        i = item.data(ROLE)
        if i is None or not 0 <= i < len(self.stream_rows):
            return
        stream = self.stream_rows[i][1]
        if not self._plays(stream):
            if page := self._page(stream):
                return webbrowser.open(page)
            return self.ctx.toast("The player cannot open this source")
        info = self._info_of(i)
        if url := self._direct(stream):
            self.start(info | {"url": url})
        else:
            self.open_torrent(stream, info)

    def _info_of(self, i):
        """The story of source i of the title whose page is open."""
        episodes = [self._episode(v) for v in self.videos]
        index = next((n for n, e in enumerate(episodes) if e["id"] == self.ident), -1)
        return {"id": self.meta.get("id", ""), "from_list": self.section == "mylist",
                "name": str(self.meta.get("name", "Untitled")), "kind": self.meta.get("type") or "movie",
                "ident": self.ident, "episodes": episodes, "index": index, "subtitles": [], "embedded": self.embedded,
                "sources": [(a["name"], s) for a, s in self.stream_rows], "source": i}

    def download(self, stream, info):
        """Save it as a file, whatever is played meanwhile."""
        if url := self._direct(stream):
            work = downloads.from_url(url, addons.headers_of(stream), (stream.get("behaviorHints") or {}).get("filename") or "")
        else:
            def work(d):
                self._backend().save(stream, lambda videos: self._file_of(stream, info, videos), d.open, d.tell, d.stop.is_set)
        return self.ctx.saving.add(self.ctx.track_name(info), work)

    def download_playing(self):
        """The source that plays, or that is being opened."""
        if info := (self.ctx.opening or {}).get("info") or self.ctx.streamed():
            sources, n = info.get("sources") or [], info.get("source", -1)
            self.download(sources[n][1] if 0 <= n < len(sources) else {"url": info["url"]}, info)

    def _show_saves(self):
        self.saves.setText(summary(self.ctx.saving.list))

    def _backend(self):
        """The torrent engine, made when it is first needed. Any thread."""
        with self.making:
            if self.torrent_backend is None and not self.closed:
                from ..torrent import TorrentBackend
                self.torrent_backend = TorrentBackend()
        return self.torrent_backend

    def _clear_torrents(self):
        """At the start: what is left of streams when the app or the PC went down in the middle of one."""
        from ..torrent import DATA, clear_out
        with self.making:
            if self.torrent_backend is None:
                clear_out(DATA / "torrents")

    def open_torrent(self, stream, info):
        info = {k: v for k, v in info.items() if k not in ("url", "torrent", "torrent_file")}
        patience = 25 if info.get("hunting") and self.next_source(info) is not None else 90
        episode = info["episodes"][info["index"]]["label"] if info.get("index", -1) >= 0 else ""
        token = self._begin("  ·  ".join(x for x in (info["name"], episode) if x), "Finding people who share this…", info)

        def work():
            return self._backend().prepare(stream, timeout=patience, dropped=lambda: self.closed or token != self.attempt)

        self.submit(work, lambda offer, error: self._torrent_ready(token, stream, info, offer, error), self.torrent_pool)

    def _torrent_ready(self, token, stream, info, offer, error):
        if token != self.attempt:
            return
        if error:
            return self._fail(error)
        videos = [f for f in offer.files if f.video]
        if not videos:
            return self._fail("There is no video in this torrent.")
        selected = self._file_of(stream, info, videos)
        self.ctx.open_stream(self.ctx.opening | {"note": "Loading the start of the video…"})
        backend = self.torrent_backend
        self.submit(lambda: backend.stream_url(offer, selected.index),
                    lambda url, err: self._torrent_started(token, info, url, selected, err), self.torrent_pool)

    @staticmethod
    def _file_of(stream, info, videos):
        """Which file is meant: the one the add-on names, the one with this episode's number, else the largest."""
        hint = stream.get("fileIdx")
        if hint is not None and str(hint).isdecimal() and (f := next((f for f in videos if f.index == int(hint)), None)):
            return f
        name = str((stream.get("behaviorHints") or {}).get("filename") or "").casefold()
        if name and (f := next((f for f in videos if f.path.casefold().endswith(name)), None)):
            return f
        if info.get("index", -1) >= 0:
            season, episode = info["episodes"][info["index"]].get("number", (None, None))
            if episode is not None:
                same = [f for f in videos if (t := titles.read(f.path)).episode == episode and t.season == season]
                if same:
                    return max(same, key=lambda f: f.size)
        return max(videos, key=lambda f: f.size)

    def _torrent_started(self, token, info, url, selected, error):
        if token != self.attempt:
            return
        if error:
            return self._fail(error)
        self.start(info | {"url": url, "torrent": True, "torrent_file": selected.path})

    def torrent_facts(self):
        """"5 people · 1.2 MB/s", about the torrent in use."""
        f = self.torrent_backend.facts if self.torrent_backend else {}
        if not f:
            return ""
        rate = f["rate"] / 1e6
        return f"{plural(f['peers'], 'peer')}  ·  {rate:.1f} MB/s" if f["done"] < 1 else "loaded completely"

    def arriving(self):
        """Does the torrent in use send at least something?"""
        return bool(self.torrent_backend and self.torrent_backend.facts.get("rate", 0) > 50_000)

    def struggling(self, seconds=25):
        """Has it been waiting that long without getting any better? More people, a higher speed or a fuller buffer than
        ever before in this wait are signs that it is on its way: then it is left in peace."""
        f = self.torrent_backend.facts if self.torrent_backend else {}
        info = (self.ctx.opening or {}).get("info") or self.ctx.streamed() or {}
        source, now = (info.get("ident"), info.get("source")), time.monotonic()
        signs = (f.get("rate", 0) / 1.1, f.get("peers", 0), self.ctx.control.buffering or 0)
        if self.best is None or self.best[0] != source:
            self.best = (source, signs, now)
        elif any(a > b for a, b in zip(signs, self.best[1])):
            self.best = (source, tuple(max(a, b) for a, b in zip((f.get("rate", 0), *signs[1:]), self.best[1])), now)
        return now - self.best[2] > seconds

    def kick(self):
        if (backend := self.torrent_backend) and not self.closed:
            self.submit(backend.kick, lambda *_: None, self.torrent_pool)

    def play_again(self, info):
        """The same source once more, from where it stopped."""
        info = {k: v for k, v in info.items() if k != "hunting"}
        self.switch_source(info, info["source"]) if info.get("sources") else self.start(info)

    def next_source(self, info):
        """The number of the best source not tried yet: the wanted picture size first (without a wish, the same one), then
        smaller ones, then the rest. The torrent that just failed is not taken again under another name."""
        sources, least, want = info.get("sources") or [], self.ctx.lib.get("stream_seeders"), self.ctx.lib.get("stream_quality")
        tried = info.get("tried", set()) | {info.get("source")}
        known = {quality.same(sources[n][1]) for n in tried if n is not None and 0 <= n < len(sources)}
        left = [n for n, (_, s) in enumerate(sources)
                if n not in tried and self._plays(s) and quality.shared(s, least) and quality.same(s) not in known]
        if not left:
            return None
        order = quality.ORDER
        here = order.index(want if want in order else quality.resolution(sources[info["source"]][1]))

        def rank(n):
            s = info["sources"][n][1]
            size = order.index(quality.resolution(s))
            return ((size - here) % len(order), not self._direct(s), -quality.seeders(s), n)
        return min(left, key=rank)

    def try_another(self, info):
        """One click is enough: while "hunting", a source that does not start is followed by the next one by itself."""
        n = self.next_source(info)
        if n is None:
            return self._fail("There is no other source to try" + (" with that many seeders." if self.ctx.lib.get("stream_seeders") else "."))
        self.switch_source(info | {"hunting": True, "tried": info.get("tried", set()) | {info.get("source")}}, n)

    def source_text(self, info):
        """"Source 3 of 14 · 1080p · 👤 12": shows that a click on Try another source did something."""
        sources, n = info.get("sources") or [], info.get("source", -1)
        if not 0 <= n < len(sources):
            return ""
        tried, least, stream = info.get("tried", set()) | {n}, self.ctx.lib.get("stream_seeders"), sources[n][1]
        every = {quality.same(s) for i, (_, s) in enumerate(sources) if i in tried or self._plays(s) and quality.shared(s, least)}
        seeds = quality.seeders(stream)
        return "  ·  ".join(x for x in (f"Source {len(tried)} of {max(len(every), len(tried))}", quality.resolution(stream).replace("Other", ""),
                                        f"👤 {seeds}" if seeds >= 0 else "") if x)

    @classmethod
    def _episode(cls, v):
        return {"id": v.get("id", ""), "label": cls._episode_label(v), "number": (v.get("season"), v.get("episode"))}

    @staticmethod
    def _episode_label(v):
        title = str(v.get("title") or v.get("name") or "Episode")
        if v.get("season") is not None and v.get("episode") is not None:
            return f"S{int(v['season']):02}E{int(v['episode']):02}  ·  {title}"
        return title

    def start(self, info):
        """Play it, and fetch its subtitles meanwhile; they appear in the player's menu when they arrive."""
        self.attempt += 1
        self.ctx.opening = None
        last = self.ctx.lib.get("stream_progress", {}).get(info.get("id"))
        if last and last["ident"] == info["ident"] and last["pos"] > 10:
            self.ctx.lib.save_position(info["url"], last["pos"], last["dur"], True)     # Control takes it up from here
        c, (_name, stream) = self.ctx.control, info["sources"][info["source"]] if info.get("sources") else ("", {})
        c.headers = {info["url"]: addons.headers_of(stream)}
        self.ctx.play_stream(info)
        self.submit(lambda: addons.subtitles(self.installed, info["kind"], info["ident"]),
                    lambda found, _: info.update(subtitles=found or []))

    def play_episode(self, info, index):
        """Another episode of the series that plays: its first source the player can open."""
        if not 0 <= index < len(info["episodes"]):
            return
        ident = info["episodes"][index]["id"]

        def found(rows, _):
            if token != self.attempt:
                return
            sources = [(a["name"], x) for a, x in rows or [] if self._plays(x)]
            if not sources:
                return self._fail("That episode has no source the player can open.")
            next_info = {k: v for k, v in info.items() if k not in ("next", "tried", "hunting")} | {"ident": ident, "index": index, "sources": sources}
            self.switch_source(next_info, self._choose(sources, self.ctx.lib.get("stream_quality")))

        self.ctx.note_progress()
        token = self._begin(f"{info['name']}  ·  {info['episodes'][index]['label']}", "Asking your add-ons for sources…")
        if (ready := info.get("next")) and ready[0] == ident:
            return found(ready[1], None)
        self.submit(lambda: self._sources(info["kind"], ident, info.get("embedded")), found)

    def _choose(self, sources, want):
        """Which of the (add-on, stream) sources plays without asking: the wanted size, a direct link before a torrent."""
        if not sources:
            return -1
        least = self.ctx.lib.get("stream_seeders")
        fit = quality.preferred([r for r in sources if quality.shared(r[1], least)] or sources, want)
        best = next((r for r in fit if self._direct(r[1])), fit[0])
        return sources.index(best)

    def switch_source(self, info, n):
        """Play source n of info["sources"]; the same title carries on where it was."""
        stream = info["sources"][n][1]
        url = self._direct(stream)
        next_info = {k: v for k, v in info.items() if k not in ("url", "torrent", "torrent_file")} | {"source": n, "subtitles": []}
        if url:
            self.start(next_info | {"url": url})
        else:
            self.open_torrent(stream, next_info)

    def close(self):
        self.closed = True
        for pool in (self.pool, self.art_pool, self.torrent_pool):
            pool.shutdown(wait=False, cancel_futures=True)
        with self.making:
            if self.torrent_backend:
                self.torrent_backend.close()

    def stop_torrent(self):
        if self.torrent_backend:
            self.torrent_backend.pause_current()
