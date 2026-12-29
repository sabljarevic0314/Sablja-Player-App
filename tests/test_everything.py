"""Presses every button of every page, and opens every menu, with the dialogs answered. Nothing may raise, and no window
may appear that has no business being there (a widget shown before it has a parent flashes up as a window of its own)."""

import os
import sys

import pytest
from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtWidgets import (QAbstractButton, QAbstractItemView, QApplication, QDialog, QFileDialog, QInputDialog, QMenu, QMessageBox, QWidget)

from conftest import wait
from test_ui import music, win  # noqa: F401
from test_videos import films  # noqa: F401


class Watch(QObject):
    """Every window that appears."""
    KNOWN = {"Window", "MiniPlayer", "Effects", "Picker", "Colours", "Info", "Shortcuts", "DownloadsWindow", "QMenu", "QTipLabel", "QComboBoxPrivateContainer"}

    def __init__(self):
        super().__init__()
        self.strange = []

    def eventFilter(self, w, e):
        if e.type() == QEvent.Type.Show and isinstance(w, QWidget) and w.isWindow() and type(w).__name__ not in self.KNOWN:
            self.strange.append(f"{type(w).__name__} {w.objectName()} {getattr(w, 'text', lambda: '')()}")
        return False


@pytest.fixture
def calm(app, monkeypatch, tmp_path):
    """No dialog waits for a person, nothing leaves the app, and errors in slots are kept."""
    import webbrowser
    from player.ui import core, tracks
    opened, errors = [], []
    monkeypatch.setattr(sys, "excepthook", lambda *e: errors.append(e))
    monkeypatch.setattr(webbrowser, "open", opened.append)
    monkeypatch.setattr(tracks, "explore", opened.append)
    monkeypatch.setattr(os, "startfile", opened.append, raising=False)
    for name, answer in (("getOpenFileName", ("", "")), ("getOpenFileNames", ([], "")), ("getSaveFileName", ("", "")), ("getExistingDirectory", "")):
        monkeypatch.setattr(QFileDialog, name, lambda *a, answer=answer, **k: answer)
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("", False))
    monkeypatch.setattr(QInputDialog, "getItem", lambda *a, **k: ("", False))
    for name in ("question", "information", "warning"):
        monkeypatch.setattr(QMessageBox, name, lambda *a, **k: QMessageBox.StandardButton.No)
    menus = set()

    def choose_all(menu, _at):
        """In place of showing a menu and waiting for a click: every entry is chosen, once in the test."""
        for a in list(all_of(menu)):
            text = a.text()
            if a.isEnabled() and text not in menus:
                menus.add(text)
                if not any(s in text for s in ("Recycle", "Delete", "Mini player", "ull screen", "Exit", "Close")):
                    a.trigger()
        menu.deleteLater()
    for name, module in list(sys.modules.items()):
        if name.startswith("player.ui.") and hasattr(module, "popup"):
            monkeypatch.setattr(module, "popup", choose_all)
    watch = Watch()
    app.installEventFilter(watch)
    yield watch, errors, menus, opened
    app.removeEventFilter(watch)


def all_of(menu):
    for a in menu.actions():
        if a.menu():
            yield from all_of(a.menu())
        elif not a.isSeparator():
            yield a


def close_popups():
    while p := QApplication.activePopupWidget():
        p.close()
    for w in QApplication.topLevelWidgets():
        if isinstance(w, QDialog) and w.isVisible():
            w.close()


def press_all(root, skip=()):
    """Every button that can be seen; pages change underneath, so they are looked up again each time."""
    done = 0
    for b in root.findChildren(QAbstractButton):
        try:
            if not b.isVisible() or not b.isEnabled() or any(s in (b.text() + b.toolTip()) for s in skip):
                continue
            b.click()
            done += 1
        except RuntimeError:            # an earlier button took it away
            continue
        QApplication.processEvents()
        close_popups()
    return done


