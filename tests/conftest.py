import os
import sys
import tempfile
from pathlib import Path

os.environ["SABLJA_DATA_DIR"] = tempfile.mkdtemp(prefix="sablja-player-test-")      # never the real library
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).parent.parent))

import pytest  # noqa: E402
from PySide6.QtCore import QEventLoop, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

CLIPS = Path(__file__).parent / "clips"


@pytest.fixture(scope="session")
def app():
    yield QApplication.instance() or QApplication([])


def wait(cond, seconds=6):
    """Run the event loop until cond() holds."""
    loop, tick, end = QEventLoop(), QTimer(interval=10), QTimer(singleShot=True, interval=int(seconds * 1000))
    tick.timeout.connect(lambda: cond() and loop.quit())
    end.timeout.connect(loop.quit)
    tick.start()
    end.start()
    if not cond():
        loop.exec()
    return bool(cond())


@pytest.fixture
def clip():
    return lambda name: str(CLIPS / name)


@pytest.fixture
def lib(tmp_path):
    from player.library import Library
    x = Library(tmp_path / "test.db")
    x.set("folders", [])
    yield x
    x.close()


@pytest.fixture
def control(app, lib):
    from player.control import Control
    from player.engine import Engine
    e = Engine(vo="null", ao="null", gpu_context="auto")
    c = Control(e, lib)
    yield c
    c.saver.stop()
    e.close()
