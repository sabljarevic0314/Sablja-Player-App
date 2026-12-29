"""Looking for a newer version (once a day when allowed, or from Settings) and installing it."""

import os
import subprocess
import threading
import time
import webbrowser

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QMessageBox

from .. import __version__, updater


class Updates(QObject):
    said = Signal(str)                  # the line under Settings → Updates

    def __init__(self, ctx):
        super().__init__()
        self.ctx, self.busy, self.status, self.manual = ctx, False, "", False

    def say(self, text):
        self.status = text
        self.said.emit(text)
        if self.manual:                 # asked for from the top bar or Settings: shown wherever the user is
            self.ctx.toast(text)

    def _work(self, job, done):
        def run():
            try:
                result = job(), None
            except Exception as e:
                result = None, str(e)
            if not self.ctx.closed:
                self.ctx.bridge.post(done, *result)
        threading.Thread(target=run, daemon=True).start()

    def check(self, manual=False):
        if self.busy:
            return
        if not manual and (not self.ctx.lib.get("update_auto") or time.time() - self.ctx.lib.get("update_checked", 0) < 86400):
            return
        self.busy = True
        self.manual = manual
        if manual:
            self.say("Checking GitHub…")
        self._work(updater.latest, lambda info, error: self._found(manual, info, error))

    def _found(self, manual, info, error):
        self.busy = False
        if error or not info["tag"]:
            if manual:
                self.say(f"The check failed: {error or 'no release found'}")
            return
        self.ctx.lib.set("update_checked", time.time())
        tag = info["tag"]
        if not updater.newer(tag):
            if manual:
                self.say(f"You have the newest version ({__version__}).")
            return
        self.say(f"Version {tag.lstrip('v')} is available.")
        if manual or self.ctx.lib.get("update_skip", "") != tag:
            self._ask(info)

    def _ask(self, info):
        installs = updater.running_installed() and bool(info["asset"])
        box = QMessageBox(self.ctx)
        box.setWindowTitle("Update")
        box.setText(f"Version {info['tag'].lstrip('v')} is available. You have {__version__}.")
        box.setInformativeText("Your library, playlists and settings stay. The player closes while the installer runs."
                               if installs else "This copy was not installed with the setup program: get it from the release page.")
        if info["notes"]:
            box.setDetailedText(info["notes"])
        yes = box.addButton("Download and install" if installs else "Open release page", QMessageBox.ButtonRole.AcceptRole)
        box.addButton("Later", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() is not yes:
            self.ctx.lib.set("update_skip", info["tag"])
        elif installs:
            self.busy = True
            self.manual = True
            self.say("Downloading the update…")
            self._work(lambda: updater.download(info), self._downloaded)
        else:
            webbrowser.open(info["page"])

    def _downloaded(self, path, error):
        self.busy = False
        if error:
            self.say(f"The download failed: {error}")
            return
        # through cmd, so that the installer (which closes the player) is not the player's own child; without the reset
        # the new exe would look for Python in this run's folder
        subprocess.Popen(["cmd", "/c", "start", "", path], creationflags=subprocess.CREATE_NO_WINDOW,
                         env=os.environ | {"PYINSTALLER_RESET_ENVIRONMENT": "1"})
        self.ctx.close()
