/// The sound of the Music section: it goes on with the screen off, with buttons in the notification and on headphones.
library;

import 'dart:async';

import 'package:audio_service/audio_service.dart';
import 'package:audio_session/audio_session.dart';
import 'package:flutter/foundation.dart';
import 'package:media_kit/media_kit.dart';

import 'native.dart';
import 'play_queue.dart';
import 'store.dart';

/// One place in the queue: the same song may be in it twice.
class Entry {
  Entry(this.song);
  final Song song;
}

const eqBands = [31, 62, 125, 250, 500, 1000, 2000, 4000, 8000, 16000];
const eqPresets = {
  'Flat': [0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
  'Bass': [6, 5, 4, 2, 0, 0, 0, 0, 0, 0],
  'Treble': [0, 0, 0, 0, 0, 1, 2, 4, 5, 6],
  'Voice': [-3, -2, -1, 1, 3, 4, 3, 2, 0, -1],
  'Loud': [5, 4, 2, 0, -1, -1, 0, 2, 4, 5],
};

class Music extends BaseAudioHandler with ChangeNotifier {
  Music(this.store) {
    queued.repeat = Repeat.values.asNameMap()[store.get('repeat', 'off')] ?? Repeat.off;
    queued.shuffled = store.get('shuffle', false);
    _player.stream.playlist.listen(_moved);
    _player.stream.playing.listen((_) => _tell());
    _player.stream.buffering.listen((_) => _tell());
    _player.stream.completed.listen((done) {
      if (done && queued.following < 0) {
        _ended = true;
        _tell();
      }
    });
    _player.stream.position.listen((p) {
      if (_opened) position.value = p;
      if (_opened && (p - _saved).abs() > const Duration(seconds: 10)) {
        _saved = p;
        store.set('music_pos', p.inSeconds, quiet: true);
      }
    });
    unawaited(_session());
    unawaited(_do(_sound));
  }

  final Store store;
  final queued = PlayQueue<Entry>();
  final position = ValueNotifier(Duration.zero);
  final _player = Player(configuration: const PlayerConfiguration(title: 'Sablja Player', bufferSize: 8 * 1024 * 1024));
  Entry? _current, _ahead; // what the player has: the song in use, and the next one, so that they follow without a gap
  bool _opened = false, _ended = false, _resume = false;
  Duration _saved = Duration.zero;
  Future<void> _work = Future.value();

  bool get playing => _player.state.playing && !_ended;
  Song? get song => queued.now?.song;
  Duration get length => _opened && _player.state.duration > Duration.zero ? _player.state.duration : song?.length ?? Duration.zero;

  Future<void> _session() async {
    final session = await AudioSession.instance;
    await session.configure(const AudioSessionConfiguration.music());
    session.becomingNoisyEventStream.listen((_) => pause());
    session.interruptionEventStream.listen((e) {
      if (e.begin) {
        if (e.type == AudioInterruptionType.duck) {
          _player.setVolume(35);
        } else if (playing) {
          _resume = e.type == AudioInterruptionType.pause; // a call, not another player
          pause(byUser: false);
        }
      } else {
        _player.setVolume(100);
        if (_resume) play();
        _resume = false;
      }
    });
  }

  /// One change to the player after the other.
  Future<void> _do(Future<void> Function() what) => _work = _work.then((_) => what()).catchError((Object e) => debugPrint('Music: $e'));

  Media _media(Entry e) => Media(e.song.path, extras: {'entry': e});

  void _moved(Playlist list) {
    if (list.medias.isEmpty || list.index < 0 || list.index >= list.medias.length) return;
    final entry = list.medias[list.index].extras?['entry'];
    if (entry == null || !identical(entry, _ahead) || _ahead == null) return;
    queued.at = queued.following;
    _current = _ahead;
    _ahead = null;
    _changed();
    _do(() async {
      if (_player.state.playlist.medias.length > 1) await _player.remove(0);
      await _putNext();
    });
  }

  /// Give the player the song that follows, after anything has changed about it.
  Future<void> _putNext() async {
    if (!_opened) return;
    while (_player.state.playlist.medias.length > 1) {
      await _player.remove(_player.state.playlist.medias.length - 1);
    }
    final i = queued.following;
    _ahead = i < 0 ? null : Entry(queued.rows[i].song);
    if (_ahead != null) await _player.add(_media(_ahead!));
  }

  void _changed() {
    final s = song;
    if (s != null) {
      mediaItem.add(MediaItem(
          id: '${s.id}', title: s.title, artist: s.artist, album: s.album, duration: s.length,
          artUri: Uri.parse('content://media/external/audio/albumart/${s.albumId}')));
      store.set('music_at', queued.at, quiet: true);
    }
    _tell();
  }

  void _keepQueue() {
    store.set('music_queue', [for (final e in queued.rows.take(5000)) e.song.id], quiet: true);
    store.set('music_at', queued.at, quiet: true);
  }

  void _tell() {
    playbackState.add(PlaybackState(
      controls: [MediaControl.skipToPrevious, playing ? MediaControl.pause : MediaControl.play, MediaControl.skipToNext, MediaControl.stop],
      androidCompactActionIndices: const [0, 1, 2],
      systemActions: const {MediaAction.seek},
      processingState: song == null ? AudioProcessingState.idle : AudioProcessingState.ready,
      playing: playing,
      updatePosition: position.value,
      speed: speed,
    ));
    notifyListeners();
  }

  Future<void> _start(Duration from) => _do(() async {
        final e = queued.now;
        if (e == null) return;
        await (await AudioSession.instance).setActive(true);
        _ended = false;
        _current = e;
        _ahead = null;
        _opened = true;
        position.value = from;
        await _player.open(Playlist([Media(e.song.path, extras: {'entry': e}, start: from > Duration.zero ? from : null)]));
        await _putNext();
        _changed();
      });

  // ---- how it sounds
  late double speed = store.get<num>('music_speed', 1).toDouble().clamp(.5, 2);
  late bool deeper = store.get('music_deeper', false); // slower also sounds deeper, as with a record
  late List<int> eq = () {
    final kept = store.get<List>('music_eq', const []);
    return [for (var i = 0; i < eqBands.length; i++) kept.length == eqBands.length && kept[i] is num ? (kept[i] as num).toInt().clamp(-12, 12) : 0];
  }();
  final _sounds = <String, String>{};
  Timer? _tuning;

  /// What the engine is told: its names and values.
  @visibleForTesting
  Map<String, String> get sound {
    final bands = [for (final (i, hz) in eqBands.indexed) if (eq[i] != 0) 'equalizer=f=$hz:t=o:w=1.2:g=${eq[i]}'];
    return {
      'audio-pitch-correction': deeper ? 'no' : 'yes',
      // the equaliser takes only some kinds of sound, and the phone's engine lacks the filter that would convert them
      'af': bands.isEmpty ? '' : 'format=format=floatp,lavfi=[${bands.join(',')}]',
      'speed': speed.toStringAsFixed(2),
    };
  }

  Future<void> _sound() async {
    final engine = _player.platform;
    if (engine is! NativePlayer) return;
    for (final e in sound.entries) {
      if (_sounds[e.key] == e.value) continue; // setting the same filter again would click
      _sounds[e.key] = e.value;
      await engine.setProperty(e.key, e.value);
    }
  }

  void tune({double? speed, bool? deeper, List<int>? eq}) {
    this.speed = speed ?? this.speed;
    this.deeper = deeper ?? this.deeper;
    this.eq = eq ?? this.eq;
    store
      ..set('music_speed', this.speed, quiet: true)
      ..set('music_deeper', this.deeper, quiet: true)
      ..set('music_eq', this.eq, quiet: true);
    _tuning ??= Timer(const Duration(milliseconds: 120), () {
      _tuning = null;
      _do(_sound);
      _tell();
    });
    notifyListeners();
  }

  // ---- favourites
  List<int> get favourites => [for (final i in store.get<List>('favourites', const [])) if (i is num) i.toInt()];
  bool liked(Song s) => favourites.contains(s.id);
  void like(Song s) {
    final all = favourites;
    store.set('favourites', all.contains(s.id) ? [...all.where((i) => i != s.id)] : [s.id, ...all]);
    notifyListeners();
  }

  // ---- for the screens
  void playAll(List<Song> songs, [int start = 0]) {
    if (songs.isEmpty) return;
    queued.fill([for (final s in songs) Entry(s)], start);
    _keepQueue();
    _start(Duration.zero);
  }

  /// The queue of last time, paused.
  void restore(List<Song> all) {
    if (queued.length > 0) return;
    final byId = {for (final s in all) s.id: s};
    final ids = store.get<List>('music_queue', const []);
    final at = store.get('music_at', 0);
    final wanted = at >= 0 && at < ids.length ? ids[at] : null;
    final rows = [for (final i in ids) if (byId[i] != null) byId[i]!];
    if (rows.isEmpty) return;
    final shuffled = queued.shuffled;
    queued.shuffled = false;
    final here = rows.indexWhere((s) => s.id == wanted);
    queued.fill([for (final s in rows) Entry(s)], here < 0 ? 0 : here);
    queued.shuffled = shuffled;
    position.value = here < 0 ? Duration.zero : Duration(seconds: store.get('music_pos', 0));
    notifyListeners();
  }

  void jump(int i) {
    if (i < 0 || i >= queued.length) return;
    queued.at = i;
    _start(Duration.zero);
  }

  void _edited() {
    _keepQueue();
    notifyListeners();
    _do(_putNext);
  }

  void addNext(List<Song> songs) {
    queued.playNext([for (final s in songs) Entry(s)]);
    _edited();
  }

  void addLast(List<Song> songs) {
    queued.add([for (final s in songs) Entry(s)]);
    _edited();
  }

  void removeAt(int i) {
    queued.removeAt(i);
    _edited();
  }

  void move(int from, int to) {
    queued.move(from, to);
    _edited();
  }

  void toggleShuffle() {
    queued.shuffle(!queued.shuffled);
    store.set('shuffle', queued.shuffled, quiet: true);
    _edited();
  }

  void nextRepeat() {
    queued.repeat = Repeat.values[(queued.repeat.index + 1) % 3];
    store.set('repeat', queued.repeat.name, quiet: true);
    _edited();
  }

  // ---- for the notification and headphones too
  @override
  Future<void> play() async {
    if (!_opened || _ended) return _start(_ended ? Duration.zero : position.value);
    await (await AudioSession.instance).setActive(true);
    await _player.play();
  }

  @override
  Future<void> pause({bool byUser = true}) async {
    if (byUser) _resume = false;
    store.set('music_pos', position.value.inSeconds, quiet: true);
    await _player.pause();
  }

  @override
  Future<void> click([MediaButton button = MediaButton.media]) => switch (button) {
        MediaButton.next => skipToNext(),
        MediaButton.previous => skipToPrevious(),
        _ => playing ? pause() : play(),
      };

  @override
  Future<void> seek(Duration position) async {
    this.position.value = position;
    if (_opened) await _player.seek(position);
    _tell();
  }

  @override
  Future<void> skipToNext() async => jump(queued.step(1));

  @override
  Future<void> skipToPrevious() async =>
      position.value > const Duration(seconds: 4) || queued.step(-1) < 0 ? await seek(Duration.zero) : jump(queued.step(-1));

  @override
  Future<void> stop() async {
    await pause();
    playbackState.add(playbackState.value.copyWith(processingState: AudioProcessingState.idle, playing: false));
    await super.stop();
  }

  @override
  Future<void> onTaskRemoved() => stop();

  @visibleForTesting
  PlatformPlayer? get engine => _player.platform;

  /// The song of which the player really has the sound; for tests.
  @visibleForTesting
  Entry? get current => _current;
}