SKIP = ("Close", "Minimise", "Maximise", "Smaller window", "Mini player", "theme", "Check for updates", "Check now", "Full screen",
        "Open with", "Remove", "Install", "Media keys", "Stop and close", "Windows default")


def test_every_button(win, clip, films, calm, monkeypatch):  # noqa: F811
    watch, errors, menus, _ = calm
    monkeypatch.setattr(win.pages["streaming"], "submit", lambda *a, **k: None)         # nothing goes to the internet
    win.lib.add_videos([str(films)], "films")
    win.lib.scan_videos()
    c, pressed = win.control, 0
    m = win.pages["music"]
    for tab in m.TABS:
        win.go("music")
        m.tab(tab[0])
        pressed += press_all(win.root, SKIP)
    for section in ("queue", "playlists"):
        win.go(section)
        pressed += press_all(win.pages[section], SKIP)
    c.play_paths([clip("tone.mp3")])
    assert wait(lambda: c.duration)
    win.go("playing")
    pressed += press_all(win.root, SKIP)
    for tab, _ in win.pages["videos"].TABS:
        win.go("videos")
        win.pages["videos"].go(tab)
        pressed += press_all(win.pages["videos"], SKIP)
    c.play_paths([clip("clip.mkv")])
    assert wait(lambda: c.video)
    win.go("playing")
    pressed += press_all(win.root, SKIP)
    c.play_paths([clip("clip.mkv")])
    assert wait(lambda: c.video)
    for a in list(all_of(win.tools.menu())):
        if "full screen" not in a.text().lower() and a.isEnabled():
            a.trigger()
            QApplication.processEvents()
            close_popups()
    for key in ("streaming", "settings"):
        win.go(key)
        pressed += press_all(win.pages[key], SKIP)
    win.enter_mini()
    pressed += press_all(win.mini, ("full player", "Full player", "Minimise"))
    win.mini.close()
    assert pressed > 80
    assert not errors, [str(e[1]) for e in errors]
    assert not watch.strange, watch.strange


def test_the_sound_panel_opens_in_one_piece(win, clip, calm):  # noqa: F811
    watch, errors, _, _ = calm
    for name in ("tone.mp3", "clip.mkv"):
        win.control.play_paths([clip(name)])
        assert wait(lambda: win.control.tracks)
        win.bar.effects.click()
        assert type(QApplication.activePopupWidget()).__name__ == "Effects"
        close_popups()
    assert not watch.strange and not errors


def test_every_key(win, clip, calm):  # noqa: F811
    watch, errors, _, _ = calm
    keys = [k for k in Qt.Key if Qt.Key.Key_A <= k <= Qt.Key.Key_Z or Qt.Key.Key_0 <= k <= Qt.Key.Key_9]
    keys += [Qt.Key.Key_Escape, Qt.Key.Key_Delete, Qt.Key.Key_F1, Qt.Key.Key_BracketLeft, Qt.Key.Key_BracketRight, Qt.Key.Key_Backspace,
             Qt.Key.Key_PageUp, Qt.Key.Key_PageDown, Qt.Key.Key_Comma, Qt.Key.Key_Period]
    for file, page in (("tone.mp3", "music"), ("tone.mp3", "playing"), ("clip.mkv", "playing"), ("clip.mkv", "videos"), ("clip.mkv", "settings")):
        for k in keys:
            if win.isFullScreen():
                win.toggle_full()
            if not win.control.active:
                win.control.play_paths([clip(file)])
            win.go(page)
            win.key(k, Qt.KeyboardModifier.NoModifier)
            QApplication.processEvents()
            close_popups()
    assert not errors, [str(e[1]) for e in errors]
    assert not watch.strange, watch.strange


def test_plus_only_adds_and_play_plays(win, music):  # noqa: F811
    m, c = win.pages["music"], win.control
    m.tab("songs")
    m.list.press(1, 1)
    assert len(c.queue.items) == 1 and not c.active
    m.list.press(2, 1)
    assert len(c.queue.items) == 2 and not c.active and m.tabs["queue"].text() == " Queue (2)"
    c.toggle()
    assert wait(lambda: c.active and not c.paused)
    c.stop()
    m.list.press(0, 0)
    assert wait(lambda: c.active) and len(c.queue.items) == len(m.list.rows.rows)


