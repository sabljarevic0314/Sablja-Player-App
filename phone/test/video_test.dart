/// The video page on the desktop's libmpv: playing, the next episode, and sources that fail. The clips have only sound:
/// without a real screen mpv waits for ever to show a picture.
library;

import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:sablja_player/app.dart';
import 'package:sablja_player/music.dart';
import 'package:sablja_player/native.dart';
import 'package:sablja_player/sources.dart';
import 'package:sablja_player/store.dart';
import 'package:sablja_player/video_page.dart';

import 'silent_engine.dart';

void main() {
  final binding = TestWidgetsFlutterBinding.ensureInitialized();
  late Directory dir;
  final calls = <String>[];

  setUpAll(() {
    HttpOverrides.global = null;
    for (final name in ['com.ryanheise.audio_session', 'com.ryanheise.av_audio_session', 'com.ryanheise.android_audio_manager']) {
      binding.defaultBinaryMessenger.setMockMethodCallHandler(MethodChannel(name), (_) async => null);
    }
    // the surface for the picture: answered with one that shows nothing
    const surface = MethodChannel('com.alexmercerind/media_kit_video');
    binding.defaultBinaryMessenger.setMockMethodCallHandler(surface, (call) async {
      if (call.method == 'VideoOutputManager.Create') {
        final told = MethodCall('VideoOutput.Resize', {
          'handle': int.parse((call.arguments as Map)['handle'] as String), 'id': 1, 'rect': {'left': 0, 'top': 0, 'width': 64, 'height': 36},
        });
        Future.microtask(() => binding.defaultBinaryMessenger.handlePlatformMessage(surface.name, surface.codec.encodeMethodCall(told), (_) {}));
      }
      return null;
    });
    binding.defaultBinaryMessenger.setMockMethodCallHandler(const MethodChannel('sablja'), (call) async {
      calls.add(call.method);
      if (call.method == 'torrentFiles') throw PlatformException(code: 'failed', message: 'Nobody who shares this torrent could be reached.');
      return null;
    });
    startSilentEngine();
    dir = Directory.systemTemp.createTempSync('sablja');
    store = Store(File('${dir.path}/s.json'));
    music = Music(store);
  });
  tearDownAll(() async {
    store.flush();
    await removeAll(dir);
  });

  Future<void> until(WidgetTester tester, bool Function() what, String why) async {
    for (var i = 0; i < 260; i++) {
      await tester.runAsync(() => Future<void>.delayed(const Duration(milliseconds: 50)));
      await tester.pump(const Duration(milliseconds: 50));
      if (what()) return;
    }
    fail('Waited in vain: $why. On the screen: ${tester.widgetList<Text>(find.byType(Text)).map((t) => t.data).join(' | ')}');
  }

  Future<void> show(WidgetTester tester, Show what) async {
    tester.view.devicePixelRatio = 2;
    tester.view.physicalSize = const Size(1600, 780);
    addTearDown(tester.view.reset);
    await tester.pumpWidget(MaterialApp(home: Builder(builder: (context) => TextButton(onPressed: () => VideoPage.open(context, what), child: const Text('open')))));
    await tester.tap(find.text('open'));
    await tester.pump();
  }

  testWidgets('episodes follow each other, and a source that fails gives way to the next', (tester) async {
    for (final n in [1, 2]) {
      File('../tests/clips/tone.flac').copySync('${dir.path}/Show S01E0$n.mkv');
    }
    final videos = [for (final n in [1, 2]) LocalVideo({'uri': '${dir.path}/Show S01E0$n.mkv'.replaceAll(r'\', '/'), 'name': 'Show S01E0$n.mkv', 'kind': 'series'})];
    final two = Show.local(videos, 0);
    await show(tester, two);
    await until(tester, () => find.byTooltip('Pause').evaluate().isNotEmpty, 'it plays');
    expect(find.text('Show  ·  S01E01'), findsOneWidget);
    await until(tester, () => two.index == 1, 'the next episode by itself');
    await until(tester, () => find.byTooltip('Pause').evaluate().isNotEmpty && find.textContaining('S01E02').evaluate().isNotEmpty, 'it plays too');
    await until(tester, () => find.text('open').evaluate().isNotEmpty, 'the page closes after the last one');
    for (final v in videos) {
      expect((store.progress['file:${v.uri}'] as Map?)?['pos'], 0, reason: 'seen to the end');
    }
    expect(tester.takeException(), isNull);
    // ---- a source that fails is told, and the next one plays. In the same test: the video library belongs to its first one
    final server = await tester.runAsync(() => HttpServer.bind('127.0.0.1', 0));
    final clip = File('../tests/clips/tone.flac').readAsBytesSync();
    server!.listen((r) {
      r.response.statusCode = r.uri.path == '/good.mkv' ? 200 : 404;
      if (r.uri.path == '/good.mkv') r.response.add(clip);
      r.response.close();
    });
    final page = TitleInfo({'id': 'tt1', 'type': 'movie', 'name': 'A film'}, {});
    final sources = [
      Source('T', {'infoHash': 'a' * 40, 'title': '1080p'}),
      Source('T', {'url': 'http://127.0.0.1:${server.port}/bad.mkv', 'title': '1080p'}),
      Source('T', {'url': 'http://127.0.0.1:${server.port}/good.mkv', 'title': '1080p'}),
    ];
    final what = Show.stream({'id': 'tt1', 'type': 'movie', 'name': 'A film'}, page, 'tt1', sources: sources, source: 0);
    await show(tester, what);
    await until(tester, () => find.textContaining('could be reached').evaluate().isNotEmpty, 'the trouble is told');
    await tester.tap(find.text('Try another source'));
    await until(tester, () => what.source == 2 && find.byTooltip('Pause').evaluate().isNotEmpty, 'the third is reached over the second');
    await until(tester, () => find.text('open').evaluate().isNotEmpty, 'it ends');
    expect(store.maps('recent').single['name'], 'A film');
    expect(calls, containsAll(['torrentStop', 'wifi']));
    expect(tester.takeException(), isNull);
    await tester.runAsync(() => server.close(force: true));
    // the player library deletes its helper files five seconds after opening and lets go of a video five after closing
    for (var i = 0; i < 30; i++) {
      await tester.runAsync(() => Future<void>.delayed(const Duration(milliseconds: 30)));
      await tester.pump(const Duration(milliseconds: 500));
    }
  }, timeout: const Timeout(Duration(seconds: 50)));
}
