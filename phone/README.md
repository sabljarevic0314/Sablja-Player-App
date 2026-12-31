# Sablja Player for Android

Music, videos on the phone, and Streaming with Stremio-compatible add-ons, for Android 8 or newer on 64-bit phones. A Flutter
app of its own: the Windows interface (Qt) does not run on Android. Playback is mpv through media_kit, torrents go through
libtorrent4j.

- `lib` is the app. `sources.dart`, `addons.dart` and `titles.dart` follow the rules of the desktop's Python files.
- `android/app/src/main/java/.../Torrents.java` streams a torrent through a local address and takes watched parts off the phone.
- `android/app/src/main/kotlin/.../MainActivity.kt` reads the phone's index of music and lets the user pick videos.
- `android/app/src/main/cpp/holes.c` gives the storage of watched parts back.

Build: `.\phone\build.ps1` makes `dist\SabljaPlayer-<version>.apk` and removes its build folder (about 900 MB) again.

Tests, all without sound: `flutter test` in this folder, and `.\phone\tools\check_torrents.ps1` for the torrent engine.

To release: raise the version in `pubspec.yaml` and `lib/app.dart`, build, and publish a GitHub release tagged
`android-v<version>`. **Never mark it as the latest release**: the Windows app looks there for its own update.

Not in it, unlike on Windows: downloads, a small window outside the app, visualiser and updates from inside the app.
