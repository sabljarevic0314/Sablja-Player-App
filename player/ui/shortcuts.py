"""Every shortcut, by the section it works in. Shown with F1, by the keyboard button on top, and in Settings."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QGridLayout, QHBoxLayout, QScrollArea, QVBoxLayout, QWidget

from .core import button, label, row

GROUPS = (
    ("Everywhere", (("Space", "play / pause"), ("← →", "5 seconds back / forward; with Shift 1 minute"), ("0 – 9", "jump to 0 % – 90 %"),
                    ("Ctrl + ← →", "previous / next"), ("Ctrl + ↑ ↓", "volume"), ("M", "mute"), ("S / R", "shuffle / repeat"),
                    ("[ ] and Backspace", "slower, faster, normal speed"), ("E", "sound: equaliser, speed, pitch"),
                    ("Ctrl + 1 2 3 4", "Music, Videos, Streaming, Settings"), ("Ctrl + F", "search in the open section"),
                    ("Ctrl + O", "open files"), ("Ctrl + M", "mini player"), ("Esc or Alt + ←", "back"), ("F1", "this list"))),
    ("Music", (("Enter", "play the selected song, open the folder"), ("Q", "add the selection to the queue"), ("J", "show the song that plays"),
               ("Ctrl + S", "save the queue as a playlist"), ("Delete", "take out of the queue or playlist"), ("Ctrl + A", "select everything"))),
    ("Videos", (("Enter", "play, or open the series"), ("W", "watched / not watched"), ("Delete", "remove from the library (the file stays)"),
                ("Ctrl + N", "add files to the open tab"), ("Ctrl + Shift + N", "add a folder to the open tab"))),
    ("Streaming", (("Enter", "open the title"), ("P", "play its best source at once"), ("L", "add to or remove from My list"),
                   ("W", "watched / not watched"), ("Ctrl + + / −", "bigger / smaller posters and text; Ctrl + 0: as usual"))),
    ("While a video plays", (("F, F11, double click", "full screen"), ("A / C", "next sound track / next subtitles"),
                             ("U", "show or hide the list or the sources"), ("O", "stream: try another source"),
                             ("G / H", "subtitles earlier / later"), ("J / K", "sound earlier / later"), ("T", "go to a time"),
                             ("B", "loop a part: start, end, off"), (", .", "one picture back / forward"), ("X", "shape of the picture"),
                             ("P", "take a picture"), ("I", "about this video"), ("Page Up / Down", "next / previous chapter"))),
    ("Mini player", (("L", "show or hide the list"), ("Enter", "play the selected song"), ("Delete", "take it out of the queue or playlist"),
                     ("Esc", "back to the full player"))),
)


def table(rows):
    w = QWidget()
    grid = QGridLayout(w)
    grid.setContentsMargins(0, 0, 0, 0)
    grid.setHorizontalSpacing(18)
    grid.setVerticalSpacing(7)
    for n, (key, what) in enumerate(rows):
        grid.addWidget(label(key, "key"), n, 0, Qt.AlignmentFlag.AlignLeft)
        grid.addWidget(label(what, muted=True, wrap=True), n, 1)
    grid.setColumnStretch(1, 1)
    return w


class Shortcuts(QDialog):
    def __init__(self, ctx):
        super().__init__(ctx)
        self.setWindowTitle("Keyboard shortcuts")
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        body, columns = QWidget(), QHBoxLayout()
        columns.setSpacing(36)
        for names in (("Everywhere", "Mini player"), ("While a video plays",), ("Music", "Videos", "Streaming")):
            column = QVBoxLayout()
            column.setSpacing(10)
            for name, rows in GROUPS:
                if name in names:
                    column.addWidget(label(name, "group"))
                    column.addWidget(table(rows))
                    column.addSpacing(10)
            column.addStretch()
            columns.addLayout(column, 1)
        body.setLayout(columns)
        scroll = QScrollArea(widgetResizable=True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(body)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 18, 14, 16)
        lay.addWidget(scroll, 1)
        lay.addWidget(row(None, button("Close", self.close, primary=True)))
        self.resize(1100, min(760, ctx.screen().availableGeometry().height() - 80))
