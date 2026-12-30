/// A small client for Stremio-compatible add-ons, as on the desktop.
library;

import 'dart:async';
import 'dart:convert';
import 'dart:io' hide BytesBuilder;
import 'dart:typed_data';

typedef Json = Map<String, dynamic>;

const presets = [
  ('com.linvo.cinemeta', 'Cinemeta', 'Movies and Series: posters, descriptions, episode lists', 'https://v3-cinemeta.strem.io/manifest.json'),
  ('community.anime.kitsu', 'Anime Kitsu', 'The Anime section', 'https://anime-kitsu.strem.fun/manifest.json'),
  ('com.stremio.torrentio.addon', 'Torrentio', 'Lists torrent sources', 'https://torrentio.strem.fun/manifest.json'),
  ('org.stremio.opensubtitlesv3', 'OpenSubtitles', 'Subtitles for what you stream', 'https://opensubtitles-v3.strem.io/manifest.json'),
];

class AddonError implements Exception {
  AddonError(this.text);
  final String text;
  @override
  String toString() => text;
}

final _client = HttpClient()
  ..userAgent = 'SabljaPlayer/1.3'
  ..connectionTimeout = const Duration(seconds: 12)
  ..maxConnectionsPerHost = 8;

Uri webAddress(String url) {
  final u = Uri.tryParse(url.trim());
  if (u == null || !(u.isScheme('http') || u.isScheme('https')) || u.host.isEmpty || u.userInfo.isNotEmpty) {
    throw AddonError('Add-on and stream addresses must use HTTP or HTTPS');
  }
  return u.removeFragment();
}

Future<List<int>> fetchBytes(String url, {int limit = 5 * 1024 * 1024}) async {
  final uri = webAddress(url);
  try {
    return await () async {
      final response = await (await _client.getUrl(uri)).close();
      if (response.statusCode != 200) {
        unawaited(response.listen((_) {}).cancel());
        throw AddonError('The server answered with error ${response.statusCode}');
      }
      final out = BytesBuilder(copy: false);
      await for (final part in response) {
        out.add(part);
        if (out.length > limit) throw AddonError('The answer is too large');
      }
      return out.takeBytes();
    }()
        .timeout(const Duration(seconds: 20));
  } on AddonError {
    rethrow;
  } on TimeoutException {
    throw AddonError('${uri.host} did not answer in time');
  } on Exception {
    throw AddonError('${uri.host} could not be reached');
  }
}

Future<Json> _fetchJson(String url) async {
  try {
    final data = jsonDecode(utf8.decode(await fetchBytes(url, limit: 8 * 1024 * 1024)));
    return data is Json ? data : {};
  } on FormatException {
    throw AddonError('The add-on gave an answer that cannot be read');
  }
}

/// The manifest address behind whatever was copied: a manifest, a /configure page or a stremio:// link.
String manifestUrl(String url) {
  url = url.trim();
  if (url.toLowerCase().startsWith('stremio://')) url = 'https://${url.substring('stremio://'.length)}';
  final u = webAddress(url);
  final path = u.path.replaceFirst(RegExp(r'/+$'), '').replaceFirst(RegExp(r'/manifest\.json$'), '').replaceFirst(RegExp(r'/configure$'), '');
  return u.replace(path: '$path/manifest.json').toString();
}

List _list(Object? v) => v is List ? [for (final x in v) ?x] : const [];
Json _map(Object? v) => v is Map ? Map<String, dynamic>.from(v) : {};
List<Json> _maps(Object? v) => [for (final x in _list(v)) if (x is Map) _map(x)];

class Catalog {
  Catalog(this.addon, this.json);
  final Addon addon;
  final Json json;
  String get type => '${json['type']}';
  String get id => '${json['id']}';
  String get name => '${json['name'] ?? json['id']}';

  /// What it can be asked for ("skip", "genre", "search"), from the new and the old way to declare it.
  late final Map<String, Json> extras = {
    for (final n in _list(json['extraSupported']))
      '$n': {'isRequired': _list(json['extraRequired']).contains(n), if (n == 'genre') 'options': _list(json['genres'])},
    for (final e in _maps(json['extra'])) '${e['name']}': e,
  };
  late final Set<String> required = {
    for (final e in extras.entries) if (e.value['isRequired'] == true) e.key,
    for (final n in _list(json['extraRequired'])) '$n',
  };
  List<String> get genres => [for (final g in _list(extras['genre']?['options'])) '$g'];
  bool get browsable => required.difference({'genre'}).isEmpty;
  bool get searchable => extras.containsKey('search') && required.difference({'search'}).isEmpty;
}

class Addon {
  Addon(this.url, this.json);
  final String url;
  final Json json;

