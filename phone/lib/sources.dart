/// The sources add-ons give for a film or episode: what they are, which is best, and which file of a torrent is meant.
library;

import 'addons.dart';
import 'titles.dart';

const sizes = ['4K', '1080p', '720p', 'SD', 'Other'];
const seederChoices = [0, 2, 5, 10, 25, 50, 100];

final _lines = RegExp(r'(?<![a-z0-9])(2160|1440|1080|720|576|480|360)[pi](?![a-z0-9])', caseSensitive: false);
final _uhd = RegExp(r'(?<![a-z0-9])(4k|uhd)(?![a-z0-9])', caseSensitive: false);
final _fhd = RegExp(r'(?<![a-z0-9])(fhd|full ?hd)(?![a-z0-9])', caseSensitive: false);
final _seeders = RegExp(r'(?:👤|\bseed(?:er)?s?\s*:)\s*(\d+)', caseSensitive: false, unicode: true);
final _hash = RegExp(r'^([a-fA-F0-9]{40}|[a-zA-Z2-7]{32})$');

class Source {
  Source(this.addon, this.json);
  final String addon;
  final Json json;

  Map get _hints => json['behaviorHints'] is Map ? json['behaviorHints'] as Map : const {};
  String get fileName => '${_hints['filename'] ?? ''}';
  String get head => '${json['name'] ?? addon}'.replaceAll(RegExp(r'\s+'), ' ').trim();
  String get about => '${json['title'] ?? json['description'] ?? fileName}'.trim();

  /// One of [sizes]. A stated number of lines counts for more than words like "4K remaster".
  late final String size = () {
    final text = [json['name'], json['title'], json['description'], fileName].map((x) => '${x ?? ''}').join(' ');
    final m = _lines.firstMatch(text);
    if (m != null) {
      final n = int.parse(m.group(1)!);
      return n > 1440 ? '4K' : n >= 1080 ? '1080p' : n == 720 ? '720p' : 'SD';
    }
    return _uhd.hasMatch(text) ? '4K' : _fhd.hasMatch(text) ? '1080p' : 'Other';
  }();

  /// How many share the torrent, as add-ons write it ("👤 158"); -1 when not told.
  late final int seeders = int.tryParse(_seeders.firstMatch('${json['title'] ?? ''} ${json['description'] ?? ''}')?.group(1) ?? '') ?? -1;

  /// Do enough people share it? One that does not tell, such as a direct link, always passes.
  bool shared(int least) => seeders < 0 || seeders >= least;

  String? get direct {
    try {
      return json['url'] is String ? webAddress(json['url'] as String).toString() : null;
    } on AddonError {
      return null;
    }
  }

  String? get _magnet {
    for (final k in ['externalUrl', 'url']) {
      if ('${json[k] ?? ''}'.toLowerCase().startsWith('magnet:')) return '${json[k]}';
    }
    return null;
  }

  /// What two entries have in common when they lead to the same torrent; null for no torrent.
  String? get torrentKey {
    final hash = '${json['infoHash'] ?? ''}'.trim();
    if (_hash.hasMatch(hash)) return hash.toLowerCase();
    final m = RegExp(r'urn:btih:([a-zA-Z0-9]+)', caseSensitive: false).firstMatch(_magnet ?? '');
    return m != null && _hash.hasMatch(m.group(1)!) ? m.group(1)!.toLowerCase() : null;
  }

  String get magnet {
    if (_magnet != null) return _magnet!;
    final out = StringBuffer('magnet:?xt=urn:btih:$torrentKey');
    for (final s in json['sources'] is List ? json['sources'] as List : const []) {
      if ('$s'.startsWith(RegExp('tracker:(udp|https?)://'))) out.write('&tr=${Uri.encodeComponent('$s'.substring('tracker:'.length))}');
    }
    return out.toString();
  }

  bool get plays => direct != null || torrentKey != null;

  /// A web page to open in the browser: some add-ons only point to a site or a YouTube video.
  String? get page {
    final yt = '${json['ytId'] ?? ''}';
    if (RegExp(r'^[\w-]+$').hasMatch(yt)) return 'https://www.youtube.com/watch?v=$yt';
    try {
      return json['externalUrl'] is String ? webAddress(json['externalUrl'] as String).toString() : null;
    } on AddonError {
      return null;
    }
  }

  String get same => (torrentKey ?? json['url'] ?? json['externalUrl'] ?? '').toString().toLowerCase();

  /// What the stream's server wants to be sent along (many refuse a player without the right Referer).
  Map<String, String> get headers {
    final proxy = _hints['proxyHeaders'];
    final wanted = proxy is Map ? proxy['request'] : null;
    return {
      if (wanted is Map)
        for (final e in wanted.entries)
          if (!'${e.key}${e.value}'.contains(RegExp('[\r\n\u0000]')) &&
              !'${e.key}'.contains(':') &&
              !['', 'host', 'range', 'content-length'].contains('${e.key}'.trim().toLowerCase()))
            '${e.key}'.trim(): '${e.value}'.trim(),
    };
  }
}

/// Which source plays without asking: the wanted size with the most seeders, a direct link before a torrent. -1: none.
int choose(List<Source> all, String want, int least) {
  final can = all.where((s) => s.plays).toList();
  if (can.isEmpty) return -1;
  final enough = can.where((s) => s.shared(least)).toList();
  final from = enough.isEmpty ? can : enough;
  final fit = from.where((s) => s.size == want).toList();
  _bySeeders(fit);
  final rows = fit.isEmpty ? from : fit;
  return all.indexOf(rows.firstWhere((s) => s.direct != null, orElse: () => rows.first));
}

