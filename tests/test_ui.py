"""The real window, off screen."""

import shutil
import subprocess
import sys
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QMimeData, QPoint, QPointF, Qt, QUrl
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
    s = win.pages["videos"].search                                  # of the section whose player is open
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
    assert wait(lambda: not win.isFullScreen() and win.stack.currentWidget() is win.pages["videos"], 3)      # back to the list
    assert not win.bar.isVisible() and win.nav.isVisible()


def test_the_bar_belongs_to_its_section(win, clip, music):
    c = win.control
    assert win.bar.isVisible() and not win.rail.isVisible()
    c.play_paths([str(music / "Rock/Bob/Song.mp3")])
    assert wait(lambda: c.active and c.duration)
    for key in ("videos", "streaming", "settings"):
        win.go(key)
        assert not win.bar.isVisible() and win.rail.isVisible() and win.rail.title.full
    win.go("music")
    assert win.bar.isVisible() and not win.rail.isVisible()
    win.open_paths([clip("clip.mkv")], add=False)
    assert wait(lambda: c.video) and win.stack.currentWidget() is win.pages["playing"]
    assert win.bar.isVisible() and win.pages["playing"].sections.isVisible() and win.pages["playing"].maximize.isVisible()
    win.go("music")
    assert not win.bar.isVisible() and win.rail.isVisible()         # a film's bar is not for the music page
    win.rail_clicked("videos")
    assert win.stack.currentWidget() is win.pages["playing"]
    win.rail_clicked("videos")
    assert win.stack.currentWidget() is win.pages["videos"]


def test_row_buttons_and_folder_queue(win):
    m, c = win.pages["music"], win.control
    m.list.press(0, 1)                                              # + on the folder Pop
    assert len(c.queue.items) == 2 and not c.active                 # it only adds
    m._open_row(0)
    m._open_row(0)
    assert m.queue.isVisible() and m.queue.text() == " Add folder to queue"
    m.queue.click()
    assert len(c.queue.items) == 4
    m.list.press(1, 0)                                              # play on the second song
    assert wait(lambda: c.path.endswith("2 - Druga.mp3") and not c.paused and c.duration)
    m.list.press(1, 0)
    assert wait(lambda: c.paused)
    box = m.list.buttons.box(m.list.visualRect(m.list.rows.index(0, 0)), 1).center()
    n = len(c.queue.items)
    QTest.mouseClick(m.list.viewport(), Qt.MouseButton.LeftButton, MOD.NoModifier, box)
    assert len(c.queue.items) == n + 1
    m.list.selectRow(0)
    press(win, K.Key_Q)
    assert len(c.queue.items) == n + 2
    win.go("queue")
    q = win.pages["queue"]
    q.list.press(0, 1)                                              # in the queue the second button takes out
    assert len(c.queue.items) == n + 1


def test_artist_page_shows_who_it_is(win, monkeypatch):
    from PySide6.QtCore import QBuffer, QIODevice
    from PySide6.QtGui import QImage
    from player import artists
    im, buf = QImage(400, 300, QImage.Format.Format_RGB32), QBuffer()
    im.fill(0xFFFF2E97)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    im.save(buf, "PNG")
    monkeypatch.setattr(artists, "picture", lambda name: bytes(buf.data()))
    monkeypatch.setattr(artists, "about", lambda name: {"text": "Sings songs.", "short": "singer", "url": "https://en.wikipedia.org/wiki/X"})
    m = win.pages["music"]
    m.go(("artist", "Somebody"))
    assert wait(lambda: m.banner.isVisible() and m.face.pm and m.bio.text() == "Sings songs.") and m.who.text() == "Singer"


def test_drop(win, clip, music):
    c = win.control
    drop(win, music / "Pop")
    assert wait(lambda: len(c.queue.items) == 2 and c.active)
    win.go("queue")
    drop(win, clip("tone.wav"))
    assert wait(lambda: len(c.queue.items) == 3)
    win.nav_buttons["music"].click()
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
    p.list.reorder.emit([0], 3)
    assert titles(p.list) == ["Druga", "Song", "Prva"]
    p.list.delete.emit([1])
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


