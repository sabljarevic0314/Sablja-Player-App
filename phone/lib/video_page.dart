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

part 'mini_video.dart';
part 'video_session.dart';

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
  const VideoPage(this.video, {super.key});
  final VideoSession video;

  static Future<void> open(BuildContext context, Show show) {
    music.pause();
    openVideo.value?.close();
    return Navigator.of(context, rootNavigator: true).push(route(openVideo.value = VideoSession(show)));
  }

  /// Black at once, before the screen turns, and faded out when it has turned back.
  static Route<void> route(VideoSession video) => PageRouteBuilder<void>(
      transitionDuration: Duration.zero, reverseTransitionDuration: const Duration(milliseconds: 180),
      pageBuilder: (_, _, _) => VideoPage(video), transitionsBuilder: (_, a, _, child) => FadeTransition(opacity: a, child: child));

  @override
  State<VideoPage> createState() => _VideoPageState();
}

class _VideoPageState extends State<VideoPage> {
  late final _v = widget.video;
  Show get show => _v.show;

  bool _controls = true, _locked = false, _tall = false, _fill = false, _looks = false;
  bool _leaving = false, _kept = false, _ran = false;
  Timer? _hide, _jumpGone;
  String _jump = '';

  @override
  void initState() {
    super.initState();
    SystemChrome.setEnabledSystemUIMode(SystemUiMode.immersiveSticky);
    _turn();
    _ran = _v._started;
    _v
      .._over = _leave
      .._say = ((t) => toast(context, t))
      ..addListener(_changed);
    _wake();
  }

  @override
  void dispose() {
    _hide?.cancel();
    _jumpGone?.cancel();
    _v.removeListener(_changed);
    _v
      .._over = null
      .._say = null;
    if (_kept) {
      // after this frame: two pictures of one video would quarrel about keeping the screen on
      WidgetsBinding.instance.addPostFrameCallback((_) => _v._show(false));
    } else if (_v._gone) {
      _v._free();
    } else {
      WidgetsBinding.instance.addPostFrameCallback((_) => _v.close()); // taken away by something else
    }
    if (!_leaving) {
      SystemChrome.setEnabledSystemUIMode(SystemUiMode.edgeToEdge);
      turnBack();
    }
    super.dispose();
  }

  void _changed() {
    if (_v._started && !_ran) _wake();
    setState(() {
      _ran = _v._started;
      if (_v._trouble.isNotEmpty) _controls = true;
    });
  }

  void _turn() => SystemChrome.setPreferredOrientations(
      _tall ? const [DeviceOrientation.portraitUp] : const [DeviceOrientation.landscapeLeft, DeviceOrientation.landscapeRight]);

  /// Closes this page and what lies over it, and never anything below: without the app's own page the screen is black.
  /// The screen turns back first, behind black, so that the page below is never seen sideways.
  /// keep: the video goes on in the small window.
  Future<void> _leave({bool keep = false}) async {
    final route = ModalRoute.of(context);
    if (_leaving || route == null || !route.isActive || route.isFirst) return;
    final nav = Navigator.of(context);
    _leaving = true;
    _kept = keep;
    if (!keep) _v._quit();
    nav.popUntil((r) => r == route);
    setState(() => _controls = false);
    SystemChrome.setEnabledSystemUIMode(SystemUiMode.edgeToEdge);
    turnBack();
    for (var i = 0; i < 16 && mounted && _sideways; i++) {
      await Future<void>.delayed(const Duration(milliseconds: 50));
    }
    if (mounted && route.isActive) nav.pop();
  }

  bool get _sideways {
    final view = View.of(context);
    return isPhone(view) && view.physicalSize.width > view.physicalSize.height;
  }

  /// Size and height of the subtitles, seen as they change.
  Future<void> _subtitleLooks() async {
    setState(() => _looks = true);
    await showDialog<void>(context: context, barrierColor: Colors.transparent, builder: (_) => const SubtitleLooks());
    if (mounted) setState(() => _looks = false);
    if (mounted) _wake();
  }

  static String _name(String id, String? title, String? lang) =>
      [language(lang), title ?? ''].where((x) => x.isNotEmpty).toSet().join('  ·  ').ifEmpty('Track $id');

