/// However a video is left, the app itself must still be there: without its page the screen stays black.
library;

import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:sablja_player/native.dart';
import 'package:sablja_player/video_page.dart';

import 'video_stage.dart';

void main() {
  setTheStage();

  testWidgets('leaving a video always leads back to the app', (tester) async {
    File('../tests/clips/tone.flac').copySync('${dir.path}/VID_1.mp4');
    final clip = LocalVideo({'uri': '${dir.path}/VID_1.mp4'.replaceAll(r'\\', '/'), 'name': 'VID_1.mp4', 'kind': 'clip'});

    Future<void> wait(int ms, {int step = 0}) async {
      for (var i = 0; i < ms ~/ 50; i++) {
        await tester.runAsync(() => Future<void>.delayed(const Duration(milliseconds: 50)));
        await tester.pump(Duration(milliseconds: step));
      }
    }

    // each way out, while the page is still closing when the clip reaches its end
    final ways = <String, Future<void> Function()>{
      'the arrow': () => tester.tap(find.byTooltip('Back')),
      "the phone's own Back": () async => tester.binding.handlePopRoute(),
      'by itself, with a menu open': () async {
        await tester.tap(find.byTooltip('Picture'));
        await wait(300, step: 100);
        expect(find.text('Fill the screen'), findsOneWidget);
      },
      'by itself': () async {},
    };
    for (final MapEntry(key: way, value: go) in ways.entries) {
      await show(tester, Show.local([clip], 0));
      await until(tester, () => find.byTooltip('Pause').evaluate().isNotEmpty, 'it plays: $way');
      await go();
      await wait(3500, step: 1);
      await until(tester, () => find.byType(VideoPage).evaluate().isEmpty, 'the video closes: $way');
      await wait(200, step: 300);
      expect(find.text('open'), findsOneWidget, reason: 'the app is gone after: $way');
      expect(find.text('Fill the screen'), findsNothing, reason: way);
      expect(tester.takeException(), isNull, reason: way);
    }

    // left before it even plays
    await show(tester, Show.local([clip], 0));
    await wait(100, step: 400);
    await tester.binding.handlePopRoute();
    await wait(600, step: 100);
    expect(find.text('open'), findsOneWidget);
    expect(tester.takeException(), isNull);
    await windDown(tester);
  }, timeout: const Timeout(Duration(seconds: 60)));
}
