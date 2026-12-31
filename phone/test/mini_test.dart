/// On a phone that turns when it is told to: where the subtitles are, leaving without showing the app sideways, and the
/// small window.
library;

import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:media_kit_video/media_kit_video.dart' show Video;
import 'package:sablja_player/app.dart';
import 'package:sablja_player/native.dart';
import 'package:sablja_player/video_page.dart';

import 'video_stage.dart';

void main() {
  setTheStage();

  testWidgets('subtitles, leaving, and the small window', (tester) async {
    const upright = Size(1080, 2400), flat = Size(2400, 1080);
    Size? turning;
    var sideways = 0;
    tester.binding.defaultBinaryMessenger.setMockMethodCallHandler(SystemChannels.platform, (call) async {
      if (call.method == 'SystemChrome.setPreferredOrientations') turning = '${call.arguments}'.contains('landscape') ? flat : upright;
      return null;
    });
    addTearDown(() => tester.binding.defaultBinaryMessenger.setMockMethodCallHandler(SystemChannels.platform, null));

    // time passes; the phone takes 200 ms to turn, and the app must never be seen while it lies on its side
    var slow = 0;
    Future<void> pass(int ms) async {
      for (var t = 0; t < ms; t += 50) {
        await tester.runAsync(() => Future<void>.delayed(const Duration(milliseconds: 50)));
        if (turning != null && ++slow >= 4) {
          tester.view.physicalSize = turning!;
          turning = null;
          slow = 0;
        }
        await tester.pump(const Duration(milliseconds: 50));
        if (tester.view.physicalSize == flat && find.text('open').evaluate().isNotEmpty) sideways++;
      }
    }

    Future<void> wait(bool Function() what, String why) async {
      for (var i = 0; i < 160 && !what(); i++) {
        await pass(50);
      }
      expect(what(), isTrue, reason: why);
    }

    final film = '${dir.path}/Film.mkv'.replaceAll(r'\', '/'), other = '${dir.path}/Other.mkv'.replaceAll(r'\', '/');
    for (final f in [film, other]) {
      File(f).writeAsBytesSync(silence());
    }
    Show of(String uri) => Show.local([LocalVideo({'uri': uri, 'name': uri.split('/').last, 'kind': 'movie'})], 0);

    Future<void> start(String uri) async {
      await show(tester, of(uri));
      tester.view.devicePixelRatio = 2.75;
      tester.view.physicalSize = upright;
      await wait(() => find.byType(Slider).evaluate().isNotEmpty && tester.view.physicalSize == flat, 'it plays, and the phone has turned');
    }

    double place() => (store.progress['file:$film'] as Map?)?['pos'] as double? ?? -1;
    expect(place(), -1);
    final page = find.byType(VideoPage), mini = find.descendant(of: find.byType(MiniVideo), matching: find.byIcon(Icons.close));

    // ---- subtitles
    await start(film);
    final tall = tester.view.physicalSize.height / 2.75;
    await tester.tap(find.byTooltip('Subtitles'));
    await pass(400);
    await tester.tap(find.text('From a file…'));
    final said = find.text('Hello there');
    await wait(() => said.evaluate().isNotEmpty, 'a subtitle is shown');
    await tester.tapAt(const Offset(200, 120)); // hides the controls or shows them
    await pass(500);
    if (find.byTooltip('Back').evaluate().isNotEmpty) {
      await tester.tapAt(const Offset(200, 120));
      await pass(500);
    }
    var box = tester.getRect(said);
    debugPrint('subtitle $box of $tall');
    expect(tall - box.bottom, lessThan(tall * .05), reason: 'at the bottom');
    await shot(tester, '1-subtitle');
    await tester.tapAt(const Offset(200, 120));
    await pass(500);
    expect(tester.getRect(said).bottom, lessThanOrEqualTo(tester.getRect(find.byType(Slider)).top), reason: 'above the bar while it is shown');
    await shot(tester, '2-with-controls');

    await tester.tap(find.byTooltip('Subtitles'));
    await pass(400);
    await tester.tap(find.text('Size and position…'));
    await pass(400);
    for (var i = 0; i < 6; i++) {
      await tester.tap(find.byTooltip('Size: more'));
      await pass(50);
    }
    expect(store.get('sub_size', 100), 160);
    expect(tester.getRect(said).height, closeTo(box.height * 1.6, 2), reason: 'larger at once');
    final low = tester.getRect(said).bottom;
    for (var i = 0; i < 5; i++) {
      await tester.tap(find.byTooltip('Height: more'));
      await pass(50);
    }
    expect(store.get('sub_up', 3), 8);
    expect(low - tester.getRect(said).bottom, closeTo(tall * .05, 1), reason: 'higher at once');
    await shot(tester, '3-looks');
    expect(tester.getRect(find.descendant(of: find.byType(SubtitleLooks), matching: find.byType(Material)).first).overlaps(tester.getRect(said)), isFalse, reason: 'the subtitles stay in sight');
    await tester.tap(find.text('Usual'));
    await pass(50);
    expect(tester.getRect(said).height, closeTo(box.height, 1));
    await tester.tap(find.byTooltip('Close'));
    await pass(400);

    // ---- into the small window, and back to the whole screen
    final video = openVideo.value!;
    await wait(() => find.byTooltip('Small window').evaluate().isNotEmpty, 'the controls');
    await tester.tap(find.byTooltip('Small window'));
    await wait(() => mini.evaluate().isNotEmpty && page.evaluate().isEmpty, 'the small window');
    expect((openVideo.value, video.playing), (video, true), reason: 'the same video, still playing');
    expect(tester.view.physicalSize, upright);
    expect(find.text('open'), findsOneWidget, reason: 'the app can be used');
    await shot(tester, '4-mini');
    final card = find.descendant(of: find.byType(MiniVideo), matching: find.byType(Positioned)).first;
    final before = tester.getRect(find.byWidget((tester.widget<Positioned>(card)).child));
    await tester.drag(find.descendant(of: find.byType(MiniVideo), matching: find.byType(Video)), const Offset(-60, -200), warnIfMissed: false);
    await pass(100);
    final after = tester.getRect(find.byWidget((tester.widget<Positioned>(card)).child));
    expect(after.top, lessThan(before.top - 100), reason: 'it can be dragged');
    expect(page, findsNothing);
    await tester.tap(find.descendant(of: find.byType(MiniVideo), matching: find.byType(Video)), warnIfMissed: false);
    await wait(() => page.evaluate().isNotEmpty && find.byTooltip('Back').evaluate().isNotEmpty && tester.view.physicalSize == flat, 'the whole screen again');
    expect((openVideo.value, video.playing, mini.evaluate().length), (video, true, 0));

    // ---- leaving, by the phone's own Back
    await tester.binding.handlePopRoute();
    await wait(() => page.evaluate().isEmpty, 'it closes');
    await pass(300);
    expect((openVideo.value, find.text('open').evaluate().length, mini.evaluate().length), (null, 1, 0));

    // ---- music and the small window: whoever started last. Another video takes its place
    await start(film);
    await tester.tap(find.byTooltip('Small window'));
    await wait(() => mini.evaluate().isNotEmpty, 'small again');
    final first = openVideo.value!;
    music.playAll([Song({'_id': 1, '_data': film, 'title': 'Song'})]);
    await wait(() => music.playing && !first.playing, 'the music stops the video');
    await pass(200);
    await tester.tap(find.descendant(of: find.byType(MiniVideo), matching: find.byIcon(Icons.play_arrow)));
    await wait(() => !music.playing && first.playing, 'and the video the music');
    await tester.drag(find.descendant(of: find.byType(MiniVideo), matching: find.byType(Video)), const Offset(60, 400), warnIfMissed: false); // off the button
    await pass(100);
    await tester.tap(find.text('open'));
    await wait(() => page.evaluate().isNotEmpty && find.byType(Slider).evaluate().isNotEmpty && tester.view.physicalSize == flat, 'another one');
    expect(identical(openVideo.value, first), isFalse);
    expect(first.small, isFalse);
    await tester.tap(find.byTooltip('Small window'));
    await wait(() => mini.evaluate().isNotEmpty, 'small');
    await tester.tap(mini);
    await pass(300);
    expect((openVideo.value, mini.evaluate().length, page.evaluate().length), (null, 0, 0), reason: 'closed from the small window');

    expect(sideways, 0, reason: 'the app was seen lying on its side');
    expect(tester.takeException(), isNull);
    music.stop().ignore(); // waited for by letting time pass
    await pass(800);
    await windDown(tester);
  }, timeout: const Timeout(Duration(seconds: 90)));
}
