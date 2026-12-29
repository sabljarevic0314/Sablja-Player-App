"""The Sound panel: an equaliser drawn as one curve, and sliders for speed and pitch."""

from PySide6.QtCore import QPoint, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QButtonGroup, QCheckBox, QGridLayout, QPushButton, QVBoxLayout, QWidget

from ..control import EQ_BANDS
from .core import Slider, button, label, row
from .theme import P

PRESETS = {"Flat": (0,) * 10, "Bass boost": (7, 6, 5, 3, 1, 0, 0, 0, 0, 0), "Treble boost": (0, 0, 0, 0, 0, 1, 3, 5, 6, 7),
           "Vocal": (-4, -3, -2, 1, 4, 5, 4, 2, 0, -1), "Rock": (5, 4, 3, 0, -2, -1, 2, 4, 5, 5),
           "Electronic": (6, 5, 2, 0, -2, 1, 0, 2, 5, 6), "Hip-hop": (6, 6, 3, 2, -1, -1, 1, 0, 2, 3),
           "Acoustic": (3, 3, 2, 1, 2, 2, 3, 3, 2, 1), "Loud": (5, 3, 0, 0, -1, 0, 0, 1, 4, 5), "Night": (-6, -4, -2, 0, 2, 3, 2, 0, -2, -4)}


