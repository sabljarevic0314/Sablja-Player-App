/// The video page on the desktop's libmpv: playing, the next episode, and sources that fail. The clips have only sound:
/// without a real screen mpv waits for ever to show a picture.
library;

import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:sablja_player/app.dart';
import 'package:sablja_player/native.dart';
import 'package:sablja_player/sources.dart';
import 'package:sablja_player/video_page.dart';

import 'video_stage.dart';

void main() {
  setTheStage();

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
    await windDown(tester);
  }, timeout: const Timeout(Duration(seconds: 50)));
}