void _bySeeders(List<Source> rows) {
  final at = {for (final (n, s) in rows.indexed) s: n};
  rows.sort((a, b) => a.seeders != b.seeders ? b.seeders - a.seeders : at[a]! - at[b]!);
}

/// The best source not tried yet: the wanted size first, then smaller ones, then the rest. -1: none is left.
int nextSource(List<Source> all, Set<int> tried, int now, String want, int least) {
  final known = {for (final n in tried) all[n].same};
  final here = sizes.indexOf(sizes.contains(want) ? want : all[now].size);
  final left = [
    for (final (n, s) in all.indexed) if (!tried.contains(n) && s.plays && s.shared(least) && !known.contains(s.same)) n,
  ];
  if (left.isEmpty) return -1;
  List<int> rank(int n) =>
      [(sizes.indexOf(all[n].size) - here) % sizes.length, all[n].direct == null ? 1 : 0, -all[n].seeders, n];
  left.sort((a, b) {
    final x = rank(a), y = rank(b);
    for (var i = 0; i < x.length; i++) {
      if (x[i] != y[i]) return x[i] - y[i];
    }
    return 0;
  });
  return left.first;
}

class TorrentFile {
  const TorrentFile(this.index, this.path, this.size);
  final int index, size;
  final String path;
  static final _video = RegExp(r'\.(mkv|mp4|avi|mov|webm|wmv|mpe?g|m2?ts|flv|m4v|ogv|3gp)$', caseSensitive: false);
  bool get video => _video.hasMatch(path);
}

/// Which file is meant: the one the add-on names, the one with this episode's number, else the largest.
TorrentFile? fileOf(Source source, List<TorrentFile> files, int? season, int? episode) {
  final videos = files.where((f) => f.video).toList()..sort((a, b) => b.size - a.size);
  if (videos.isEmpty) return null;
  final hint = int.tryParse('${source.json['fileIdx'] ?? ''}');
  final name = source.fileName.toLowerCase();
  bool numbered(TorrentFile f) {
    final t = readTitle(f.path);
    return t.episode == episode && t.season == (season ?? 0);
  }

  return videos.where((f) => f.index == hint).firstOrNull ??
      (name.isEmpty ? null : videos.where((f) => f.path.toLowerCase().endsWith(name)).firstOrNull) ??
      (episode == null ? null : videos.where(numbered).firstOrNull) ??
      videos.first;
}

class Episode {
  Episode(Json v)
      : id = '${v['id'] ?? ''}',
        name = '${v['title'] ?? v['name'] ?? 'Episode'}',
        season = v['season'] is num ? (v['season'] as num).toInt() : null,
        episode = v['episode'] is num ? (v['episode'] as num).toInt() : null;
  final String id, name;
  final int? season, episode;

  String get label => season == null || episode == null
      ? name
      : 'S${'$season'.padLeft(2, '0')}E${'$episode'.padLeft(2, '0')}  ·  $name';
}

/// A title's page, read: its episodes, the id a film is asked for by, and sources some add-ons put right into it.
class TitleInfo {
  TitleInfo(Json meta, Json found)
      : id = '${meta['id']}',
        kind = '${meta['type'] ?? 'movie'}',
        facts = {...meta, ...found} {
    final videos = [for (final v in found['videos'] is List ? found['videos'] as List : const []) if (v is Map) Map<String, dynamic>.from(v)];
    int n(Object? v, int none) => v is num && v != 0 ? v.toInt() : none;
    final at = {for (final (i, v) in videos.indexed) v: i};
    videos.sort((a, b) {
      final s = n(a['season'], 10000) - n(b['season'], 10000);
      final e = n(a['episode'], 0) - n(b['episode'], 0);
      return s != 0 ? s : e != 0 ? e : at[a]! - at[b]!;
    });
    for (final v in videos) {
      if (v['streams'] is List) {
        embedded['${v['id']}'] = [
          for (final x in v['streams'] as List) if (x is Map) Source('${found['_from'] ?? 'Add-on'}', Map<String, dynamic>.from(x)),
        ];
      }
    }
    if (videos.length > 1 || videos.isNotEmpty && kind == 'series') episodes = [for (final v in videos) Episode(v)];
    final hints = found['behaviorHints'];
    main = '${(hints is Map ? hints['defaultVideoId'] : null) ?? (videos.length == 1 ? videos.first['id'] : null) ?? id}';
  }

  final String id, kind;
  final Json facts;
  final Map<String, List<Source>> embedded = {};
  List<Episode> episodes = const [];
  late final String main;
  String get name => '${facts['name'] ?? 'Untitled'}';
}

/// Every add-on is asked at the same time; [some] is told each time one answers.
Future<List<Source>> findSources(List<Addon> addons, TitleInfo page, String ident, {void Function(List<Source>, int waiting)? some}) async {
  final ask = addons.where((a) => a.serves('stream', page.kind, ident)).toList();
  final rows = List<List<Source>>.generate(ask.length + 1, (_) => const []);
  rows[0] = page.embedded[ident] ?? const [];
  var waiting = ask.length;
  List<Source> all() => rows.expand((x) => x).toList();
  some?.call(all(), waiting);
  await Future.wait([
    for (final (n, a) in ask.indexed)
      a.streams(page.kind, ident).then((found) {
        rows[n + 1] = [for (final s in found) Source(a.name, s)];
        waiting--;
        some?.call(all(), waiting);
      }),
  ]);
  return all();
}
