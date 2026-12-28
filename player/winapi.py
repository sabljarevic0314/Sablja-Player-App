"""Windows: media keys, "Open with" registration, one running copy."""

import ctypes
import hashlib
import json
import os
import sys
import threading
import winreg
from ctypes import wintypes

from PySide6.QtCore import QObject
from PySide6.QtNetwork import QLocalServer, QLocalSocket

from .config import APP_ID, APP_NAME, DATA
from .media import AUDIO, PLAYLISTS, VIDEO

user32, kernel32 = ctypes.WinDLL("user32"), ctypes.WinDLL("kernel32")
KEYS = {0xB3: "toggle", 0xB0: "next", 0xB1: "prev", 0xB2: "stop"}


class MediaKeys:
    """The keyboard's media keys, also while another window is in front. A key another program already took stays with it."""
    WM_HOTKEY, WM_QUIT = 0x0312, 0x0012

    def __init__(self, bridge, handler):
        self.bridge, self.handler, self.thread, self.tid = bridge, handler, None, 0

    def start(self):
        if not self.thread:
            up = threading.Event()
            self.thread = threading.Thread(target=self._run, args=(up,), daemon=True)
            self.thread.start()
            up.wait(2)

    def _run(self, up):
        self.tid = kernel32.GetCurrentThreadId()
        msg = wintypes.MSG()
        user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)       # makes the thread's message queue
        taken = [vk for vk in KEYS if user32.RegisterHotKey(None, vk, 0x4000, vk)]
        up.set()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == self.WM_HOTKEY and msg.wParam in KEYS:
                self.bridge.post(self.handler, KEYS[msg.wParam])
        for vk in taken:
            user32.UnregisterHotKey(None, vk)

    def stop(self):
        if self.thread:
            user32.PostThreadMessageW(self.tid, self.WM_QUIT, 0, 0)
            self.thread.join(2)
            self.thread = None


class Single(QObject):
    """One running copy: a second start hands its files to the first through a named pipe (local, not the network)."""

    def __init__(self, on_files):
        super().__init__()
        self.name = f"{APP_ID}-{hashlib.sha1(str(DATA).lower().encode()).hexdigest()[:12]}"
        self.on_files, self.server = on_files, None

    def hand_over(self, paths):
        """True when another copy is running and took the files."""
        s = QLocalSocket()
        s.connectToServer(self.name)
        if not s.waitForConnected(300):
            return False
        user32.AllowSetForegroundWindow(-1)
        s.write(json.dumps(paths).encode() + b"\n")
        ok = s.waitForBytesWritten(2000)
        s.waitForReadyRead(2000)
        s.disconnectFromServer()
        return ok

    def listen(self):
        self.server = QLocalServer(self)
        self.server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        self.server.newConnection.connect(self._new)
        return self.server.listen(self.name)

    def _new(self):
        s = self.server.nextPendingConnection()

        def read():
            if s.canReadLine():
                try:
                    paths = [str(p) for p in json.loads(bytes(s.readLine()).decode())]
                except (ValueError, TypeError):
                    paths = []
                s.write(b"ok\n")
                s.flush()
                self.on_files(paths)
        s.readyRead.connect(read)
        s.disconnected.connect(s.deleteLater)
        read()


# ---- "Open with"
PROGID = f"{APP_ID}.media"
CLASSES, CAPS = r"Software\Classes", rf"Software\{APP_ID}\Capabilities"


def exe():
    """The built program; None when run from source, where there is nothing to register."""
    return sys.executable if getattr(sys, "frozen", False) else None


def _write(key, values):
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key) as k:
        for name, v in values.items():
            winreg.SetValueEx(k, name, 0, winreg.REG_SZ, v)


def _delete_tree(key):
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key, 0, winreg.KEY_ALL_ACCESS) as k:
            while True:
                try:
                    sub = winreg.EnumKey(k, 0)
                except OSError:
                    break
                _delete_tree(rf"{key}\{sub}")
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, key)
    except FileNotFoundError:
        pass


def _delete_value(key, name):
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key, 0, winreg.KEY_SET_VALUE) as k:
            winreg.DeleteValue(k, name)
    except FileNotFoundError:
        pass


def register(program):
    """Offer the app in Explorer's "Open with" and in Windows' default apps. For this user only; changes no default."""
    types = sorted(AUDIO | VIDEO | PLAYLISTS)
    _write(rf"{CLASSES}\{PROGID}", {"": f"{APP_NAME} media file"})
    _write(rf"{CLASSES}\{PROGID}\DefaultIcon", {"": f'"{program}",0'})
    _write(rf"{CLASSES}\{PROGID}\shell\open\command", {"": f'"{program}" "%1"'})
    _write(CAPS, {"ApplicationName": APP_NAME, "ApplicationDescription": "Plays music and video, offline"})
    _write(rf"{CAPS}\FileAssociations", {t: PROGID for t in types})
    _write(r"Software\RegisteredApplications", {APP_NAME: CAPS})
    for t in types:
        _write(rf"{CLASSES}\{t}\OpenWithProgids", {PROGID: ""})
    _tell_explorer()


def unregister():
    """Take back exactly what register wrote."""
    for t in AUDIO | VIDEO | PLAYLISTS:
        _delete_value(rf"{CLASSES}\{t}\OpenWithProgids", PROGID)
    _delete_value(r"Software\RegisteredApplications", APP_NAME)
    _delete_tree(rf"Software\{APP_ID}")
    _delete_tree(rf"{CLASSES}\{PROGID}")
    _tell_explorer()


def registered():
    try:
        return winreg.QueryValue(winreg.HKEY_CURRENT_USER, rf"{CLASSES}\{PROGID}\shell\open\command")
    except OSError:
        return None


def _tell_explorer():
    ctypes.WinDLL("shell32").SHChangeNotify(0x08000000, 0, None, None)


def default_apps():
    os.startfile("ms-settings:defaultapps")
