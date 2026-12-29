import shutil

import pytest
from PySide6.QtGui import QImage
from test_ui import press, win, music  # noqa: F401
from PySide6.QtCore import Qt

from conftest import CLIPS, wait
from player import frames, titles


@pytest.mark.parametrize("path, want", [
    (r"The.Matrix.1999.1080p.BluRay.x264-GRP.mkv", ("The Matrix", 1999, 0, 0, "")),
    (r"2001 A Space Odyssey (1968).mp4", ("2001 A Space Odyssey", 1968, 0, 0, "")),
    (r"1917.2019.mkv", ("1917", 2019, 0, 0, "")),
    (r"Lepa sela lepo gore.avi", ("Lepa sela lepo gore", 0, 0, 0, "")),
    (r"Film [1920x1080].mkv", ("Film", 0, 0, 0, "")),
    (r"The.Office.US.S02E05.Halloween.720p.WEB-DL.mkv", ("The Office US", 0, 2, 5, "Halloween")),
    (r"Show 3x07 - Name.mkv", ("Show", 0, 3, 7, "Name")),
    (r"Otpisani\Sezona 1\03 - Garaza.avi", ("Otpisani", 0, 1, 3, "Garaza")),
    (r"Dark (2017)\Season 2\S02E01.mkv", ("Dark", 2017, 2, 1, "")),
    (r"Dark Season 2\Episode 4.mkv", ("Dark", 0, 2, 4, "")),
])
def test_names(path, want):
    t = titles.read("D:\\Video\\" + path, "D:\\Video")
    assert (t.name, t.year, t.season, t.episode, t.detail) == want


@pytest.fixture
def films(tmp_path):
    root = tmp_path / "Video"
    for n in ("Film (2001).mkv", "Show/Season 1/Show S01E01.mkv", "Show/Season 1/Show S01E02 - Two.mkv", "Show/Season 2/show.s02e01.mkv"):
        (root / n).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(CLIPS / "clip.mkv", root / n)
    im = QImage(200, 300, QImage.Format.Format_RGB32)
    im.fill(0xFF00FF00)
    im.save(str(root / "Show" / "poster.jpg"))
    return root


def test_library(lib, films):
    lib.set("video_folders", [str(films)])
    assert lib.scan_videos() == (True, []) and lib.scan_videos() == (False, [])
    assert [(f.name, f.year) for f in lib.films()] == [("Film", 2001)]
    show, = lib.shows()
    assert [e.label for e in show] == ["S01E01", "S01E02 · Two", "S02E01"]
    assert lib.up_next(show) is show[0]
    lib.save_position(show[0].path, 100, 200, True)
    assert lib.up_next(lib.shows()[0]).episode == 1
    lib.save_position(show[0].path, 0, 200, True, True)
    assert lib.up_next(lib.shows()[0]).detail == "Two"
    lib.mark(show, True)
    assert lib.up_next(lib.shows()[0]) is None
    lib.mark(show, False)
    assert not any(e.done for e in lib.shows()[0]) and lib.show_of(lib.films()[0].path) == []
    films.rename(films.parent / "away")
    away = [str(films)]
    assert lib.scan_videos() == (True, away) and lib.scan_videos() == (False, away)     # remembered, but not to be listed now
    assert len(lib.films()) == 1 and lib.films()[0].path in lib.missing


def test_pictures(app, films):
    ep = str(films / "Show" / "Season 1" / "Show S01E01.mkv")
    assert frames.beside(ep, 2) == str(films / "Show" / "poster.jpg") and frames.beside(ep) is None
    im = frames.grab(ep)
    assert (im.width(), im.height()) == (640, 360) and im.pixelColor(600, 10).blue() > 60


def test_page(win, films, monkeypatch):  # noqa: F811
    from player import control as mod
    monkeypatch.setitem(mod.LONG, True, 5)
    win.lib.set("video_folders", [str(films)])
    win.scan()
    assert wait(lambda: not win.scanning)
    p = win.pages["videos"]
    win.go("videos")
    assert p.stack.currentWidget() is p.grid and [f.name for f in p.tiles.rows] == ["Film"]
    assert wait(lambda: win.covers.mem.get((p.tiles.rows[0].path, "film")))
    p.go("shows")
    p._open_tile(p.tiles.rows[0])
    assert p.next.text() == " Play S01E01" and p.list.count() == 5          # two season headings
    win.control.set_shuffle(True)
    p.next.click()
    c = win.control
    assert wait(lambda: c.video and c.duration > 5) and len(c.queue.items) == 3 and not c.queue.shuffle
    c.seek(7.8)
    assert wait(lambda: c.path.endswith("S01E02 - Two.mkv") and c.time > 0.2, 5)       # the next episode by itself
    c.seek(6)
    assert wait(lambda: (c.engine.value("time-pos") or 0) >= 6)
    c.stop()
    win.go("videos")
    assert p.next.text() == " Continue S01E02"
    p.go("recent")
    assert p.list.count() == 1 and p.list.item(0).text().startswith("Show · S01E02 · Two\n0:06 of 0:08")
    p.go("shows")
    p._open_tile(p.tiles.rows[0])
    press(win, Qt.Key.Key_Left, Qt.KeyboardModifier.AltModifier)
    assert p.stack.currentWidget() is p.grid


