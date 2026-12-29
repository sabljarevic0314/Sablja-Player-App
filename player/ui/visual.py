"""A spectrum that follows the song: bars with falling caps and a glow."""

import threading

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QRadialGradient
from PySide6.QtWidgets import QWidget

from .. import wave
from ..media import is_video

NEON = ("#22d3ee", "#a78bfa", "#f472b6")


class Waves:
    """Decoded songs, one worker at a time; only the last two are kept."""

    def __init__(self, ctx):
        self.ctx, self.done, self.busy = ctx, {}, None

    def get(self, path):
        if path in self.done:
            return self.done[path]
        c = self.ctx.control
        if not self.busy and path and "://" not in path and not is_video(path) and 0 < c.duration < 20 * 60:
            self.busy = path
            threading.Thread(target=self._work, args=(path,), daemon=True).start()
        return None

    def _work(self, path):
        try:
            data = wave.decode(path)
        except Exception:
            data = None
        if not self.ctx.closed:
            self.ctx.bridge.post(self._keep, path, data)

    def _keep(self, path, data):
        self.busy = None
        self.done[path] = data
        while len(self.done) > 2:
            self.done.pop(next(iter(self.done)))


class Spectrum(QWidget):
    def __init__(self, ctx, height=90):
        super().__init__()
        self.ctx = ctx
        self.setMinimumHeight(height)
        self.levels, self.caps = [0.0] * wave.BANDS, [0.0] * wave.BANDS
        self.timer = QTimer(self, interval=33, timeout=self.step)

    def showEvent(self, e):
        super().showEvent(e)
        self.timer.start()

    def hideEvent(self, e):
        super().hideEvent(e)
        self.timer.stop()

    def step(self):
        c = self.ctx.control
        data = self.ctx.waves.get(c.path) if c.active and not c.video else None
        now = wave.bands(data, c.time) if data and not c.paused else [0.0] * wave.BANDS
        levels = [max(n, v * 0.84) for n, v in zip(now, self.levels)]
        caps = [max(v, cap - 0.012) for v, cap in zip(levels, self.caps)]
        if max(levels + caps) > 0.005 or max(self.levels + self.caps) > 0.005:
            self.levels, self.caps = levels, caps
            self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        loud = sum(self.levels[:6]) / 6
        glow = QRadialGradient(w / 2, h, max(w / 2, 1))
        color = QColor(NEON[1])
        color.setAlphaF(0.30 * loud)
        glow.setColorAt(0, color)
        glow.setColorAt(1, QColor(0, 0, 0, 0))
        p.fillRect(self.rect(), glow)
        fill = QLinearGradient(0, 0, w, 0)
        for stop, name in zip((0, 0.5, 1), NEON):
            fill.setColorAt(stop, QColor(name))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(fill)
        step = w / len(self.levels)
        for i, (v, cap) in enumerate(zip(self.levels, self.caps)):
            x, bar = i * step + step * 0.18, step * 0.64
            tall = max(2.0, v * (h - 6))
            p.drawRoundedRect(QRectF(x, h - tall, bar, tall), 3, 3)
            p.drawRect(QRectF(x, h - max(2.0, cap * (h - 6)) - 4, bar, 2))
