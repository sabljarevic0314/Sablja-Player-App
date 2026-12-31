import 'dart:async';
import 'dart:io';

import 'package:audio_service/audio_service.dart';
import 'package:flutter/material.dart';
import 'package:media_kit/media_kit.dart';
import 'package:path_provider/path_provider.dart';

import 'app.dart';
import 'music.dart';
import 'music_page.dart';
import 'settings_page.dart';
import 'store.dart';
import 'streaming_page.dart';
import 'video_page.dart';
import 'videos_page.dart';

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  MediaKit.ensureInitialized();
  PaintingBinding.instance.imageCache.maximumSizeBytes = 80 << 20;
  final home = await getApplicationSupportDirectory(), cache = await getApplicationCacheDirectory();
  await sweep([home, cache]);
  store = Store(File('${home.path}/settings.json'));
  posters = Posters(Directory('${cache.path}/posters'));
  music = await AudioService.init(
    builder: () => Music(store),
    config: const AudioServiceConfig(
        androidNotificationChannelId: 'com.sablja.player.music',
        androidNotificationChannelName: 'Music',
        androidNotificationIcon: 'drawable/ic_playing',
        androidNotificationOngoing: true),
  );
  unawaited(addons.load());
  runApp(const SabljaApp());
}

class SabljaApp extends StatefulWidget {
  const SabljaApp({super.key});
  @override
  State<SabljaApp> createState() => _SabljaAppState();
}

class _SabljaAppState extends State<SabljaApp> with WidgetsBindingObserver {
  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    WidgetsBinding.instance.addPostFrameCallback((_) => turnBack()); // by then the size of the screen is known
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    super.dispose();
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.paused) store.flush(); // the phone may end the app without another word
    if (state == AppLifecycleState.detached) openVideo.value?.close(); // its torrent ends with the app's window
  }

  @override
  Widget build(BuildContext context) => ListenableBuilder(
        listenable: store,
        builder: (_, _) => MaterialApp(
          title: 'Sablja Player',
          debugShowCheckedModeBanner: false,
          theme: Neon.white.theme(Brightness.light),
          darkTheme: Neon.black.theme(Brightness.dark),
          themeMode: store.get('theme', 'Black') == 'White' ? ThemeMode.light : ThemeMode.dark,
          navigatorKey: appNavigator,
          builder: (_, page) => Stack(children: [page!, const MiniVideo()]),
          home: const Home(),
        ),
      );
}

class Home extends StatefulWidget {
  const Home({super.key});
  @override
  State<Home> createState() => _HomeState();
}

class _HomeState extends State<Home> {
  late int _at = store.get('section', 0).clamp(0, 3);
  late final _seen = {_at}; // a section is made when it is first opened

  static const _pages = [MusicPage(), VideosPage(), StreamingPage(), SettingsPage()];

  @override
  Widget build(BuildContext context) => Scaffold(
        body: SafeArea(
          bottom: false,
          child: Column(children: [
            if (_at != 0) const SmallBar(),
            Expanded(child: IndexedStack(index: _at, children: [for (final (i, p) in _pages.indexed) _seen.contains(i) ? p : const SizedBox()])),
          ]),
        ),
        bottomNavigationBar: Column(mainAxisSize: MainAxisSize.min, children: [
          if (_at == 0) const MusicBar(),
          NavigationBar(
            selectedIndex: _at,
            onDestinationSelected: (i) {
              setState(() {
                _at = i;
                _seen.add(i);
              });
              store.set('section', i, quiet: true);
            },
            destinations: const [
              NavigationDestination(icon: Icon(Icons.music_note), label: 'Music'),
              NavigationDestination(icon: Icon(Icons.video_library_outlined), label: 'Videos'),
              NavigationDestination(icon: Icon(Icons.live_tv), label: 'Streaming'),
              NavigationDestination(icon: Icon(Icons.settings_outlined), label: 'Settings'),
            ],
          ),
        ]),
      );
}
