/// Every screen at the size of a phone, with a made-up phone and a made-up add-on. An overflow or an error fails it.
/// The variable SHOTS, a folder, also saves what they look like.
library;

import 'dart:convert';
import 'dart:io';
import 'dart:ui' as ui;

import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:sablja_player/addons.dart';
import 'package:sablja_player/app.dart';
import 'package:sablja_player/main.dart';
import 'package:sablja_player/music.dart';
import 'package:sablja_player/store.dart';
import 'package:sablja_player/video_page.dart';

import 'silent_engine.dart';

const songs = [
  {'_id': 1, '_data': '/storage/emulated/0/Music/A/1.mp3', 'title': 'Đurđevdan', 'artist': 'Bijelo dugme', 'album': 'Ćiribiribela', 'album_id': 1, 'duration': 244000, 'track': 1},
  {'_id': 2, '_data': '/storage/emulated/0/Music/A/2.mp3', 'title': 'A song with a name that is much too long to fit on the screen of any phone', 'artist': '<unknown>', 'album': null, 'album_id': 2, 'duration': 61000, 'track': null},
];
const videos = [
  {'_id': 1, '_data': '/storage/emulated/0/Movies/Dark.S01E01.mkv', 'duration': 3000000},
  {'_id': 2, '_data': '/storage/emulated/0/Movies/Dark.S01E02.mkv', 'duration': 3000000},
  {'_id': 3, '_data': '/storage/emulated/0/Movies/The.Matrix.1999.1080p.mkv', 'duration': 8000000},
  {'_id': 4, '_data': '/storage/emulated/0/DCIM/Camera/VID_1.mp4', 'duration': 9000},
];
final answers = <String, Object>{
  '/manifest.json': {
    'id': 'demo', 'name': 'Demo lists', 'types': ['movie', 'series'], 'idPrefixes': ['tt'], 'resources': ['catalog', 'meta', 'stream'],
    'description': 'Titles made up for this test',
    'catalogs': [
      for (final t in ['movie', 'series'])
        {'type': t, 'id': 'top', 'name': 'Popular', 'extra': [{'name': 'genre', 'options': ['Drama', 'Comedy']}, {'name': 'search'}]},
    ],
  },
  '/catalog/movie/top.json': {'metas': [for (var i = 1; i < 14; i++) {'id': 'tt$i', 'name': 'Film number $i', 'releaseInfo': '${2000 + i}'}]},
  '/catalog/series/top.json': {'metas': [{'id': 'tt99', 'name': 'A series', 'releaseInfo': '2020-'}]},
  '/meta/movie/tt1.json': {'meta': {'id': 'tt1', 'type': 'movie', 'name': 'Film number 1', 'description': 'What it is about. ' * 20, 'runtime': '120 min', 'imdbRating': '8.1', 'genres': ['Drama', 'Comedy', 'Crime']}},
  '/meta/series/tt99.json': {'meta': {'id': 'tt99', 'type': 'series', 'name': 'A series', 'description': 'Short.', 'videos': [
    for (final s in [1, 2]) for (final e in [1, 2, 3]) {'id': 'tt99:$s:$e', 'season': s, 'episode': e, 'title': 'Episode name $e'}]}},
  '/stream/movie/tt1.json': {'streams': [
    {'name': 'Demo\n1080p', 'title': 'Film.1.2001.1080p.BluRay\n👤 158 💾 2.1 GB', 'infoHash': 'a' * 40},
    {'name': 'Demo\n4k', 'title': 'Film.1.2001.2160p\n👤 12 💾 20 GB', 'infoHash': 'b' * 40},
    {'name': 'Demo', 'title': 'A direct link', 'url': 'https://example.invalid/a.mp4'}]},
};

