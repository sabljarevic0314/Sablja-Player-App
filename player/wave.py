"""The sound of a song as numbers, for the visualiser: a second, silent engine decodes it to a small mono file."""

import array
import math
import os
import tempfile
import wave

RATE, SIZE, BANDS = 8000, 384, 24


def decode(path):
    """Samples of a local file at 8 kHz, mono."""
    from .engine import LOCAL_ONLY, mpv
    fd, out = tempfile.mkstemp(suffix=".wav", prefix="sablja-wave-")
    os.close(fd)
    try:
        m = mpv.MPV(ao="pcm", ao_pcm_file=out, vid="no", idle="yes", audio_samplerate=RATE, audio_channels="mono", audio_format="s16",
                    **LOCAL_ONLY)
        try:
            m.play(path)
            m.wait_for_playback(timeout=60)
        finally:
            m.terminate()
        with wave.open(out) as w:
            return array.array("h", w.readframes(w.getnframes()))
    finally:
        try:
            os.remove(out)
        except OSError:
            pass


_HANN = [0.5 - 0.5 * math.cos(2 * math.pi * n / (SIZE - 1)) for n in range(SIZE)]
_COEF = [2 * math.cos(2 * math.pi * 60 * (3600 / 60) ** (i / (BANDS - 1)) / RATE) for i in range(BANDS)]


def bands(samples, seconds):
    """How loud each of the BANDS pitches is at that moment, 0..1."""
    at = max(0, int(seconds * RATE))
    block = samples[at:at + SIZE]
    if len(block) < SIZE:
        return [0.0] * BANDS
    block = [s * h for s, h in zip(block, _HANN)]
    out = []
    for i, c in enumerate(_COEF):                       # Goertzel: one pitch at a time
        a = b = 0.0
        for s in block:
            a, b = s + c * a - b, a
        power = math.sqrt(max(0.0, a * a + b * b - c * a * b)) / (SIZE * 8192)
        db = 20 * math.log10(power + 1e-9) + i * 0.6    # high pitches are quieter by nature
        out.append(min(1.0, max(0.0, (db + 52) / 44)))
    return out
