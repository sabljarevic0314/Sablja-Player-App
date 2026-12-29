"""Colours, icons and the style sheet. Same look as the other Sablja apps: nav rail, near-black cards, one accent."""

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QGuiApplication, QIcon, QPainter, QPalette, QPixmap

from ..config import ASSETS

PALETTES = {
    "Black": dict(bg="#0f1012", surface="#16171b", card="#1d1f24", card_hi="#26292f", line="#2a2d33", text="#e7e9ed", muted="#9298a3",
                  accent="#b39dff", on_accent="#1c1038", select="#352d52"),
    "White": dict(bg="#eef0f3", surface="#f7f8fa", card="#ffffff", card_hi="#e3e6eb", line="#d4d8de", text="#1f2126", muted="#5f6570",
                  accent="#5b3fd1", on_accent="#ffffff", select="#ddd6f8"),
}
P = dict(PALETTES["Black"])         # the palette in use

# Windows' own icon font (Windows 11: Segoe Fluent Icons, Windows 10: Segoe MDL2 Assets, same characters)
ICONS = dict(play="\ue768", pause="\ue769", prev="\ue892", next="\ue893", shuffle="\ue8b1", repeat="\ue8ee", repeat_one="\ue8ed",
             volume="\ue767", mute="\ue74f", full="\ue740", window="\ue73f", search="\ue721", folder="\ue8b7", artist="\ue77b",
             album="\ue93c", song="\uec4f", playlist="\ue90b", settings="\ue713", video="\ue714", queue="\uea37", tracks="\ued1f",
             add="\ue710", delete="\ue74d", back="\ue72b", refresh="\ue72c", open="\ue8e5", music="\uec4f", stop="\ue71a", now="\ue7f4",
             history="\ue81c", up="\ue74a", edit="\ue70f", export="\ue74e", globe="\ue774")


def icon_font(px):
    names = QFontDatabase.families()
    f = QFont("Segoe Fluent Icons" if "Segoe Fluent Icons" in names else "Segoe MDL2 Assets")
    f.setPixelSize(px)
    return f


def icon_pixmap(name, size, color):
    ratio = QGuiApplication.primaryScreen().devicePixelRatio() if QGuiApplication.primaryScreen() else 1
    pm = QPixmap(QSize(size, size) * ratio)
    pm.setDevicePixelRatio(ratio)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
    p.setFont(icon_font(round(size * 0.92)))
    p.setPen(QColor(color))
    p.drawText(QRectF(0, 0, size, size), Qt.AlignmentFlag.AlignCenter, ICONS[name])
    p.end()
    return pm


def icon(name, size=20, color=None, on=None):
    """on: colour while the button is checked."""
    i = QIcon(icon_pixmap(name, size, color or P["text"]))
    i.addPixmap(icon_pixmap(name, size, P["muted"]), QIcon.Mode.Disabled)
    if on:
        i.addPixmap(icon_pixmap(name, size, on), QIcon.Mode.Normal, QIcon.State.On)
    return i


def apply(app, name):
    P.update(PALETTES.get(name, PALETTES["Black"]))
    app.styleHints().setColorScheme(Qt.ColorScheme.Light if name == "White" else Qt.ColorScheme.Dark)     # the title bar too
    pal = QPalette()
    for role, c in (("Window", "bg"), ("Base", "surface"), ("AlternateBase", "card"), ("Text", "text"), ("WindowText", "text"),
                    ("ButtonText", "text"), ("Button", "card"), ("Highlight", "select"), ("HighlightedText", "text"),
                    ("ToolTipBase", "card_hi"), ("ToolTipText", "text"), ("PlaceholderText", "muted"), ("Accent", "accent"),
                    ("Link", "accent")):
        pal.setColor(getattr(QPalette.ColorRole, role), QColor(P[c]))
    app.setPalette(pal)
    marks = {"down": (ASSETS / "down.png").as_posix(), "tick": (ASSETS / f"tick_{'light' if name == 'White' else 'dark'}.png").as_posix()}
    app.setStyleSheet(QSS % (P | marks))


