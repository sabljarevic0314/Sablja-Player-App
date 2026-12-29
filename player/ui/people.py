"""Artists' pictures and descriptions for the Music page, fetched by worker threads as they come into view."""

from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QImage, QPixmap

from .. import artists


class People(QObject):
    ready = Signal(str)                 # artist
    SIDE = 340

    def __init__(self, ctx):
        super().__init__()
        self.ctx, self.pool, self.closed = ctx, ThreadPoolExecutor(3, thread_name_prefix="artist"), False
        self.mem, self.asked = OrderedDict(), set()         # ("picture" or "about", artist) -> what was found

    def picture(self, artist):
        return self._get("picture", artist, self._load)

    def about(self, artist):
        return self._get("about", artist, artists.about)

    def _get(self, what, artist, work):
        key = (what, artist)
        if key in self.mem:
            self.mem.move_to_end(key)
            return self.mem[key]
        if artist and key not in self.asked and not self.closed and self.ctx.lib.get("artist_info"):
            self.asked.add(key)
            self.pool.submit(self._work, key, work)
        return None

    def _load(self, artist):
        data = artists.picture(artist)
        image = QImage.fromData(data) if data else QImage()
        return None if image.isNull() else image.scaled(self.SIDE, self.SIDE, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                                                        Qt.TransformationMode.SmoothTransformation)

    def _work(self, key, work):
        if self.closed:
            return
        try:
            found = work(key[1])
        except Exception:               # offline, or asked too often: nothing is shown, and nothing remembered on the drive
            found = None
        if not self.closed:
            self.ctx.bridge.post(self._done, key, found)

    def _done(self, key, found):
        self.asked.discard(key)
        self.mem[key] = QPixmap.fromImage(found) if isinstance(found, QImage) else found
        while len(self.mem) > 500:
            self.mem.popitem(last=False)
        self.ready.emit(key[1])

    def close(self):
        self.closed = True
        self.pool.shutdown(wait=False, cancel_futures=True)
