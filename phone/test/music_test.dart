/// The music engine with real sound files, on the desktop's libmpv (engine\libmpv-2.dll).
library;

import 'dart:io';

import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:media_kit/media_kit.dart';
import 'package:sablja_player/music.dart';
import 'package:sablja_player/native.dart';
import 'package:sablja_player/play_queue.dart';
import 'package:sablja_player/store.dart';

import 'silent_engine.dart';

Future<void> until(bool Function() what, String why) async {
  final end = DateTime.now().add(const Duration(seconds: 12));
  while (!what()) {
    if (DateTime.now().isAfter(end)) fail('Waited in vain: $why');
    await Future<void>.delayed(const Duration(milliseconds: 20));
  }
}

void main() {
  final binding = TestWidgetsFlutterBinding.ensureInitialized();
  for (final name in ['com.ryanheise.audio_session', 'com.ryanheise.av_audio_session', 'com.ryanheise.android_audio_manager']) {
    binding.defaultBinaryMessenger.setMockMethodCallHandler(MethodChannel(name), (_) async => null);
  }
  Song song(int id, String file) => Song({'_id': id, '_data': File('../tests/clips/$file').absolute.path, 'title': file, 'duration': 2000});

  test('songs follow each other, repeat, and the queue comes back', () async {
    startSilentEngine();
    final dir = Directory.systemTemp.createTempSync('sablja');
    final store = Store(File('${dir.path}/s.json'));
    final music = Music(store);
    try {
      final songs = [song(1, 'tone.mp3'), song(2, 'tone.flac'), song(3, 'tone.ogg')];
      music.playAll(songs);
      await until(() => music.playing && music.position.value > Duration.zero, 'the first song plays');
      expect(music.song!.id, 1);
      expect(music.mediaItem.value!.title, 'tone.mp3');
      await until(() => music.song!.id == 2, 'the second follows by itself');
      music.addNext([song(4, 'tone.wav')]);
      await until(() => music.song!.id == 4, 'a song put in front is next');
      await music.skipToNext();
      await until(() => music.song!.id == 3 && music.playing, 'Next');
      await until(() => !music.playing, 'it stops after the last one');
      expect(music.queued.at, 3);
      await music.play();
      await until(() => music.playing, 'Play starts the last one again');
      music.nextRepeat();
      expect(music.queued.repeat, Repeat.all);
      await until(() => music.song!.id == 1, 'repeat all goes back to the first');

      // speed and equaliser reach the engine, which goes on playing with them
      expect(music.sound['af'], '');
      music.tune(speed: .5, deeper: true, eq: [6, 0, 0, 0, 0, 0, 0, 0, 0, -3]);
      final engine = music.engine as NativePlayer;
      var af = '', speed = '';
      for (var i = 0; i < 100 && !(af.contains('equalizer') && speed.startsWith('0.5')); i++) {
        await Future<void>.delayed(const Duration(milliseconds: 30));
        af = await engine.getProperty('af');
        speed = await engine.getProperty('speed');
      }
      expect(af, allOf(contains('floatp'), contains('f=31:t=o:w=1.2:g=6'), contains('f=16000'), isNot(contains('f=62:'))));
      expect((double.parse(speed), await engine.getProperty('audio-pitch-correction')), (.5, 'no'));
      music.playAll([song(2, 'tone.flac'), song(1, 'tone.mp3')]);
      for (final id in [2, 1]) {
        await until(() => music.song!.id == id && music.playing && music.position.value > const Duration(milliseconds: 300), 'it plays with them: $id');
        expect(await engine.getProperty('af'), contains('equalizer'), reason: 'mpv takes a filter out that does not work');
        expect(await engine.getProperty('audio-out-params/samplerate'), isNotEmpty);
      }
      expect(Music(store).speed, .5, reason: 'kept for the next start');

      music.like(song(3, 'tone.ogg'));
      expect(music.favourites, [3]);
      expect(music.liked(song(3, 'x')), isTrue);
      music.like(song(3, 'tone.ogg'));
      expect(music.favourites, isEmpty);
      music.playAll(songs);
      await until(() => music.playing && music.song!.id == 1, 'the first list again');

      await music.pause();
      await until(() => !music.playing, 'pause');

      final later = Music(store)..restore(songs);
      expect((later.song!.id, later.queued.length, later.playing), (1, 3, false));
    } finally {
      store.flush();
      dir.deleteSync(recursive: true);
    }
  }, skip: Platform.isWindows ? false : 'needs the desktop engine', timeout: const Timeout(Duration(seconds: 55)));
}
