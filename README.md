<p align="center"><img src="assets/icon.png" width="128" alt="Sablja Player"></p>

# Sablja Player

**One player for music and video on Windows.** It replaces Winamp and VLC for files on your own PC: no account and no
tracking. It only reads your media files and never changes, moves or deletes them. It goes online only for the Streaming
page, for artist pictures and descriptions, and to look for updates; the last two can be turned off in Settings.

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

## On an Android phone

Download `SabljaPlayer-1.0.0.apk` from the [Android release](https://github.com/sabljarevic0314/Sablja-Player-App/releases/tag/android-v1.0.0)
on the phone and open it (Android 8 or newer, 64-bit). It plays the phone's music and videos and has Streaming with add-ons.
More in [phone/README.md](phone/README.md).

## What it does

- **Music**: browse by folder, artist, album or song. Search ignores accents and accepts Cyrillic (`djordje` finds *Đorđe*).
  Every song has a small play and a **+** (add to queue) button; double-click plays too. Folders, albums and artists can be
  played or queued whole.
- **Artists**: a picture and a few words about who they are, from Deezer and Wikipedia. Only the artist's name is sent.
  **Settings → Look** turns it off.
- **Queue** (a tab of Music): play now, play next, add, drag to reorder, shuffle, repeat all or one. Songs follow each other without a gap.
- **Playlists** (a tab of Music): right-click any song, album, artist or folder. M3U import and export.
- **Video**: subtitles (inside the file, next to it, or dropped on the picture), audio tracks, speed, full screen, decoding
  on the graphics card.
- **Videos** has Movies, Series and Anime. **Add files** and **Add folder** put things into the tab you are on; right-click moves
  a title to another. Pictures, seasons, watched marks, and the next episode by itself. Shows are recognised by names like
  `Show S01E02`, `Show 1x02` or `Show\Season 1\02 - Name`. The picture is a `poster.jpg` next to the video, else a frame from
  the video. Nothing about your videos is looked up online.
- **Video tools** (the Tools button, or right-click the picture): A-B loop, take a picture, go to a time, aspect, zoom, rotate,
  deinterlace, brightness and colours, volume boost, mono, subtitle and sound timing, chapters, sleep timer, always on top,
  and facts about the file.
- **Sound**: ten-band equaliser with presets, and separate sliders for speed and pitch. **Mini player**: a small window on top,
  with a visualiser and, under it, the queue or a playlist: double-click plays, drag changes the order, files can be dropped on it. The visualiser follows the sound of local songs.
- **My list** (in Streaming): saved titles, where each stopped, and Play my list.
- **Resume**: videos, and audio longer than 20 minutes, continue where they stopped. The last queue comes back, paused.
- **Drag and drop**: files and folders play at once; on the Queue tab or an open playlist they are added.
- **Media keys** work while another window is in front.
- **Streaming**: Movies, Series and Anime as poster walls with search, genres, episode lists and sources, from
  Stremio-compatible add-ons (Add-ons tab; paste a manifest, configure-page or `stremio://` link). Cinemeta fills Movies and
  Series, Anime Kitsu fills Anime; Torrentio has no catalog, only sources. Direct HTTP/HTTPS sources play in the player.
  Torrent results play through the built-in torrent engine, which downloads only the chosen file and adds a few public
  trackers so that peers are found faster. A stream is not a download: only a
  stretch in front of the player is fetched, what was watched is taken off the drive while the film plays (about 1 GB
  is there at most), and nothing stays after it. **Download** is what saves a video.
- **When a stream breaks**: it is taken up again where it was, twice; then the player says so and offers another source. While it
  waits it says what for, with the number of people and the speed for torrents.
- **Languages**: the Audio button under the video lists its sound tracks, and there and in Settings a language can be chosen that
  is taken whenever a video has it; the same for subtitles.
- **Your add-ons**: every add-on that has catalogs or finds sources gets its own tab in Streaming. One that only finds
  sources (such as Torrentio) shows the shared lists there, with its own sources first; its results also appear on every title. The poster walls load more as you scroll. Point at a card for play and
  My list, or right-click it.
- **Bigger posters**: the two magnifiers above the posters, or Ctrl and the mouse wheel, make them and their text larger or smaller (75 % to 200 %).
- **Sources**: they can be filtered by picture size (4K, 1080p, 720p, SD), by the least number of seeders and by add-on, also beside the player; within one size the
  torrents with the most seeders come first. The size you pick is also used
  for Continue and the next episode, and you can switch source in the player.
- **Downloads**: Download in the player, or a right click on a source, saves the film or episode as a file in a folder you choose.
  Two run at a time, also while something else plays. They stop when the app is closed.
- **Players**: Music, Videos and Streaming each have their own: cover, visualiser and Up next for music; picture and playlist
  for video; picture, episodes and sources for streams. Subtitles come from the file, a file you pick, or the OpenSubtitles add-on;
  long lists open in a searchable box.
- **Look**: neon pink and cyan on black, or the same on white. Donate, updates, the switch and the shortcuts are in the bar on top.
- **Music elsewhere**: in Videos and Streaming the playing song is a small card at the left; the big bar stays in its own section.

Formats: MP3, FLAC, M4A/AAC, OGG, Opus, WAV, WMA, APE, WavPack and more; MKV, MP4, AVI, MOV, WebM, WMV, MPEG, TS, FLV and more,
with H.264, H.265, AV1, VP9 and older codecs.

### Keys

F1 shows them in the app.

**Everywhere**

| Key | Action |
| --- | --- |
| Space | play / pause |
| ← → | 5 seconds back / forward; with Shift 1 minute |
| 0 – 9 | jump to 0 % – 90 % |
| Ctrl + ← → | previous / next |
| Ctrl + ↑ ↓ | volume |
| M | mute |
| S / R | shuffle / repeat |
| [ ] and Backspace | slower, faster, normal speed |
| E | sound: equaliser, speed, pitch |
| Ctrl + 1 2 3 4 | Music, Videos, Streaming, Settings |
| Ctrl + F | search in the open section |
| Ctrl + O | open files |
| Ctrl + M | mini player |
| Esc or Alt + ← | back |
| F1 | this list |

**Music**

| Key | Action |
| --- | --- |
| Enter | play the selected song, open the folder |
| Q | add the selection to the queue |
| J | show the song that plays |
| Ctrl + S | save the queue as a playlist |
| Delete | take out of the queue or playlist |
| Ctrl + A | select everything |

**Videos**

| Key | Action |
| --- | --- |
| Enter | play, or open the series |
| W | watched / not watched |
| Delete | remove from the library (the file stays) |
| Ctrl + N | add files to the open tab |
| Ctrl + Shift + N | add a folder to the open tab |

**Streaming**

| Key | Action |
| --- | --- |
| Enter | open the title |
| P | play its best source at once |
| L | add to or remove from My list |
| W | watched / not watched |
| Ctrl + + / − / 0 | bigger, smaller, usual posters and text; also Ctrl and the wheel |

**While a video plays**

| Key | Action |
| --- | --- |
| F, F11, double click | full screen |
| A / C | next sound track / next subtitles |
| U | show or hide the list or the sources |
| O | stream: try another source |
| G / H | subtitles earlier / later |
| J / K | sound earlier / later |
| T | go to a time |
| B | loop a part: start, end, off |
| , . | one picture back / forward |
| X | shape of the picture |
| P | take a picture |
| I | about this video |
| Page Up / Down | next / previous chapter |

**Mini player**

| Key | Action |
| --- | --- |
| L | show or hide the list |
| Enter | play the selected song |
| Delete | take it out of the queue or playlist |
| Esc | back to the full player |

## Your data

Library, playlists, positions and settings are in `%LOCALAPPDATA%\Sablja Player`, with small copies of covers. Deleting that
folder resets the app; your media is not touched.

## Engine and licences

Playback is **[mpv](https://mpv.io) as a library (libmpv 0.36)** with **FFmpeg 6.0**, in `engine\libmpv-2.dll`. This is the LGPL
build made by the media_kit project, under **LGPL 2.1 or later**. Local playback stays restricted to local files, including
when a local playlist points at an internet address. Direct HTTP(S) playback is enabled only after the user selects a stream
from the Streaming page.

The rest: Qt through PySide6 (LGPL 3), python-mpv (LGPL 2.1 or later), TinyTag for tags (MIT), and libtorrent for BitTorrent (BSD). The licence texts are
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

For native torrent playback, the bundled app uses a project-only Python 3.13 environment because the official Windows
libtorrent wheel targets Python 3.13. This does not change the system Python or the environments for your other apps:

```powershell
uv venv --python 3.13 .venv-torrent
uv pip install --python .venv-torrent\Scripts\python.exe -r requirements-torrent.txt
.venv-torrent\Scripts\python.exe main.py
```

`build.ps1` automatically uses `.venv-torrent` when it exists and still writes to the usual `dist\SabljaPlayer` folder.

Tests: `.\tools\test.ps1`. They play the short clips in `tests\clips` for real, with sound and picture sent nowhere.

Build: `.\build.ps1` makes the folder `dist\SabljaPlayer` (`-Out dist\new` puts it elsewhere). It is a folder and not a single exe, so nothing is unpacked into
Temp when the app starts. `.\installer\make_setup.ps1` then makes `dist\SabljaPlayer-Setup.exe` (needs NSIS).

To release: raise `__version__`, build both, and publish a GitHub release tagged `v<version>` with `SabljaPlayer-Setup.exe`.
