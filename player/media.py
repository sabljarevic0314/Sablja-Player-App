"""Which files the app plays, folder listing and M3U playlists. Media files are only ever read."""

import os
import re
from pathlib import Path

AUDIO = set(".mp3 .flac .m4a .m4b .aac .ogg .oga .opus .wav .wma .alac .aif .aiff .ape .wv .mpc .tta .tak .ac3 .dts .eac3 .mka .au "
            ".dsf".split())
VIDEO = set(".mkv .mp4 .m4v .avi .mov .webm .wmv .asf .mpg .mpeg .m2v .vob .ts .m2ts .mts .flv .3gp .3g2 .ogv .ogm .rm .rmvb .divx "
            ".f4v .qt .mxf .nut .dv .gxf .m2t .m2p .mp2v .mpv .mpe .amv .nsv .trp .tp .wtv .y4m .h264 .h265 .hevc .264 .265 .ivf "
            ".mjpg .mjpeg".split())
SUBS = set(".srt .ass .ssa .sub .vtt".split())
PLAYLISTS = set(".m3u .m3u8".split())
_URL = re.compile(r"^[a-z][a-z0-9+.\-]+://", re.I)


def ext(path):
    return os.path.splitext(str(path))[1].lower()


def is_media(path):
    return ext(path) in AUDIO or ext(path) in VIDEO


def is_video(path):
    return ext(path) in VIDEO


def natural(text):
    """Sort key: "2 - b" before "10 - a", without regard to case."""
    return [(0, int(p), "") if p.isdecimal() else (1, 0, p) for p in re.split(r"(\d+)", str(text).casefold()) if p]


def walk(root):
    """Every media file under a folder, folder by folder in natural order."""
    for folder, dirs, files in os.walk(root):
        dirs.sort(key=natural)
        for f in sorted(files, key=natural):
            if is_media(f):
                yield os.path.join(folder, f)


def expand(paths):
    """Files, folders and playlists as a flat list of existing media files."""
    out = []
    for p in map(str, paths):
        if os.path.isdir(p):
            out += walk(p)
        elif ext(p) in PLAYLISTS and os.path.isfile(p):
            out += read_m3u(p)
        elif is_media(p) and os.path.isfile(p):
            out.append(os.path.abspath(p))
    return out


def read_m3u(path):
    """Local files named in an M3U playlist. Internet addresses are skipped: the app never goes online."""
    raw = Path(path).read_bytes()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("cp1250", "replace")
    base, out = os.path.dirname(os.path.abspath(path)), []
    for line in map(str.strip, text.splitlines()):
        if not line or line.startswith("#") or _URL.match(line):
            continue
        p = os.path.normpath(os.path.join(base, line))
        if is_media(p) and os.path.isfile(p):
            out.append(p)
    return out


def write_m3u(path, tracks):
    """tracks: (path, seconds, label). Written as UTF-8 with full paths."""
    lines = ["#EXTM3U"]
    for p, seconds, label in tracks:
        lines += [f"#EXTINF:{int(seconds or -1)},{label}", p]
    Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8")


def inside(path, folders):
    """Is path in one of these folders (or below)?"""
    p = os.path.normcase(os.path.abspath(path))
    return any(p == f or p.startswith(f.rstrip("\\/") + os.sep) for f in (os.path.normcase(os.path.abspath(x)) for x in folders))


def clock(seconds):
    s = int(max(0, seconds or 0))
    h, s = divmod(s, 3600)
    return f"{h}:{s // 60:02}:{s % 60:02}" if h else f"{s // 60}:{s % 60:02}"