  Future<void> _subtitles() async {
    final now = _v._player.state.track.subtitle;
    final own = _v._player.state.tracks.subtitle.where((t) => t.id != 'auto' && t.id != 'no').toList();
    final first = store.get('sub_lang', '');
    final online = [..._v._online]..sort((a, b) {
        final x = language(a.$1), y = language(b.$1);
        return x == y ? 0 : x == first ? -1 : y == first ? 1 : x.compareTo(y);
      });
    final counts = <String, int>{};
    final what = await pickFrom<Object>(context, 'Subtitles', [
      ('off', 'Off'),
      ('looks', 'Size and position…'),
      for (final t in own) (t, _name(t.id, t.title, t.language)),
      ('file', 'From a file…'),
      ('early', 'Show them half a second earlier'),
      ('late', 'Show them half a second later'),
      for (final s in online) (s, '${language(s.$1)} ${counts.update(s.$1, (n) => n + 1, ifAbsent: () => 1)}  ·  from an add-on'),
    ], now: now.id == 'no' ? 'off' : own.where((t) => t.id == now.id).firstOrNull);
    if (what == null || !mounted) return;
    if (what == 'looks') return _subtitleLooks();
    _v._chosen = _v._attempt;
    switch (what) {
      case 'off':
        await _v._player.setSubtitleTrack(SubtitleTrack.no());
      case 'file':
        try {
          final data = await Native.pick();
          if (data != null) await _v._player.setSubtitleTrack(SubtitleTrack.data(subtitleText(data), title: 'From a file'));
        } on PlatformException catch (e) {
          if (mounted) toast(context, e.message ?? 'That file could not be read');
        }
      case 'early' || 'late':
        _v._subDelay += what == 'late' ? .5 : -.5;
        await _v._set('sub-delay', '$_v._subDelay');
        if (mounted) toast(context, 'Subtitles ${_v._subDelay == 0 ? 'on time' : '${_v._subDelay.abs()} s ${_v._subDelay > 0 ? 'later' : 'earlier'}'}');
      case final SubtitleTrack t:
        await _v._player.setSubtitleTrack(t);
      case (final String lang, final String url):
        await _v._take(url, language(lang));
    }
  }

  Future<void> _audio() async {
    final own = _v._player.state.tracks.audio.where((t) => t.id != 'auto' && t.id != 'no').toList();
    final now = _v._player.state.track.audio.id;
    final t = await pickFrom(context, 'Sound', [for (final t in own) (t, _name(t.id, t.title, t.language))],
        now: own.where((t) => t.id == now).firstOrNull);
    if (t != null) await _v._player.setAudioTrack(t);
  }

