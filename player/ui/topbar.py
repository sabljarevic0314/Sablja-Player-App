"""The strip on top, which is also the window's title bar: the app's name, and on the right donate, updates, day or night
(the same three, in this order, in every Sablja app), the shortcuts, and minimise, maximise, close."""

import webbrowser

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QFont, QIcon, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QAbstractButton, QHBoxLayout, QLabel, QWidget

from ..config import ASSETS
from .core import set_icon, tool
from .theme import P

KOFI = "https://ko-fi.com/sabljarevic"


class Sign(QWidget):
    """The name as a neon sign: outlined letters with a glow."""

    def __init__(self, text):
        super().__init__()
        self.text = text
        self.face = QFont("Segoe UI Variable Display")
        self.face.setPixelSize(17)
        self.face.setWeight(QFont.Weight.Black)
        self.face.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 3)
        self.path = QPainterPath()
        self.path.addText(QPointF(6, 28), self.face, text)
        self.setFixedSize(round(self.path.boundingRect().right()) + 10, 42)
        self.setAccessibleName(text)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        ink = QLinearGradient(0, 0, self.width(), 0)
        ink.setColorAt(0, QColor(P["accent"]))
        ink.setColorAt(1, QColor(P["accent2"]))
        for width, strength in ((9, 0.10), (5, 0.18)) if P["bg"] < "#8" else ():       # white paper does not glow
            p.setOpacity(strength)
            p.strokePath(self.path, QPen(ink, width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.setOpacity(1)
        p.fillPath(self.path, ink)


class TopBar(QWidget):
    def __init__(self, ctx):
        super().__init__(objectName="topbar")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setFixedHeight(46)
        self.ctx = ctx
        mark = QLabel()
        mark.setPixmap(QIcon(str(ASSETS / "icon.ico")).pixmap(26, 26))
        self.donate = tool("heart", "Donate on Ko-fi (opens your browser)", lambda: webbrowser.open(KOFI), 17, flat=True)
        self.update_button = tool("download", "Check for updates", lambda: ctx.updates.check(True), 17, flat=True)
        self.theme_button = tool("sun", "", ctx.flip_theme, 17, flat=True)
        self.keys = tool("keyboard", "Keyboard shortcuts (F1)", ctx.show_keys, 17, flat=True)
        line = QWidget(objectName="divider")
        line.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        line.setFixedSize(1, 22)
        self.small = tool("minimize", "Minimise", ctx.showMinimized, 12)
        self.big = tool("maximize", "Maximise", self.zoom, 12)
        self.shut = tool("shut", "Close", ctx.close, 12)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(16, 0, 8, 0)
        lay.setSpacing(4)
        lay.addWidget(mark)
        lay.addSpacing(4)
        lay.addWidget(Sign("SABLJA PLAYER"))
        lay.addStretch()
        for w in (self.donate, self.update_button, self.theme_button, self.keys):
            lay.addWidget(w)
        lay.addSpacing(4)
        lay.addWidget(line)
        lay.addSpacing(4)
        for w in (self.small, self.big, self.shut):
            w.setObjectName("shut" if w is self.shut else "frame")
            w.setFixedSize(42, 32)
            lay.addWidget(w)
        self.refresh()

    def zoom(self):
        self.ctx.showNormal() if self.ctx.isMaximized() else self.ctx.showMaximized()

    def refresh(self):
        day = self.ctx.lib.get("theme") == "White"
        set_icon(self.donate, "heart", P["accent"])
        set_icon(self.update_button, "download")
        set_icon(self.theme_button, "moon" if day else "sun")
        set_icon(self.keys, "keyboard")
        for b in (self.small, self.shut):
            set_icon(b, b.name)
        self.theme_button.setToolTip("Night theme" if day else "Day theme")
        self.framed()
        self.update()

    def framed(self):
        big = self.ctx.isMaximized()
        set_icon(self.big, "restore" if big else "maximize")
        self.big.setToolTip("Smaller window" if big else "Maximise")

    def grips(self, pos):
        """Whether the window is moved by this place: everywhere but on the buttons."""
        return self.rect().contains(pos) and not isinstance(self.childAt(pos), QAbstractButton)