class Curve(QWidget):
    """Drag a point, or anywhere above its number. Wheel and arrow keys work too; a double click sets a band to 0."""
    changed = Signal(list)
    MAX, LEFT, TOP, BOTTOM = 12, 30, 12, 24

    def __init__(self, gains):
        super().__init__()
        self.gains, self.band = list(gains), -1
        self.setFixedHeight(200)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName("Equaliser")
        self.setToolTip("Drag the points. Double click: back to 0")

    def put(self, gains):
        self.gains = list(gains)
        self.update()

    def _x(self, n):
        return self.LEFT + (self.width() - self.LEFT - 16) * n / (len(self.gains) - 1)

    def _y(self, gain):
        h = self.height() - self.TOP - self.BOTTOM
        return self.TOP + h * (self.MAX - gain) / (2 * self.MAX)

    def _near(self, x):
        return min(range(len(self.gains)), key=lambda n: abs(self._x(n) - x))

    def _set(self, n, gain):
        gain = max(-self.MAX, min(self.MAX, round(gain)))
        if self.gains[n] != gain:
            self.gains[n] = gain
            self.changed.emit(list(self.gains))
        self.update()

    def _drag(self, e):
        h = self.height() - self.TOP - self.BOTTOM
        self._set(self.band, self.MAX - (e.position().y() - self.TOP) / h * 2 * self.MAX)

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self.band = self._near(e.position().x())
            self._drag(e)

    def mouseMoveEvent(self, e):
        if e.buttons() & Qt.MouseButton.LeftButton:
            self._drag(e)
        elif self.band != (n := self._near(e.position().x())):
            self.band = n
            self.update()

    def mouseDoubleClickEvent(self, e):
        self._set(self._near(e.position().x()), 0)

    def wheelEvent(self, e):
        n = self._near(e.position().x())
        self._set(n, self.gains[n] + (1 if e.angleDelta().y() > 0 else -1))
        e.accept()

    def leaveEvent(self, _):
        self.band = -1
        self.update()

    def keyPressEvent(self, e):
        step = {Qt.Key.Key_Left: (-1, 0), Qt.Key.Key_Right: (1, 0), Qt.Key.Key_Up: (0, 1), Qt.Key.Key_Down: (0, -1)}.get(e.key())
        if not step:
            return super().keyPressEvent(e)
        self.band = max(0, min(len(self.gains) - 1, self.band + step[0]))
        self._set(self.band, self.gains[self.band] + step[1])

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        small = QFont(self.font())
        small.setPixelSize(11)
        p.setFont(small)
        for gain in (12, 6, 0, -6, -12):
            y = self._y(gain)
            p.setPen(QPen(QColor(P["line"]), 1, Qt.PenStyle.SolidLine if gain == 0 else Qt.PenStyle.DotLine))
            p.drawLine(QPointF(self.LEFT, y), QPointF(self.width() - 16, y))
            p.setPen(QColor(P["muted"]))
            p.drawText(QRectF(0, y - 8, self.LEFT - 8, 16), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, f"{gain:+d}" if gain else "0")
        points = [QPointF(self._x(n), self._y(g)) for n, g in enumerate(self.gains)]
        line = QPainterPath(points[0])
        for a, b in zip(points, points[1:]):
            half = (b.x() - a.x()) / 2
            line.cubicTo(QPointF(a.x() + half, a.y()), QPointF(b.x() - half, b.y()), b)
        ink = QLinearGradient(self.LEFT, 0, self.width(), 0)
        ink.setColorAt(0, QColor(P["accent"]))
        ink.setColorAt(1, QColor(P["accent2"]))
        under = QPainterPath(line)
        under.lineTo(points[-1].x(), self._y(0))
        under.lineTo(points[0].x(), self._y(0))
        p.setOpacity(0.16)
        p.fillPath(under, ink)
        for width, strength in ((11, 0.10), (7, 0.22), (2.6, 1)):       # wide and faint under the line: the glow
            p.setOpacity(strength)
            p.setPen(QPen(ink, width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(line)
        p.setOpacity(1)
        for n, (at, hz) in enumerate(zip(points, EQ_BANDS)):
            hot = n == self.band
            p.setPen(QPen(ink, 2))
            p.setBrush(QColor(P["text" if hot else "card"]))
            p.drawEllipse(at, 7 if hot else 5, 7 if hot else 5)
            p.setPen(QColor(P["text" if hot else "muted"]))
            name = f"{hz // 1000}k" if hz >= 1000 else str(hz)
            p.drawText(QRectF(at.x() - 22, self.height() - 18, 44, 16), Qt.AlignmentFlag.AlignCenter, f"{self.gains[n]:+d}" if hot else name)


class Effects(QWidget):
    def __init__(self, ctx, parent):
        super().__init__(parent, Qt.WindowType.Popup)
        c = self.c = ctx.control
        self.setObjectName("card")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)

        self.curve = Curve(c.eq)
        self.curve.changed.connect(self._curve)
        self.chips, chips = QButtonGroup(self), QGridLayout()
        chips.setSpacing(6)
        for n, name in enumerate(PRESETS):
            b = QPushButton(name, checkable=True, objectName="chip", cursor=Qt.CursorShape.PointingHandCursor)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.clicked.connect(lambda _=0, name=name: self._preset(name))
            self.chips.addButton(b)
            chips.addWidget(b, n // 5, n % 5)
        self._mark()

        video = c.video
        self.speed, self.speed_text = Slider(300), label(name="section")
        self.speed.setRange(25, 300)
        self.speed.setAccessibleName("Speed")
        self.pitch, self.pitch_text = Slider(24), label(name="section")
        self.pitch.setRange(-24, 24)                    # half semitones
        self.pitch.setAccessibleName("Pitch")
        self.speed.moved.connect(lambda v: (c.set_speed(v / 100), self._show()))
        self.pitch.moved.connect(lambda v: (c.set_pitch(v / 2), self._show()))
        self.link = QCheckBox("Speed also changes the pitch, like a record")
        self.link.setChecked(c.pitch_follows)
        self.link.toggled.connect(lambda on: (c.set_pitch_follows(on), self._show()))

        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 14, 18, 16)
        lay.setSpacing(8)
        lay.addWidget(row(label("Equaliser", "section"), None, chip("Reset", lambda: self._preset("Flat"))))
        lay.addWidget(self.curve)
        lay.addLayout(chips)
        lay.addSpacing(8)
        lay.addWidget(row(label("Speed", "section"), None, self.speed_text, chip("Reset", lambda: (c.set_speed(1), self._show()))))
        lay.addWidget(self.speed)
        if not video:
            lay.addWidget(row(label("Pitch", "section"), None, self.pitch_text, chip("Reset", lambda: (c.set_pitch(0), self._show()))))
            lay.addWidget(self.pitch)
            lay.addWidget(self.link)
            lay.addWidget(row(*(chip(name, lambda v=v: self._mode(*v)) for name, v in
                                (("Normal", (1, 0, False)), ("Slowed", (0.85, 0, True)), ("Sped up", (1.25, 0, True)),
                                 ("Deep voice", (1, -4, False)), ("High voice", (1, 4, False)))), None, spacing=6))
        self.setFixedWidth(520)
        self._show()

    def _curve(self, gains):
        self.c.set_eq(gains)
        self._mark()

    def _preset(self, name):
        self.curve.put(PRESETS[name])
        self.c.set_eq(PRESETS[name])
        self._mark()

    def _mark(self):
        self.chips.setExclusive(False)
        for b in self.chips.buttons():
            b.setChecked(tuple(self.c.eq) == PRESETS[b.text()])
        self.chips.setExclusive(True)

    def _mode(self, speed, pitch, link):
        self.c.set_speed(speed)
        self.c.set_pitch(pitch)
        self.link.setChecked(link)
        self._show()

    def _show(self):
        self.speed.setValue(round(self.c.speed * 100))
        self.speed_text.setText(f"{self.c.speed:.2f}x")
        self.pitch.setValue(round(self.c.pitch * 2))
        self.pitch_text.setText(f"{self.c.pitch:+g} semitones" if self.c.pitch else "original")

    def open_at(self, anchor):
        self.adjustSize()
        place_popup(self, anchor)
        self.curve.setFocus()


def chip(text, slot):
    b = button(text, slot, name="chip")
    b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    return b


def place_popup(w, anchor):
    """Above the button it belongs to, or below when there is no room."""
    at = anchor.mapToGlobal(QPoint(anchor.width(), 0))
    screen = anchor.screen().availableGeometry()
    x = max(screen.left(), min(at.x() - w.width(), screen.right() - w.width()))
    y = at.y() - w.height() - 8
    if y < screen.top():
        y = min(at.y() + anchor.height() + 8, screen.bottom() - w.height())
    w.move(x, max(screen.top(), y))
    w.show()
