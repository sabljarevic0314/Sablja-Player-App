"""Settings, keyboard shortcuts and what the app is made of."""

import os

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QCheckBox, QComboBox, QFileDialog, QGridLayout, QMessageBox, QScrollArea, QVBoxLayout, QWidget

from .. import __version__, winapi
from .core import button, label, plural, row, tool

SHORTCUTS = (("Space", "play / pause"), ("← →", "5 seconds back / forward (Shift: 1 minute)"), ("Ctrl + ← →", "previous / next"),
             ("Ctrl + ↑ ↓", "volume (also the wheel over a video)"), ("M", "mute"), ("F, F11, double click", "full screen"),
             ("Esc", "leave full screen"), ("S / R", "shuffle / repeat"), ("A", "next audio track"), ("C", "next subtitles"),
             ("G / H", "subtitles earlier / later"), ("J / K", "sound earlier / later"), ("[ ] and Backspace", "slower, faster, normal speed"),
             (", .", "one frame back / forward"), ("Ctrl + F", "search the music"), ("Ctrl + O", "open files"), ("Delete", "remove from the queue or playlist"))


class SettingsPage(QScrollArea):
    def __init__(self, ctx):
        super().__init__(objectName="page")
        self.ctx, self.lib = ctx, ctx.lib
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.build()

    def build(self):
        body = QWidget()
        self.lay = QVBoxLayout(body)
        self.lay.setContentsMargins(24, 18, 24, 24)
        self.lay.setSpacing(14)
        self.lay.addWidget(label("Settings", "title"))

        self.folders = self.card("Music folders", "The app only reads these folders. It never changes, moves or deletes your files.")
        self.folder_rows = QVBoxLayout()
        self.folders.addLayout(self.folder_rows)
        self.status = label("" if self.ctx.scanning else plural(self.lib.count()[0], "song"), muted=True)
        self.scan = button("Scan now", self.ctx.scan, icon_name="refresh")
        self.folders.addWidget(row(button("Add folder…", self.add_folder, icon_name="add"), self.scan, self.status, None))
        self.check(self.folders, "Look for new music when the app starts", "scan_on_start")
        self.show_folders()

        c = self.card("Playback")
        self.check(c, "Continue videos, and audio longer than 20 minutes, where they stopped", "resume")
        self.check(c, "Bring back the last queue when the app starts", "restore_queue")
        self.check(c, "Media keys work while another window is in front", "media_keys", self.ctx.media_keys)
        self.choice(c, "Even out loudness (ReplayGain)", "replaygain", (("no", "Off"), ("track", "By song"), ("album", "By album")))
        c.addWidget(row(button("Forget where files stopped", self.forget, icon_name="history"), None))

        c = self.card("Video")
        self.check(c, "Let the graphics card decode video", "hwdec", self.ctx.control.apply_settings)
        self.choice(c, "Subtitle size", "sub_size", ((75, "Small"), (100, "Normal"), (130, "Large"), (160, "Very large")))
        self.choice(c, "Older subtitle files are written in", "sub_codepage",
                    (("cp1250", "Latin (čćžšđ)"), ("cp1251", "Cyrillic"), ("cp1252", "Western European")))

        c = self.card("Look")
        self.choice(c, "Theme", "theme", (("Black", "Black"), ("White", "White")), self.ctx.set_theme)

        c = self.card("Windows", "Adds the app to Explorer's “Open with” for your user. To make it the default player, choose it "
                      "afterwards in Windows' default apps.")
        self.reg = label(muted=True)
        self.add = button("Add to “Open with”", self.register)
        self.take = button("Remove", self.unregister)
        c.addWidget(row(self.add, self.take, button("Windows default apps…", winapi.default_apps), self.reg, None))
        self.show_registered()

        c = self.card("Keyboard")
        grid = QGridLayout()
        grid.setHorizontalSpacing(24)
        for n, (key, what) in enumerate(SHORTCUTS):
            grid.addWidget(label(key), n, 0)
            grid.addWidget(label(what, muted=True), n, 1)
        grid.setColumnStretch(1, 1)
        c.addLayout(grid)

        e = self.ctx.engine
        c = self.card("About")
        c.addWidget(label(f"Sablja Player {__version__}. Works offline: no account, no tracking, no internet connection.", wrap=True))
        c.addWidget(label(f"Playback: {e.value('mpv-version', 'mpv')} (libmpv) with FFmpeg {e.value('ffmpeg-version', '')}, both LGPL 2.1 or later. "
                          "Window: Qt with PySide6, LGPL 3. Tags: Mutagen, GPL 2 or later.", muted=True, wrap=True))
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
        while self.folder_rows.count():
            self.folder_rows.takeAt(0).widget().deleteLater()
        for f in self.lib.get("folders"):
            missing = "" if os.path.isdir(f) else "not found right now"
            self.folder_rows.addWidget(row(label(f), label(missing, muted=True), None,
                                           tool("delete", f"Take {f} out of the library (the files stay)", lambda f=f: self.drop_folder(f), 16, True)))

    def add_folder(self):
        f = QFileDialog.getExistingDirectory(self.ctx, "Music folder")
        if f:
            f = os.path.normpath(f)
            have = self.lib.get("folders")
            if any(os.path.normcase(f) == os.path.normcase(x) or f.lower().startswith(x.lower().rstrip("\\") + "\\") for x in have):
                return self.ctx.toast("This folder is already in the library")
            self.lib.set("folders", [x for x in have if not x.lower().startswith(f.lower().rstrip("\\") + "\\")] + [f])
            self.show_folders()
            self.ctx.scan()

    def drop_folder(self, f):
        self.lib.set("folders", [x for x in self.lib.get("folders") if x != f])
        self.show_folders()
        self.ctx.scan()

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
