"""Equaliser, speed, the visualiser's numbers and the mini player."""

from conftest import wait
from player import wave
from test_ui import music, win  # noqa: F401  (fixtures)


def test_eq_and_speed_reach_the_engine(control, clip):
    c = control
    c.play_paths([clip("tone.mp3")])
    assert wait(lambda: c.duration)
    af = lambda: str(c.engine.value("af"))
    c.set_eq([6, 0, 0, 0, 0, -3, 0, 0, 0, 0])
    assert wait(lambda: "equalizer=f=31" in af() and "f=1000" in af(), 2)
    c.set_eq([0] * 10)
    assert wait(lambda: not c.engine.value("af"), 2)
    c.set_pitch(12)                                 # an octave up at the same speed: twice as fast, and half the tempo
    assert wait(lambda: c.engine.value("speed") == 2 and "0.50000" in af(), 2) and c.speed == 1
    c.set_pitch(0)
    c.set_pitch_follows(True)
    c.set_speed(1.25)
    assert wait(lambda: c.engine.value("speed") == 1.25 and not c.engine.value("af"), 2)
    assert c.engine.value("audio-pitch-correction") is False


def test_five_saved_bands_become_ten():
    from player.control import ten_bands
    assert ten_bands([0] * 5) == [0] * 10 and ten_bands(range(10)) == list(range(10))
    out = ten_bands([5, -1, 4, 3, 0])
    assert len(out) == 10 and out[0] == 5 and out[-1] == 0


def test_wave_has_the_song(clip):
    data = wave.decode(clip("tone.mp3"))
    assert len(data) > wave.RATE and max(wave.bands(data, 0.5)) > 0.3
    assert wave.bands(data, 999) == [0.0] * wave.BANDS


def test_mini_player(win, clip):
    win.open_paths([clip("tone.mp3")], add=False)
    assert wait(lambda: win.control.duration)
    win.enter_mini()
    assert win.mini.isVisible() and not win.isVisible()
    assert wait(lambda: win.mini.title.full != "Nothing is playing")
    win.mini.close()
    assert wait(lambda: win.isVisible() and win.mini is None)
