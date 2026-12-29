"""Paths, defaults and app metadata (no imports of app code)."""

import os
import sys
from pathlib import Path

APP_NAME = "Sablja Player"
APP_ID = "SabljaPlayer"
BASE = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))      # code, or the build's _internal
ASSETS = BASE / "assets"
ENGINE = BASE / "engine"                                                          # libmpv-2.dll
DATA = Path(os.environ.get("SABLJA_DATA_DIR") or Path(os.environ.get("LOCALAPPDATA") or Path.home()) / APP_NAME)
DB_FILE = DATA / "player.db"
COVERS = DATA / "covers"

DEFAULTS = {
    "theme": "Black",
    "folders": ["D:\\Muzika"],      # the music library; only ever read
    "video_folders": [],            # films and shows; only ever read
    "video_files": [],              # single videos added by hand
    "video_kinds": {},              # folder or file -> films / shows / anime, where the user has said which
    "artist_info": True,            # pictures and a few words about artists, from Deezer and Wikipedia
    "torrent_cache_gb": 0,          # what streamed torrents may keep on the drive; the oldest go first; 0: no limit
    "addon_urls": [],               # Stremio-compatible streaming add-ons
    "audio_lang": "",               # "" is the file's own first choice, else a name from control.LANGUAGES
    "sub_lang": "",
    "video_hidden": [],             # taken out of the library although their folder is in it
    "mini_list": True,              # the mini player shows its list
    "mini_size": [420, 540],
    "stream_quality": "all",        # all / 4K / 1080p / 720p / SD: which sources are shown and played
    "stream_seeders": 0,            # torrents that fewer people share are neither shown nor played; 0: all are
    "stream_card": 100,             # size of the posters in Streaming, percent
    "download_folder": "",          # where films and episodes from Streaming are saved; "" asks
    "scan_on_start": True,
    "update_auto": True,            # look for a newer version once a day (installed or built app)
    "media_keys": True,             # play/pause/next keys work while another window is in front
    "resume": True,                 # continue long files where they stopped
    "restore_queue": True,
    "replaygain": "no",             # no / track / album
    "hwdec": True,
    "sub_size": 100,
    "sub_codepage": "cp1250",       # for subtitles that are not UTF-8: cp1250 Latin, cp1251 Cyrillic, cp1252 Western
    "volume": 80,
    "eq": [0] * 10,                 # dB per band
    "pitch_follows": False,         # "slowed" and "sped up": the pitch moves with the speed
    "muted": False,
    "shuffle": False,
    "repeat": "off",                # off / all / one
}
