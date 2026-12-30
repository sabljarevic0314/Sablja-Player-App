/// What a video's file and folder names tell: a film with its year, or an episode of a show. As on the desktop.
library;

final _junk = RegExp(
    r'\b(2160p|1080[pi]|720p|576p|480p|4k|uhd|x ?26[45]|h ?26[45]|hevc|avc|xvid|divx|blu ?ray|b[dr]rip|web ?dl|web ?rip|hdtv|'
    r'hd ?rip|dvd ?rip|dvd|remux|proper|repack|extended|unrated|remastered|multi|aac|ac3|dts|10 ?bit|hdr\d*)\b.*',
    caseSensitive: false);
final _episode = [RegExp(r'\bS(\d{1,2}) ?E(\d{1,3})', caseSensitive: false), RegExp(r'\b(\d{1,2})x(\d{2,3})\b', caseSensitive: false)];
final _inSeason = RegExp(r'(?:^|\b(?:episode|epizoda|ep|e) ?|- ?)(\d{1,3})\b', caseSensitive: false);
final _season = RegExp(r'\b(?:season|series|sezona|s) ?(\d{1,2})\b', caseSensitive: false);
final _year = RegExp(r'(?<=\S)[ (]+((?:19|20)\d{2})\b(?!p)');

class Title {
  const Title(this.name, {this.year = 0, this.season = 0, this.episode = 0, this.detail = ''});
  final String name, detail;
  final int year, season, episode;
  bool get isEpisode => season > 0 || episode > 0;
}

String _tidy(String text) =>
    text.replaceAll(RegExp(r'\[[^\]]*\]'), ' ').replaceAll(RegExp(r'[._]+'), ' ').replaceAll(RegExp(r'\s+'), ' ').trim();

String _clean(String text) => text
    .replaceFirst(_junk, '')
    .replaceFirst(RegExp(r'[({]\s*[)}]?\s*$'), '')
    .replaceAll(RegExp(r'^[ \-–]+|[ \-–]+$'), '');

(String, int) _named(String text) {
  final years = _year.allMatches(text).toList();
  return years.isEmpty ? (_clean(text), 0) : (_clean(text.substring(0, years.last.start)), int.parse(years.last.group(1)!));
}

/// The nearest folder that is not just "Season 2"; in "Show Season 2" the part before it.
(String, int) _show(List<String> above) {
  for (final x in above.reversed) {
    final m = _season.firstMatch(x);
    final (name, year) = _named(m == null ? x : x.substring(0, m.start));
    if (name.isNotEmpty) return (name, year);
  }
  return ('', 0);
}

Title readTitle(String path) {
  final parts = path.split('/');
  final file = parts.removeLast();
  final dot = file.lastIndexOf('.');
  final stem = _tidy(dot > 0 ? file.substring(0, dot) : file);
  // /storage/emulated/0/Movies says nothing
  final above = [for (final x in parts.skip(parts.length > 4 && parts[1] == 'storage' ? 5 : parts.length > 1 ? 1 : 0)) _tidy(x)]
    ..removeWhere((x) => x.isEmpty);
  for (final pattern in _episode) {
    final m = pattern.firstMatch(stem);
    if (m == null) continue;
    var (show, year) = _named(stem.substring(0, m.start));
    if (show.isEmpty) (show, year) = _show(above);
    return Title(show.isEmpty ? 'Unknown show' : show,
        year: year, season: int.parse(m.group(1)!), episode: int.parse(m.group(2)!), detail: _clean(stem.substring(m.end)));
  }
  final season = above.isEmpty ? null : _season.firstMatch(above.last);
  final m = season == null ? null : _inSeason.firstMatch(stem);
  if (m != null) {
    final (show, year) = _show(above);
    if (show.isNotEmpty) {
      return Title(show, year: year, season: int.parse(season!.group(1)!), episode: int.parse(m.group(1)!), detail: _clean(stem.substring(m.end)));
    }
  }
  final (name, year) = _named(stem);
  return Title(name.isEmpty ? stem : name, year: year);
}
