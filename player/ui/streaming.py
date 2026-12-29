"""Streaming from Stremio-compatible add-ons: Movies, Series and Anime as poster walls, a page per title, the add-ons."""

from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlsplit

from PySide6.QtCore import QAbstractListModel, QModelIndex, QRect, QSize, Qt
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPixmap
from PySide6.QtWidgets import (QButtonGroup, QComboBox, QInputDialog, QLabel, QLineEdit, QListView, QListWidget, QListWidgetItem,
                               QMessageBox, QPushButton, QStackedWidget, QStyle, QStyledItemDelegate, QVBoxLayout, QHBoxLayout,
                               QWidget)

from .. import addons
from .core import button, label, row, tool
from .theme import P, icon
from .videos import TilePainter

ROLE = Qt.ItemDataRole.UserRole
SECTIONS = (("movie", "Movies"), ("series", "Series"), ("anime", "Anime"), ("addons", "Add-ons"))
CINEMETA = "https://v3-cinemeta.strem.io/manifest.json"
KITSU = "https://anime-kitsu.strem.fun/manifest.json"
OPENSUBS = "https://opensubtitles-v3.strem.io/manifest.json"
PRESETS = (
    ("com.linvo.cinemeta", "Cinemeta", "Movies and Series: posters, descriptions, episode lists", CINEMETA),
    ("community.anime.kitsu", "Anime Kitsu", "The Anime section", KITSU),
    ("com.stremio.torrentio.addon", "Torrentio", "Lists sources for a title. They are torrents, which this player cannot play yet",
     "https://torrentio.strem.fun/manifest.json"),
    ("org.stremio.opensubtitlesv3", "OpenSubtitles", "Subtitles for what you stream, in the player's subtitle menu", OPENSUBS),
)


def extras(catalog):
    return {e.get("name"): e for e in catalog.get("extra") or [] if isinstance(e, dict)}


def required(catalog):
    return {n for n, e in extras(catalog).items() if e.get("isRequired")} | set(catalog.get("extraRequired") or [])


class Posters(QAbstractListModel):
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
        meta = self.rows[i.row()]
        if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.ToolTipRole, Qt.ItemDataRole.AccessibleTextRole):
            return str(meta.get("name", "Untitled"))
        if role == ROLE:
            return meta


class PosterPainter(QStyledItemDelegate):
    W, H, PAD = 150, 222, 10

    def __init__(self, page):
        super().__init__()
        self.page = page

    def sizeHint(self, *_):
        return QSize(self.W + 2 * self.PAD, self.H + 2 * self.PAD + 44)

    def paint(self, p, opt, i):
        meta = i.data(ROLE)
        p.save()
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        on, over = opt.state & QStyle.StateFlag.State_Selected, opt.state & QStyle.StateFlag.State_MouseOver
        if on or over:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(P["select" if on else "card"]))
            p.drawRoundedRect(opt.rect.adjusted(2, 2, -2, -2), 14, 14)
        box = QRect(opt.rect.x() + self.PAD, opt.rect.y() + self.PAD, self.W, self.H)
        TilePainter._picture(p, box, self.page.picture(meta.get("poster")), 0)
        bold = QFont(opt.font)
        bold.setWeight(QFont.Weight.DemiBold)
        rating = meta.get("imdbRating")
        second = "  ·  ".join(str(x) for x in (meta.get("releaseInfo"), f"★ {rating}" if rating else None) if x)
        for text, font, color, y in ((str(meta.get("name", "Untitled")), bold, "text", 6), (second, opt.font, "muted", 25)):
            p.setFont(font)
            p.setPen(QColor(P[color]))
            line = QRect(box.x() + 2, box.bottom() + y, self.W - 4, 20)
            p.drawText(line, Qt.AlignmentFlag.AlignVCenter, p.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, line.width()))
        p.restore()


