"""In-app updates from this project's GitHub releases (no UI here; ui/updates.py shows it).

Only the copy the installer put in place (registered in HKCU\\Software\\SabljaPlayer) installs updates itself; a source
checkout or a copied folder gets the release page.
"""

import hashlib
import json
import os
import re
import sys
import tempfile
from urllib.request import Request, urlopen

from . import __version__

REPO_URL = "https://github.com/sabljarevic0314/Sablja-Player-App"
API = "https://api.github.com/repos/sabljarevic0314/Sablja-Player-App/releases/latest"
ASSET = "SabljaPlayer-Setup.exe"
AGENT = {"User-Agent": f"SabljaPlayer/{__version__}"}


def version_key(v):
    """'v1.4' / '1.4.0' -> (1, 4, 0)."""
    nums = [int(n) for n in re.findall(r"\d+", str(v or ""))][:3]
    return tuple(nums + [0] * (3 - len(nums)))


def newer(tag):
    return version_key(tag) > version_key(__version__)


def running_installed():
    if not getattr(sys, "frozen", False):
        return False
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\SabljaPlayer") as k:
            folder = str(winreg.QueryValueEx(k, "InstallDir")[0])
        return os.path.normcase(os.path.abspath(folder)) == os.path.normcase(os.path.dirname(os.path.abspath(sys.executable)))
    except OSError:
        return False


def latest():
    with urlopen(Request(API, headers=AGENT | {"Accept": "application/vnd.github+json"}), timeout=12) as r:
        j = json.load(r)
    asset = next((a for a in j.get("assets") or [] if str(a.get("name", "")).lower() == ASSET.lower()), {})
    return {"tag": str(j.get("tag_name") or "").strip(), "page": j.get("html_url") or f"{REPO_URL}/releases/latest",
            "notes": str(j.get("body") or "").strip()[:3000], "asset": asset}


def clean():
    """Delete installers this app has fetched: those of this version and older ones have done their work."""
    for name in os.listdir(tempfile.gettempdir()):
        if (m := re.fullmatch(r"SabljaPlayer-Setup-(v?[\d.]+)\.exe(\.part)?", name)) and not newer(m[1]):
            try:
                os.remove(os.path.join(tempfile.gettempdir(), name))
            except OSError:
                pass                    # it still runs: next time


def download(info):
    """The installer, in %TEMP%. It is run only when its size and SHA-256 are what GitHub says."""
    asset = info.get("asset") or {}
    url, digest = str(asset.get("browser_download_url") or ""), str(asset.get("digest") or "")
    if not url.startswith(f"{REPO_URL}/releases/download/"):
        raise RuntimeError("unexpected download address")
    if not digest.startswith("sha256:"):
        raise RuntimeError("the release has no checksum")
    tag = re.sub(r"[^0-9A-Za-z._-]+", "_", info.get("tag") or "latest")
    dest = os.path.join(tempfile.gettempdir(), f"SabljaPlayer-Setup-{tag}.exe")
    part, h, size = dest + ".part", hashlib.sha256(), 0
    try:
        with urlopen(Request(url, headers=AGENT), timeout=60) as r, open(part, "wb") as f:
            while chunk := r.read(1 << 16):
                f.write(chunk)
                h.update(chunk)
                size += len(chunk)
        if asset.get("size") and size != int(asset["size"]):
            raise RuntimeError("the download is not complete")
        if h.hexdigest() != digest[7:].lower():
            raise RuntimeError("the checksum does not match")
        os.replace(part, dest)
    finally:
        if os.path.exists(part):
            os.remove(part)
    return dest
