/// The controls over a video on a phone held sideways: the bar at the bottom, taps elsewhere, and the arrow back.
library;

import 'dart:io';
import 'dart:typed_data';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:sablja_player/native.dart';
import 'package:sablja_player/sources.dart';
import 'package:sablja_player/video_page.dart';

import 'video_stage.dart';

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

void main() {
  setTheStage();

  testWidgets('the bar is at the bottom, taps do not move the video, the arrow leads back', (tester) async {
    final bytes = silence();
    File('${dir.path}/Film.mkv').writeAsBytesSync(bytes);
    final server = (await tester.runAsync(() => HttpServer.bind('127.0.0.1', 0)))!;
    server.listen((r) {
      r.response.add(bytes);
      r.response.close();
    });
    final film = {'id': 'tt1', 'type': 'movie', 'name': 'A film'};
    final shows = {
      'own video': () => Show.local([LocalVideo({'uri': '${dir.path}/Film.mkv'.replaceAll(r'\', '/'), 'name': 'Film.mkv', 'kind': 'movie'})], 0),
      'stream': () => Show.stream(film, TitleInfo(film, {}), 'tt1', sources: [Source('T', {'url': 'http://127.0.0.1:${server.port}/film.mkv', 'title': '1080p'})], source: 0),
    };

    Future<void> rest(int ms) async {
      await tester.runAsync(() => Future<void>.delayed(const Duration(milliseconds: 120)));
      await tester.pump(Duration(milliseconds: ms));
      await tester.pump();
    }

    for (final MapEntry(key: what, value: make) in shows.entries) {
      await show(tester, make());
      // a usual phone, held sideways, with its camera at the left
      tester.view.devicePixelRatio = 2.75;
      tester.view.physicalSize = const Size(2400, 1080);
      tester.view.padding = tester.view.viewPadding = const FakeViewPadding(left: 100);
      final bar = find.byType(Slider), arrow = find.byTooltip('Back');
      await until(tester, () => bar.evaluate().isNotEmpty && tester.widget<Slider>(bar).max > 50000, 'it plays: $what');
      await rest(900);
      final screen = tester.getSize(find.byType(VideoPage)), box = tester.getRect(bar);
      double at() => tester.widget<Slider>(bar).value / 1000;
      debugPrint('$what: screen $screen, bar $box');
      expect(box.height, lessThanOrEqualTo(48), reason: what);
      expect(box.top, greaterThan(screen.height * .8), reason: '$what: the bar belongs to the bottom');

      // anywhere else a tap hides and shows the controls, and the video goes on where it was
      for (final spot in const [Offset(.2, .3), Offset(.5, .22), Offset(.85, .4), Offset(.15, .6), Offset(.9, .75)]) {
        final before = at(), p = Offset(screen.width * spot.dx, screen.height * spot.dy);
        await tester.tapAt(p);
        await rest(400);
        expect(arrow, findsNothing, reason: '$what: a tap at $spot hides the controls');
        await tester.tapAt(p);
        await rest(400);
        expect(arrow, findsOneWidget, reason: '$what: and shows them again');
        expect(at() - before, inInclusiveRange(0, 5), reason: '$what: a tap at $spot moved the video');
      }

      // the bar itself still jumps
      await tester.tapAt(Offset(box.left + box.width * .5, box.center.dy));
      await until(tester, () => (at() - 30).abs() < 5, 'it jumps to the middle: $what');

      // the arrow, touched at its edges as a thumb does
      final a = tester.getRect(arrow);
      expect(a.shortestSide, greaterThanOrEqualTo(40));
      await tester.tapAt(what == 'stream' ? a.bottomRight - const Offset(6, 6) : a.center);
      for (var i = 0; i < 12; i++) {
        await rest(100);
      }
      expect(find.byType(VideoPage), findsNothing, reason: '$what: the arrow closes it');
      expect(find.text('open'), findsOneWidget, reason: what);
      expect(tester.takeException(), isNull, reason: what);
    }
    await tester.runAsync(() => server.close(force: true));
    await windDown(tester);
  }, timeout: const Timeout(Duration(seconds: 60)));
}
