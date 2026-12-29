"""Settings, keyboard shortcuts and what the app is made of."""

import os
import webbrowser

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QCheckBox, QComboBox, QFileDialog, QMessageBox, QScrollArea, QVBoxLayout, QWidget

from .. import __version__, winapi
from ..media import inside
from ..control import FAMILIAR
from .core import button, label, plural, row
from .shortcuts import GROUPS, table

class SettingsPage(QScrollArea):
    def __init__(self, ctx):
        super().__init__(objectName="page")
        self.ctx, self.lib = ctx, ctx.lib
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.folder_rows = {}

    def showEvent(self, e):
        """Made when it is first opened: it has more widgets than all the rest, and each makes a change of theme slower."""
        if not self.folder_rows:
            self.build()
        super().showEvent(e)

    def say(self, text):
        """About the search for music."""
        if self.folder_rows:
            self.status.setText(text)

    def build(self):
        body = QWidget()
        self.lay = QVBoxLayout(body)
        self.lay.setContentsMargins(24, 18, 24, 24)
        self.lay.setSpacing(14)
        self.lay.addWidget(label("Settings", "title"))
        c = self.card("Support Sablja Player", "Free, with no ads and no tracking. If you enjoy it, you can buy its maker a coffee.")
        c.addWidget(row(button("Support on Ko-fi", lambda: webbrowser.open("https://ko-fi.com/sabljarevic"), icon_name="heart", primary=True), None))

        for key, title, text in (("folders", "Music folders", "The app only reads these folders. It never changes, moves or deletes your files."),
                                 ("video_folders", "Video folders", "Films and shows from here appear under Videos. Shows are recognised by "
                                  "names like “Show S01E02”. A poster.jpg next to a video is used as its picture.")):
            c = self.card(title, text)
            self.folder_rows[key] = QVBoxLayout()
            c.addLayout(self.folder_rows[key])
            add = button("Add folder…", lambda key=key: self.add_folder(key), icon_name="add")
            if key == "folders":
                self.status = label("" if self.ctx.scanning else plural(self.lib.count()[0], "song"), muted=True)
                c.addWidget(row(add, button("Scan now", self.ctx.scan, icon_name="refresh"), self.status, None))
                self.check(c, "Look for new music and videos when the app starts", "scan_on_start")
            else:
                c.addWidget(row(add, None))
        self.show_folders()

        c = self.card("Playback")
        self.check(c, "Continue videos, and audio longer than 20 minutes, where they stopped", "resume")
        self.check(c, "Bring back the last queue when the app starts", "restore_queue")
        self.check(c, "Media keys work while another window is in front", "media_keys", self.ctx.media_keys)
        self.choice(c, "Even out loudness (ReplayGain)", "replaygain", (("no", "Off"), ("track", "By song"), ("album", "By album")))
        c.addWidget(row(button("Forget where files stopped", self.forget, icon_name="history"), None))

        c = self.card("Video")
        self.check(c, "Let the graphics card decode video", "hwdec", self.ctx.control.apply_settings)
        names = [(name, name) for name in FAMILIAR]
        self.choice(c, "Sound: take this language when a video has it", "audio_lang", (("", "The video decides"), *names))
        self.choice(c, "Subtitles: take this language when a video has it", "sub_lang", (("", "The video decides"), *names))
        self.choice(c, "Subtitle size", "sub_size", ((75, "Small"), (100, "Normal"), (130, "Large"), (160, "Very large")))
        self.choice(c, "Older subtitle files are written in", "sub_codepage",
                    (("cp1250", "Latin (čćžšđ)"), ("cp1251", "Cyrillic"), ("cp1252", "Western European")))

        c = self.card("Streaming")
        self.choice(c, "Streamed torrents may keep on this PC", "torrent_cache_gb",
                    ((5, "5 GB"), (20, "20 GB"), (50, "50 GB"), (100, "100 GB"), (0, "No limit")), lambda: None)
        where = label(self.lib.get("download_folder") or "Asked at the first download", muted=True)
        self.ctx.saving.moved.connect(where.setText)
        c.addWidget(row(label("Downloads are saved in"), None, where, button("Change…", self.ctx.saving.choose)))

        c = self.card("Look")
        self.choice(c, "Theme", "theme", (("Black", "Neon night"), ("White", "Neon day")),
                    lambda: QTimer.singleShot(0, self.ctx, self.ctx.set_theme))        # not at once: it takes this very box away
        self.check(c, "Show pictures and a few words about artists (sends the artist's name to Deezer and Wikipedia)", "artist_info")

        c = self.card("Windows", "Adds the app to Explorer's “Open with” for your user. To make it the default player, choose it "
                      "afterwards in Windows' default apps.")
        self.reg = label(muted=True)
        self.add = button("Add to “Open with”", self.register)
        self.take = button("Remove", self.unregister)
        c.addWidget(row(self.add, self.take, button("Windows default apps…", winapi.default_apps), self.reg, None))
        self.show_registered()

        c = self.card("Keyboard")
        for name, rows in GROUPS:
            c.addWidget(label(name, "group"))
            c.addWidget(table(rows))

        c = self.card("Updates")
        self.check(c, "Look for a newer version once a day", "update_auto")
        u = self.ctx.updates
        said = label(u.status, muted=True, wrap=True)
        u.said.connect(said.setText)
        c.addWidget(row(button("Check now", lambda: u.check(True), icon_name="refresh"), None))
        c.addWidget(said)

        e = self.ctx.engine
        c = self.card("About")
        c.addWidget(label(f"Sablja Player {__version__}. The local library works offline. Streaming add-ons connect to their configured servers.", wrap=True))
        c.addWidget(label(f"Playback: {e.value('mpv-version', 'mpv')} (libmpv) with FFmpeg {e.value('ffmpeg-version', '')}, both LGPL 2.1 or later. "
                          "Window: Qt with PySide6, LGPL 3. Tags: TinyTag, MIT.", muted=True, wrap=True))
        self.lay.addStretch()
        self.setWidget(body)

    # ---- building blocks
    def card(self, title, text=None):
        w = QWidget(objectName="card")
        w.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        lay = QVBoxLayout(w)
        lay.setContentsMargins(18, 14, 18, 16)
        lay.setSpacing(10)
        lay.addWidget(label(title, "section"))
        if text:
            lay.addWidget(label(text, muted=True, wrap=True))
        self.lay.addWidget(w)
        return lay

    def check(self, lay, text, key, then=None):
        b = QCheckBox(text)
        b.setChecked(self.lib.get(key))
        b.toggled.connect(lambda on: (self.lib.set(key, on), then and then()))
        lay.addWidget(b)

    def choice(self, lay, text, key, options, then=None):
        b = QComboBox()
        b.setAccessibleName(text)
        for v, name in options:
            b.addItem(name, v)
        b.setCurrentIndex(max(0, b.findData(self.lib.get(key))))
        b.wheelEvent = lambda e: e.ignore()             # scrolling the page must not change settings
        b.activated.connect(lambda _: (self.lib.set(key, b.currentData()), (then or self.ctx.control.apply_settings)()))
        lay.addWidget(row(label(text), None, b))

    # ---- folders
    def show_folders(self):
        for key, rows in self.folder_rows.items():
            while rows.count():
                rows.takeAt(0).widget().deleteLater()
            for f in self.lib.get(key):
                missing = "" if os.path.isdir(f) else "not found right now"
                rows.addWidget(row(label(f), label(missing, muted=True), None,
                                   button("Remove", lambda key=key, f=f: self.set_folders(key, [x for x in self.lib.get(key) if x != f]),
                                          icon_name="delete")))

    def set_folders(self, key, folders):
        self.lib.set(key, folders)
        self.show_folders()
        self.ctx.scan()

    def add_folder(self, key):
        f = QFileDialog.getExistingDirectory(self.ctx, "Music folder" if key == "folders" else "Video folder")
        if f:
            f = os.path.normpath(f)
            have = self.lib.get(key)
            if any(inside(os.path.join(f, "x"), [x]) for x in have):
                return self.ctx.toast("This folder is already in the library")
            self.set_folders(key, [x for x in have if not inside(x, [f])] + [f])

    def forget(self):
        if QMessageBox.question(self.ctx, "Forget where files stopped", "Clear the list of videos and every remembered position?") \
                == QMessageBox.StandardButton.Yes:
            self.lib.forget()

    # ---- "Open with"
    def show_registered(self):
        now, me = winapi.registered(), winapi.exe()
        self.add.setEnabled(bool(me))
        self.take.setVisible(bool(now))
        self.reg.setText("Only in the built app" if not me else "" if not now else
                         "Added" if me.lower() in now.lower() else "Points to another copy of the app: add again to use this one")

    def register(self):
        winapi.register(winapi.exe())
        self.show_registered()

    def unregister(self):
        winapi.unregister()
        self.show_registered()
