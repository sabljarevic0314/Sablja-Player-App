"""The real window, off screen."""

import shutil
import subprocess
import sys
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QMimeData, QPointF, Qt, QUrl
from PySide6.QtGui import QDropEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from conftest import CLIPS, wait
from player import winapi
from player.library import Library

K, MOD = Qt.Key, Qt.KeyboardModifier


@pytest.fixture
def music(tmp_path):
    for n in ("Pop/Ana/1 - Prva.mp3", "Pop/Ana/2 - Druga.mp3", "Rock/Bob/Song.mp3"):
        f = tmp_path / "Music" / n
        f.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(CLIPS / "tone.mp3", f)
    return tmp_path / "Music"


@pytest.fixture
def win(app, tmp_path, music):
    from player.ui import theme
    from player.ui.window import Window
    lib = Library(tmp_path / "ui.db")
    lib.set("folders", [str(music)])
    lib.set("media_keys", False)
    theme.apply(app, "Black")
    w = Window(lib, vo="null", ao="null", gpu_context="auto")
    w.show()
    w.activateWindow()
    assert wait(lambda: lib.count()[0] == 3 and not w.scanning)
    yield w
    w.close()


def press(w, key, mod=MOD.NoModifier):
    QTest.keyClick(w.windowHandle(), key, mod)


def titles(table):
    return [table.rows.data(table.rows.index(n, 1)) for n in range(table.rows.rowCount())]


def drop(w, *paths):
    data = QMimeData()
    data.setUrls([QUrl.fromLocalFile(str(p)) for p in paths])
    w.dropEvent(QDropEvent(QPointF(300, 300), Qt.DropAction.CopyAction, data, Qt.MouseButton.LeftButton, MOD.NoModifier))


def test_browse_and_play(win):
    m = win.pages["music"]
    assert titles(m.list) == ["Pop", "Rock"]
    m._open_row(0)
    m._open_row(0)
    assert titles(m.list) == ["Prva", "Druga"]
    m._open_row(1)
    assert wait(lambda: win.control.active and win.control.time > 0.1)
    assert win.control.path.endswith("2 - Druga.mp3") and len(win.control.queue.items) == 2 and "Druga" in win.windowTitle()
    assert wait(lambda: win.bar.title.full == "Druga" and win.bar.seek.maximum() > 1500)
    m.go_back()
    m.go_back()
    assert titles(m.list) == ["Pop", "Rock"] and not m.back.isVisible()
    m.search.setText("prva")
    assert wait(lambda: titles(m.list) == ["Prva"])
    m.search.clear()
    assert wait(lambda: titles(m.list) == ["Pop", "Rock"])
    for tab in ("artists", "albums", "songs"):
        m.tab(tab)
        assert len(m.all_paths()) == 3


def test_keys(win, clip):
    c = win.control
    win.open_paths([clip("clip.mkv"), clip("tone.mp3")], add=False)
    c.play_uid(c.queue.items[0].uid)
    assert wait(lambda: c.video and c.time > 0.1)
    assert win.stack.currentWidget() is win.pages["playing"]
    press(win, K.Key_Space)
    assert wait(lambda: c.paused)
    press(win, K.Key_Right)
    assert wait(lambda: 5 < (c.engine.value("time-pos") or 0) < 6.5)
    press(win, K.Key_A)
    assert wait(lambda: c.aid == 2)
    press(win, K.Key_H)
    assert c.engine.value("sub-delay") == pytest.approx(0.1)
    press(win, K.Key_S)
    press(win, K.Key_R)
    assert c.queue.shuffle and c.queue.repeat == "all"
    v = c.volume
    press(win, K.Key_Down, MOD.ControlModifier)
    assert c.volume == v - 5
    press(win, K.Key_F)
    assert win.isFullScreen()
    press(win, K.Key_Escape)
    assert not win.isFullScreen() and win.bar.isVisible() and win.nav.isVisible()
    press(win, K.Key_F, MOD.ControlModifier)
    s = win.pages["music"].search
    assert QApplication.focusWidget() is s
    for k in (K.Key_M, K.Key_S, K.Key_Space, K.Key_A):              # typing is typing
        press(win, k)
    assert s.text().lower() == "ms a" and not c.muted and c.queue.shuffle


def test_full_screen_bar_hides(win, clip, monkeypatch):
    win.open_paths([clip("clip.mkv")], add=False)
    assert wait(lambda: win.control.video)
    win.toggle_full()
    win._mouse_moved()
    assert win.bar.isVisible() and win.engine.value("sub-pos") < 100
    monkeypatch.setattr("player.ui.window.QCursor", SimpleNamespace(pos=lambda: win.root.mapToGlobal(win.root.rect().topLeft())))
    win._hide_bar()
    assert not win.bar.isVisible() and win.engine.value("sub-pos") == 100
    win.control.stop()
    assert wait(lambda: not win.isFullScreen(), 2) and win.bar.isVisible()