QSS = """
* { font-family: "Segoe UI Variable Text", "Segoe UI"; font-size: 14px; }
QMainWindow, QDialog, #page { background: %(bg)s; }
QLabel { background: transparent; color: %(text)s; }
QLabel[muted="true"] { color: %(muted)s; font-size: 13px; }
QLabel#title { font-size: 24px; font-weight: 700; }
QLabel#section { font-size: 15px; font-weight: 600; }
QToolTip { background: %(card_hi)s; color: %(text)s; border: 1px solid %(line)s; padding: 4px 6px; }
#nav { background: %(surface)s; }
#nav QToolButton { border: none; border-radius: 12px; padding: 8px 2px; color: %(muted)s; font-size: 12px; }
#nav QToolButton:hover { background: %(card_hi)s; }
#nav QToolButton:checked { background: %(select)s; color: %(text)s; }
#bar { background: %(surface)s; border-top: 1px solid %(line)s; }
#bar QToolButton, #flat { border: none; border-radius: 18px; padding: 8px; background: transparent; }
#bar QToolButton:hover, #flat:hover { background: %(card_hi)s; }
#bar QToolButton#play { background: %(accent)s; border-radius: 22px; padding: 11px; }
#bar QToolButton::menu-indicator { image: none; }
#card { background: %(card)s; border-radius: 16px; }
QPushButton { background: %(card)s; color: %(text)s; border: 1px solid %(line)s; border-radius: 10px; padding: 7px 14px; }
QPushButton:hover { background: %(card_hi)s; }
QPushButton:focus { border-color: %(accent)s; }
QPushButton:disabled { color: %(muted)s; }
QPushButton#primary { background: %(accent)s; color: %(on_accent)s; border-color: %(accent)s; font-weight: 600; }
QPushButton#tab { border: none; background: transparent; color: %(muted)s; padding: 7px 16px; border-radius: 10px; }
QPushButton#tab:hover { background: %(card_hi)s; }
QPushButton#tab:checked { background: %(select)s; color: %(text)s; }
QLineEdit { background: %(card)s; border: 1px solid %(line)s; border-radius: 10px; padding: 7px 10px; color: %(text)s;
            selection-background-color: %(select)s; selection-color: %(text)s; }
QLineEdit:focus { border-color: %(accent)s; }
QComboBox { background: %(card_hi)s; border: 1px solid %(line)s; border-radius: 8px; padding: 6px 10px; min-width: 150px; }
QComboBox:focus { border-color: %(accent)s; }
QComboBox::drop-down { border: none; width: 22px; }
QComboBox QAbstractItemView { background: %(card_hi)s; border: 1px solid %(line)s; selection-background-color: %(select)s; outline: 0; }
QComboBox::down-arrow { image: url("%(down)s"); width: 14px; height: 14px; }
QCheckBox { spacing: 10px; }
QCheckBox::indicator { width: 18px; height: 18px; border: 1px solid %(muted)s; border-radius: 5px; background: transparent; }
QCheckBox::indicator:hover, QCheckBox::indicator:focus { border-color: %(accent)s; }
QCheckBox::indicator:checked { background: %(accent)s; border-color: %(accent)s; image: url("%(tick)s"); }
QAbstractItemView { background: transparent; border: none; outline: 0; }
QTableView::item { border: none; padding: 0 8px; }
QListView::item:hover { background: %(card)s; }
QTableView::item:selected, QListView::item:selected { background: %(select)s; color: %(text)s; }
QListView#names::item { padding: 9px 10px; border-radius: 10px; }
QHeaderView::section { background: %(bg)s; color: %(muted)s; border: none; border-bottom: 1px solid %(line)s; padding: 6px 8px;
                       font-size: 12px; }
QMenu { background: %(card_hi)s; border: 1px solid %(line)s; padding: 6px; }
QMenu::item { padding: 7px 26px 7px 14px; border-radius: 6px; }
QMenu::item:selected { background: %(select)s; }
QMenu::item:disabled { color: %(muted)s; }
QMenu::separator { height: 1px; background: %(line)s; margin: 5px 8px; }
QSlider { min-height: 22px; background: transparent; }
QSlider::groove:horizontal { height: 4px; border-radius: 2px; background: %(line)s; }
QSlider::sub-page:horizontal { height: 4px; border-radius: 2px; background: %(accent)s; }
QSlider::sub-page:horizontal:disabled { background: %(line)s; }
QSlider::handle:horizontal { width: 14px; height: 14px; margin: -5px 0; border-radius: 7px; background: %(text)s; }
QSlider::handle:horizontal:disabled { background: %(line)s; }
QScrollBar:vertical { width: 12px; background: transparent; }
QScrollBar::handle:vertical { background: %(line)s; min-height: 40px; border-radius: 4px; margin: 2px; }
QScrollBar::handle:vertical:hover { background: %(muted)s; }
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page { background: none; height: 0; }
QScrollArea, QScrollArea > QWidget > QWidget { background: transparent; border: none; }
#toast { background: %(card_hi)s; color: %(text)s; border: 1px solid %(line)s; border-radius: 12px; padding: 10px 16px; }
"""
