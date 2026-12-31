part of 'video_page.dart';

/// The video that is open, on its page or in the small window; null when there is none.
final openVideo = ValueNotifier<VideoSession?>(null);

/// A video from opening to closing. It belongs to no page, so that it can go on in the small window.
class VideoSession extends ChangeNotifier {
  VideoSession(this.show) {
    final s = _player.stream;
    _subs.addAll([
      s.position.listen(_moved),
      s.completed.listen((done) => done ? _ended() : null),
      s.tracks.listen((_) => _languages()),
      s.playing.listen((on) {
        if (on && music.playing) music.pause();
        _tell();
      }),
      s.error.listen((e) {
        debugPrint('Video: $e');
        if (!_started && (e.contains('Failed to open') || e.contains('Failed to recognize'))) _fail(show.streams ? 'This source could not be opened.' : 'This video could not be opened.');
      }),
    ]);
    AudioSession.instance.then((a) {
      if (_gone) return;
      _subs
        ..add(a.becomingNoisyEventStream.listen((_) => _player.pause()))
        ..add(a.interruptionEventStream.listen((e) => e.begin && e.type != AudioInterruptionType.duck ? _player.pause() : null));
    });
    music.addListener(_musicChanged);
    if (show.streams) Native.wifi(true).catchError((Object _) {});
    _watch = Timer.periodic(const Duration(seconds: 1), (_) => _look());
    _open();
  }

  final Show show;
  late final _player = Player(configuration: const PlayerConfiguration(title: 'Sablja Player', bufferSize: 64 * 1024 * 1024));
  late final _video = VideoController(_player);
  final _subs = <StreamSubscription<Object?>>[];
  int _attempt = 0, _breaks = 0;
  String _note = '', _trouble = '', _facts = '';
  bool _started = false, _torrent = false, _gone = false, _full = true;
  Duration _from = Duration.zero, _last = Duration.zero;
  DateTime _saved = DateTime.now(), _opened = DateTime.now(), _dry = DateTime.now();
  Timer? _watch;
  List<(String, String)> _online = const [];
  double _speed = 1, _subDelay = 0;
  bool _musicPlayed = music.playing;

  /// What the page does when the video is over, and how it tells the user something; null in the small window.
  VoidCallback? _over;
  ValueChanged<String>? _say;

  /// Ready when the video closed last has given everything back.
  static Future<void> _freed = Future.value();

  bool get small => !_full && !_gone;
  bool get playing => _player.state.playing;

  void _tell([VoidCallback? change]) {
    change?.call();
    if (!_gone) notifyListeners();
  }

  void _show(bool full) => _tell(() => _full = full);

  /// One of the two plays: whoever started last.
  void _musicChanged() {
    if (music.playing && !_musicPlayed) _player.pause();
    _musicPlayed = music.playing;
  }

  /// It is over: what the player still does no longer matters. The picture stays until [_free].
  void _quit() {
    if (_gone) return;
    _keepPlace();
    store.flush();
    _attempt++;
    _gone = true;
    _watch?.cancel();
    music.removeListener(_musicChanged);
    for (final s in _subs) {
      s.cancel();
    }
    _subs.clear();
    _player.pause();
    if (openVideo.value == this) openVideo.value = null;
  }

  bool _given = false;
  void _free() {
    if (_given) return;
    _given = true;
    _freed = () async {
      try {
        await _player.dispose();
      } on Object catch (e) {
        debugPrint('Video: $e');
      }
      if (show.streams) {
        await Native.torrentStop().catchError((Object _) {});
        await Native.wifi(false).catchError((Object _) {});
      }
    }();
  }

  /// Ends it where no page does so.
  void close() {
    _quit();
    WidgetsBinding.instance.addPostFrameCallback((_) => _free()); // when its picture is off the screen
    WidgetsBinding.instance.scheduleFrame();
  }

  // ---- opening
  Future<void> _set(String name, String value) async {
    final p = _player.platform;
    if (p is NativePlayer) await p.setProperty(name, value);
  }

  static const _mb = 1024 * 1024;

