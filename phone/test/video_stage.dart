/// What the tests of the video page share: a phone that answers, silent playing, and waiting.
library;

import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:sablja_player/app.dart';
import 'package:sablja_player/music.dart';
import 'package:sablja_player/store.dart';
import 'package:sablja_player/video_page.dart';

import 'silent_engine.dart';

late Directory dir;
final calls = <String>[];

void setTheStage() {
  final binding = TestWidgetsFlutterBinding.ensureInitialized();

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
}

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

/// The player library deletes its helper files five seconds after opening and lets go of a video five after closing.
Future<void> windDown(WidgetTester tester) async {
  for (var i = 0; i < 30; i++) {
    await tester.runAsync(() => Future<void>.delayed(const Duration(milliseconds: 30)));
    await tester.pump(const Duration(milliseconds: 500));
  }
}
