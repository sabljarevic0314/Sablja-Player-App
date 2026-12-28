"""Make small test clips (tests/clips): tones, and a moving picture with two audio tracks and two subtitle tracks.

    .venv\\Scripts\\python -m pip install av
    .venv\\Scripts\\python tools\\make_clips.py
"""

import math
import sys
from fractions import Fraction
from pathlib import Path

import av
import numpy as np

OUT = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).parent.parent / "tests" / "clips")
RATE = 48000


def tone(stream, hz, seconds, box):
    """Encode a sine tone in frames of the size the codec wants."""
    stream.codec_context.open(strict=False)
    fmt, size = stream.codec_context.format.name, stream.codec_context.frame_size or 1024
    resampler = av.AudioResampler(format=fmt, layout="stereo", rate=RATE, frame_size=size)
    n = int(RATE * seconds)
    wave = (np.sin(2 * math.pi * hz * np.arange(n) / RATE) * 6000).astype(np.int16)
    for i in range(0, n, 4800):
        part = wave[i:i + 4800]
        f = av.AudioFrame.from_ndarray(np.repeat(part, 2).reshape(1, -1), format="s16", layout="stereo")
        f.sample_rate, f.pts, f.time_base = RATE, i, Fraction(1, RATE)
        for r in resampler.resample(f):
            yield from stream.encode(r)
    for r in resampler.resample(None):
        yield from stream.encode(r)
    yield from stream.encode(None)


def audio(name, codec, hz=440, seconds=2):
    with av.open(str(OUT / name), "w") as box:
        s = box.add_stream(codec, rate=RATE, layout="stereo")
        s.bit_rate = 128000
        for p in tone(s, hz, seconds, box):
            box.mux(p)


def video(name, codec, acodec, seconds=8, tracks=("eng",), size=(640, 360)):
    with av.open(str(OUT / name), "w") as box:
        v = box.add_stream(codec, rate=25)
        v.width, v.height, v.pix_fmt = *size, "yuv420p"
        sounds = []
        for lang in tracks:
            a = box.add_stream(acodec, rate=RATE, layout="stereo")
            a.metadata["language"] = lang
            sounds.append(a)
        packets = []
        w, h = size
        for i in range(25 * seconds):
            img = np.zeros((h, w, 3), np.uint8)
            img[..., 0] = np.linspace(20, 160, w, dtype=np.uint8)
            img[..., 2] = np.linspace(180, 60, h, dtype=np.uint8)[:, None]
            x = int((w - 80) * i / (25 * seconds))
            img[h // 2 - 40:h // 2 + 40, x:x + 80] = (255, 210, 60)
            f = av.VideoFrame.from_ndarray(img, format="rgb24")
            packets += v.encode(f)
        packets += v.encode(None)
        for n, a in enumerate(sounds):
            packets += tone(a, 330 * (n + 1), seconds, box)
        for p in sorted((p for p in packets if p.dts is not None), key=lambda p: p.dts * p.time_base):
            box.mux(p)


SRT = "1\n00:00:00,500 --> 00:00:07,500\n{}\n"

if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    for name, codec in (("tone.mp3", "libmp3lame"), ("tone.flac", "flac"), ("tone.ogg", "libopus"), ("tone.opus", "libopus"),
                        ("tone.m4a", "aac"), ("tone.wav", "pcm_s16le"), ("tone.wma", "wmav2")):
        audio(name, codec)
    audio("other.mp3", "libmp3lame", 660)
    video("clip.mkv", "libx264", "aac", tracks=("eng", "srp"))
    video("hevc.mp4", "libx265", "aac", 3)
    video("vp9.webm", "libvpx-vp9", "libopus", 3)
    video("av1.mkv", "libsvtav1", "libopus", 3)
    video("old.avi", "mpeg4", "libmp3lame", 3)
    (OUT / "clip.en.srt").write_text(SRT.format("English subtitles"), encoding="utf-8")
    (OUT / "clip.sr.srt").write_bytes(SRT.format("Srpski titl: čćžšđ ČĆŽŠĐ").encode("cp1250"))
    print(*sorted(f"{p.name} {p.stat().st_size}" for p in OUT.iterdir()), sep="\n")