def test_drop(win, clip, music):
    c = win.control
    drop(win, music / "Pop")
    assert wait(lambda: len(c.queue.items) == 2 and c.active)
    win.go("queue")
    drop(win, clip("tone.wav"))
    assert wait(lambda: len(c.queue.items) == 3)
    win.go("music")
    win.last_open = 0
    drop(win, clip("clip.mkv"))
    assert wait(lambda: len(c.queue.items) == 1 and len(c.tracks_of("sub")) == 2)
    drop(win, clip("clip.sr.srt"))
    assert wait(lambda: c.sid) and len(c.queue.items) == 1
    pid = win.lib.new_playlist("Mine")
    win.playlists_changed(pid)
    win.go("playlists")
    drop(win, music)
    assert wait(lambda: len(win.lib.playlist(pid)) == 3) and len(c.queue.items) == 1


def test_queue_page(win, music):
    c, q = win.control, win.pages["queue"]
    c.play_paths([str(p) for p in sorted(music.rglob("*.mp3"))])
    win.go("queue")
    assert titles(q.list) == ["Prva", "Druga", "Song"]
    q.list.reorder.emit([2], 0)
    assert titles(q.list) == ["Song", "Prva", "Druga"]
    q.list.selectRow(0)
    QTest.keyClick(q.list, K.Key_Delete)
    assert titles(q.list) == ["Prva", "Druga"] and len(list(music.rglob("*.mp3"))) == 3      # the file itself stays
    q.clear.click()
    assert not c.active and q.empty.isVisible()


def test_playlist_page(win, music):
    p = win.pages["playlists"]
    paths = [str(x) for x in sorted(music.rglob("*.mp3"))]
    win.playlists_changed(win.lib.new_playlist("Mine", paths))
    p._reorder([0], 3)
    assert titles(p.list) == ["Druga", "Song", "Prva"]
    p._delete_rows([1])
    assert titles(p.list) == ["Druga", "Prva"]


def test_theme_change_while_playing(win, clip):
    win.open_paths([clip("clip.mkv")], add=False)
    assert wait(lambda: win.control.video)
    win.lib.set("theme", "White")
    win.set_theme()
    t = win.control.time
    assert wait(lambda: win.control.time > t + 0.2) and win.bar.isVisible()
    win.go("music")
    assert titles(win.pages["music"].list) == ["Pop", "Rock"]


def test_second_start_hands_over(app, clip):
    got = []
    a = winapi.Single(got.append)
    assert not a.hand_over(["x"]) and a.listen()
    code = ("import sys; sys.path.insert(0, '.'); from PySide6.QtCore import QCoreApplication; q = QCoreApplication([]); "
            "from player.winapi import Single; print(Single(None).hand_over(sys.argv[1:]))")
    p = subprocess.Popen([sys.executable, "-c", code, clip("tone.mp3")], stdout=subprocess.PIPE, text=True, cwd=CLIPS.parent.parent)
    assert wait(lambda: got, 10) and got == [[clip("tone.mp3")]]
    assert p.communicate(timeout=10)[0].strip() == "True"
    a.server.close()


class FakeRegistry:
    """Just enough of winreg, in memory: the tests must not touch the real registry."""
    HKEY_CURRENT_USER, REG_SZ, KEY_ALL_ACCESS, KEY_SET_VALUE = "HKCU", 1, 0, 0

    def __init__(self):
        self.keys = {}

    class Key(str):
        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

    def CreateKey(self, _root, key):
        parts = key.split("\\")
        for n in range(1, len(parts) + 1):
            self.keys.setdefault("\\".join(parts[:n]), {})
        return self.Key(key)

    def OpenKey(self, _root, key, *_):
        if key not in self.keys:
            raise FileNotFoundError(key)
        return self.Key(key)

    def SetValueEx(self, k, name, _res, _kind, value):
        self.keys[k][name] = value

    def DeleteValue(self, k, name):
        if name not in self.keys[k]:
            raise FileNotFoundError(name)
        del self.keys[k][name]

    def EnumKey(self, k, n):
        subs = [x for x in self.keys if x.startswith(k + "\\") and "\\" not in x[len(k) + 1:]]
        if n >= len(subs):
            raise OSError
        return subs[n][len(k) + 1:]

    def DeleteKey(self, _root, key):
        if key not in self.keys:
            raise FileNotFoundError(key)
        assert not any(x.startswith(key + "\\") for x in self.keys)
        del self.keys[key]

    def QueryValue(self, _root, key):
        if key not in self.keys:
            raise FileNotFoundError(key)
        return self.keys[key].get("", "")


def test_open_with_registration_is_undone(monkeypatch):
    reg = FakeRegistry()
    monkeypatch.setattr(winapi, "winreg", reg)
    monkeypatch.setattr(winapi, "_tell_explorer", lambda: None)
    mp3 = r"Software\Classes\.mp3\OpenWithProgids"
    reg.SetValueEx(reg.CreateKey(None, mp3), "VLC.mp3", 0, 1, "")
    reg.SetValueEx(reg.CreateKey(None, r"Software\RegisteredApplications"), "Other", 0, 1, "x")
    winapi.register(r"C:\x\SabljaPlayer.exe")
    assert winapi.registered() == r'"C:\x\SabljaPlayer.exe" "%1"' and set(reg.keys[mp3]) == {"VLC.mp3", winapi.PROGID}
    winapi.unregister()
    assert winapi.registered() is None and reg.keys[mp3] == {"VLC.mp3": ""}
    assert {k: v for k, v in reg.keys.items() if v} == {mp3: {"VLC.mp3": ""}, r"Software\RegisteredApplications": {"Other": "x"}}
