"""Walls of pictures: albums, artists, films and posters share one list view and one painter. The tile under the mouse
shows small buttons on its picture, so that common actions need no menu."""

from dataclasses import dataclass

from PySide6.QtCore import QAbstractListModel, QModelIndex, QPoint, QRect, QSize, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QListView, QStyle, QStyledItemDelegate, QToolTip

from .theme import P, icon_pixmap

ROLE = Qt.ItemDataRole.UserRole


@dataclass(slots=True)
class Card:
    title: str
    line: str = ""
    picture: object = None              # QPixmap or None
    icon: str = "video"                 # shown when there is no picture
    part: float = 0                     # how much of it was watched
    star: bool = False


class Cards(QAbstractListModel):
    """name(row) and tip(row) tell what a row is called."""

    def __init__(self, name, tip=None):
        super().__init__()
        self.name, self.tip, self.rows = name, tip or name, []

    def show(self, rows):
        self.beginResetModel()
        self.rows = list(rows)
        self.endResetModel()

    def append(self, rows):
        if rows:
            self.beginInsertRows(QModelIndex(), len(self.rows), len(self.rows) + len(rows) - 1)
            self.rows += rows
            self.endInsertRows()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def data(self, i, role=Qt.ItemDataRole.DisplayRole):
        if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.AccessibleTextRole):
            return self.name(self.rows[i.row()])
        if role == Qt.ItemDataRole.ToolTipRole:
            return self.tip(self.rows[i.row()])
        if role == ROLE:
            return self.rows[i.row()]


