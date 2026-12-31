import 'dart:convert';
import 'dart:io';
import 'dart:math';

import 'package:flutter_test/flutter_test.dart' hide matches;
import 'package:media_kit/media_kit.dart' show Media;
import 'package:sablja_player/addons.dart';
import 'package:sablja_player/app.dart' show sweep;
import 'package:sablja_player/native.dart';
import 'package:sablja_player/play_queue.dart';
import 'package:sablja_player/sources.dart';
import 'package:sablja_player/store.dart';
import 'package:sablja_player/text.dart';
import 'package:sablja_player/titles.dart';

Source src(Map<String, dynamic> j) => Source('A', j);
String hash(int n) => n.toRadixString(16).padLeft(40, '0');

void main() {
  group('words', () {
    test('search without accents and in Cyrillic', () {
      expect(matches('Đorđe Balašević', 'djordje balas'), isTrue);
      expect(matches('Ђорђе Балашевић', 'balasevic'), isTrue);
      expect(matches('Metallica', 'balas'), isFalse);
    });
    test('language codes', () => expect([language('sr-Latn'), language('scc'), language('eng'), language('xx')], ['Serbian', 'Serbian', 'English', 'xx']));
    test('subtitle encodings', () {
      expect(subtitleText(utf8.encode('Šta je, đače?')), 'Šta je, đače?');
      expect(subtitleText([0x8a, 0x74, 0x61, 0x20, 0xe8, 0xe6, 0x9e, 0xf0, 0x9a]), 'Šta čćžđš');
      expect(subtitleText([0xff, 0xfe, 0x61, 0x01]), 'š');
      expect(subtitleText([0xef, 0xbb, 0xbf, 0x31]), '1');
    });
    test('clock', () => expect([clock(const Duration(seconds: 65)), clock(const Duration(hours: 1, seconds: 5))], ['1:05', '1:00:05']));
  });

  group('titles', () {
    void is_(String path, String name, [int season = 0, int episode = 0, int year = 0]) {
      final t = readTitle(path);
      expect((t.name, t.season, t.episode, t.year), (name, season, episode, year), reason: path);
    }

    test('films', () {
      is_('/storage/emulated/0/Movies/The.Matrix.1999.1080p.BluRay.mkv', 'The Matrix', 0, 0, 1999);
      is_('/storage/emulated/0/Movies/2001 A Space Odyssey (1968).mkv', '2001 A Space Odyssey', 0, 0, 1968);
    });
    test('episodes', () {
      is_('/storage/emulated/0/Movies/Dark.S01E02.720p.mkv', 'Dark', 1, 2);
      is_('/storage/emulated/0/Download/Dark 1x02.mkv', 'Dark', 1, 2);
      is_('/storage/emulated/0/Movies/Dark/Season 2/03 - Ghosts.mkv', 'Dark', 2, 3);
      is_('Show/Show S01E02.mkv', 'Show', 1, 2);
    });
  });

  group('sources', () {
    test('size and seeders', () {
      expect(src({'title': 'Film 4K remaster 1080p\n👤 158 💾 2 GB'}).size, '1080p');
      expect(src({'name': 'UHD'}).size, '4K');
      expect(src({'title': 'x\n👤 158 💾 2 GB'}).seeders, 158);
      expect(src({'title': 'x'}).seeders, -1);
    });
    test('torrents and links', () {
      final t = src({'infoHash': hash(10).toUpperCase(), 'sources': ['tracker:udp://a.b:1/announce', 'dht:x', 'tracker:file:///x']});
      expect(t.torrentKey, hash(10));
      expect(t.magnet, 'magnet:?xt=urn:btih:${hash(10)}&tr=udp%3A%2F%2Fa.b%3A1%2Fannounce');
      expect(src({'url': 'magnet:?xt=urn:btih:${hash(5)}&dn=x'}).torrentKey, hash(5));
      expect(src({'url': 'file:///etc/passwd'}).plays, isFalse);
      expect(src({'infoHash': 'nonsense'}).plays, isFalse);
      expect(src({'url': 'https://x.y/a.mp4', 'behaviorHints': {'proxyHeaders': {'request': {'Referer': 'https://x.y', 'Host': 'z', 'A': 'b\r\nc'}}}}).headers,
          {'Referer': 'https://x.y'});
      expect(src({'ytId': 'abc-1'}).page, 'https://www.youtube.com/watch?v=abc-1');
    });
    test('the best one, and the next', () {
      final all = [
        src({'title': '720p 👤 900', 'infoHash': hash(1)}),
        src({'title': '1080p 👤 5', 'infoHash': hash(2)}),
        src({'title': '1080p 👤 50', 'infoHash': hash(3)}),
        src({'title': '1080p 👤 50', 'infoHash': hash(3)}),
        src({'title': '4K 👤 70', 'infoHash': hash(4)}),
        src({'externalUrl': 'https://x.y'}),
      ];
      expect(choose(all, '1080p', 0), 2);
      expect(choose(all, 'all', 0), 0);
      expect(choose([all.last], 'all', 0), -1);
      expect(nextSource(all, {2}, 2, '1080p', 0), 1);
      expect(nextSource(all, {2}, 2, '1080p', 10), 0);
      expect(nextSource(all, {0, 1, 2, 4}, 0, 'all', 0), -1);
    });
    test('the file that is meant', () {
      const files = [TorrentFile(0, 'S/Show S01E01.mkv', 10), TorrentFile(1, 'S/Show S01E02.mkv', 9), TorrentFile(2, 'S/a.txt', 99)];
      expect(fileOf(src({'fileIdx': 1}), files, 1, 1)!.index, 1);
      expect(fileOf(src({'behaviorHints': {'filename': 'show s01e02.mkv'}}), files, 1, 1)!.index, 1);
      expect(fileOf(src({}), files, 1, 2)!.index, 1);
      expect(fileOf(src({}), files, null, null)!.index, 0);
      expect(fileOf(src({}), const [TorrentFile(0, 'a.txt', 1)], null, null), isNull);
    });
    test('a title page', () {
      final p = TitleInfo({'id': 'tt1', 'type': 'series', 'name': 'X'}, {
        '_from': 'B',
        'videos': [
          {'id': 'c', 'season': 0, 'episode': 1},
          {'id': 'b', 'season': 1, 'episode': 2, 'title': 'Two', 'streams': [{'url': 'https://x.y/z'}]},
          {'id': 'a', 'season': 1, 'episode': 1},
        ],
      });
      expect([for (final e in p.episodes) e.id], ['a', 'b', 'c']);
      expect(p.episodes[1].label, 'S01E02  ·  Two');
      expect(p.embedded['b']!.single.addon, 'B');
      expect(TitleInfo({'id': 'tt1'}, {'behaviorHints': {'defaultVideoId': 'v'}}).main, 'v');
    });
  });

  group('add-ons', () {
    test('addresses', () {
      expect(manifestUrl('stremio://a.b/x/manifest.json'), 'https://a.b/x/manifest.json');
      expect(manifestUrl('https://a.b/x/configure'), 'https://a.b/x/manifest.json');
      expect(() => manifestUrl('file:///x'), throwsA(isA<AddonError>()));
      final a = Addon('https://a.b/k=1|2/manifest.json?t=9', const {});
      expect('${a.address('catalog', 'movie', 'top', {'genre': 'Sci-Fi & x', 'skip': '50'})}',
          'https://a.b/k=1%7C2/catalog/movie/top/genre=Sci-Fi%20%26%20x&skip=50.json?t=9');
      expect(a.address('stream', 'series', 'tt1:1:2').path, endsWith('/stream/series/tt1:1:2.json'));
    });

    test('a whole round against a server', () async {
      final server = await HttpServer.bind('127.0.0.1', 0);
      addTearDown(() => server.close(force: true));
      final asked = <String>[];
      final answers = <String, Object>{
        '/manifest.json': {
          'id': 'x', 'name': 'X', 'types': ['movie'], 'idPrefixes': ['tt'], 'resources': ['catalog', 'meta', 'stream', 'subtitles'],
          'catalogs': [{'type': 'movie', 'id': 'top', 'extra': [{'name': 'skip'}, {'name': 'genre', 'options': ['Drama']}, {'name': 'search'}]}],
        },
        '/catalog/movie/top.json': {'metas': [{'id': 'tt1', 'name': 'One'}, 'junk', {'name': 'no id'}]},
        '/meta/movie/tt1.json': {'meta': {'id': 'tt1', 'name': 'One', 'description': 'D'}},
        '/stream/movie/tt1.json': {'streams': [{'infoHash': hash(7), 'title': '1080p 👤 3'}]},
        '/subtitles/movie/tt1.json': {'subtitles': [{'url': 'https://s.t/1', 'lang': 'srp'}, {'lang': 'eng'}]},
      };
      server.listen((r) {
        asked.add(r.uri.path);
        final a = answers[r.uri.path];
        r.response.statusCode = a == null ? 404 : 200;
        if (a != null) r.response.add(utf8.encode(jsonEncode(a)));
        r.response.close();
      });
      final a = await Addon.load('http://127.0.0.1:${server.port}/configure');
      expect(a.keptApart, isFalse);
      final c = a.catalogs.single;
      expect([c.browsable, c.searchable, c.genres], [true, true, ['Drama']]);
      final found = await a.titles(c, {});
      expect(found.single['type'], 'movie');
      final page = TitleInfo(found.single, await details([a], 'movie', 'tt1', a.url));
      expect(page.facts['description'], 'D');
      expect((await findSources([a], page, page.main)).single.size, '1080p');
      await a.streams('movie', 'tt1');
      expect(asked.where((p) => p.startsWith('/stream')).length, 1, reason: 'an answer is used again');
      expect(await subtitles([a], 'movie', 'tt1'), [('srp', 'https://s.t/1')]);
      expect(await a.streams('movie', 'tt404'), isEmpty);
      await expectLater(a.titles(c, {'skip': '9'}), throwsA(isA<AddonError>()));
    });
  });

  group('queue', () {
    test('shuffle and back', () {
      final q = PlayQueue<String>(Random(1))..fill(['a', 'b', 'c', 'd', 'e'], 2);
      q.shuffle(true);
      expect(q.now, 'c');
      expect(q.rows.toSet().length, 5);
      q.shuffle(false);
      expect((q.rows.join(), q.now), ('abcde', 'c'));
    });
    test('what follows', () {
      final q = PlayQueue<String>()..fill(['a', 'b'], 1);
      expect(q.following, -1);
      q.repeat = Repeat.all;
      expect((q.following, q.step(1), q.step(-1)), (0, 0, 0));
      q.repeat = Repeat.one;
      expect((q.following, q.step(1)), (1, 0));
      expect(PlayQueue<String>().step(1), -1);
    });
    test('changes keep the song in use', () {
      final q = PlayQueue<String>()..fill(['a', 'b', 'c'], 1);
      q.playNext(['x']);
      expect(q.rows.join(), 'abxc');
      q.removeAt(0);
      expect((q.rows.join(), q.now), ('bxc', 'b'));
      q.move(0, 2);
      expect((q.rows.join(), q.now), ('xcb', 'b'));
      q.removeAt(q.at);
      expect(q.length, 3);
    });
  });

  test('settings are kept, and a damaged file does no harm', () async {
    final dir = Directory.systemTemp.createTempSync('sablja');
    addTearDown(() => dir.deleteSync(recursive: true));
    final f = File('${dir.path}/s.json');
    Store(f)
      ..set('a', 1)
      ..note('t', 'e', 'L', const Duration(minutes: 10), const Duration(minutes: 100))
      ..note('u', '', '', const Duration(minutes: 99), const Duration(minutes: 100))
      ..flush();
    final s = Store(f);
    expect((s.get('a', 0), s.get('a', 'x')), (1, 'x'));
    expect((s.progress['t'] as Map)['pos'], 600);
    expect((s.progress['u'] as Map)['pos'], 0);
    f.writeAsStringSync('{broken');
    expect(Store(f).get('a', 5), 5);
  });

  test('left-over helper files go, and nothing else does', () async {
    final dir = Directory.systemTemp.createTempSync('sablja');
    try {
      final junk = ['679d636d-388b-477f-937e-844da8bf0285', 'com.alexmercerind.media_kit.NativeReferenceHolder.12'], own = ['settings.json', 'posters', '679d636d'];
      for (final n in [...junk, ...own]) {
        File('${dir.path}/$n').writeAsStringSync('x');
      }
      await sweep([dir, Directory('${dir.path}/none')]);
      expect({for (final f in dir.listSync()) f.uri.pathSegments.last}, own.toSet());
    } finally {
      dir.deleteSync(recursive: true);
    }
  });

  test('settings written in the background are complete, the last ones win', () async {
    final dir = Directory.systemTemp.createTempSync('sablja');
    try {
      final store = Store(File('${dir.path}/s.json'))..set('a', 1);
      await Future<void>.delayed(const Duration(milliseconds: 900));
      expect(Store(File('${dir.path}/s.json')).get('a', 0), 1);
      store
        ..set('a', 2)
        ..flush();
      expect(Store(File('${dir.path}/s.json')).get('a', 0), 2);
    } finally {
      dir.deleteSync(recursive: true);
    }
  });

  test('added videos: a series by its name or its folder, and the address the player is given', () {
    LocalVideo v(String name, [String folder = '']) => LocalVideo({'uri': 'content://x', 'name': name, 'folder': folder, 'kind': 'series'});
    expect(v('Dark.S01E02.1080p.mkv', 'Downloads').show, 'Dark');
    expect(v('Part one.mkv', 'My series').show, 'My series');
    expect(v('Part one.mkv').show, 'Part one');
    expect(Media('fdclose://12').uri, 'fdclose://12', reason: 'the library must not change it');
  });
}
