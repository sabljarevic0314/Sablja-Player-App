/// What every screen shares: colours, settings, the installed add-ons, pictures, and small pieces.
library;

import 'dart:async';
import 'dart:io';
import 'dart:ui' show FlutterView;

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import 'addons.dart';
import 'music.dart';
import 'native.dart';
import 'store.dart';

const appVersion = '1.0.3';

late final Store store;
late final Music music;
final addons = AddonList();
late final Posters posters;
final appNavigator = GlobalKey<NavigatorState>();

bool isPhone(FlutterView view) => view.physicalSize.shortestSide / view.devicePixelRatio < 600;

/// The app itself stands upright on a phone; only videos lie sideways. A tablet turns as it likes.
void turnBack() => SystemChrome.setPreferredOrientations(
    WidgetsBinding.instance.platformDispatcher.views.every(isPhone) ? const [DeviceOrientation.portraitUp] : const []);

/// Neon signs at night, or the same two inks printed on white.
class Neon {
  const Neon(this.bg, this.surface, this.card, this.line, this.text, this.muted, this.accent, this.accent2, this.onAccent);
  final Color bg, surface, card, line, text, muted, accent, accent2, onAccent;
  static const black = Neon(Color(0xff050408), Color(0xff0b0912), Color(0xff14101f), Color(0xff33284d), Color(0xfff5f0ff), Color(0xffa096bb),
      Color(0xffff2e97), Color(0xff1ce8ff), Color(0xff1a0010));
  static const white = Neon(Color(0xfff8f4fb), Color(0xffffffff), Color(0xffffffff), Color(0xffdccfe6), Color(0xff1c1326), Color(0xff675a76),
      Color(0xffcf006d), Color(0xff007891), Color(0xffffffff));

  ThemeData theme(Brightness b) {
    final scheme = ColorScheme.fromSeed(seedColor: accent, brightness: b).copyWith(
        primary: accent, onPrimary: onAccent, secondary: accent2, onSecondary: onAccent, surface: bg, onSurface: text, onSurfaceVariant: muted,
        outline: line, outlineVariant: line, surfaceContainer: surface, surfaceContainerLow: surface, surfaceContainerHigh: card,
        surfaceContainerHighest: card, secondaryContainer: Color.alphaBlend(accent.withValues(alpha: .22), bg), onSecondaryContainer: text,
        primaryContainer: Color.alphaBlend(accent.withValues(alpha: .22), bg), onPrimaryContainer: text);
    return ThemeData(
      colorScheme: scheme, scaffoldBackgroundColor: bg, dividerColor: line,
      appBarTheme: AppBarTheme(backgroundColor: bg, surfaceTintColor: Colors.transparent),
      navigationBarTheme: NavigationBarThemeData(backgroundColor: surface, height: 64),
      snackBarTheme: SnackBarThemeData(
          behavior: SnackBarBehavior.floating, backgroundColor: card, contentTextStyle: TextStyle(color: text)),
    );
  }
}

class AddonList extends ChangeNotifier {
  List<Addon> all = [];
  List<String> unreachable = [];
  bool loaded = false;

  List<String> get urls => [for (final u in store.get<List>('addon_urls', const [])) '$u'];

  Future<void> load() async {
    final found = await Future.wait([
      for (final u in urls) Addon.load(u).then<Addon?>((a) => a).catchError((_) => null, test: (e) => e is AddonError),
    ]);
    all = [for (final a in found) ?a];
    unreachable = [for (final (i, u) in urls.indexed) if (i < found.length && found[i] == null) u];
    loaded = true;
    notifyListeners();
  }

  Future<String> install(String url) async {
    final a = await Addon.load(url);
    final old = {for (final x in all) if (x.id == a.id && Uri.parse(x.url).host == Uri.parse(a.url).host) x.url};
    all = [...all.where((x) => !old.contains(x.url)), a];
    store.set('addon_urls', [...urls.where((u) => !old.contains(u) && u != a.url), a.url]);
    loaded = true;
    notifyListeners();
    return a.name;
  }

  void remove(String url) {
    all = [...all.where((a) => a.url != url)];
    unreachable = [...unreachable.where((u) => u != url)];
    store.set('addon_urls', [...urls.where((u) => u != url)]);
    notifyListeners();
  }
}

/// The player library's small helper files, left behind when the phone ended the app while it played.
Future<void> sweep(List<Directory> places) async {
  final own = RegExp(r'^([0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}|com\.alexmercerind\.media_kit\..*)$');
  for (final place in places) {
    try {
      await for (final f in place.list()) {
        if (f is File && own.hasMatch(f.uri.pathSegments.last)) await f.delete();
      }
    } on FileSystemException {
      // next time
    }
  }
}

/// Posters, kept on the phone so that they are fetched once: 40 MB at most.
class Posters {
  Posters(this._dir) {
    unawaited(_tidy());
  }
  final Directory _dir;
  final _coming = <String, Future<File?>>{};
  static const _most = 40 * 1024 * 1024;
  int _fresh = 0;

  static String _name(String url) {
    var h = 0xcbf29ce484222325;
    for (final c in url.codeUnits) {
      h = (h ^ c) * 0x100000001b3;
    }
    return h.toUnsigned(64).toRadixString(16);
  }

