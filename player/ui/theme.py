"""Colours, icons and the style sheet: neon pink and cyan on black, and the same two inks on white."""

from functools import lru_cache

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QGuiApplication, QIcon, QPainter, QPalette, QPen, QPixmap

from ..config import ASSETS

PALETTES = {
    # neon signs at night: pink leads, cyan answers
    "Black": dict(bg="#050408", surface="#0b0912", card="#14101f", card_hi="#211a33", line="#33284d", text="#f5f0ff", muted="#a096bb",
                  accent="#ff2e97", accent2="#1ce8ff", on_accent="#1a0010", select="#40103a"),
    # the same two inks printed on white: deep enough to read
    "White": dict(bg="#f8f4fb", surface="#ffffff", card="#ffffff", card_hi="#f0e7f6", line="#dccfe6", text="#1c1326", muted="#675a76",
                  accent="#cf006d", accent2="#007891", on_accent="#ffffff", select="#ffd9ec"),
}
P = dict(PALETTES["Black"])         # the palette in use

# Windows' own icon font (Windows 11: Segoe Fluent Icons, Windows 10: Segoe MDL2 Assets, same characters)
ICONS = dict(play="\ue768", pause="\ue769", prev="\ue892", next="\ue893", shuffle="\ue8b1", repeat="\ue8ee", repeat_one="\ue8ed",
             volume="\ue767", mute="\ue74f", full="\ue740", window="\ue73f", search="\ue721", folder="\ue8b7", artist="\ue77b",
             album="\ue93c", song="\uec4f", playlist="\ue90b", settings="\ue713", video="\ue714", queue="\uea37", tracks="\ued1f",
             add="\ue710", delete="\ue74d", back="\ue72b", refresh="\ue72c", open="\ue8e5", music="\uec4f", stop="\ue71a", now="\ue7f4",
             history="\ue81c", up="\ue74a", edit="\ue70f", export="\ue74e", globe="\ue774", effects="\ue9e9", mini="\ue8a7", heart="\ueb52", sun="\ue706", moon="\ue708", download="\ue896", star="\ue735", star_off="\ue734",
             more="\ue712", close="\ue711", check="\ue73e", camera="\ue722", info="\ue946", pip="\ue8a7", link="\ue71b",
             keyboard="\ue765", minimize="\ue921", maximize="\ue922", restore="\ue923", shut="\ue8bb", film="\ue8b2", tv="\ue7f4", plug="\uea86",
             bigger="\ue8a3", smaller="\ue71f")


def icon_font(px):
    names = QFontDatabase.families()
    f = QFont("Segoe Fluent Icons" if "Segoe Fluent Icons" in names else "Segoe MDL2 Assets")
    f.setPixelSize(px)
    return f


def icon_pixmap(name, size, color):
    return _pixmap(name, size, color, QGuiApplication.primaryScreen().devicePixelRatio() if QGuiApplication.primaryScreen() else 1)


@lru_cache(512)                     # lists ask for the same few on every repaint
def _pixmap(name, size, color, ratio):
    pm = QPixmap(QSize(size, size) * ratio)
    pm.setDevicePixelRatio(ratio)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    if name == "enqueue":                       # Windows' font has none that reads as "to the list": three lines and a plus
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(QColor(color), max(1.2, size / 12), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        for x1, y1, x2, y2 in ((.08, .2, .8, .2), (.08, .48, .8, .48), (.08, .76, .42, .76), (.76, .62, .76, .98), (.58, .8, .94, .8)):
            p.drawLine(QPointF(x1 * size, y1 * size), QPointF(x2 * size, y2 * size))
        p.end()
        return pm
    p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
    p.setFont(icon_font(round(size * 0.92)))
    p.setPen(QColor(color))
    p.drawText(QRectF(0, 0, size, size), Qt.AlignmentFlag.AlignCenter, ICONS[name])
    p.end()
    return pm


def icon(name, size=20, color=None, on=None):
    """on: colour while the button is checked."""
    return _icon(name, size, color or P["text"], on, P["muted"])


@lru_cache(512)
def _icon(name, size, color, on, off):
    i = QIcon(icon_pixmap(name, size, color))
    i.addPixmap(icon_pixmap(name, size, off), QIcon.Mode.Disabled)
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
                    ("Link", "accent2")):
        pal.setColor(getattr(QPalette.ColorRole, role), QColor(P[c]))
    app.setPalette(pal)
    marks = {"neon": P["accent"] if name == "White" else
             f"qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 {P['accent']}, stop:1 #ff6ac1)",
             "down": (ASSETS / "down.png").as_posix(), "tick": (ASSETS / f"tick_{'light' if name == 'White' else 'dark'}.png").as_posix()}
    app.setStyleSheet(QSS % (P | marks))


