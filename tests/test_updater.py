import hashlib
import io

import pytest

from player import __version__, updater


def test_versions():
    assert updater.newer("v99.0") and not updater.newer("v" + __version__) and not updater.newer("v0.9")


def test_download_runs_only_what_matches(monkeypatch, tmp_path):
    data = b"setup" * 1000
    monkeypatch.setattr(updater.tempfile, "gettempdir", lambda: str(tmp_path))
    monkeypatch.setattr(updater, "urlopen", lambda *a, **k: io.BytesIO(data))
    asset = {"browser_download_url": updater.REPO_URL + "/releases/download/v9/x.exe", "size": len(data),
             "digest": "sha256:" + hashlib.sha256(data).hexdigest()}
    assert open(updater.download({"tag": "v9", "asset": asset}), "rb").read() == data
    for bad in ({"digest": "sha256:" + "0" * 64}, {"digest": ""}, {"size": 1}, {"browser_download_url": "https://example.com/x.exe"}):
        with pytest.raises(RuntimeError):
            updater.download({"tag": "v8", "asset": asset | bad})
    assert not list(tmp_path.glob("*v8*"))


def test_used_installers_are_deleted(monkeypatch, tmp_path):
    monkeypatch.setattr(updater.tempfile, "gettempdir", lambda: str(tmp_path))
    old = [f"SabljaPlayer-Setup-v{__version__}.exe", "SabljaPlayer-Setup-v0.9.0.exe", "SabljaPlayer-Setup-v0.9.0.exe.part"]
    keep = ["SabljaPlayer-Setup-v99.0.exe", "SabljaMangaReaderApp-Setup-0.1.0.exe", "SabljaPlayer-Setup-mine.exe"]
    for name in old + keep:
        (tmp_path / name).write_bytes(b"x")
    updater.clean()
    assert sorted(f.name for f in tmp_path.iterdir()) == sorted(keep)
