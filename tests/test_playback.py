"""Real decoding through libmpv, with the sound and the picture sent nowhere."""

import socket
import threading

import pytest

from conftest import wait


@pytest.mark.parametrize("name", "tone.mp3 tone.flac tone.ogg tone.opus tone.m4a tone.wav tone.wma".split())
def test_audio_formats(control, clip, name):
    control.play_paths([clip(name)])
    assert wait(lambda: control.time > 0.3) and not control.video
    assert 1.8 < control.duration < 2.3


@pytest.mark.parametrize("name", "clip.mkv hevc.mp4 vp9.webm av1.mkv old.avi".split())
def test_video_formats(control, clip, name):
    control.play_paths([clip(name)])
    assert wait(lambda: control.time > 0.3 and control.video)
    assert control.engine.value("video-params/w") == 640 and control.engine.value("hwdec-current")


def test_plays_through_the_queue_and_stops(control, clip):
    seen = []
    control.track_changed.connect(lambda: seen.append(control.path if control.active else None))
    control.play_paths([clip("tone.mp3"), clip("other.mp3"), clip("tone.wav")])
    assert wait(lambda: len(control.entries) == 2, 1)           # the next one is already with the engine
    assert wait(lambda: not control.active, 12)
    assert seen == [clip("tone.mp3"), clip("other.mp3"), clip("tone.wav"), None]


def test_queue_change_reaches_the_engine(control, clip):
    control.play_paths([clip("tone.mp3"), clip("other.mp3")])
    assert wait(lambda: control.time > 0.2)
    control.enqueue([clip("tone.flac")], next_=True)
    assert wait(lambda: control.path == clip("tone.flac") and control.time > 0.1, 5)
    control.remove([control.queue.items[2].uid])
    assert wait(lambda: not control.active, 5)


def test_repeat_one(control, clip):
    control.queue.repeat = "one"
    control.play_paths([clip("tone.mp3"), clip("other.mp3")])
    n = []
    control.track_changed.connect(lambda: n.append(control.path))
    assert wait(lambda: len(n) >= 1 and control.time > 0.2, 5) and n[0] == clip("tone.mp3")
    control.next()
    assert control.path == clip("other.mp3")


def test_pause_seek_volume(control, clip):
    control.play_paths([clip("clip.mkv")])
    assert wait(lambda: control.time > 0.2)
    control.toggle()
    assert wait(lambda: control.paused)
    control.seek(5)
    assert wait(lambda: abs((control.engine.value("time-pos") or 0) - 5) < 0.1)
    control.seek(-2, True)
    assert wait(lambda: abs((control.engine.value("time-pos") or 0) - 3) < 0.1)
    control.set_volume(140)
    assert control.volume == 100 and control.engine.value("volume") == 100
    control.set_muted(True)
    assert control.engine.value("mute") is True


def test_audio_and_subtitle_tracks(control, clip):
    from player.control import track_name
    control.play_paths([clip("clip.mkv")])
    assert wait(lambda: len(control.tracks_of("sub")) == 2)
    assert [t["lang"] for t in control.tracks_of("audio")] == ["eng", "srp"]
    assert track_name(control.tracks_of("audio")[1]).startswith("Serbian (aac")
    control.cycle("aid")
    assert wait(lambda: control.aid == 2)
    texts = set()
    for t in control.tracks_of("sub"):
        control.select("sid", t["id"])
        assert wait(lambda: control.sid == t["id"])
        control.seek(2)
        assert wait(lambda: control.engine.value("sub-text"))
        texts.add(control.engine.value("sub-text"))
    assert texts == {"English subtitles", "Srpski titl: čćžšđ ČĆŽŠĐ"}
    control.select("sid", False)
    assert wait(lambda: not control.sid)
    control.play_paths([clip("hevc.mp4")])
    assert wait(lambda: control.video)
    assert not control.tracks_of("sub")
    control.add_subtitles(clip("clip.en.srt"))
    assert wait(lambda: len(control.tracks_of("sub")) == 1 and control.sid)


def test_broken_and_missing_files_are_skipped(control, clip, tmp_path):
    bad = tmp_path / "bad.mp3"
    bad.write_bytes(b"not music" * 500)
    said = []
    control.notice.connect(said.append)
    control.play_paths([str(bad), str(tmp_path / "missing.mp3"), clip("tone.mp3")])
    assert wait(lambda: control.path == clip("tone.mp3") and control.time > 0.1)
    assert len(said) == 2
    control.queue.repeat = "all"
    control.play_paths([str(bad), str(tmp_path / "missing.mp3")])
    assert wait(lambda: not control.active)                     # does not go round forever