QSS = """
* { font-family: "Segoe UI Variable Text", "Segoe UI"; font-size: 14px; }
QMainWindow, #page { background: %(bg)s; }
QDialog { background: %(surface)s; }
QLabel { background: transparent; color: %(text)s; }
QLabel[muted="true"] { color: %(muted)s; font-size: 13px; }
QLabel#title { font-size: 24px; font-weight: 700; }
QLabel#section { font-size: 15px; font-weight: 600; }
QToolTip { background: %(card_hi)s; color: %(text)s; border: 1px solid %(line)s; padding: 4px 6px; }
#nav { background: %(surface)s; border-right: 1px solid %(line)s; }
#nav QToolButton { border: 1px solid transparent; border-radius: 12px; padding: 8px 2px; color: %(muted)s; font-size: 12px; }
#topbar { background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 %(select)s, stop:0.35 %(surface)s, stop:1 %(surface)s);
          border-bottom: 1px solid qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 %(accent)s, stop:1 %(accent2)s); }
#topbar #flat { border-radius: 10px; padding: 7px; }
#divider { background: %(line)s; }
#frame, #shut { border: none; border-radius: 8px; background: transparent; }
#frame:hover { background: %(card_hi)s; }
#shut:hover { background: #e81123; }
QLabel#group { font-size: 15px; font-weight: 700; color: %(accent)s; }
QLabel#key { color: %(accent2)s; background: %(card_hi)s; border: 1px solid %(line)s; border-radius: 6px; padding: 2px 8px; font-size: 12px; font-weight: 600; }
QProgressBar#loading { background: %(line)s; border: none; border-radius: 3px; }
QProgressBar#loading::chunk { border-radius: 3px; background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 %(accent)s, stop:1 %(accent2)s); }
#rail { background: %(card)s; border: 1px solid %(accent2)s; border-radius: 12px; }
#rail QToolButton { border: none; border-radius: 13px; padding: 5px; }
#rail QLabel { font-size: 14px; font-weight: 600; }
#rail QLabel[muted="true"] { font-size: 12px; font-weight: 400; }
#nav QToolButton:hover { background: %(card_hi)s; }
#nav QToolButton:checked { background: %(select)s; color: %(text)s; border-color: %(accent)s; }
#bar { background: %(surface)s; border-top: 1px solid %(line)s; }
#bar QToolButton, #flat { border: none; border-radius: 18px; padding: 8px; background: transparent; }
#bar QToolButton:hover, #flat:hover { background: %(card_hi)s; }
#bar QToolButton#play, #mini QToolButton#play { background: %(neon)s; border-radius: 22px; padding: 11px; }
#mini { background: %(bg)s; border: 1px solid %(accent)s; }
#mini QToolButton { border: none; border-radius: 18px; padding: 8px; }
#mini QToolButton:hover { background: %(card_hi)s; }
QPushButton#pill { border: 1px solid %(accent2)s; border-radius: 11px; padding: 3px 11px; color: %(accent2)s; background: transparent;
                   font-size: 13px; font-weight: 600; }
QPushButton#pill:hover { background: %(card_hi)s; }
QPushButton#overlay { background: %(accent)s; color: %(on_accent)s; border: 2px solid %(accent2)s; border-radius: 0; padding: 9px 16px;
                      font-weight: 700; }
#bar QToolButton::menu-indicator { image: none; }
#card { background: %(card)s; border: 1px solid %(line)s; border-radius: 16px; }
QPushButton { background: %(card)s; color: %(text)s; border: 1px solid %(line)s; border-radius: 10px; padding: 7px 14px; }
QPushButton:hover { background: %(card_hi)s; border-color: %(accent2)s; }
QPushButton:focus { border-color: %(accent)s; }
QPushButton:disabled { color: %(muted)s; }
QPushButton#primary { background: %(neon)s; color: %(on_accent)s; border-color: %(accent)s; font-weight: 600; }
QPushButton#back { background: %(select)s; border: 2px solid %(accent)s; border-radius: 12px; padding: 8px 20px 8px 14px; font-size: 16px; font-weight: 700; }
QPushButton#back:hover { background: %(card_hi)s; border-color: %(accent2)s; }
QPushButton#tab { border: none; border-bottom: 3px solid transparent; border-radius: 0; background: transparent; color: %(muted)s;
                  padding: 8px 12px 6px 12px; font-weight: 600; }
QPushButton#tab:hover { color: %(accent2)s; border-bottom-color: %(line)s; }
QPushButton#tab:checked { color: %(text)s; border-bottom: 3px solid %(accent)s;
                          background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 transparent, stop:1 %(select)s); }
QPushButton#chip { border: 1px solid %(line)s; border-radius: 13px; padding: 4px 10px; font-size: 12px; background: transparent; }
QPushButton#chip:hover { border-color: %(accent2)s; }
QPushButton#chip:checked { background: %(select)s; border-color: %(accent)s; }
QLineEdit { background: %(card)s; border: 1px solid %(line)s; border-radius: 10px; padding: 7px 10px; color: %(text)s;
            selection-background-color: %(select)s; selection-color: %(text)s; }
QLineEdit:focus { border-color: %(accent)s; }
QComboBox { background: %(card_hi)s; border: 1px solid %(line)s; border-radius: 8px; padding: 6px 10px; min-width: 150px; }
QComboBox:focus { border-color: %(accent)s; }
QComboBox { combobox-popup: 0; }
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
QMenu { background: %(card)s; border: 1px solid %(accent)s; padding: 6px; menu-scrollable: 1; }
QMenu::item { padding: 7px 26px 7px 14px; border-radius: 6px; }
QMenu::item:selected { background: %(select)s; }
QMenu::item:disabled { color: %(muted)s; }
QMenu::separator { height: 1px; background: %(line)s; margin: 5px 8px; }
QSlider { min-height: 22px; background: transparent; }
QSlider::groove:horizontal { height: 5px; border-radius: 2px; background: %(line)s; }
QSlider::sub-page:horizontal { height: 5px; border-radius: 2px;
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 %(accent)s, stop:1 %(accent2)s); }
QSlider::sub-page:horizontal:disabled { background: %(line)s; }
QSlider::handle:horizontal { width: 14px; height: 14px; margin: -5px 0; border-radius: 7px; background: %(text)s; }
QSlider::handle:horizontal:disabled { background: %(line)s; }
QScrollBar:vertical { width: 12px; background: transparent; }
QScrollBar::handle:vertical { background: %(line)s; min-height: 40px; border-radius: 4px; margin: 2px; }
QScrollBar::handle:vertical:hover { background: %(accent)s; }
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page { background: none; height: 0; }
QScrollArea, QScrollArea > QWidget > QWidget { background: transparent; border: none; }
#toast { background: %(card_hi)s; color: %(text)s; border: 1px solid %(accent2)s; border-radius: 12px; padding: 10px 16px; }
"""
