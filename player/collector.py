"""Python's garbage collector, kept on the UI's thread.

By itself the collector runs on whichever thread happens to create objects: here also mpv's event thread, the scanner and the
cover loaders. When it then finds dead Qt objects (timers, event loops) it destroys them on the wrong thread and the app
crashes with an access violation, rarely and at random. So the automatic collector is off and a timer does its work.
"""

import gc

from PySide6.QtCore import QCoreApplication, QObject, QTimer


class Collector(QObject):
    def __init__(self, app):
        super().__init__(app)
        gc.disable()
        self.ticks = 0
        self.timer = QTimer(self, interval=1000, timeout=self.run)
        self.timer.start()

    def run(self):
        self.ticks += 1
        if self.ticks % 60 == 0:
            gc.collect()
        elif gc.get_count()[0] > 2000:
            gc.collect(1)


def start():
    app = QCoreApplication.instance()
    if not getattr(app, "collector", None):
        app.collector = Collector(app)
