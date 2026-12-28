"""Sablja Player - entry point.   Run:  .venv\\Scripts\\python main.py [files or folders]"""

import ctypes
import os
import sys

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from player import winapi
from player.config import APP_ID, APP_NAME


def main():
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(f"Sablja.{APP_ID}")
    QApplication.setAttribute(Qt.ApplicationAttribute.AA_DontCreateNativeWidgetSiblings)
    app = QApplication(sys.argv[:1])
    app.setApplicationName(APP_NAME)
    app.setStyle("Fusion")
    paths = [os.path.abspath(p) for p in sys.argv[1:] if os.path.exists(p)]
    window = None
    waiting = []
    single = winapi.Single(lambda files: window.from_outside(files) if window else waiting.append(files))
    if single.hand_over(paths):
        return 0
    single.listen()

    from player.library import Library
    from player.ui import theme
    from player.ui.window import Window
    lib = Library()
    theme.apply(app, lib.get("theme"))
    window = Window(lib)
    window.show()
    if paths:
        window.open_paths(paths, add=False)
    elif lib.get("restore_queue"):
        window.control.restore_session()
    for files in waiting:
        window.from_outside(files)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