class StreamingPage(QWidget):
    def __init__(self, ctx):
        super().__init__(objectName="page")
        self.ctx = ctx
        self.closed = self.loaded = self.loading = False
        self.pool = ThreadPoolExecutor(5, thread_name_prefix="stremio-addon")
        self.art_pool = ThreadPoolExecutor(6, thread_name_prefix="stremio-poster")     # posters never hold up the lists
        self.art, self.asked = {}, set()
        self.installed, self.unreachable = [], []
        self.section, self.meta, self.videos, self.stream_rows = "movie", None, [], []
        self.browse_token = self.stream_token = 0
        self.ident = ""

        self.tabs, group = {}, QButtonGroup(self)
        for key, name in SECTIONS:
            b = QPushButton(name, checkable=True, objectName="tab", cursor=Qt.CursorShape.PointingHandCursor)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.clicked.connect(lambda _=0, k=key: self.go(k))
            group.addButton(b)
            self.tabs[key] = b
        self.search = QLineEdit(placeholderText="Search (press Enter)", clearButtonEnabled=True, maximumWidth=320, minimumWidth=200)
        self.search.addAction(icon("search", 16, P["muted"]), QLineEdit.ActionPosition.LeadingPosition)
        self.search.returnPressed.connect(self.browse)
        self.search.textChanged.connect(lambda t: t or self.browse())

        self.catalog, self.genre = QComboBox(), QComboBox()
        self.catalog.activated.connect(lambda _: (self._fill_genres(), self.search.clear(), self.browse()))
        self.genre.activated.connect(lambda _: (self.search.clear(), self.browse()))
        self.status = label(muted=True)
        self.filters = row(self.catalog, self.genre, self.status, None, spacing=10)

        self.grid = QListView(viewMode=QListView.ViewMode.IconMode, resizeMode=QListView.ResizeMode.Adjust, uniformItemSizes=True,
                              movement=QListView.Movement.Static, verticalScrollMode=QListView.ScrollMode.ScrollPerPixel,
                              mouseTracking=True, cursor=Qt.CursorShape.PointingHandCursor)
        self.posters = Posters()
        self.grid.setModel(self.posters)
        self.painter = PosterPainter(self)
        self.grid.setItemDelegate(self.painter)
        self.grid.clicked.connect(lambda i: self.open(self.posters.rows[i.row()]))
        self.grid.activated.connect(lambda i: self.open(self.posters.rows[i.row()]))

        self.stack = QStackedWidget()
        for w in (self.grid, self._message_view(), self._detail_view(), self._addons_view()):
            self.stack.addWidget(w)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 18, 12, 0)
        lay.setSpacing(10)
        lay.addWidget(row(*self.tabs.values(), None, self.search, spacing=4))
        lay.addWidget(self.filters)
        lay.addWidget(self.stack, 1)
        self.go("movie")

    # ---- building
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
        self.back = tool("back", "Back (Alt+Left)", self.go_back, flat=True)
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
        self.streams = QListWidget(objectName="names", wordWrap=True, horizontalScrollBarPolicy=Qt.ScrollBarPolicy.ScrollBarAlwaysOff,
                                   verticalScrollMode=QListView.ScrollMode.ScrollPerPixel)
        self.streams.itemActivated.connect(self.play_stream)
        self.streams.itemClicked.connect(self.play_stream)
        self.stream_status = label(muted=True, wrap=True)

        self.episode_box, self.source_box = QWidget(), QWidget()
        for box, widgets in ((self.episode_box, (row(label("Episodes", "section"), None, self.season), self.episodes)),
                             (self.source_box, (label("Sources", "section"), self.stream_status, self.streams))):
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
        lay.addWidget(row(self.back, label("Back", muted=True), None))
        lay.addLayout(body, 1)
        return self.detail

    def _addons_view(self):
        self.addons_page = QWidget()
        lay = QVBoxLayout(self.addons_page)
        lay.setContentsMargins(0, 0, 12, 16)
        lay.setSpacing(10)
        self.preset_buttons = {}

        def box(*widgets):
            card = QWidget(objectName="card")
            card.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
            line = QHBoxLayout(card)
            line.setContentsMargins(16, 12, 16, 12)
            text = QVBoxLayout()
            text.addWidget(widgets[0])
            text.addWidget(widgets[1])
            line.addLayout(text, 1)
            line.addWidget(widgets[2])
            return card

        for ident, name, hint, url in PRESETS:
            b = button("Install", lambda url=url: self.install(url), primary=True)
            self.preset_buttons[ident] = b
            lay.addWidget(box(label(name, "section"), label(hint, muted=True, wrap=True), b))
        self.add_url = button("Add by link…", self.add_addon, icon_name="add")
        self.addon_status = label(muted=True, wrap=True)
        lay.addWidget(row(label("Installed", "section"), None, self.add_url))
        lay.addWidget(self.addon_status)
        self.addon_list = QListWidget(objectName="names")
        lay.addWidget(self.addon_list, 1)
        self.remove_button = button("Remove selected", self.remove_selected, icon_name="delete")
        lay.addWidget(row(self.remove_button, None))
        return self.addons_page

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
        if url and url not in self.art and url not in self.asked and not self.closed:
            self.asked.add(url)
            self.submit(lambda: QImage.fromData(addons.fetch_bytes(url)), lambda image, _: self._picture_done(url, image), self.art_pool)
        return self.art.get(url)

    def _picture_done(self, url, image):
        self.art[url] = None if image is None or image.isNull() else QPixmap.fromImage(image).scaled(
            400, 592, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        self.grid.viewport().update()
        if self.meta and self.meta.get("poster") == url:
            self._show_poster()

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
        self.unreachable = [u for m, u in result or [] if not m]
        self.addon_list.clear()
        for a in self.installed:
            item = QListWidgetItem(f"{a['name']}   v{a['version']}\n{a['url']}")
            item.setData(ROLE, a["url"])
            self.addon_list.addItem(item)
        for url in self.unreachable:
            item = QListWidgetItem(f"Could not be reached\n{url}")
            item.setData(ROLE, url)
            self.addon_list.addItem(item)
        have = {a["id"] for a in self.installed}
        for ident, b in self.preset_buttons.items():
            b.setText("Installed ✓" if ident in have else "Install")
            b.setEnabled(ident not in have)
        self.remove_button.setVisible(self.addon_list.count() > 0)
        self.addon_status.setText(error or ("" if self.addon_list.count() else "Nothing installed yet."))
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
        self.reload()

    def add_addon(self):
        url, ok = QInputDialog.getText(self, "Add an add-on", "Paste the add-on's link (manifest, configure page or stremio://)")
        if ok and url.strip():
            self.install(url.strip())

    def remove_selected(self):
        item = self.addon_list.currentItem()
        if not item:
            self.addon_status.setText("Select an add-on in the list first.")
            return
        gone = item.data(ROLE)
        if QMessageBox.question(self, "Remove add-on", f"Remove this add-on?\n{gone}") != QMessageBox.StandardButton.Yes:
            return

        def same(url):
            try:
                return url == gone or addons.manifest_url(url) == gone
            except addons.AddonError:
                return False

        self.ctx.lib.set("addon_urls", [u for u in self.ctx.lib.get("addon_urls", []) if not same(u)])
        self.reload()

    # ---- the sections
    def go(self, section):
        self.section, self.meta = section, None
        self.tabs[section].setChecked(True)
        browsing = section != "addons"
        self.search.setVisible(browsing)
        self.search.blockSignals(True)
        self.search.clear()
        self.search.blockSignals(False)
        self.catalog.clear()
        if not browsing:
            self.filters.hide()
            self.stack.setCurrentWidget(self.addons_page)
            return
        for addon, cat in addons.catalogs(self.installed):
            if cat["type"] == section and required(cat) <= {"genre"}:
                self.catalog.addItem(str(cat.get("name") or cat["id"]), (addon, cat))
        self._fill_genres()
        self.browse()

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
        self.browse_token += 1
        token, section, term = self.browse_token, self.section, self.search.text().strip()
        self.meta = None
        self.filters.setVisible(True)
        data = self.catalog.currentData()
        if not self.loaded:
            return self._say("Loading add-ons…")
        if term:        # every catalog of this section that can search, also the ones that are for searching only
            jobs = [(a, c, {"search": term}) for a, c in addons.catalogs(self.installed)
                    if c["type"] == section and "search" in extras(c) and required(c) <= {"search"}]
        else:
            genre = self.genre.currentData()
            jobs = [(*data, {"genre": genre} if genre else None)] if data else []
        if not jobs:
            name = dict(SECTIONS)[section]
            preset = "Anime Kitsu" if section == "anime" else "Cinemeta"
            return self._say(f"The {name} section needs an add-on with a catalog, for example {preset}.", setup=True)

        def load():
            found, errors = {}, []
            for addon, cat, extra in jobs:
                try:
                    for m in addons.request(addon, "catalog", cat["type"], cat["id"], extra).get("metas") or []:
                        found.setdefault(m.get("id"), m)
                except addons.AddonError as e:
                    errors.append(str(e))
            if errors and not found:
                raise addons.AddonError(errors[0])
            return list(found.values())

        self.status.setText("Loading…")
        self.posters.show([])
        self.stack.setCurrentWidget(self.grid)
        self.submit(load, lambda metas, error: self._browse_done(token, term, metas, error))

    def _browse_done(self, token, term, metas, error):
        if token != self.browse_token or self.meta or self.section == "addons":
            return
        if error:
            self.status.setText("")
            return self._say(f"The list could not be loaded. {error}")
        self.posters.show(metas)
        self.grid.scrollToTop()
        self.status.setText(f"{len(metas):,} {'found' if term else 'titles'}")
        if not metas:
            self._say(f"Nothing found for “{term}”." if term else "This catalog is empty.")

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
        self.stack.setCurrentWidget(self.detail)
        kind, ident = meta.get("type") or "movie", meta.get("id", "")
        self.submit(lambda: addons.details(self.installed, kind, ident), lambda found, _: self._details_done(meta, found))

    def go_back(self):
        if self.meta:
            self.meta = None
            self.stream_token += 1
            self.search.show()
            self.filters.setVisible(True)
            self.stack.setCurrentWidget(self.grid)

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
        self.videos = sorted((found or {}).get("videos") or [], key=lambda v: (v.get("season") or 10_000, v.get("episode") or 0))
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
        self.stream_status.setText("Looking for sources…")
        self.submit(lambda: addons.streams(self.installed, kind, ident), lambda found, error: self._streams_done(token, found, error))

    def _streams_done(self, token, found, error):
        if token != self.stream_token:
            return
        self.stream_rows = found or []
        self.streams.clear()
        playable = 0
        for addon, stream in self.stream_rows:
            url = self._direct(stream)
            playable += bool(url)
            head = " ".join(str(stream.get("name") or addon["name"]).split())
            text = str(stream.get("title") or stream.get("description") or (stream.get("behaviorHints") or {}).get("filename") or "")
            item = QListWidgetItem(f"{head}   ·   {'Plays here' if url else 'Cannot play yet'}\n{text.strip()[:160]}")
            if not url:
                item.setForeground(QColor(P["muted"]))
            self.streams.addItem(item)
        self.streams.setVisible(bool(self.stream_rows))
        n = len(self.stream_rows)
        if error:
            self.stream_status.setText(f"The lookup failed. {error}")
        elif not n:
            self.stream_status.setText("No sources. Install an add-on that provides them on the Add-ons tab.")
        else:
            self.stream_status.setText(f"{n} found, {playable} can play here." +
                                       ("" if playable else " These are torrents or links to other sites."))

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

    def play_stream(self, item):
        i = self.streams.row(item)
        if not 0 <= i < len(self.stream_rows):
            return
        url = self._direct(self.stream_rows[i][1])
        if not url:
            return self.ctx.toast("This source is a torrent or another site. The player cannot play it yet.")
        episodes = [{"id": v.get("id", ""), "label": self._episode_label(v)} for v in self.videos]
        index = next((n for n, e in enumerate(episodes) if e["id"] == self.ident), -1)
        self.start({"url": url, "name": str(self.meta.get("name", "Untitled")), "kind": self.meta.get("type") or "movie",
                    "ident": self.ident, "episodes": episodes, "index": index, "subtitles": []})

    @staticmethod
    def _episode_label(v):
        title = str(v.get("title") or v.get("name") or "Episode")
        if v.get("season") is not None and v.get("episode") is not None:
            return f"S{int(v['season']):02}E{int(v['episode']):02}  ·  {title}"
        return title

    def start(self, info):
        """Play it, and fetch its subtitles meanwhile; they appear in the player's menu when they arrive."""
        self.ctx.play_stream(info)
        self.submit(lambda: addons.subtitles(self.installed, info["kind"], info["ident"]),
                    lambda found, _: info.update(subtitles=found or []))

    def play_episode(self, info, index):
        """Another episode of the series that plays: its first source the player can open."""
        if not 0 <= index < len(info["episodes"]):
            return
        ident = info["episodes"][index]["id"]

        def found(rows, _):
            url = next((u for _a, x in rows or [] if (u := self._direct(x))), None)
            if not url:
                return self.ctx.toast("That episode has no source the player can open")
            self.start(info | {"url": url, "ident": ident, "index": index, "subtitles": []})

        self.ctx.toast("Looking for the episode…")
        self.submit(lambda: addons.streams(self.installed, info["kind"], ident), found)

    def close(self):
        self.closed = True
        for pool in (self.pool, self.art_pool):
            pool.shutdown(wait=False, cancel_futures=True)
