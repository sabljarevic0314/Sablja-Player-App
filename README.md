<p align="center"><img src="assets/icon.png" width="128" alt="Sablja Player"></p>

# Sablja Player

**One player for music and video on Windows.** It replaces Winamp and VLC for files on your own PC: no account and no
tracking. It only reads your media files and never changes, moves or deletes them. It goes online only for the Streaming
page and to look for updates (which you can turn off).

## Start

Download `SabljaPlayer-Setup.exe` from the [latest release](https://github.com/sabljarevic0314/Sablja-Player-App/releases/latest)
and run it. It installs for your user, without admin rights. Windows may warn that the publisher is unknown, because the
installer is not signed.

**Updates**: the installed app looks once a day, asks, downloads the new setup, checks it and installs it over the old one.
Your library and settings stay. **Settings → Updates** has a manual check.

The first start reads the tags of everything in `D:\Muzika` (about 40 seconds for 3,700 songs). After that only new and
changed files are read. Other folders: **Settings → Music folders**.

To open files from Explorer: **Settings → Windows → Add to "Open with"**. To make the app the default player, choose it
afterwards in Windows' default apps. If you move the folder, press the button again.

## What it does

- **Music**: browse by folder, artist, album or song. Search ignores accents and accepts Cyrillic (`djordje` finds *Đorđe*).
- **Queue**: play now, play next, add, drag to reorder, shuffle, repeat all or one. Songs follow each other without a gap.
- **Playlists**: right-click any song, album, artist or folder. M3U import and export.
- **Video**: subtitles (inside the file, next to it, or dropped on the picture), audio tracks, speed, full screen, decoding
  on the graphics card.
- **Films and shows** from your own folders (**Settings → Video folders**): pictures, seasons, watched marks, and the next
  episode by itself. Shows are recognised by names like `Show S01E02`, `Show 1x02` or `Show\Season 1\02 - Name`. The picture
  is a `poster.jpg` next to the video, else a frame from the video. Nothing is looked up online.
- **Continue watching**: everything unfinished, and the next episode of each show.
- **Resume**: videos, and audio longer than 20 minutes, continue where they stopped. The last queue comes back, paused.
- **Drag and drop**: files and folders play at once; on the Queue page or an open playlist they are added.
- **Media keys** work while another window is in front.
- **Streaming**: Movies, Series and Anime as poster walls with search, genres, episode lists and sources, from
  Stremio-compatible add-ons (Add-ons tab; paste a manifest, configure-page or `stremio://` link). Cinemeta fills Movies and
  Series, Anime Kitsu fills Anime; Torrentio has no catalog, only sources. Direct HTTP/HTTPS sources play in the player.
  Torrent results are listed but cannot be played.
- **Player**: opens by itself when you play a stream, with -10s / +10s buttons, an episode list with Previous and Next, the next
  episode at the end of one, and subtitles (in the file, from a file, or from the OpenSubtitles add-on).

Formats: MP3, FLAC, M4A/AAC, OGG, Opus, WAV, WMA, APE, WavPack and more; MKV, MP4, AVI, MOV, WebM, WMV, MPEG, TS, FLV and more,
with H.264, H.265, AV1, VP9 and older codecs.

### Keys

| Key | Action |
| --- | --- |
| **Space** | play / pause |
| **← →**, with **Shift** | 5 seconds, 1 minute |
| **Ctrl + ← →** | previous / next |
| **Ctrl + ↑ ↓**, **M** | volume, mute |
| **F**, **F11** or double click, **Esc** | full screen, leave it |
| **S**, **R** | shuffle, repeat |
| **A**, **C** | next audio track, next subtitles |
| **G H**, **J K** | subtitle timing, sound timing |
| **[ ]**, **Backspace** | slower / faster, normal speed |
| **, .** | one frame back / forward |
| **Ctrl + F**, **Ctrl + O** | search, open files |

If old subtitles show the wrong letters, change **Settings → Video → Older subtitle files are written in**.

## Your data

Library, playlists, positions and settings are in `%LOCALAPPDATA%\Sablja Player`, with small copies of covers. Deleting that
folder resets the app; your media is not touched.

## Engine and licences

Playback is **[mpv](https://mpv.io) as a library (libmpv 0.36)** with **FFmpeg 6.0**, in `engine\libmpv-2.dll`. This is the LGPL
build made by the media_kit project, under **LGPL 2.1 or later**. Local playback stays restricted to local files, including
when a local playlist points at an internet address. Direct HTTP(S) playback is enabled only after the user selects a stream
from the Streaming page.

The rest: Qt through PySide6 (LGPL 3), python-mpv (LGPL 2.1 or later) and TinyTag for tags (MIT). The licence texts are
in `licenses`. The app's own code is under [LICENSE](LICENSE), for personal use.

To update the engine, put a newer 64-bit `libmpv-2.dll` in `engine`, run the tests and build again.

The other Sablja apps use Flet. This one uses Qt, because Flet's video control cannot choose audio tracks and Flet windows do
not accept files dropped from Explorer. The look is the same.

## Run from source

Python 3.14:

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements-dev.txt
.venv\Scripts\python main.py
```

Tests: `.\tools\test.ps1`. They play the short clips in `tests\clips` for real, with sound and picture sent nowhere.

Build: `.\build.ps1` makes the folder `dist\SabljaPlayer`. It is a folder and not a single exe, so nothing is unpacked into
Temp when the app starts. `.\installer\make_setup.ps1` then makes `dist\SabljaPlayer-Setup.exe` (needs NSIS).

To release: raise `__version__`, build both, and publish a GitHub release tagged `v<version>` with `SabljaPlayer-Setup.exe`.