  Future<File?> get(String url) => _coming[url] ??= () async {
        final f = File('${_dir.path}/${_name(url)}');
        try {
          if (await f.exists()) return f;
          final data = await fetchBytes(url);
          await _dir.create(recursive: true);
          final part = await File('${f.path}.part').writeAsBytes(data);
          final kept = await part.rename(f.path);
          if (++_fresh % 200 == 0) unawaited(_tidy());
          return kept;
        } on Exception {
          unawaited(Future(() => _coming.remove(url))); // tried again when it is next on the screen
          return null;
        }
      }();

  Future<int> size() async {
    var sum = 0;
    try {
      if (await _dir.exists()) {
        await for (final f in _dir.list()) {
          if (f is File) sum += await f.length();
        }
      }
    } on FileSystemException {
      // one went away meanwhile
    }
    return sum;
  }

  Future<void> clear() async {
    _coming.clear();
    try {
      if (await _dir.exists()) await _dir.delete(recursive: true);
    } on FileSystemException {
      // the rest goes next time
    }
  }

  Future<void> _tidy() async {
    try {
      if (!await _dir.exists()) return;
      final all = [await for (final f in _dir.list()) if (f is File) (f, await f.lastModified())]..sort((a, b) => b.$2.compareTo(a.$2));
      var room = _most;
      for (final (f, at) in all) {
        final half = f.path.endsWith('.part') && DateTime.now().difference(at) > const Duration(minutes: 5);
        if (half || (room -= await f.length()) < 0) {
          await f.delete();
          _coming.clear();
        }
      }
    } on FileSystemException {
      // next time
    }
  }
}

class Poster extends StatelessWidget {
  const Poster(this.url, {super.key, this.icon = Icons.movie_outlined, this.width = 300});
  final String? url;
  final IconData icon;
  final int width;

  @override
  Widget build(BuildContext context) {
    final c = Theme.of(context).colorScheme;
    final none = ColoredBox(color: c.surfaceContainerHigh, child: Center(child: Icon(icon, color: c.outline, size: 34)));
    if (url == null || url!.isEmpty) return none;
    return FutureBuilder(
      key: ValueKey(url),
      future: posters.get(url!),
      builder: (_, s) => s.data == null
          ? none
          : Image.file(s.data!, fit: BoxFit.cover, cacheWidth: width, gaplessPlayback: true, errorBuilder: (_, _, _) => none),
    );
  }
}

/// A picture the phone has itself: an album's cover (art) or a still of a video (still).
class PhonePicture extends StatelessWidget {
  const PhonePicture(this.what, this.id, {super.key, this.size = 160, this.icon = Icons.music_note});
  final String what;
  final Object id; // an album's number, or a video's address
  final int size;
  final IconData icon;
  static final _had = <String, Future<Uint8List?>>{};

  @override
  Widget build(BuildContext context) {
    final c = Theme.of(context).colorScheme;
    final none = ColoredBox(color: c.surfaceContainerHigh, child: Center(child: Icon(icon, color: c.outline)));
    final key = '$what/$id/$size';
    final picture = _had.remove(key) ?? Native.picture(what, id, size).catchError((_) => null);
    _had[key] = picture;
    if (_had.length > 250) _had.remove(_had.keys.first);
    return FutureBuilder(
      key: ValueKey(key),
      future: picture,
      builder: (_, s) => s.data == null
          ? none
          : Image.memory(s.data!, fit: BoxFit.cover, gaplessPlayback: true, errorBuilder: (_, _, _) => none),
    );
  }
}

void toast(BuildContext context, String text) => ScaffoldMessenger.of(context)
  ..hideCurrentSnackBar()
  ..showSnackBar(SnackBar(content: Text(text), duration: const Duration(seconds: 3)));

class Message extends StatelessWidget {
  const Message(this.text, {super.key, this.icon = Icons.info_outline, this.button, this.onPressed});
  final String text;
  final IconData icon;
  final String? button;
  final VoidCallback? onPressed;

  @override
  Widget build(BuildContext context) => Center(
        child: SingleChildScrollView(
          padding: const EdgeInsets.all(32),
          child: Column(mainAxisSize: MainAxisSize.min, spacing: 16, children: [
            Icon(icon, size: 48, color: Theme.of(context).colorScheme.outline),
            Text(text, textAlign: TextAlign.center, style: TextStyle(color: Theme.of(context).colorScheme.onSurfaceVariant)),
            if (button != null) FilledButton(onPressed: onPressed, child: Text(button!)),
          ]),
        ),
      );
}

/// A choice from a list, at the bottom of the screen. Returns its value, or null when nothing was chosen.
Future<T?> pickFrom<T extends Object>(BuildContext context, String title, List<(T, String)> rows, {T? now}) => showModalBottomSheet<T>(
      context: context,
      isScrollControlled: true,
      showDragHandle: true,
      constraints: BoxConstraints(maxHeight: MediaQuery.sizeOf(context).height * .8, maxWidth: 560),
      builder: (context) => SafeArea(
        child: Column(mainAxisSize: MainAxisSize.min, children: [
          Padding(padding: const EdgeInsets.fromLTRB(24, 0, 24, 8), child: Text(title, style: Theme.of(context).textTheme.titleMedium)),
          Flexible(
            child: ListView(shrinkWrap: true, children: [
              for (final (value, text) in rows)
                ListTile(
                    title: Text(text),
                    trailing: value == now ? Icon(Icons.check, color: Theme.of(context).colorScheme.primary) : null,
                    onTap: () => Navigator.pop(context, value)),
            ]),
          ),
        ]),
      ),
    );