  Future<void> _more() async {
    final what = await pickFrom(context, 'Picture', [
      ('speed', 'Speed: $_v._speed×'),
      ('fill', _fill ? 'Show the whole picture' : 'Fill the screen'),
      ('turn', _tall ? 'Turn to landscape' : 'Turn to portrait'),
      ('lock', 'Lock the screen against touches'),
    ]);
    if (what == null || !mounted) return;
    switch (what) {
      case 'speed':
        final v = await pickFrom(context, 'Speed', [for (final x in const [.5, .75, 1.0, 1.25, 1.5, 1.75, 2.0]) (x, '$x×')], now: _v._speed);
        if (v == null) return;
        _v._speed = v;
        await _v._player.setRate(v);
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
    if (n != null && n != show.index) _v._go(n);
  }

  Future<void> _choose() async {
    final n = await pickFrom<int>(context, 'Sources', [
      for (final (i, s) in (show.sources ?? const <Source>[]).indexed)
        if (s.plays) (i, '${s.size == 'Other' ? '' : '${s.size}  ·  '}${s.head}${s.seeders >= 0 ? '  ·  👤 ${s.seeders}' : ''}\n${s.about.split('\n').first}'),
    ], now: show.source);
    if (n != null) _v._use(n);
  }

  // ---- touch
  void _wake() {
    _hide?.cancel();
    if (!_controls) setState(() => _controls = true);
    _hide = Timer(const Duration(seconds: 4), () {
      if (mounted && _v._player.state.playing && _v._trouble.isEmpty) setState(() => _controls = false);
    });
  }

  void _skip(int seconds) {
    final to = _v._player.state.position + Duration(seconds: seconds), end = _v._player.state.duration;
    _v._player.seek(to < Duration.zero ? Duration.zero : end > Duration.zero && to > end ? end : to);
    _jumpGone?.cancel();
    setState(() => _jump = seconds > 0 ? '+$seconds s' : '$seconds s');
    _jumpGone = Timer(const Duration(milliseconds: 700), () => mounted ? setState(() => _jump = '') : null);
  }

  @override
  Widget build(BuildContext context) => PopScope(canPop: false, onPopInvokedWithResult: (gone, _) => gone ? null : _leave(), child: _screen(context));

  Widget _screen(BuildContext context) {
    if (_leaving && !_kept) return const Scaffold(backgroundColor: Colors.black);
    return Theme(
      data: Neon.black.theme(Brightness.dark),
      child: Scaffold(
        backgroundColor: Colors.black,
        body: Stack(fit: StackFit.expand, children: [
          Video(
            controller: _v._video,
            controls: NoVideoControls,
            fit: _fill ? BoxFit.cover : BoxFit.contain,
            fill: Colors.black,
            subtitleViewConfiguration: const SubtitleViewConfiguration(visible: false), // it would keep the height it had at first
          ),
          Subtitles(_v, raised: _controls && !_locked && !_looks, sample: _looks),
          GestureDetector(
            behavior: HitTestBehavior.opaque,
            onTap: () {
              if (_locked) return _wake();
              if (_controls && _v._trouble.isEmpty && _v._note.isEmpty) {
                setState(() => _controls = false);
              } else {
                _wake();
              }
            },
            onDoubleTapDown: (d) {
              if (_locked || !_v._started) return;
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
          if (_controls && !_locked && !_looks) ..._panels(context),
          if (_v._note.isNotEmpty || _v._trouble.isNotEmpty) _status(context) else _waiting(),
        ]),
      ),
    );
  }

  Widget _waiting() => IgnorePointer(
        child: StreamBuilder(
          stream: _v._player.stream.buffering,
          builder: (_, s) => !(s.data ?? false) || !_v._started
              ? const SizedBox()
              : Center(
                  child: Column(mainAxisSize: MainAxisSize.min, spacing: 90, children: [
                    const SizedBox(),
                    Row(mainAxisSize: MainAxisSize.min, spacing: 12, children: [
                      const SizedBox.square(dimension: 22, child: CircularProgressIndicator(strokeWidth: 3)),
                      if (_v._torrent) Text(_v._facts, style: const TextStyle(shadows: [Shadow(blurRadius: 6)])),
                    ]),
                  ]),
                ),
        ),
      );

  Widget _status(BuildContext context) => Center(
        child: ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: 460),
          child: Column(mainAxisSize: MainAxisSize.min, spacing: 14, children: [
            if (_v._trouble.isEmpty) const CircularProgressIndicator() else const Icon(Icons.error_outline, size: 40),
            Text(_v._trouble.isEmpty ? _v._note : _v._trouble, textAlign: TextAlign.center),
            if (_v._trouble.isEmpty && _v._torrent && _v._facts.isNotEmpty) Text(_v._facts, style: TextStyle(color: Neon.black.muted)),
            Wrap(spacing: 12, runSpacing: 8, alignment: WrapAlignment.center, children: [
              if (_v._trouble.isNotEmpty) OutlinedButton(onPressed: () => _v._open(from: _v._from), child: const Text('Try again')),
              if (_v._another() >= 0) FilledButton(onPressed: _v._tryAnother, child: const Text('Try another source')),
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
                Text([source.addon, if (source.size != 'Other') source.size, if (_v._torrent && _v._facts.isNotEmpty) _v._facts].join('  ·  '),
                    maxLines: 1, overflow: TextOverflow.ellipsis, style: TextStyle(fontSize: 12, color: Neon.black.muted)),
            ]),
          ),
          tool('Small window', Icons.picture_in_picture_alt, () => _leave(keep: true)),
          if (show.count > 1) tool(show.streams ? 'Episodes' : 'Videos', Icons.playlist_play, _episodes),
          if (show.streams && show.sources != null) tool('Sources', Icons.swap_horiz, _choose),
          tool('Sound', Icons.audiotrack, _audio),
          tool('Subtitles', Icons.subtitles_outlined, _subtitles),
          tool('Picture', Icons.more_vert, _more),
        ]),
      ),
      if (_v._note.isEmpty && _v._trouble.isEmpty)
        Center(
          child: Row(mainAxisSize: MainAxisSize.min, spacing: 28, children: [
            if (show.count > 1)
              IconButton(tooltip: 'Previous', iconSize: 36, icon: const Icon(Icons.skip_previous), onPressed: show.index > 0 ? () => _v._go(show.index - 1) : null),
            StreamBuilder(
              stream: _v._player.stream.playing,
              initialData: _v._player.state.playing,
              builder: (_, s) => IconButton.filled(
                  tooltip: s.data! ? 'Pause' : 'Play', iconSize: 48, icon: Icon(s.data! ? Icons.pause : Icons.play_arrow),
                  onPressed: () {
                    _v._player.playOrPause();
                    _wake();
                  }),
            ),
            if (show.count > 1)
              IconButton(
                  tooltip: 'Next', iconSize: 36, icon: const Icon(Icons.skip_next), onPressed: show.index + 1 < show.count ? () => _v._go(show.index + 1) : null),
          ]),
        ),
      if (_v._started && _v._trouble.isEmpty)
        shade(
          Alignment.bottomCenter,
          Padding(
            padding: const EdgeInsets.fromLTRB(16, 0, 16, 8),
            child: StreamBuilder(
              stream: _v._player.stream.position,
              builder: (_, _) => SeekBar(_v._player.state.position, _v._player.state.duration, (to) {
                _v._player.seek(to);
                _wake();
              }, onTouch: _wake),
            ),
          ),
        ),
    ];
  }
}