  /// How much is read before it is needed, and how long is waited after running dry: a few seconds at once are better
  /// than stuttering from piece to piece.
  Future<void> _buffer() async {
    final web = show.streams && !_torrent;
    for (final MapEntry(:key, :value) in {
      'cache-on-disk': 'no', // the library's own choice would write a whole stream to the phone
      'demuxer-max-bytes': '${(web ? 128 : 64) * _mb}',
      'demuxer-max-back-bytes': '${(web ? 32 : 16) * _mb}',
      'cache-pause-initial': show.streams ? 'yes' : 'no',
      'cache-pause-wait': web ? '3' : '2',
      'stream-buffer-size': '1MiB',
      'network-timeout': _torrent ? '250' : '30',
      // a dropped connection is taken up again
      'stream-lavf-o': web ? 'reconnect=1,reconnect_streamed=1,reconnect_delay_max=8' : '',
      'load-unsafe-playlists': show.streams ? 'no' : 'yes', // an open file of the phone counts as one
    }.entries) {
      await _set(key, value);
    }
  }

  /// All add-ons' sources, or after eight seconds those that are there: one slow add-on must not hold up the episode.
  Future<List<Source>> _find() async {
    var got = <Source>[];
    final all = findSources(addons.all, show.page!, show.ident, some: (rows, _) => got = rows);
    return all.timeout(const Duration(seconds: 8), onTimeout: () => got.any((s) => s.plays) ? got : all);
  }

  Future<void> _open({Duration? from}) async {
    final mine = ++_attempt;
    bool old() => mine != _attempt || _gone;
    _tell(() {
      _note = show.streams ? 'Looking for sources…' : '';
      _trouble = _facts = '';
      _started = false;
      _last = Duration.zero;
      _opened = DateTime.now();
    });
    try {
      await _freed; // the video before this one lets go of its torrent first
      if (old()) return;
      await _player.stop();
      if (old()) return;
      final place = store.progress[show.key];
      _from = from ?? (place is Map && place['ident'] == show.part && (place['pos'] as num) > 10 ? Duration(seconds: (place['pos'] as num).toInt()) : Duration.zero);
      var url = '';
      if (!show.streams) {
        _torrent = false;
        final uri = show.videos[show.index].uri;
        url = uri.startsWith('content:') ? 'fdclose://${await Native.openVideo(uri)}' : uri;
      }
      var headers = const <String, String>{};
      if (show.streams) {
        final all = show.sources ??= await _find();
        if (old()) return;
        if (show.source < 0) show.source = choose(all, show.size.isEmpty ? store.get('stream_quality', 'all') : show.size, store.get('stream_seeders', 0));
        if (show.source < 0) return _fail('None of your add-ons has a source for this title.', false);
        show.tried.add(show.source);
        final source = all[show.source];
        show.size = source.size;
        _torrent = source.direct == null;
        if (_torrent) {
          _tell(() => _note = 'Finding people who share it…');
          final files = await Native.torrentFiles(source.torrentKey!, source.magnet);
          if (old()) return;
          final file = fileOf(source, files, show.episode?.season, show.episode?.episode);
          if (file == null) return _fail('This torrent has no video in it.');
          url = await Native.torrentPlay(file.index);
        } else {
          await Native.torrentStop().catchError((Object _) {});
          url = source.direct!;
          headers = source.headers;
        }
        if (old()) return;
        _findSubtitles(mine);
      }
      if (old()) return;
      _tell(() {
        _note = show.streams ? 'Starting…' : '';
        _opened = DateTime.now();
      });
      final audio = languages[store.get('audio_lang', '')], subs = languages[store.get('sub_lang', '')];
      await _set('alang', audio?.join(',') ?? '');
      await _set('slang', subs?.join(',') ?? '');
      await _buffer();
      _subDelay = 0;
      await _set('sub-delay', '0');
      await (await AudioSession.instance).setActive(true);
      if (old()) return;
      await _player.open(Media(url, httpHeaders: headers.isEmpty ? null : headers, start: _from > Duration.zero ? _from : null));
      if (_speed != 1) await _player.setRate(_speed);
    } on PlatformException catch (e) {
      if (!old()) _fail(show.streams ? e.message ?? 'This source could not be opened.' : 'This video could not be opened. It may have been moved or deleted.');
    } on Exception catch (e) {
      if (!old()) _fail('This could not be opened. $e');
    }
  }

  void _fail(String text, [bool hunt = true]) {
    if (_gone) return;
    if (hunt && show.hunting && _another() >= 0) return _tryAnother();
    _attempt++;
    _player.stop();
    _tell(() {
      _note = '';
      _trouble = text;
    });
  }

  int _another() => !show.streams || show.sources == null || show.source < 0
      ? -1
      : nextSource(show.sources!, show.tried, show.source, store.get('stream_quality', 'all'), store.get('stream_seeders', 0));