void main() {
  final binding = TestWidgetsFlutterBinding.ensureInitialized();
  final shots = Platform.environment['SHOTS'];
  late Directory dir;
  late HttpServer server;

  setUpAll(() async {
    HttpOverrides.global = null; // Flutter's tests answer every request with 400 otherwise
    final fonts = File(Platform.resolvedExecutable).parent.parent.parent.parent.uri.resolve('artifacts/material_fonts/');
    for (final (family, file) in const [('Roboto', 'Roboto-Regular.ttf'), ('MaterialIcons', 'MaterialIcons-Regular.otf')]) {
      for (final base in [fonts, Uri.file('${Platform.environment['FLUTTER_ROOT']}/bin/cache/artifacts/material_fonts/')]) {
        final f = File.fromUri(base.resolve(file));
        if (f.existsSync()) {
          await (FontLoader(family)..addFont(Future.value(ByteData.sublistView(f.readAsBytesSync())))).load();
          break;
        }
      }
    }
    dir = Directory.systemTemp.createTempSync('sablja');
    server = await HttpServer.bind('127.0.0.1', 0);
    server.listen((r) {
      final a = answers[r.uri.path];
      r.response.statusCode = a == null ? 404 : 200;
      if (a != null) r.response.add(utf8.encode(jsonEncode(a)));
      r.response.close();
    });
    for (final name in ['com.ryanheise.audio_session', 'com.ryanheise.av_audio_session', 'com.ryanheise.android_audio_manager']) {
      binding.defaultBinaryMessenger.setMockMethodCallHandler(MethodChannel(name), (_) async => null);
    }
    binding.defaultBinaryMessenger.setMockMethodCallHandler(const MethodChannel('sablja'), (call) async => switch (call.method) {
          'permission' => true, 'songs' => songs, 'videos' => videos, 'torrentFacts' => {'peers': 3, 'rate': 1200000},
          'torrentFiles' => throw PlatformException(code: 'failed', message: 'Nobody who shares this torrent could be reached.'),
          _ => null,
        });
    startSilentEngine();
    store = Store(File('${dir.path}/s.json'));
    posters = Posters(Directory('${dir.path}/posters'));
    music = Music(store);
  });
  tearDownAll(() async {
    await server.close(force: true);
    store.flush();
    dir.deleteSync(recursive: true);
  });

  testWidgets('all screens', (tester) async {
    tester.view.devicePixelRatio = 2;
    tester.view.physicalSize = const Size(780, 1600);
    addTearDown(tester.view.reset);
    final frame = GlobalKey();

    Future<void> settle() async {
      for (var i = 0; i < 8; i++) {
        await tester.runAsync(() => Future<void>.delayed(const Duration(milliseconds: 40)));
        await tester.pump(const Duration(milliseconds: 200));
      }
    }

    Future<void> shot(String name) async {
      await settle();
      expect(tester.takeException(), isNull, reason: name);
      if (shots == null) return;
      await tester.runAsync(() async {
        final image = await (frame.currentContext!.findRenderObject()! as RenderRepaintBoundary).toImage();
        File('$shots/$name.png').writeAsBytesSync((await image.toByteData(format: ui.ImageByteFormat.png))!.buffer.asUint8List());
      });
    }

    Future<void> tap(Finder f) async {
      await tester.tap(f.first);
      await settle();
    }

    await tester.runAsync(() => addons.install('http://127.0.0.1:${server.port}/manifest.json'));
    await tester.pumpWidget(RepaintBoundary(key: frame, child: const SabljaApp()));
    await shot('1-songs');
    expect(find.text('Đurđevdan'), findsOneWidget);
    await tester.enterText(find.byType(TextField).first, 'djurdjev');
    await settle();
    expect(find.byType(ListTile), findsOneWidget);
    await tap(find.byIcon(Icons.close));
    for (final t in ['Albums', 'Artists', 'Folders', 'Playlists', 'Queue']) {
      await tap(find.text(t));
      expect(tester.takeException(), isNull, reason: t);
    }
    await tap(find.text('Videos'));
    await shot('2-videos');
    expect(find.textContaining('The Matrix (1999)'), findsOneWidget);
    await tap(find.text('Series'));
    expect(find.text('2 episodes'), findsOneWidget);
    await tap(find.text('Clips'));
    expect(find.text('0:09'), findsOneWidget);

    await tap(find.text('Streaming'));
    await tap(find.text('Movies').last);
    await shot('3-streaming');
    expect(find.text('Film number 1'), findsOneWidget);
    await tap(find.text('Film number 1'));
    await shot('4-title');
    expect(find.text('3 sources'), findsOneWidget);
    await tester.drag(find.byType(CustomScrollView).last, const Offset(0, -400));
    await tap(find.text('1080p 1'));
    await tap(find.text('Add to My list'));
    expect(store.maps('my_list').single['name'], 'Film number 1');
    await tester.pageBack();
    await settle();
    await tap(find.widgetWithText(ChoiceChip, 'Series'));
    await tap(find.text('A series'));
    await tap(find.text('Season 2'));
    await shot('5-series');
    expect(find.text('3.  Episode name 3'), findsOneWidget);
    await tester.pageBack();
    await settle();
    await tap(find.byTooltip('Add-ons'));
    await shot('6-addons');
    expect(find.text('Torrentio'), findsOneWidget);
    await tester.pageBack();
    await settle();
    await tap(find.text('Settings'));
    await shot('7-settings');
    await tap(find.text('Colours'));
    await tap(find.text('The same on white'));
    await shot('8-white');
    await tap(find.text('Music'));
    await shot('9-white-songs');
    store.set('theme', 'Black');
    await tester.pumpWidget(const SizedBox());
    await settle();
  }, timeout: const Timeout(Duration(seconds: 60)));

  test('a show carries on where it stopped', () {
    final page = Show.local(const [], 0);
    expect((page.streams, page.part), (false, ''));
    expect(slim({'id': 1, 'videos': [], 'name': 'x'}), {'id': 1, 'name': 'x'});
    expect(presets.length, 4);
  });
}
