/// The picture, full screen: videos of the phone, and streams with their episodes and sources.
library;

import 'dart:async';

import 'package:audio_session/audio_session.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:media_kit/media_kit.dart';
import 'package:media_kit_video/media_kit_video.dart';

import 'addons.dart' as net;
import 'app.dart';
import 'music_page.dart' show SeekBar;
import 'native.dart';
import 'sources.dart';
import 'text.dart';

/// What to play: a list of the phone's videos, or a title from the add-ons.
class Show {
  Show.local(this.videos, this.index) : page = null, ident = '', sources = null, source = -1;
  Show.stream(net.Json meta, this.page, this.ident, {this.sources, this.source = -1})
      : _meta = meta, videos = const [], index = page!.episodes.indexWhere((e) => e.id == ident);

  final List<LocalVideo> videos;
  final TitleInfo? page;
  net.Json _meta = const {};
  int index;
  String ident;
  List<Source>? sources; // null: they are still to be looked for
  int source; // -1: the best one
  String size = ''; // of the source in use: the next episode gets the same
  final tried = <int>{};
  bool hunting = false; // after "Try another source", one that does not start is followed by the next by itself

  bool get streams => page != null;
  int get count => streams ? page!.episodes.length : videos.length;
  Episode? get episode => streams && index >= 0 ? page!.episodes[index] : null;
  String get title => !streams
      ? (videos[index].title.isEpisode ? '${videos[index].show}  ·  ${videos[index].label}' : videos[index].label)
      : episode == null ? page!.name : '${page!.name}  ·  ${episode!.label}';
  String get key => streams ? page!.id : 'file:${videos[index].uri}';
  String get part => streams ? ident : '';
}

/// What Continue needs to show a title again.
net.Json slim(net.Json meta) => {
      for (final k in const ['id', 'type', 'name', 'poster', 'releaseInfo', 'imdbRating', 'description', 'genres', 'runtime', '_addon'])
        if (meta[k] != null) k: meta[k],
    };

class VideoPage extends StatefulWidget {
  const VideoPage(this.show, {super.key});
  final Show show;

  static Future<void> open(BuildContext context, Show show) {
    music.pause();
    return Navigator.of(context, rootNavigator: true).push(MaterialPageRoute<void>(builder: (_) => VideoPage(show)));
  }

  @override
  State<VideoPage> createState() => _VideoPageState();
}

class _VideoPageState extends State<VideoPage> {
  late final _player = Player(configuration: const PlayerConfiguration(title: 'Sablja Player', bufferSize: 64 * 1024 * 1024));
  late final _video = VideoController(_player);
  final _subs = <StreamSubscription<Object?>>[];
  Show get show => widget.show;

  int _attempt = 0;
  String _note = '', _trouble = '', _facts = '';
  bool _started = false, _torrent = false, _controls = true, _locked = false, _tall = false, _fill = false;
  int _breaks = 0;
  Duration _from = Duration.zero, _last = Duration.zero;
  DateTime _saved = DateTime.now(), _opened = DateTime.now(), _dry = DateTime.now();
  Timer? _hide, _watch;
  List<(String, String)> _online = const [];
  double _speed = 1, _subDelay = 0;
  String _jump = '';
  Timer? _jumpGone;

  @override
  void initState() {
    super.initState();
    SystemChrome.setEnabledSystemUIMode(SystemUiMode.immersiveSticky);
    _turn();
    final s = _player.stream;
    _subs.addAll([
      s.position.listen(_moved),
      s.completed.listen((done) => done ? _ended() : null),
      s.tracks.listen((_) => _languages()),
      s.error.listen((e) {
        debugPrint('Video: $e');
        if (!_started && (e.contains('Failed to open') || e.contains('Failed to recognize'))) _fail(show.streams ? 'This source could not be opened.' : 'This video could not be opened.');
      }),
    ]);
    AudioSession.instance.then((a) {
      if (!mounted || _subs.isEmpty) return;
      _subs
        ..add(a.becomingNoisyEventStream.listen((_) => _player.pause()))
        ..add(a.interruptionEventStream.listen((e) => e.begin && e.type != AudioInterruptionType.duck ? _player.pause() : null));
    });
    if (show.streams) Native.wifi(true).catchError((Object _) {});
    _watch = Timer.periodic(const Duration(seconds: 1), (_) => _look());
    _open();
    _wake();
  }

