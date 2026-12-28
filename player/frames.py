"""Pictures for the video library: an image next to the file, else a frame of the video itself. Nothing comes from the internet."""

import os
import time

from PySide6.QtGui import QImage

from .engine import LOCAL_ONLY, mpv

PICTURES = (".jpg", ".jpeg", ".png", ".webp")
NAMES = ("poster", "folder", "cover", "movie", "show")


def beside(path, folders_up=0):
    """A picture named after the video, or a poster in its folder (for a show also in the folders above)."""
    folder, stem = os.path.dirname(path), os.path.splitext(os.path.basename(path))[0].lower()
    for level in range(folders_up + 1):
        try:
            pics = {n.lower(): n for n in os.listdir(folder) if n.lower().endswith(PICTURES)}
        except OSError:
            return None
        for name in ((stem, stem + "-poster") if not level else ()) + NAMES:
            for e in PICTURES:
                if name + e in pics:
                    return os.path.join(folder, pics[name + e])
        folder = os.path.dirname(folder)
    return None


def grab(path, seconds=12):
    """A frame from a fifth into the video, or None. A new engine each time: a used one may still show the file before."""
    m = mpv.MPV(vo="null", ao="null", aid="no", sid="no", pause=True, hwdec="no", keep_open="yes", vd_lavc_threads="2", **LOCAL_ONLY)
    try:
        m.command("loadfile", path, "replace", "start=20%")
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            try:
                r = m.command("screenshot-raw", "video")
                return QImage(r["data"], r["w"], r["h"], r["stride"], QImage.Format.Format_RGB32).copy()
            except Exception:                   # no frame yet
                time.sleep(0.03)
        return None
    finally:
        m.terminate()