class Grid(QListView):
    """actions(row) gives the hover buttons of a tile as (icon, tip, function), the first one on the right."""
    GAP = 8

    def __init__(self, model, card, width, height, round_=False, actions=None):
        super().__init__(viewMode=QListView.ViewMode.IconMode, resizeMode=QListView.ResizeMode.Adjust, uniformItemSizes=True,
                         movement=QListView.Movement.Static, verticalScrollMode=QListView.ScrollMode.ScrollPerPixel, mouseTracking=True)
        self.actions = actions or (lambda row: [])
        self.zoomed = None                      # called with 1 or -1 for the wheel with Ctrl
        self.over = self.held = (-1, -1)        # (row, button) under the mouse, and pressed
        self.setModel(model)
        self.painter = CardPainter(self, card, width, height, round_)
        self.setItemDelegate(self.painter)
        model.modelReset.connect(self._forget)

    def _forget(self):
        self.over = self.held = (-1, -1)

    def set_zoom(self, percent):
        """Bigger or smaller tiles, with their words and buttons. What was on top stays in sight."""
        if percent != self.painter.percent:
            top = self.indexAt(QPoint(self.painter.w // 2, self.painter.h // 2))
            self.painter.set_zoom(percent)
            self.doItemsLayout()
            if top.isValid():
                self.scrollTo(top, QListView.ScrollHint.PositionAtTop)
            self.viewport().update()

    def wheelEvent(self, e):
        if self.zoomed and e.modifiers() & Qt.KeyboardModifier.ControlModifier:
            if step := e.angleDelta().y():
                self.zoomed(1 if step > 0 else -1)
            return e.accept()
        super().wheelEvent(e)

    def at_mouse(self):
        """The row under the mouse, else the current one; -1 for none."""
        i = self.indexAt(self.viewport().mapFromGlobal(self.cursor().pos())) if self.viewport().underMouse() else self.currentIndex()
        i = i if i.isValid() else self.currentIndex()
        return i.row() if i.isValid() else -1

    def button_box(self, picture, n):
        b = self.painter.px(36)
        return QRect(picture.right() - self.GAP - (n + 1) * b - n * 6, picture.bottom() - self.GAP - b, b, b)

    def _hit(self, pos):
        i = self.indexAt(pos)
        if not i.isValid():
            return -1, -1
        picture = self.painter.box(self.visualRect(i))
        for n in range(len(self.actions(i.data(ROLE)))):
            if self.button_box(picture, n).contains(pos):
                return i.row(), n
        return i.row(), -1

    def _point(self, hit):
        if hit != self.over:
            for row in {hit[0], self.over[0]} - {-1}:
                self.update(self.model().index(row, 0))
            self.over = hit

    def mouseMoveEvent(self, e):
        self._point(self._hit(e.position().toPoint()))
        super().mouseMoveEvent(e)

    def leaveEvent(self, e):
        self._point((-1, -1))
        super().leaveEvent(e)

    def mousePressEvent(self, e):
        hit = self._hit(e.position().toPoint())
        if e.button() == Qt.MouseButton.LeftButton and hit[1] >= 0:
            self.held = hit
            return
        super().mousePressEvent(e)

    def mouseReleaseEvent(self, e):
        held, self.held = self.held, (-1, -1)
        if held[1] < 0:
            return super().mouseReleaseEvent(e)
        if self._hit(e.position().toPoint()) == held:
            self.actions(self.model().rows[held[0]])[held[1]][2]()
            self.viewport().update()

    def mouseDoubleClickEvent(self, e):
        if self._hit(e.position().toPoint())[1] >= 0:       # a quick second press on a button is not "open"
            return self.mousePressEvent(e)
        super().mouseDoubleClickEvent(e)

    def viewportEvent(self, e):
        if e.type() == e.Type.ToolTip and self.over[1] >= 0 and self.over[0] < len(self.model().rows):
            found = self.actions(self.model().rows[self.over[0]])
            if self.over[1] < len(found):
                QToolTip.showText(e.globalPos(), found[self.over[1]][1], self)
                return True
        return super().viewportEvent(e)


class CardPainter(QStyledItemDelegate):
    PAD = 10

    def __init__(self, grid, card, width, height, round_):
        super().__init__(grid)
        self.grid, self.card, self.size, self.round = grid, card, (width, height), round_
        self.set_zoom(100)

    def set_zoom(self, percent):
        self.percent = percent
        self.w, self.h = (round(x * percent / 100) for x in self.size)

    def px(self, n):
        """A length that grows with the tile; words and buttons never get smaller than usual."""
        return round(n * max(100, self.percent) / 100)

    def sizeHint(self, *_):
        return QSize(self.w + 2 * self.PAD, self.h + 2 * self.PAD + self.px(44))

    def box(self, rect):
        return QRect(rect.x() + self.PAD, rect.y() + self.PAD, self.w, self.h)

    def paint(self, p, opt, i):
        c = self.card(i.data(ROLE))
        p.save()
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        on, over = opt.state & QStyle.StateFlag.State_Selected, opt.state & QStyle.StateFlag.State_MouseOver
        if on or over:
            p.setPen(QPen(QColor(P["accent" if on else "accent2"]), 1))
            p.setBrush(QColor(P["select" if on else "card"]))
            p.drawRoundedRect(opt.rect.adjusted(2, 2, -3, -3), 14, 14)
        box = self.box(opt.rect)
        draw_picture(p, box, c.picture, c.icon, box.width() / 2 if self.round else 10, c.part)
        if c.star:
            p.drawPixmap(box.x() + 8, box.y() + 8, icon_pixmap("star", self.px(20), P["accent"]))
        if i.row() == self.grid.over[0]:
            for n, (name, _tip, _fn) in enumerate(self.grid.actions(i.data(ROLE))):
                b, hot = self.grid.button_box(box, n), self.grid.over[1] == n
                p.setPen(QPen(QColor(P["accent"]), 1.5))
                p.setBrush(QColor(P["accent"] if hot else P["card"]))
                p.drawEllipse(b)
                s = self.px(18)
                p.drawPixmap(b.center() - QPoint(s // 2 - 1, s // 2 - 1), icon_pixmap(name, s, P["on_accent"] if hot else P["accent"]))
        plain = QFont(opt.font)
        if self.percent > 100:
            plain.setPixelSize(self.px(14))
        bold = QFont(plain)
        bold.setWeight(QFont.Weight.DemiBold)
        align = Qt.AlignmentFlag.AlignVCenter | (Qt.AlignmentFlag.AlignHCenter if self.round else Qt.AlignmentFlag.AlignLeft)
        for text, font, color, y in ((c.title, bold, "text", 6), (c.line, plain, "muted", 25)):
            p.setFont(font)
            p.setPen(QColor(P[color]))
            line = QRect(box.x() + 2, box.bottom() + self.px(y), self.w - 4, self.px(20))
            p.drawText(line, align, p.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, line.width()))
        p.restore()


def draw_picture(p, box, pm, icon_name, radius, part=0):
    """Fills the box; a wide picture in a tall box lies across the middle. A plain tile with an icon when there is none."""
    path = QPainterPath()
    path.addRoundedRect(box, radius, radius)
    p.save()
    p.setClipPath(path)
    p.fillRect(box, QColor(P["card_hi"]))
    if not pm:
        s = min(box.width() // 3, 160)
        p.drawPixmap(box.center().x() - s // 2, box.center().y() - s // 2, icon_pixmap(icon_name, s, P["muted"]))
    elif box.height() > box.width() * 1.2 and pm.width() >= pm.height():
        h = box.width() * pm.height() // pm.width()
        p.drawPixmap(QRect(box.x(), box.center().y() - h // 2, box.width(), h), pm)
    else:
        w = min(pm.width(), pm.height() * box.width() // box.height())
        h = min(pm.height(), pm.width() * box.height() // box.width())
        p.drawPixmap(box, pm, QRect((pm.width() - w) // 2, (pm.height() - h) // 2, w, h))
    if part:
        p.fillRect(QRect(box.x(), box.bottom() - 4, box.width(), 5), QColor(0, 0, 0, 150))
        p.fillRect(QRect(box.x(), box.bottom() - 4, round(box.width() * part), 5), QColor(P["accent"]))
    p.restore()
