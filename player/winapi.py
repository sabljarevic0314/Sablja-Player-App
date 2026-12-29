"""Windows: media keys, "Open with" registration, one running copy."""

import ctypes
import hashlib
import json
import os
import sys
import threading
import winreg
from ctypes import wintypes

from PySide6.QtCore import QObject, QPoint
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
        # No function here may hold on to the socket: the two would keep each other alive after the server has deleted it,
        # and the garbage collector crashes on such a pair.
        s = self.server.nextPendingConnection()
        s.readyRead.connect(self._ready)
        s.disconnected.connect(s.deleteLater)
        self._read(s)

    def _ready(self):
        self._read(self.sender())

    def _read(self, s):
        if s and s.canReadLine():
            try:
                paths = [str(p) for p in json.loads(bytes(s.readLine()).decode())]
            except (ValueError, TypeError):
                paths = []
            s.write(b"ok\n")
            s.flush()
            self.on_files(paths)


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


# ---- windows
def keep_on_top(hwnd, on):
    """By the system call: Qt would make the window anew, and the picture's window inside it with it."""
    user32.SetWindowPos(wintypes.HWND(hwnd), wintypes.HWND(-1 if on else -2), 0, 0, 0, 0, 0x0013)      # no move, no resize, no activation


class Frame:
    """The window draws its own title bar, and is an ordinary window to Windows all the same: snapping, resizing by the
    edges, shadow and animations stay. window has top (the title bar), with grips(pos)."""
    EDGE = 7

    def __init__(self, window):
        self.window, self.hwnd = window, int(window.winId())
        user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
        user32.SetWindowLongPtrW.argtypes = wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t
        self.dress()

    def dress(self):
        style = user32.GetWindowLongPtrW(wintypes.HWND(self.hwnd), -16)
        want = style | 0x00CF0000                       # caption, sizing border, system menu, minimise and maximise boxes
        if want != style:
            user32.SetWindowLongPtrW(self.hwnd, -16, want)
            user32.SetWindowPos(wintypes.HWND(self.hwnd), None, 0, 0, 0, 0, 0x0037)     # only: work out the frame again

    def handle(self, address):
        """The answer to a Windows message, or None to leave it to Qt."""
        msg = wintypes.MSG.from_address(address)
        if msg.message == 0x0083 and msg.wParam and not self.window.isFullScreen():     # WM_NCCALCSIZE: no frame of Windows' own
            if user32.IsZoomed(wintypes.HWND(self.hwnd)):               # a maximised window hangs over the screen's edges
                r = wintypes.RECT.from_address(msg.lParam)
                dpi = user32.GetDpiForWindow(wintypes.HWND(self.hwnd))
                over = [user32.GetSystemMetricsForDpi(n, dpi) + user32.GetSystemMetricsForDpi(92, dpi) for n in (32, 33)]
                r.left, r.right, r.top, r.bottom = r.left + over[0], r.right - over[0], r.top + over[1], r.bottom - over[1]
            return 0
        if msg.message == 0x0084 and not self.window.isFullScreen():                    # WM_NCHITTEST
            return self.place(ctypes.c_short(msg.lParam & 0xFFFF).value, ctypes.c_short(msg.lParam >> 16 & 0xFFFF).value)
        return None

    def place(self, x, y):
        r = wintypes.RECT()
        user32.GetWindowRect(wintypes.HWND(self.hwnd), ctypes.byref(r))
        ratio = self.window.devicePixelRatioF()
        edge = round(self.EDGE * ratio)
        if not user32.IsZoomed(wintypes.HWND(self.hwnd)):
            side = 1 if x < r.left + edge else 2 if x >= r.right - edge else 0
            if y < r.top + edge:
                return 12 + side                        # top, its left corner, its right corner
            if y >= r.bottom - edge:
                return 15 + side
            if side:
                return 9 + side
        c = wintypes.POINT(0, 0)
        user32.ClientToScreen(wintypes.HWND(self.hwnd), ctypes.byref(c))
        inside = QPoint(round((x - c.x) / ratio), round((y - c.y) / ratio))
        return 2 if self.window.top.isVisible() and self.window.top.grips(self.window.top.mapFrom(self.window, inside)) else None


def paint_frame(hwnd, caption, border, text):
    """The title bar in the app's own colours ("#rrggbb"). Windows 11; older ones ignore it."""
    try:
        dwm = ctypes.WinDLL("dwmapi")
        for what, color in ((35, caption), (34, border), (36, text)):
            value = wintypes.DWORD(int(color[5:7] + color[3:5] + color[1:3], 16))
            dwm.DwmSetWindowAttribute(wintypes.HWND(hwnd), what, ctypes.byref(value), 4)
    except OSError:
        pass
