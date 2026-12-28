import hashlib
import shutil

import mutagen
import pytest

from conftest import CLIPS
from player import media, tags
from player.library import Library, fold


@pytest.fixture
def music(tmp_path):
    """Genre/Artist/(Year) Album, like the real library."""
    root = tmp_path / "Muzika"
    for rel, artist, album, n in (("Pop/Đorđe Balašević/(1997) Devedesete/02 - Druga.mp3", "Đorđe Balašević", "Devedesete", "2/9"),
                                  ("Pop/Đorđe Balašević/(1997) Devedesete/01 - Prva.mp3", "Đorđe Balašević", "Devedesete", "1/9"),
                                  ("Pop/Đorđe Balašević/Singl.mp3", "Đorđe Balašević", "Singles", ""),
                                  ("Rock/Maroon 5/22 - Wake Up.mp3", "Maroon 5", "Essentials", "22")):
        f = root / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(CLIPS / "tone.mp3", f)
        m = mutagen.File(f, easy=True)
        m.add_tags() if m.tags is None else None
        m.update({"title": f.stem.split(" - ")[-1], "artist": artist, "album": album, **({"tracknumber": n} if n else {})})
        if artist == "Maroon 5":
            m["albumartist"] = "Various Artists"
        m.save()
    (root / "Rock/untagged").mkdir()
    shutil.copy(CLIPS / "tone.wav", root / "Rock/untagged/07 - No tags.wav")
    (root / "Rock/untagged/notes.txt").write_text("x")
    return root


@pytest.fixture
def full(lib, music):
    lib.set("folders", [str(music)])
    lib.scan()
    return lib


def digest(root):
    return {str(p): (hashlib.md5(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns) for p in root.rglob("*") if p.is_file()}


def test_scan_leaves_the_music_untouched(lib, music):
    before = digest(music)
    lib.set("folders", [str(music)])
    assert lib.scan() == (5, 0, [])
    for t in lib.songs():
        tags.cover(t.path)
    assert digest(music) == before


def test_rescan_only_reads_changes(full, music):
    assert full.scan() == (0, 0, [])
    (music / "Pop/Đorđe Balašević/Singl.mp3").unlink()
    assert full.scan() == (0, 1, []) and full.count()[0] == 4


def test_unplugged_drive_keeps_songs(full, music):
    music.rename(music.parent / "away")
    n, gone, away = full.scan()
    assert (n, gone, len(away)) == (0, 0, 1) and full.count()[0] == 5


def test_removed_folder_leaves_the_library(full):
    full.set("folders", [])
    full.scan()
    assert full.count()[0] == 0


def test_browse(full, music):
    assert {a[0] for a in full.artists()} == {"", "Đorđe Balašević", "Maroon 5"} and full.artists()[-1][0] == ""
    assert [a[1] for a in full.albums("Đorđe Balašević")] == ["Devedesete", "Singles"]
    assert [t.title for t in full.album("Đorđe Balašević", "Devedesete")] == ["Prva", "Druga"]
    assert len(full.by_artist("Đorđe Balašević")) == 3
    subs, here = full.folder()
    assert subs == [(str(music), 5)] and not here
    assert [(s[0].split("\\")[-1], s[1]) for s in full.folder(str(music))[0]] == [("Pop", 3), ("Rock", 2)]
    subs, here = full.folder(str(music / "Pop/Đorđe Balašević"))
    assert len(subs) == 1 and [t.title for t in here] == ["Singl"]
    assert len(full.under(str(music / "Pop"))) == 3
    t = full.tracks([str(music / "Rock/untagged/07 - No tags.wav")])[0]
    assert (t.title, t.track) == ("No tags", 7) and 1.9 < t.duration < 2.1


def test_search(full):
    for text in ("djordje", "ĐORĐE", "Ђорђе", "balasevic dj"):
        artists, _, found = full.search(text)
        assert len(found) == 3 and artists[0][0] == "Đorđe Balašević", text
    assert full.search("devedesete")[1][0][1] == "Devedesete"
    assert full.search("maroon wake")[2][0].title == "Wake Up" and full.search("100%_")[2] == [] and full.search(" ")[2] == []


def test_fold():
    assert fold("Željko Šašić, Nikolić") == "zeljko sasic, nikolic" and fold("Љубав") == "ljubav"


def test_playlists(lib):
    p = lib.new_playlist("B", ["x", "y"])
    lib.new_playlist("a")
    lib.add_to_playlist(p, ["x"])
    assert lib.playlist(p) == ["x", "y", "x"] and [r[1:] for r in lib.playlists()] == [("a", 0), ("B", 3)]
    lib.rename_playlist(p, "C")
    lib.delete_playlist(lib.playlists()[0][0])
    assert [r[1] for r in lib.playlists()] == ["C"]


def test_settings_survive(tmp_path):
    a = Library(tmp_path / "s.db")
    assert a.get("folders") == ["D:\\Muzika"]
    a.set("volume", 33)
    a.close()
    b = Library(tmp_path / "s.db")
    assert b.get("volume") == 33
    b.close()


def test_m3u(tmp_path, clip):
    f = tmp_path / "Lista š.m3u8"
    media.write_m3u(f, [(clip("tone.mp3"), 2, "Čaša"), (clip("clip.mkv"), 0, "x")])
    assert media.read_m3u(f) == [clip("tone.mp3"), clip("clip.mkv")]
    shutil.copy(clip("tone.mp3"), tmp_path / "Žuta.mp3")
    old = tmp_path / "old.m3u"
    old.write_bytes("Žuta.mp3\nhttp://example.com/a.mp3\nmissing.mp3\n".encode("cp1250"))
    assert media.read_m3u(old) == [str(tmp_path / "Žuta.mp3")]


def test_expand_and_helpers(tmp_path):
    for n in ("10.mp3", "2.mp3", "a.txt", "b.MKV"):
        (tmp_path / n).write_bytes(b"")
    assert [p.split("\\")[-1] for p in media.expand([tmp_path])] == ["2.mp3", "10.mp3", "b.MKV"]
    assert media.inside(r"d:\muzika\x\y.mp3", ["D:\\Muzika"]) and not media.inside(r"D:\Muzika2\y", ["D:\\Muzika"])
    assert media.inside(r"D:\x", ["D:\\"])
    assert (media.clock(5), media.clock(3725)) == ("0:05", "1:02:05")


def test_tags_of_every_format(clip):
    for n in ("mp3", "flac", "ogg", "opus", "m4a", "wav", "wma"):
        t = tags.read(clip(f"tone.{n}"))
        assert t["title"] == "tone" and 1.8 < t["duration"] < 2.3, (n, t)