  @override
  void dispose() {
    _attempt++;
    _note = '';
    _keepPlace();
    store.flush();
    _hide?.cancel();
    _watch?.cancel();
    _jumpGone?.cancel();
    for (final s in _subs) {
      s.cancel();
    }
    _player.dispose();
    if (show.streams) {
      Native.torrentStop().catchError((Object _) {});
      Native.wifi(false).catchError((Object _) {});
    }
    SystemChrome.setEnabledSystemUIMode(SystemUiMode.edgeToEdge);
    SystemChrome.setPreferredOrientations(const []);
    super.dispose();
  }

  void _turn() => SystemChrome.setPreferredOrientations(
      _tall ? const [DeviceOrientation.portraitUp] : const [DeviceOrientation.landscapeLeft, DeviceOrientation.landscapeRight]);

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
    bool old() => mine != _attempt || !mounted;
    setState(() {
      _note = show.streams ? 'Looking for sources…' : '';
      _trouble = _facts = '';
      _started = false;
      _last = Duration.zero;
      _opened = DateTime.now();
    });
    try {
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
          setState(() => _note = 'Finding people who share it…');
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
      setState(() {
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
    if (!mounted) return;
    if (hunt && show.hunting && _another() >= 0) return _tryAnother();
    _attempt++;
    _player.stop();
    setState(() {
      _note = '';
      _trouble = text;
      _controls = true;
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
      setState(() => _note = '');
      _wake();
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
    if (!_started || !mounted) return;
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
      _leave();
    }
  }

  /// Closes this page and what lies over it, and never anything below: without the app's own page the screen is black.
  void _leave() {
    final route = ModalRoute.of(context);
    if (route == null || !route.isActive || route.isFirst) return; // it is closing already
    Navigator.of(context)
      ..popUntil((r) => r == route)
      ..pop();
  }

  /// The page is on its way out, and still there for a moment: what the video does now no longer matters.
  void _left() {
    _attempt++;
    _hide?.cancel();
    _watch?.cancel();
    for (final s in _subs) {
      s.cancel();
    }
    _subs.clear();
    _player.pause();
  }

  Future<void> _look() async {
    final waits = !_started && _trouble.isEmpty || _player.state.buffering;
    if (!waits) _dry = DateTime.now();
    if (!mounted || !show.streams) return;
    if (_torrent && _trouble.isEmpty && (waits || _controls)) {
      try {
        final (people, rate) = await Native.torrentFacts();
        final slow = DateTime.now().difference(_dry).inSeconds;
        if (waits && slow > 0 && slow % 15 == 0) await Native.torrentKick();
        if (mounted) setState(() => _facts = '${plural(people, 'peer')}  ·  ${(rate / 1e6).toStringAsFixed(1)} MB/s');
      } on Exception {
        // it was just stopped
      }
    }
    final patience = Duration(seconds: _torrent ? 120 : 45);
    if (mounted && !_started && _trouble.isEmpty && _note == 'Starting…' && DateTime.now().difference(_opened) > patience) {
      _fail('This source sends nothing.');
    }
  }

  // ---- subtitles and sound
  Future<void> _findSubtitles(int mine) async {
    final found = await net.subtitles(addons.all, show.page!.kind, show.ident);
    if (!mounted || mine != _attempt) return;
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
      if (mounted && mine == _attempt) await _player.setSubtitleTrack(SubtitleTrack.data(text, title: lang, language: lang));
    } on Exception catch (e) {
      if (mounted) toast(context, 'These subtitles could not be loaded. $e');
    }
  }

  static String _name(String id, String? title, String? lang) =>
      [language(lang), title ?? ''].where((x) => x.isNotEmpty).toSet().join('  ·  ').ifEmpty('Track $id');

  Future<void> _subtitles() async {
    final now = _player.state.track.subtitle;
    final own = _player.state.tracks.subtitle.where((t) => t.id != 'auto' && t.id != 'no').toList();
    final first = store.get('sub_lang', '');
    final online = [..._online]..sort((a, b) {
        final x = language(a.$1), y = language(b.$1);
        return x == y ? 0 : x == first ? -1 : y == first ? 1 : x.compareTo(y);
      });
    final counts = <String, int>{};
    final what = await pickFrom<Object>(context, 'Subtitles', [
      ('off', 'Off'),
      for (final t in own) (t, _name(t.id, t.title, t.language)),
      ('file', 'From a file…'),
      ('early', 'Show them half a second earlier'),
      ('late', 'Show them half a second later'),
      for (final s in online) (s, '${language(s.$1)} ${counts.update(s.$1, (n) => n + 1, ifAbsent: () => 1)}  ·  from an add-on'),
    ], now: now.id == 'no' ? 'off' : own.where((t) => t.id == now.id).firstOrNull);
    if (what == null || !mounted) return;
    _chosen = _attempt;
    switch (what) {
      case 'off':
        await _player.setSubtitleTrack(SubtitleTrack.no());
      case 'file':
        try {
          final data = await Native.pick();
          if (data != null) await _player.setSubtitleTrack(SubtitleTrack.data(subtitleText(data), title: 'From a file'));
        } on PlatformException catch (e) {
          if (mounted) toast(context, e.message ?? 'That file could not be read');
        }
      case 'early' || 'late':
        _subDelay += what == 'late' ? .5 : -.5;
        await _set('sub-delay', '$_subDelay');
        if (mounted) toast(context, 'Subtitles ${_subDelay == 0 ? 'on time' : '${_subDelay.abs()} s ${_subDelay > 0 ? 'later' : 'earlier'}'}');
      case final SubtitleTrack t:
        await _player.setSubtitleTrack(t);
      case (final String lang, final String url):
        await _take(url, language(lang));
    }
  }

  Future<void> _audio() async {
    final own = _player.state.tracks.audio.where((t) => t.id != 'auto' && t.id != 'no').toList();
    final now = _player.state.track.audio.id;
    final t = await pickFrom(context, 'Sound', [for (final t in own) (t, _name(t.id, t.title, t.language))],
        now: own.where((t) => t.id == now).firstOrNull);
    if (t != null) await _player.setAudioTrack(t);
  }

  Future<void> _more() async {
    final what = await pickFrom(context, 'Picture', [
      ('speed', 'Speed: $_speed×'),
      ('fill', _fill ? 'Show the whole picture' : 'Fill the screen'),
      ('turn', _tall ? 'Turn to landscape' : 'Turn to portrait'),
      ('lock', 'Lock the screen against touches'),
    ]);
    if (what == null || !mounted) return;
    switch (what) {
      case 'speed':
        final v = await pickFrom(context, 'Speed', [for (final x in const [.5, .75, 1.0, 1.25, 1.5, 1.75, 2.0]) (x, '$x×')], now: _speed);
        if (v == null) return;
        _speed = v;
        await _player.setRate(v);
      case 'fill':
        setState(() => _fill = !_fill);
      case 'turn':
        _tall = !_tall;
        _turn();
      case 'lock':
        setState(() {
          _locked = true;
          _controls = false;
        });
    }
  }

  Future<void> _episodes() async {
    final n = await pickFrom<int>(context, show.streams ? show.page!.name : 'Videos', [
      for (var i = 0; i < show.count; i++) (i, show.streams ? show.page!.episodes[i].label : show.videos[i].label),
    ], now: show.index);
    if (n != null && n != show.index) _go(n);
  }

  Future<void> _choose() async {
    final n = await pickFrom<int>(context, 'Sources', [
      for (final (i, s) in (show.sources ?? const <Source>[]).indexed)
        if (s.plays) (i, '${s.size == 'Other' ? '' : '${s.size}  ·  '}${s.head}${s.seeders >= 0 ? '  ·  👤 ${s.seeders}' : ''}\n${s.about.split('\n').first}'),
    ], now: show.source);
    if (n != null) _use(n);
  }

  // ---- touch
  void _wake() {
    _hide?.cancel();
    if (!_controls) setState(() => _controls = true);
    _hide = Timer(const Duration(seconds: 4), () {
      if (mounted && _player.state.playing && _trouble.isEmpty) setState(() => _controls = false);
    });
  }

  void _skip(int seconds) {
    final to = _player.state.position + Duration(seconds: seconds), end = _player.state.duration;
    _player.seek(to < Duration.zero ? Duration.zero : end > Duration.zero && to > end ? end : to);
    _jumpGone?.cancel();
    setState(() => _jump = seconds > 0 ? '+$seconds s' : '$seconds s');
    _jumpGone = Timer(const Duration(milliseconds: 700), () => mounted ? setState(() => _jump = '') : null);
  }

  @override
  Widget build(BuildContext context) => PopScope(onPopInvokedWithResult: (gone, _) => gone ? _left() : null, child: _screen(context));

  Widget _screen(BuildContext context) {
    final size = store.get('sub_size', 100) / 100;
    return Theme(
      data: Neon.black.theme(Brightness.dark),
      child: Scaffold(
        backgroundColor: Colors.black,
        body: Stack(fit: StackFit.expand, children: [
          Video(
            controller: _video,
            controls: NoVideoControls,
            fit: _fill ? BoxFit.cover : BoxFit.contain,
            fill: Colors.black,
            subtitleViewConfiguration: SubtitleViewConfiguration(
              padding: EdgeInsets.fromLTRB(24, 0, 24, _controls ? 90 : 24),
              style: TextStyle(
                  fontSize: 38 * size, height: 1.3, color: Colors.white, fontWeight: FontWeight.w500,
                  shadows: const [Shadow(blurRadius: 3), Shadow(blurRadius: 6), Shadow(offset: Offset(1, 1), blurRadius: 2)]),
            ),
          ),
          GestureDetector(
            behavior: HitTestBehavior.opaque,
            onTap: () {
              if (_locked) return _wake();
              if (_controls && _trouble.isEmpty && _note.isEmpty) {
                setState(() => _controls = false);
              } else {
                _wake();
              }
            },
            onDoubleTapDown: (d) {
              if (_locked || !_started) return;
              _skip(d.localPosition.dx < context.size!.width / 2 ? -10 : 10);
            },
            onDoubleTap: () {},
          ),
          if (_jump.isNotEmpty)
            IgnorePointer(child: Center(child: Text(_jump, style: const TextStyle(fontSize: 30, color: Colors.white, shadows: [Shadow(blurRadius: 8)])))),
          if (_controls && _locked)
            Align(
              alignment: Alignment.centerLeft,
              child: Padding(
                padding: const EdgeInsets.all(32),
                child: IconButton.filled(
                    tooltip: 'Unlock', iconSize: 32, icon: const Icon(Icons.lock_open),
                    onPressed: () {
                      setState(() => _locked = false);
                      _wake();
                    }),
              ),
            ),
          if (_controls && !_locked) ..._panels(context),
          if (_note.isNotEmpty || _trouble.isNotEmpty) _status(context) else _waiting(),
        ]),
      ),
    );
  }

  Widget _waiting() => IgnorePointer(
        child: StreamBuilder(
          stream: _player.stream.buffering,
          builder: (_, s) => !(s.data ?? false) || !_started
              ? const SizedBox()
              : Center(
                  child: Column(mainAxisSize: MainAxisSize.min, spacing: 90, children: [
                    const SizedBox(),
                    Row(mainAxisSize: MainAxisSize.min, spacing: 12, children: [
                      const SizedBox.square(dimension: 22, child: CircularProgressIndicator(strokeWidth: 3)),
                      if (_torrent) Text(_facts, style: const TextStyle(shadows: [Shadow(blurRadius: 6)])),
                    ]),
                  ]),
                ),
        ),
      );

  Widget _status(BuildContext context) => Center(
        child: ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: 460),
          child: Column(mainAxisSize: MainAxisSize.min, spacing: 14, children: [
            if (_trouble.isEmpty) const CircularProgressIndicator() else const Icon(Icons.error_outline, size: 40),
            Text(_trouble.isEmpty ? _note : _trouble, textAlign: TextAlign.center),
            if (_trouble.isEmpty && _torrent && _facts.isNotEmpty) Text(_facts, style: TextStyle(color: Neon.black.muted)),
            Wrap(spacing: 12, runSpacing: 8, alignment: WrapAlignment.center, children: [
              if (_trouble.isNotEmpty) OutlinedButton(onPressed: () => _open(from: _from), child: const Text('Try again')),
              if (_another() >= 0) FilledButton(onPressed: _tryAnother, child: const Text('Try another source')),
            ]),
          ]),
        ),
      );