def test_resume(control, clip, monkeypatch):
    from player import control as mod
    monkeypatch.setitem(mod.LONG, True, 5)
    p = clip("clip.mkv")
    control.play_paths([p])
    assert wait(lambda: control.time > 0.1 and control.tracks)
    control.seek(5.5)
    assert wait(lambda: (control.engine.value("time-pos") or 0) >= 5.5)
    control.play_paths([clip("tone.mp3")])
    assert 5.4 < control.lib.position(p) < 6.2 and control.lib.recent_videos()[0][0] == p
    control.play_paths([p])
    assert wait(lambda: control.time > 5.4)
    control.seek(7.7)
    assert wait(lambda: not control.active)
    assert control.lib.position(p) == 0 and control.lib.recent_videos()[0][4] == 1


def test_session(control, clip):
    control.play_paths([clip("tone.mp3"), clip("tone.flac")], 1)
    assert wait(lambda: control.time > 0.1)
    control.seek(1)
    assert wait(lambda: (control.engine.value("time-pos") or 0) >= 1)
    control.toggle()
    assert wait(lambda: control.paused)
    control.save_session()
    control.clear()
    assert not control.active
    control.restore_session()
    assert wait(lambda: control.time > 0.9 and control.paused) and control.path == clip("tone.flac")
    assert len(control.queue.items) == 2


def test_never_goes_online(control, tmp_path):
    """A local list that points to a server: nothing may connect."""
    srv = socket.create_server(("127.0.0.1", 0))
    srv.settimeout(3)
    hits = []

    def listen():
        try:
            hits.append(srv.accept())
        except OSError:
            pass
    th = threading.Thread(target=listen)
    th.start()
    url = f"http://127.0.0.1:{srv.getsockname()[1]}/a.ts"
    f = tmp_path / "trap.mp4"
    f.write_text(f"#EXTM3U\n#EXT-X-VERSION:3\n#EXT-X-TARGETDURATION:9\n#EXTINF:9,\n{url}\n#EXT-X-ENDLIST\n")
    e = tmp_path / "trap.mkv"
    e.write_text(f"# mpv EDL v0\n{url}\n")
    control.play_paths([str(f), str(e)])
    wait(lambda: not control.active, 3)
    th.join()
    srv.close()
    assert not hits
    with pytest.raises(FileNotFoundError):
        control.engine.play(url)


def test_garbage_is_collected_on_the_ui_thread_only(control):
    import gc
    assert not gc.isenabled() and control.engine and wait(lambda: gc.get_count()[0] < 2000, 3)


def test_what_is_watched_leaves_the_songs_alone(control, clip):
    c, songs = control, [clip("tone.mp3"), clip("tone.flac")]
    listed = lambda: [i.path for i in c.songs.items]
    c.play_paths(songs, 1)
    assert wait(lambda: c.active and c.tracks)
    c.play_paths([clip("clip.mkv")])                                # a video
    assert wait(lambda: c.video) and listed() == songs and c.path == clip("clip.mkv")
    c.enqueue([clip("tone.ogg")])                                   # a song added meanwhile does not follow the video
    assert listed() == [*songs, clip("tone.ogg")] and c.queue.peek() is None
    c.play_paths(["http://127.0.0.1:9/film.mkv"])                   # a stream
    assert c.remote and listed() == [*songs, clip("tone.ogg")]
    c.clear()
    assert c.active and not c.songs.items                           # clearing the songs does not stop the film
    c.enqueue(songs)
    c.save_session()
    assert c.lib.get("session")["paths"] == songs
    c.play_uid(c.songs.items[0].uid)
    assert wait(lambda: c.active and c.tracks) and c.path == songs[0] and c.queue is c.songs


def test_videos_added_to_music_come_after_it(control, clip):
    c = control
    c.play_paths([clip("tone.mp3")])
    assert wait(lambda: c.active and c.duration)
    c.enqueue([clip("clip.mkv")])
    assert len(c.songs.items) == 1 and c.waiting
    c.seek(c.duration - 0.3)
    assert wait(lambda: c.video, 10) and c.path == clip("clip.mkv") and not c.waiting


def test_a_mixed_folder_plays_what_was_chosen(control, clip):
    c = control
    c.play_paths([clip("clip.mkv"), clip("tone.mp3"), clip("tone.flac")], 2)
    assert c.path == clip("tone.flac") and [i.path for i in c.songs.items] == [clip("tone.mp3"), clip("tone.flac")]


def test_an_old_session_with_videos(control, clip):
    c = control
    c.lib.set("session", {"paths": [clip("clip.mkv"), clip("tone.mp3")], "index": 1, "time": 0})
    c.restore_session()
    assert [i.path for i in c.songs.items] == [clip("tone.mp3")] and c.path == clip("tone.mp3")