/// What is said, at the bottom of the picture, and above the bar while that is shown.
class Subtitles extends StatelessWidget {
  const Subtitles(this.video, {super.key, this.raised = false, this.sample = false});
  final VideoSession video;
  final bool raised, sample;

  @override
  Widget build(BuildContext context) => IgnorePointer(
        child: ListenableBuilder(
          listenable: store,
          builder: (context, _) => StreamBuilder(
            stream: video._player.stream.subtitle,
            builder: (context, _) {
              var text = [for (final l in video._player.state.subtitle) if (l.trim().isNotEmpty) l.trim()].join('\n');
              if (text.isEmpty && sample) text = 'This is how subtitles look';
              final screen = MediaQuery.sizeOf(context);
              final up = screen.height * store.get('sub_up', 3) / 100;
              return Container(
                alignment: Alignment.bottomCenter,
                padding: EdgeInsets.fromLTRB(24, 0, 24, raised && up < 68 ? 68 : up),
                child: Text(text,
                    textAlign: TextAlign.center,
                    textScaler: TextScaler.noScaling,
                    style: TextStyle(
                        fontSize: screen.shortestSide * .05 * store.get('sub_size', 100) / 100, height: 1.25, color: Colors.white, fontWeight: FontWeight.w500,
                        shadows: const [Shadow(blurRadius: 3), Shadow(blurRadius: 6), Shadow(offset: Offset(1, 1), blurRadius: 2)])),
              );
            },
          ),
        ),
      );
}

/// At the top of the screen, so that the subtitles below it show what changes.
class SubtitleLooks extends StatelessWidget {
  const SubtitleLooks({super.key});

  @override
  Widget build(BuildContext context) => Dialog(
        alignment: Alignment.topCenter,
        insetPadding: const EdgeInsets.all(12),
        child: ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: 460),
          child: Padding(
            padding: const EdgeInsets.fromLTRB(16, 4, 4, 4),
            child: ListenableBuilder(
              listenable: store,
              builder: (context, _) {
                Widget row(String name, String key, int usual, int least, int most, int step) {
                  final now = store.get(key, usual).clamp(least, most);
                  return Row(children: [
                    SizedBox(width: 92, child: Text('$name $now%')),
                    IconButton(tooltip: '$name: less', icon: const Icon(Icons.remove), onPressed: now > least ? () => store.set(key, (now - step).clamp(least, most)) : null),
                    Expanded(
                      child: SizedBox(
                        height: 48,
                        child: Slider(
                            min: least.toDouble(), max: most.toDouble(), divisions: (most - least) ~/ step, value: now.toDouble(), onChanged: (v) => store.set(key, v.round())),
                      ),
                    ),
                    IconButton(tooltip: '$name: more', icon: const Icon(Icons.add), onPressed: now < most ? () => store.set(key, (now + step).clamp(least, most)) : null),
                  ]);
                }

                return Column(mainAxisSize: MainAxisSize.min, children: [
                  Row(children: [
                    Expanded(child: Text('Subtitles', style: Theme.of(context).textTheme.titleMedium)),
                    TextButton(
                        onPressed: () => store
                          ..set('sub_size', 100)
                          ..set('sub_up', 3),
                        child: const Text('Usual')),
                    IconButton(tooltip: 'Close', icon: const Icon(Icons.close), onPressed: () => Navigator.pop(context)),
                  ]),
                  row('Size', 'sub_size', 100, 50, 250, 10),
                  row('Height', 'sub_up', 3, 0, 60, 1),
                ]);
              },
            ),
          ),
        ),
      );
}

extension on String {
  String ifEmpty(String other) => isEmpty ? other : this;
}