  List<Widget> _panels(BuildContext context) {
    Widget shade(Alignment at, Widget child) => Align(
          alignment: at,
          child: DecoratedBox(
            decoration: BoxDecoration(
                gradient: LinearGradient(
                    begin: at, end: at == Alignment.topCenter ? Alignment.bottomCenter : Alignment.topCenter,
                    colors: const [Color(0xcc000000), Color(0x00000000)])),
            child: SafeArea(top: at == Alignment.topCenter, bottom: at == Alignment.bottomCenter, child: Padding(padding: const EdgeInsets.all(8), child: child)),
          ),
        );
    IconButton tool(String tip, IconData icon, VoidCallback what) => IconButton(
        tooltip: tip,
        icon: Icon(icon),
        onPressed: () {
          _wake();
          what();
        });
    final source = show.sources != null && show.source >= 0 ? show.sources![show.source] : null;
    return [
      shade(
        Alignment.topCenter,
        Row(children: [
          IconButton(tooltip: 'Back', icon: const Icon(Icons.arrow_back), onPressed: _leave),
          Expanded(
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, mainAxisSize: MainAxisSize.min, children: [
              Text(show.title, maxLines: 1, overflow: TextOverflow.ellipsis, style: Theme.of(context).textTheme.titleMedium?.copyWith(color: Colors.white)),
              if (source != null)
                Text([source.addon, if (source.size != 'Other') source.size, if (_torrent && _facts.isNotEmpty) _facts].join('  ·  '),
                    maxLines: 1, overflow: TextOverflow.ellipsis, style: TextStyle(fontSize: 12, color: Neon.black.muted)),
            ]),
          ),
          if (show.count > 1) tool(show.streams ? 'Episodes' : 'Videos', Icons.playlist_play, _episodes),
          if (show.streams && show.sources != null) tool('Sources', Icons.swap_horiz, _choose),
          tool('Sound', Icons.audiotrack, _audio),
          tool('Subtitles', Icons.subtitles_outlined, _subtitles),
          tool('Picture', Icons.more_vert, _more),
        ]),
      ),
      if (_note.isEmpty && _trouble.isEmpty)
        Center(
          child: Row(mainAxisSize: MainAxisSize.min, spacing: 28, children: [
            if (show.count > 1)
              IconButton(tooltip: 'Previous', iconSize: 36, icon: const Icon(Icons.skip_previous), onPressed: show.index > 0 ? () => _go(show.index - 1) : null),
            StreamBuilder(
              stream: _player.stream.playing,
              initialData: _player.state.playing,
              builder: (_, s) => IconButton.filled(
                  tooltip: s.data! ? 'Pause' : 'Play', iconSize: 48, icon: Icon(s.data! ? Icons.pause : Icons.play_arrow),
                  onPressed: () {
                    _player.playOrPause();
                    _wake();
                  }),
            ),
            if (show.count > 1)
              IconButton(
                  tooltip: 'Next', iconSize: 36, icon: const Icon(Icons.skip_next), onPressed: show.index + 1 < show.count ? () => _go(show.index + 1) : null),
          ]),
        ),
      if (_started && _trouble.isEmpty)
        shade(
          Alignment.bottomCenter,
          Padding(
            padding: const EdgeInsets.fromLTRB(16, 0, 16, 8),
            child: StreamBuilder(
              stream: _player.stream.position,
              builder: (_, _) => SeekBar(_player.state.position, _player.state.duration, (to) {
                _player.seek(to);
                _wake();
              }, onTouch: _wake),
            ),
          ),
        ),
    ];
  }
}

extension on String {
  String ifEmpty(String other) => isEmpty ? other : this;
}