  static Future<Addon> load(String url) async {
    final full = manifestUrl(url);
    final data = await _fetchJson(full);
    if (data['id'] == null || data['name'] == null) throw AddonError('That address did not return a Stremio add-on');
    return Addon(full, data);
  }

  String get id => '${json['id']}';
  String get name => '${json['name']}';
  String get description => '${json['description'] ?? ''}'.replaceAll(RegExp(r'\s+'), ' ').trim();
  bool get configurable => _map(json['behaviorHints'])['configurable'] == true;
  List<String> get prefixes => [for (final p in _list(json['idPrefixes'])) '$p'];
  late final List<Catalog> catalogs = [
    for (final c in _maps(json['catalogs'])) if (c['type'] != null && c['id'] != null) Catalog(this, c),
  ];
  bool get hasLists => catalogs.any((c) => c.browsable || c.searchable);

  /// For adults, or with titles only it knows: stays out of the shared Movies and Series walls.
  bool get keptApart =>
      _map(json['behaviorHints'])['adult'] == true ||
      prefixes.isNotEmpty && !prefixes.any((p) => ['tt', 'kitsu', 'tmdb', 'mal', 'anilist'].any(p.startsWith));

  /// Whether it answers for this. What a resource leaves out, the manifest says for all.
  bool serves(String what, [String? kind, String? ident]) {
    for (final r in _list(json['resources'])) {
      final full = r is Map ? _map(r) : {'name': r};
      if (full['name'] != what) continue;
      final kinds = _list(full['types'] ?? json['types']);
      final starts = _list(full['idPrefixes'] ?? json['idPrefixes']);
      if ((kind == null || kinds.isEmpty || kinds.contains(kind)) &&
          (ident == null || starts.isEmpty || starts.any((p) => ident.startsWith('$p')))) {
        return true;
      }
    }
    return false;
  }

  static final _answers = <String, (DateTime, Json)>{};
  static const _keep = {'catalog': 600, 'meta': 1800, 'stream': 180};

  Uri address(String resource, String kind, String ident, [Map<String, String> extra = const {}]) {
    final u = Uri.parse(url);
    final base = url.split('?').first.replaceFirst(RegExp(r'/manifest\.json$'), '');
    var path = '$base/$resource/${Uri.encodeComponent(kind)}/${Uri.encodeComponent(ident).replaceAll('%3A', ':')}';
    if (extra.isNotEmpty) path += '/${extra.entries.map((e) => '${e.key}=${Uri.encodeComponent(e.value)}').join('&')}';
    return Uri.parse('$path.json${u.hasQuery ? '?${u.query}' : ''}');
  }

  Future<Json> ask(String resource, String kind, String ident, [Map<String, String> extra = const {}]) async {
    final url = address(resource, kind, ident, extra).toString();
    final hit = _answers[url];
    if (hit != null && hit.$1.isAfter(DateTime.now())) return hit.$2;
    final data = await _fetchJson(url);
    final full = data.values.any((v) => v is List ? v.isNotEmpty : v is Map ? v.isNotEmpty : v != null);
    if (full && _keep[resource] != null) {
      _answers[url] = (DateTime.now().add(Duration(seconds: _keep[resource]!)), data);
      while (_answers.length > 150) {
        _answers.remove(_answers.keys.first);
      }
    }
    return data;
  }

  Future<List<Json>> titles(Catalog c, Map<String, String> extra) async => [
        for (final m in _maps((await ask('catalog', c.type, c.id, extra))['metas']))
          if (m['id'] != null) {...m, 'type': m['type'] ?? c.type, '_addon': url},
      ];

  Future<List<Json>> streams(String kind, String ident) async {
    try {
      return _maps((await ask('stream', kind, ident))['streams']);
    } on AddonError {
      return [];
    }
  }
}

/// The title's page. The add-on it was found in is asked first.
Future<Json> details(List<Addon> addons, String kind, String ident, String? origin) async {
  final first = addons.where((a) => a.url == origin), rest = addons.where((a) => a.url != origin);
  for (final a in [...first, ...rest]) {
    if (!a.serves('meta', kind, ident)) continue;
    try {
      final found = _map((await a.ask('meta', kind, ident))['meta']);
      if (found.isNotEmpty) return {...found, '_from': a.name};
    } on AddonError {
      continue;
    }
  }
  return {};
}

Future<List<(String, String)>> subtitles(List<Addon> addons, String kind, String ident) async {
  final all = await Future.wait([
    for (final a in addons.where((a) => a.serves('subtitles', kind, ident)))
      a.ask('subtitles', kind, ident).then((d) => _maps(d['subtitles'])).catchError((_) => <Json>[], test: (e) => e is AddonError),
  ]);
  return [for (final x in all.expand((x) => x)) if (x['url'] is String) ('${x['lang'] ?? ''}', x['url'] as String)];
}
