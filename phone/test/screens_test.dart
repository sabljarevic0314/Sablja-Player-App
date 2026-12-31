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
import 'package:sablja_player/music_page.dart';
import 'package:sablja_player/store.dart';
import 'package:sablja_player/video_page.dart';

import 'silent_engine.dart';

const songs = [
  {'_id': 1, '_data': '/storage/emulated/0/Music/A/1.mp3', 'title': 'Đurđevdan', 'artist': 'Bijelo dugme', 'album': 'Ćiribiribela', 'album_id': 1, 'duration': 244000, 'track': 1},
  {'_id': 2, '_data': '/storage/emulated/0/Music/A/2.mp3', 'title': 'A song with a name that is much too long to fit on the screen of any phone', 'artist': '<unknown>', 'album': null, 'album_id': 2, 'duration': 61000, 'track': null},
];
const films = [{'uri': 'content://x/3', 'name': 'The.Matrix.1999.1080p.mkv', 'grant': 'content://x/3'}];
const folder = [
  {'uri': 'content://t/2', 'name': 'Dark.S01E02.mkv', 'folder': 'Series', 'grant': 'content://t'},
  {'uri': 'content://t/1', 'name': 'Dark.S01E01.mkv', 'folder': 'Series', 'grant': 'content://t'},
];
final calls = <String>[];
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
    binding.defaultBinaryMessenger.setMockMethodCallHandler(const MethodChannel('sablja'), (call) async => switch ((calls..add(call.method)).last) {
          'permission' => true, 'songs' => songs, 'pickVideos' => films, 'pickFolder' => folder, 'torrentFacts' => {'peers': 3, 'rate': 1200000},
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
    await removeAll(dir);
  });

  testWidgets('all screens', (tester) async {
    tester.view.devicePixelRatio = 2;
    tester.view.physicalSize = const Size(780, 1600);
    // the clock at the top and three buttons at the bottom, drawn over the app as Android 15 does
    tester.view.padding = tester.view.viewPadding = const FakeViewPadding(top: 60, bottom: 96);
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
    for (final t in ['Favourites', 'Albums', 'Artists', 'Folders', 'Playlists', 'Queue']) {
      await tap(find.text(t));
      expect(tester.takeException(), isNull, reason: t);
    }
    // ---- the player: nothing of it below the phone's own buttons
    const free = 800.0 - 48;
    await tester.drag(find.byType(TabBar), const Offset(600, 0));
    await tap(find.text('Songs'));
    await tap(find.text('Đurđevdan'));
    expect(find.byType(MusicBar), findsOneWidget);
    await tap(find.byType(MusicBar));
    await shot('2-player');
    for (final tip in ['Shuffle', 'Previous', 'Next', 'Add to a playlist']) {
      expect(tester.getRect(find.byTooltip(tip).last).bottom, lessThanOrEqualTo(free), reason: tip);
    }
    await tap(find.descendant(of: find.byType(NowPlaying), matching: find.byTooltip('Add to favourites')));
    expect(store.get<List>('favourites', const []), [1]);
    await tap(find.text('Speed and EQ'));
    await tap(find.text('Bass'));
    await tester.tapAt(tester.getTopLeft(find.byType(Slider).at(1)) + const Offset(24, 24));
    await shot('3-sound');
    expect(music.eq.first, 6);
    expect(music.speed, lessThan(1));
    expect(tester.getRect(find.text('16k')).bottom, lessThanOrEqualTo(free));
    final band = find.descendant(of: find.byType(RotatedBox), matching: find.byType(Slider)).at(5);
    await tester.drag(band, const Offset(0, -60));
    await settle();
    expect(music.eq[5], greaterThan(3), reason: 'a band follows the finger upwards');
    music.tune(speed: 1, eq: [...eqPresets['Flat']!]);
    await tap(find.byTooltip('Close'));
    Navigator.of(tester.element(find.byType(NowPlaying))).pop();
    await settle();

    // ---- videos: empty until the user adds some
    await tap(find.text('Videos'));
    expect((find.byType(MusicBar).evaluate().length, find.byType(SmallBar).evaluate().length), (0, 1));
    expect(tester.getSize(find.byType(SmallBar)).height, lessThan(42));
    expect(find.textContaining('No movies yet'), findsOneWidget);
    expect(calls.where((c) => c.contains('ideo')), isEmpty, reason: 'nothing is looked for by itself');
    await tap(find.text('Add'));
    await tap(find.text('Choose videos'));
    await shot('4-videos');
    expect(find.textContaining('The Matrix (1999)'), findsOneWidget);
    await tap(find.text('Series'));
    await tap(find.text('Add'));
    await tap(find.text('Choose a folder'));
    expect(find.text('2 episodes'), findsOneWidget);
    await tap(find.text('Dark'));
    expect(tester.getTopLeft(find.text('S01E01')).dy, lessThan(tester.getTopLeft(find.text('S01E02')).dy));
    await tester.pageBack();
    await settle();
    await tap(find.byTooltip('More').last);
    await tap(find.textContaining('Take out of the list'));
    expect((store.maps('videos').length, calls.where((c) => c == 'forget').length), (1, 1));

    await tap(find.text('Streaming'));
    await tap(find.text('Movies').last);
    await shot('5-streaming');
    expect(find.text('Film number 1'), findsOneWidget);
    await tap(find.text('Film number 1'));
    await shot('6-title');
    expect(find.text('Choose a source'), findsOneWidget);
    expect(calls, contains('torrentWarm'));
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
    await shot('7-series');
    await tap(find.text('3.  Episode name 3'));
    expect(find.byType(VideoPage), findsNothing, reason: 'a source is chosen first');
    expect(find.text('Choose a source'), findsOneWidget);
    await tester.pageBack();
    await settle();
    await tap(find.textContaining('Play S1 E1'));
    expect(find.byType(VideoPage), findsNothing);
    expect(find.text('Choose a source'), findsOneWidget);
    await tester.pageBack();
    await settle();
    await tester.pageBack();
    await settle();
    await tap(find.byTooltip('Add-ons'));
    await shot('8-addons');
    expect(find.text('Torrentio'), findsOneWidget);
    await tester.pageBack();
    await settle();
    await tap(find.text('Settings'));
    await shot('9-settings');
    await tap(find.text('Colours'));
    await tap(find.text('The same on white'));
    await shot('A-white');
    await tap(find.text('Music'));
    await shot('B-white-songs');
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
