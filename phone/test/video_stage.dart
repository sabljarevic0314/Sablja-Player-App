/// What the tests of the video page share: a phone that answers, silent playing, and waiting.
library;

import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';
import 'dart:ui' as ui;

import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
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
      if (call.method == 'pick') return utf8.encode('1\n00:00:00,000 --> 00:00:59,000\nHello there\n');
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
  await tester.pumpWidget(MaterialApp(navigatorKey: appNavigator, builder: (_, page) => RepaintBoundary(child: Stack(children: [page!, const MiniVideo()])), home: Builder(builder: (context) => TextButton(onPressed: () => VideoPage.open(context, what), child: const Text('open')))));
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

/// A minute of silence, half a megabyte.
Uint8List silence() {
  const n = 60 * 8000;
  final head = ByteData(44);
  void text(int at, String s) => [for (final (i, c) in s.codeUnits.indexed) head.setUint8(at + i, c)];
  text(0, 'RIFF');
  head.setUint32(4, 36 + n, Endian.little);
  text(8, 'WAVEfmt ');
  head
    ..setUint32(16, 16, Endian.little)
    ..setUint16(20, 1, Endian.little)
    ..setUint16(22, 1, Endian.little)
    ..setUint32(24, 8000, Endian.little)
    ..setUint32(28, 8000, Endian.little)
    ..setUint16(32, 1, Endian.little)
    ..setUint16(34, 8, Endian.little);
  text(36, 'data');
  head.setUint32(40, n, Endian.little);
  return Uint8List.fromList([...head.buffer.asUint8List(), ...List.filled(n, 128)]);
}

/// With the variable SHOTS, a folder: what the screen looks like.
Future<void> shot(WidgetTester tester, String name) async {
  final to = Platform.environment['SHOTS'];
  if (to == null) return;
  await tester.runAsync(() async {
    for (final (family, file) in const [('Roboto', 'Roboto-Regular.ttf'), ('MaterialIcons', 'MaterialIcons-Regular.otf')]) {
      final f = File('${Platform.environment['FLUTTER_ROOT']}/bin/cache/artifacts/material_fonts/$file');
      if (f.existsSync()) await (FontLoader(family)..addFont(Future.value(ByteData.sublistView(f.readAsBytesSync())))).load();
    }
  });
  await tester.pump();
  await tester.runAsync(() async {
    final image = await tester.renderObject<RenderRepaintBoundary>(find.byType(RepaintBoundary).first).toImage();
    final png = await image.toByteData(format: ui.ImageByteFormat.png);
    File('$to/$name.png').writeAsBytesSync(png!.buffer.asUint8List());
  });
}