def test_queue_and_playlists_are_tabs_of_music(win, clip):
    m = win.pages["music"]
    assert set(win.nav_buttons) == {"music", "videos", "streaming", "settings"}
    for key in ("queue", "playlists"):
        win.go(key)
        assert win.stack.currentWidget() is m and m.section == key and m.tabs[key].isChecked()
        assert win.pages[key].isVisible() and win.nav_buttons["music"].isChecked()
    m.go_back()
    assert m.section is None and m.library.isVisible()
    win.go("queue")
    win.go("settings")
    win.nav_buttons["music"].click()
    assert m.section is None                        # the rail leads to the library
    m.tab("songs")
    assert m.section is None and m.tabs["songs"].isChecked()
    win.set_theme()
    win.go("playlists")
    assert win.pages["playlists"].isVisible()


@pytest.mark.parametrize("small", [False, True])
def test_slider_survives_repeat_one(win, clip, small):
    """The same song again has the same length, which mpv does not report anew: the slider was left without a range."""
    c = win.control
    c.queue.repeat = "one"
    win.open_paths([clip("tone.mp3")], add=False)
    assert wait(lambda: c.active and c.duration > 1)
    if small:
        win.enter_mini()
    player = win.mini if small else win.bar
    starts = []
    c.track_changed.connect(lambda: starts.append(1))

    def drag(to):
        s = player.seek
        y = s.height() // 2
        QTest.mousePress(s, Qt.MouseButton.LeftButton, pos=QPoint(10, y))
        QTest.mouseMove(s, QPoint(int(s.width() * to), y))
        QTest.mouseRelease(s, Qt.MouseButton.LeftButton, pos=QPoint(int(s.width() * to), y))

    for n in range(1, 9):
        assert wait(lambda: player.seek.maximum() > 1000), f"no range after {n - 1} repeats"
        drag(0.93)
        assert wait(lambda: len(starts) >= n), f"repeat {n} never came"
    assert wait(lambda: player.seek.maximum() > 1000)
    c.engine.set("pause", True)
    assert wait(lambda: c.paused)
    drag(0.5)
    assert wait(lambda: abs(c.time / c.duration - 0.5) < 0.1)
    if small:
        win.mini.close()


def test_theme_from_its_own_box_and_the_card_of_what_plays(win, clip):
    """The box that changes the theme is on a page that is made anew; the pages keep their places, the keys go on working."""
    from PySide6.QtWidgets import QComboBox
    c = win.control
    c.queue.repeat = "one"
    win.open_paths([clip("tone.mp3")], add=False)
    assert wait(lambda: c.active and c.duration)
    win.go("settings")
    assert win.rail.isVisible() and win.nav.width() == win.rail.WIDTH and win.rail.art.width() > 100
    order = [type(win.stack.widget(i)).__name__ for i in range(win.stack.count())]
    for name in ("White", "Black"):
        old = win.pages["settings"]
        box = next(b for b in old.findChildren(QComboBox) if b.accessibleName() == "Theme")
        box.setCurrentIndex(box.findData(name))
        box.activated.emit(box.currentIndex())
        assert wait(lambda: win.pages["settings"] is not old)
        assert win.lib.get("theme") == name and win.stack.currentWidget() is win.pages["settings"]
        assert [type(win.stack.widget(i)).__name__ for i in range(win.stack.count())] == order
    press(win, K.Key_Space)
    assert wait(lambda: c.paused)
    win.go("music")
    assert not win.rail.isVisible() and win.nav.width() == 96


def test_a_start_is_never_in_full_screen(app, tmp_path):
    """The app was closed during a full screen video: the next start is a big window with working menus."""
    import base64

    from PySide6.QtWidgets import QWidget
    from player.library import Library
    from player.ui.window import Window
    was = QWidget()
    was.showFullScreen()
    lib = Library(tmp_path / "full.db")
    lib.set("folders", [])
    lib.set("media_keys", False)
    lib.set("video_tab", "recent")                                  # a tab that is gone
    lib.set("geometry", base64.b64encode(bytes(was.saveGeometry())).decode())
    was.close()
    w = Window(lib, vo="null", ao="null", gpu_context="auto")
    try:
        w.show()
        assert w.isMaximized() and not w.isFullScreen()
        w.go("videos")
        assert w.pages["videos"].tab == "films"
    finally:
        w.close()