def test_mini_player_has_the_queue_and_playlists(win, clip):  # noqa: F811
    c = win.control
    pid = win.lib.new_playlist("Mine", [clip("tone.mp3"), clip("tone.flac")])
    c.enqueue([clip("tone.flac"), clip("tone.mp3")])
    win.enter_mini()
    mini = win.mini
    try:
        assert mini.queue.isVisible() and len(mini.queue.rows.rows) == 2
        mini.queue.opened.emit(1)
        assert wait(lambda: c.path == clip("tone.mp3") and c.duration)
        mini.queue.delete.emit([0])
        assert len(c.queue.items) == 1 and len(mini.queue.rows.rows) == 1
        mini.which.setCurrentIndex(mini.which.findData(pid))
        mini.fill()
        assert mini.names.isVisible() and len(mini.names.rows.rows) == 2
        mini.names.opened.emit(1)
        assert wait(lambda: c.path == clip("tone.flac") and len(c.queue.items) == 2)
        mini.names.delete.emit([0])
        assert win.lib.playlist(pid) == [clip("tone.flac")]
        tall = mini.height()
        mini.flip_list()
        assert mini.height() < tall and not win.lib.get("mini_list")
        mini.flip_list()
        assert mini.height() == tall
    finally:
        mini.close()
    assert win.isVisible() and not win.mini


def test_a_removed_video_stays_away(win, films):  # noqa: F811
    lib, page = win.lib, win.pages["videos"]
    lib.set("video_folders", [str(films)])
    lib.scan_videos()
    win.go("videos")
    page.go("films")
    first = page.tiles.rows[0]
    page.remove([first])
    assert first.path not in [v.path for v in page.tiles.rows] and os.path.exists(first.path)
    assert wait(lambda: not win.scanning, 10)
    lib.scan_videos()
    assert first.path not in [v.path for v in lib.films()]              # its folder is still in the library
    page.bring_back()
    assert wait(lambda: not win.scanning and first.path in [v.path for v in lib.films()], 10)


def right_click(view, row=0):
    if view.model().rowCount():
        view.setCurrentIndex(view.model().index(row, 0))
        view.customContextMenuRequested.emit(view.visualRect(view.model().index(row, 0)).center())
        QApplication.processEvents()
        close_popups()


def test_every_right_click(win, clip, films, calm, monkeypatch):  # noqa: F811
    watch, errors, menus, _ = calm
    win.lib.set("video_folders", [str(films)])
    win.lib.scan_videos()
    m, v, s = win.pages["music"], win.pages["videos"], win.pages["streaming"]
    win.lib.new_playlist("Mine", [clip("tone.mp3")])
    win.playlists_changed()
    for tab in m.TABS:
        win.go("music")
        m.tab(tab[0])
        for view in m.findChildren(QAbstractItemView):
            if view.isVisible():
                right_click(view)
    win.control.play_paths([clip("tone.mp3"), clip("tone.flac")])
    for section in ("queue", "playlists"):
        win.go(section)
        for view in win.pages[section].findChildren(QAbstractItemView):
            if view.isVisible():
                right_click(view)
    seen = set(menus)
    assert len(seen) > 12, sorted(seen)
    for tab, _ in v.TABS:
        menus.clear()
        win.go("videos")
        v.go(tab)
        if v.tiles.rows:
            right_click(v.grid)
            assert any("Remove" in x for x in menus), (tab, sorted(menus))

    monkeypatch.setattr(s, "submit", lambda *a, **k: None)
    menus.clear()
    win.go("streaming")
    s.posters.show([{"id": "tt1", "type": "movie", "name": "Film"}])
    right_click(s.grid)
    assert any("My list" in x for x in menus), sorted(menus)
    assert not errors, [str(e[1]) for e in errors]
    assert not watch.strange, watch.strange