  void _tryAnother() {
    final n = _another();
    if (n < 0) {
      show.hunting = false;
      return _fail('There is no other source to try.');
    }
    show.hunting = true;
    _use(n);
  }

  void _use(int n) {
    final at = _started ? _last : _from;
    _keepPlace();
    show.source = n;
    _breaks = 0;
    _open(from: at);
  }

  void _go(int index) {
    if (index < 0 || index >= show.count) return;
    _keepPlace();
    show.index = index;
    _breaks = 0;
    _online = const [];
    if (show.streams) {
      show
        ..ident = show.page!.episodes[index].id
        ..sources = null
        ..source = -1
        ..hunting = false
        ..tried.clear();
    }
    _open();
  }

  // ---- while it plays
  void _moved(Duration p) {
    if (p <= Duration.zero || _trouble.isNotEmpty || _note.isNotEmpty && _player.state.duration <= Duration.zero) return;
    if (!_started) {
      _started = true;
      show.hunting = false;
      _tell(() => _note = '');
    }
    _last = p;
    if (DateTime.now().difference(_saved) > const Duration(seconds: 10)) _keepPlace();
  }

  void _keepPlace() {
    if (!_started) return;
    _saved = DateTime.now();
    store.note(show.key, show.part, show.episode?.label ?? '', _last, _player.state.duration);
    if (show.streams) {
      final entry = slim({...show._meta, ...show.page!.facts, 'id': show.page!.id, 'type': show.page!.kind});
      store.set('recent', [entry, ...store.maps('recent').where((m) => m['id'] != entry['id'])].take(30).toList(), quiet: true);
    }
  }

  void _ended() {
    if (!_started || _gone) return;
    final whole = _player.state.duration;
    if (show.streams && whole - _last > const Duration(seconds: 10) && _last.inMilliseconds < whole.inMilliseconds * .95) {
      if (_breaks++ < 2) {
        _open(from: _last); // it broke off: taken up again where it was
      } else {
        _from = _last;
        _fail('The stream broke off. Another source may work better.');
      }
      return;
    }
    if (whole > Duration.zero) _last = whole;
    _keepPlace();
    if (show.index >= 0 && show.index + 1 < show.count && (show.streams || show.videos[show.index].kind == 'series')) {
      _go(show.index + 1);
    } else {
      _over == null ? close() : _over!();
    }
  }

  Future<void> _look() async {
    final waits = !_started && _trouble.isEmpty || _player.state.buffering;
    if (!waits) _dry = DateTime.now();
    if (_gone || !show.streams) return;
    if (_torrent && _trouble.isEmpty) {
      try {
        final (people, rate) = await Native.torrentFacts();
        final slow = DateTime.now().difference(_dry).inSeconds;
        if (waits && slow > 0 && slow % 15 == 0) await Native.torrentKick();
        if (!_gone) _tell(() => _facts = '${plural(people, 'peer')}  ·  ${(rate / 1e6).toStringAsFixed(1)} MB/s');
      } on Exception {
        // it was just stopped
      }
    }
    final patience = Duration(seconds: _torrent ? 120 : 45);
    if (!_gone && !_started && _trouble.isEmpty && _note == 'Starting…' && DateTime.now().difference(_opened) > patience) {
      _fail('This source sends nothing.');
    }
  }

  // ---- subtitles and sound
  Future<void> _findSubtitles(int mine) async {
    final found = await net.subtitles(addons.all, show.page!.kind, show.ident);
    if (_gone || mine != _attempt) return;
    _online = found;
    _languages();
  }

  int _chosen = 0; // for which attempt subtitles from an add-on were taken by themselves

  /// The wanted language from an add-on, when the video itself does not have it.
  void _languages() {
    final want = store.get('sub_lang', '');
    if (want.isEmpty || _chosen == _attempt || !_started && _player.state.tracks.video.length < 3) return;
    if (_player.state.tracks.subtitle.any((t) => language(t.language) == want)) {
      _chosen = _attempt;
      return;
    }
    final hit = _online.where((s) => language(s.$1) == want).firstOrNull;
    if (hit == null) return;
    _chosen = _attempt;
    _take(hit.$2, want);
  }

  Future<void> _take(String url, String lang) async {
    final mine = _attempt;
    try {
      final text = subtitleText(await net.fetchBytes(url));
      if (!_gone && mine == _attempt) await _player.setSubtitleTrack(SubtitleTrack.data(text, title: lang, language: lang));
    } on Exception catch (e) {
      if (!_gone) _say?.call('These subtitles could not be loaded. $e');
    }
  }
}
