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
    assert lib.scan_videos() == (False, [str(films)]) and len(lib.films()) == 1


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