def test_deleted_files_and_folders_leave_the_list(app, tmp_path):
    import shutil

    from conftest import CLIPS, wait
    from player.library import Library
    from player.ui import theme
    from player.ui.window import Window
    one, two = tmp_path / "one", tmp_path / "two"
    for f in (one / "First.mkv", one / "Second.mkv", two / "Third.mkv"):
        f.parent.mkdir(exist_ok=True)
        shutil.copy(CLIPS / "clip.mkv", f)
    lib = Library(tmp_path / "v.db")
    lib.set("folders", [])
    lib.set("video_folders", [str(one), str(two)])
    lib.set("media_keys", False)
    theme.apply(app, "Black")
    win = Window(lib, vo="null", ao="null", gpu_context="auto")
    try:
        win.show()
        page = win.pages["videos"]
        names = lambda: sorted(v.name for v in page.tiles.rows)
        page.go("films")
        assert wait(lambda: names() == ["First", "Second", "Third"] and not win.scanning, 10)
        (one / "First.mkv").unlink()
        win.go("videos")
        assert wait(lambda: names() == ["Second", "Third"] and not win.scanning, 10)
        shutil.rmtree(one)                                   # the whole folder deleted, not an unplugged drive
        win.check_videos()
        assert wait(lambda: names() == ["Third"] and not win.scanning, 10)
        assert any(str(two) in b.text() for a in page.folders_menu().actions() if a.menu() for b in a.menu().actions())
        page.remove_folder(str(two))
        assert wait(lambda: names() == [], 10) and lib.get("video_folders") == [str(one)]
    finally:
        win.close()


@pytest.mark.parametrize("path, kind, want", [
    (r"Anime\[SubsPlease] Frieren - 05 (1080p) [ABC].mkv", "anime", ("Frieren", 0, 1, 5, "")),
    (r"One Piece\One Piece 1071.mkv", "anime", ("One Piece", 0, 1, 1071, "")),
    (r"Naruto\07.mkv", "anime", ("Naruto", 0, 1, 7, "")),
    (r"Akira 1988 1080p.mkv", "anime", ("Akira", 1988, 0, 0, "")),
    (r"My Show\Making of.mkv", "shows", ("My Show", 0, 0, 0, "Making of")),
    (r"Se7en S01E01.mkv", "films", ("Se7en S01E01", 0, 0, 0, "")),
])
def test_names_when_the_kind_is_known(path, kind, want):
    t = titles.read_as("D:\\Video\\" + path, "D:\\Video", kind)
    assert (t.name, t.year, t.season, t.episode, t.detail) == want


def test_files_and_folders_go_where_the_user_puts_them(lib, tmp_path):
    for n in ("Naruto/Naruto - 01.mkv", "Naruto/Naruto - 02.mkv", "Akira.mkv", "Loose.mkv"):
        (tmp_path / n).parent.mkdir(exist_ok=True)
        shutil.copy(CLIPS / "clip.mkv", tmp_path / n)
    lib.add_videos([str(tmp_path / "Naruto"), str(tmp_path / "Akira.mkv")], "anime")
    lib.add_videos([str(tmp_path / "Loose.mkv")], "films")
    assert lib.scan_videos()[0]
    assert [e.episode for e in lib.shows("anime")[0]] == [1, 2] and [v.name for v in lib.films("anime")] == ["Akira"]
    assert [v.name for v in lib.films()] == ["Loose"] and not lib.shows()
    lib.add_videos([str(tmp_path / "Akira.mkv")], "films")                  # moved
    assert lib.scan_videos()[0] and [v.name for v in lib.films()] == ["Akira", "Loose"]
    lib.drop_videos([str(tmp_path / "Akira.mkv"), str(tmp_path / "Naruto")])
    lib.scan_videos()
    assert [v.name for v in lib.films()] == ["Loose"] and not lib.shows("anime") and (tmp_path / "Akira.mkv").exists()


def test_library_of_an_older_version(tmp_path):
    import sqlite3
    from player.library import Library
    db = sqlite3.connect(tmp_path / "old.db")
    db.execute("CREATE TABLE videos(path TEXT PRIMARY KEY, name TEXT, year INT, season INT, episode INT, detail TEXT, key TEXT)")
    db.executemany("INSERT INTO videos VALUES(?,?,0,?,?,'',?)", [("a", "Film", 0, 0, "film"), ("b", "Show", 1, 2, "show")])
    db.commit()
    db.close()
    lib = Library(tmp_path / "old.db")
    assert [v.name for v in lib.films()] == ["Film"] and lib.shows()[0][0].label == "S01E02"
    lib.close()


def test_video_tools(win, clip, monkeypatch, tmp_path):  # noqa: F811
    from player.ui import videotools
    c, e, t = win.control, win.engine, win.tools
    win.open_paths([clip("clip.mkv")], add=False)
    assert wait(lambda: c.video and c.time > 0.2)
    names = [a.text().split("\t")[0] for a in t.menu().actions() if a.text()]
    assert len(names) <= 14 and {"Picture", "Sound", "Playback", "Take a picture"} <= set(names)
    press(win, Qt.Key.Key_X)
    assert abs(e.value("video-aspect-override") - 16 / 9) < 0.01
    press(win, Qt.Key.Key_B)
    c.seek(2)
    assert wait(lambda: (e.value("time-pos") or 0) >= 2)
    press(win, Qt.Key.Key_B)
    assert e.value("ab-loop-b") != "no"
    press(win, Qt.Key.Key_B)
    assert e.value("ab-loop-a") == "no"
    monkeypatch.setattr(videotools.QStandardPaths, "writableLocation", lambda _: str(tmp_path / "pics"))
    press(win, Qt.Key.Key_P)
    assert wait(lambda: list((tmp_path / "pics").rglob("*.png")))
    c.set_boost(6)
    assert e.value("volume") > c.volume
    c.set_stop_after(True)
    c.seek(7.8)
    assert wait(lambda: not c.active) and not c.stop_after
    assert videotools.seconds("1:02:03") == 3723 and videotools.seconds("90") == 90 and videotools.seconds("x") is None
