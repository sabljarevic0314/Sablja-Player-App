/// Streaming: Movies, Series and Anime as poster walls, a section for add-ons with lists of their own, a page per
/// title, and the add-ons.
library;

import 'dart:async';

import 'package:flutter/material.dart';
import 'package:url_launcher/url_launcher.dart';

import 'addons.dart';
import 'app.dart';
import 'music_page.dart' show SearchField;
import 'native.dart';
import 'sources.dart';
import 'text.dart';
import 'video_page.dart';

class StreamingPage extends StatefulWidget {
  const StreamingPage({super.key});
  @override
  State<StreamingPage> createState() => _StreamingPageState();
}

class _Job {
  _Job(this.list, this.extra);
  final Catalog list;
  final Map<String, String> extra;
  int? skip = 0; // how many were taken; null at the end
}

class _StreamingPageState extends State<StreamingPage> {
  String _section = store.maps('recent').isEmpty && store.maps('my_list').isEmpty ? 'movie' : 'mine';
  Catalog? _list;
  String _genre = '', _term = '', _trouble = '';
  List<Json> _rows = [];
  List<_Job> _jobs = [];
  final _seen = <Object?>{};
  bool _fetching = false;
  int _token = 0;
  Timer? _typing;
  final _scroll = ScrollController();

  @override
  void initState() {
    super.initState();
    addons.addListener(_browse);
    _scroll.addListener(() {
      if (_scroll.position.extentAfter < 1500) _fetch();
    });
    _browse();
  }

  @override
  void dispose() {
    addons.removeListener(_browse);
    _typing?.cancel();
    _scroll.dispose();
    super.dispose();
  }

  Addon? get _own => addons.all.where((a) => 'addon:${a.url}' == _section).firstOrNull;

  List<Catalog> get _catalogs => _section.startsWith('addon:')
      ? _own?.catalogs ?? const []
      : [for (final a in addons.all) if (!a.keptApart) for (final c in a.catalogs) if (c.type == _section) c];

  /// The ones that go on and can be filtered come first, the popular one before the others.
  List<Catalog> get _browsable {
    final all = _catalogs.where((c) => c.browsable).toList();
    int rank(Catalog c) =>
        (c.extras.containsKey('skip') && c.extras.containsKey('genre') ? 0 : 2) + ('${c.name} ${c.id}'.toLowerCase().contains('popular') ? 0 : 1);
    final at = {for (final (i, c) in all.indexed) c: i};
    return all..sort((a, b) => rank(a) != rank(b) ? rank(a) - rank(b) : at[a]! - at[b]!);
  }

  void _go(String section) {
    _section = section;
    _list = null;
    _genre = '';
    _browse();
  }

  void _browse() {
    if (!mounted) return;
    _token++;
    _fetching = false;
    _trouble = '';
    _rows = [];
    _seen.clear();
    _jobs = [];
    if (_section.startsWith('addon:') && _own == null && addons.loaded) _section = 'movie';
    if (_section != 'mine') {
      final lists = _browsable;
      if (!lists.contains(_list)) _list = lists.firstOrNull;
      final needs = _list?.required.contains('genre') ?? false;
      if (_genre.isEmpty && needs) _genre = _list!.genres.firstOrNull ?? '';
      _jobs = _term.isNotEmpty
          ? [for (final c in _catalogs) if (c.searchable) _Job(c, {'search': _term})]
          : [if (_list != null) _Job(_list!, {if (_genre.isNotEmpty) 'genre': _genre})];
    }
    setState(() {});
    if (_scroll.hasClients) _scroll.jumpTo(0);
    _fetch();
  }

  Future<void> _fetch() async {
    final jobs = _jobs.where((j) => j.skip != null).toList();
    if (_fetching || jobs.isEmpty) return;
    _fetching = true;
    final token = _token;
    var trouble = '';
    final pages = await Future.wait([
      for (final j in jobs)
        j.list.addon.titles(j.list, {...j.extra, if (j.skip! > 0) 'skip': '${j.skip}'}).catchError((Object e) {
          trouble = '$e';
          return <Json>[];
        }, test: (e) => e is AddonError),
    ]);
    if (!mounted || token != _token) return;
    setState(() {
      _fetching = false;
      for (final (i, found) in pages.indexed) {
        final fresh = [for (final m in found) if (_seen.add(m['id'])) m];
        _rows.addAll(fresh);
        jobs[i].skip = fresh.isNotEmpty && jobs[i].list.extras.containsKey('skip') ? jobs[i].skip! + found.length : null;
      }
      if (_rows.isEmpty) _trouble = trouble;
    });
  }

  Future<void> _open(Json meta) async {
    await Navigator.push(context, MaterialPageRoute<void>(builder: (_) => TitlePage(meta)));
    if (mounted) setState(() {});
  }

  @override
  Widget build(BuildContext context) => Column(children: [
        SearchField('Search titles', (t) {
          _term = t;
          _typing?.cancel();
          _typing = Timer(const Duration(milliseconds: 600), _browse);
        },
            trailing: IconButton(
                tooltip: 'Add-ons',
                icon: const Icon(Icons.extension_outlined),
                onPressed: () => Navigator.push(context, MaterialPageRoute<void>(builder: (_) => const AddonsPage())))),
        SizedBox(
          height: 48,
          child: ListView(scrollDirection: Axis.horizontal, padding: const EdgeInsets.symmetric(horizontal: 12), children: [
            for (final (key, name) in [
              ('mine', 'My list'), ('movie', 'Movies'), ('series', 'Series'), ('anime', 'Anime'),
              for (final a in addons.all) if (a.id != presets.first.$1 && a.hasLists) ('addon:${a.url}', a.name),
            ])
              Padding(
                padding: const EdgeInsets.symmetric(horizontal: 4),
                child: ChoiceChip(label: Text(name), selected: _section == key, showCheckmark: false, onSelected: (_) => _go(key)),
              ),
          ]),
        ),
        if (_section != 'mine' && _term.isEmpty && _list != null) _filters(),
        Expanded(child: _section == 'mine' ? _mine() : _wall()),
      ]);

  Widget _filters() {
    final lists = _browsable, genres = _list!.genres;
    return Row(children: [
      const SizedBox(width: 8),
      if (lists.length > 1)
        TextButton.icon(
          iconAlignment: IconAlignment.end,
          icon: const Icon(Icons.arrow_drop_down),
          label: Text(_list!.name),
          onPressed: () async {
            final c = await pickFrom(context, 'List', [for (final c in lists) (c, c.addon == lists.first.addon ? c.name : '${c.name}  ·  ${c.addon.name}')], now: _list);
            if (c == null) return;
            _list = c;
            _genre = '';
            _browse();
          },
        ),
      if (genres.isNotEmpty)
        TextButton.icon(
          iconAlignment: IconAlignment.end,
          icon: const Icon(Icons.arrow_drop_down),
          label: Text(_genre.isEmpty ? 'All genres' : _genre),
          onPressed: () async {
            final g = await pickFrom(context, 'Genre', [if (!_list!.required.contains('genre')) ('', 'All genres'), for (final g in genres) (g, g)], now: _genre);
            if (g == null) return;
            _genre = g;
            _browse();
          },
        ),
    ]);
  }

  Widget _mine() {
    bool shown(Json m) => _term.isEmpty || matches('${m['name']}', _term);
    final recent = store.maps('recent').where(shown).toList(), kept = store.maps('my_list').where(shown).toList();
    if (recent.isEmpty && kept.isEmpty) {
      return const Message('Nothing here yet. What you watch, and titles you add to My list, appear here.', icon: Icons.star_outline);
    }
    Widget head(String t) => SliverToBoxAdapter(
        child: Padding(padding: const EdgeInsets.fromLTRB(16, 12, 16, 0), child: Text(t, style: Theme.of(context).textTheme.titleMedium)));
    return CustomScrollView(slivers: [
      if (recent.isNotEmpty) ...[head('Continue'), _grid(recent)],
      if (kept.isNotEmpty) ...[head('My list'), _grid(kept)],
    ]);
  }

  Widget _wall() {
    if (!addons.loaded || _rows.isEmpty && _fetching) return const Center(child: CircularProgressIndicator());
    if (_rows.isNotEmpty) {
      return CustomScrollView(controller: _scroll, slivers: [
        _grid(_rows),
        if (_fetching) const SliverToBoxAdapter(child: Padding(padding: EdgeInsets.all(24), child: Center(child: CircularProgressIndicator()))),
      ]);
    }
    if (_catalogs.isEmpty) {
      return Message(
        'This section needs an add-on with lists of titles, for example ${_section == 'anime' ? 'Anime Kitsu' : 'Cinemeta'}.',
        icon: Icons.extension_outlined,
        button: 'Add-ons',
        onPressed: () => Navigator.push(context, MaterialPageRoute<void>(builder: (_) => const AddonsPage())),
      );
    }
    return Message(
        _trouble.isNotEmpty ? 'The list could not be loaded. $_trouble' : _term.isNotEmpty ? 'Nothing found for “$_term”.' : 'This add-on only has lists for searching. Type a title above.',
        button: _trouble.isEmpty ? null : 'Try again', onPressed: _browse);
  }

  Widget _grid(List<Json> rows) => SliverPadding(
        padding: const EdgeInsets.all(12),
        sliver: SliverGrid.builder(
          gridDelegate: const SliverGridDelegateWithMaxCrossAxisExtent(maxCrossAxisExtent: 150, mainAxisExtent: 232, crossAxisSpacing: 10, mainAxisSpacing: 10),
          itemCount: rows.length,
          itemBuilder: (context, i) => _Card(rows[i], () => _open(rows[i])),
        ),
      );
}

class _Card extends StatelessWidget {
  const _Card(this.meta, this.onTap);
  final Json meta;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    final p = store.progress[meta['id']];
    return InkWell(
      onTap: onTap,
      borderRadius: BorderRadius.circular(12),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Expanded(
          child: ClipRRect(
            borderRadius: BorderRadius.circular(12),
            child: Stack(fit: StackFit.expand, children: [
              Poster(meta['poster'] as String?),
              if (p is Map && (p['pos'] as num) > 0)
                Align(alignment: Alignment.bottomCenter, child: LinearProgressIndicator(value: (p['pos'] as num) / (p['dur'] as num), minHeight: 4)),
            ]),
          ),
        ),
        const SizedBox(height: 4),
        Text('${meta['name'] ?? 'Untitled'}', maxLines: 1, overflow: TextOverflow.ellipsis),
        Text('${meta['releaseInfo'] ?? ''}', maxLines: 1, style: TextStyle(fontSize: 12, color: Theme.of(context).colorScheme.onSurfaceVariant)),
      ]),
    );
  }
}

class TitlePage extends StatefulWidget {
  const TitlePage(this.meta, {super.key});
  final Json meta;
  @override
  State<TitlePage> createState() => _TitlePageState();
}

class _TitlePageState extends State<TitlePage> {
  TitleInfo? _page;
  int? _season;

  @override
  void initState() {
    super.initState();
    if (addons.all.any((a) => a.serves('stream'))) Native.torrentWarm().catchError((Object _) {}); // a stream starts seconds sooner
    _load();
  }

  Future<void> _load() async {
    final m = widget.meta;
    final found = await details(addons.all, '${m['type'] ?? 'movie'}', '${m['id']}', m['_addon'] as String?);
    if (!mounted) return;
    final page = TitleInfo(m, found);
    final last = store.progress[page.id];
    final at = page.episodes.where((e) => last is Map && e.id == last['ident']).firstOrNull ??
        page.episodes.where((e) => (e.season ?? 0) > 0).firstOrNull ?? page.episodes.firstOrNull;
    setState(() {
      _page = page;
      _season = at?.season;
    });
  }

  Future<void> _play(String ident, {required List<Source> sources, required int source}) async {
    await VideoPage.open(context, Show.stream(widget.meta, _page!, ident, sources: sources, source: source));
    if (mounted) setState(() {});
  }

  /// The episode it stopped at; the next one when that was seen to its end.
  Episode? get _next {
    final all = _page!.episodes, last = store.progress[_page!.id];
    if (all.isEmpty) return null;
    final i = last is Map ? all.indexWhere((e) => e.id == last['ident']) : -1;
    if (i < 0) return all.where((e) => (e.season ?? 0) > 0).firstOrNull ?? all.first;
    return (last as Map)['pos'] == 0 && i + 1 < all.length ? all[i + 1] : all[i];
  }

  bool get _kept => store.maps('my_list').any((m) => m['id'] == widget.meta['id']);

  void _keep() {
    final rest = store.maps('my_list').where((m) => m['id'] != widget.meta['id']).toList();
    store.set('my_list', _kept ? rest : [...rest, slim({...widget.meta, ...?_page?.facts, 'id': widget.meta['id']})]);
    setState(() {});
  }

  void _sources(Episode e) => Navigator.push(
      context,
      MaterialPageRoute<void>(
          builder: (_) => Scaffold(
              appBar: AppBar(title: Text(e.label)),
              body: CustomScrollView(slivers: [
                SourceList(_page!, e.id, (all, n) => _play(e.id, sources: all, source: n)),
                const SliverSafeArea(top: false, sliver: SliverPadding(padding: EdgeInsets.only(bottom: 24))),
              ])))).then((_) => mounted ? setState(() {}) : null);

  @override
  Widget build(BuildContext context) {
    final facts = _page?.facts ?? widget.meta, c = Theme.of(context).colorScheme, last = store.progress[widget.meta['id']];
    final genres = facts['genres'] ?? facts['genre'];
    final line = [
      facts['releaseInfo'], facts['runtime'], if (facts['imdbRating'] != null) '★ ${facts['imdbRating']}', if (genres is List) genres.take(3).join(', '),
    ].where((x) => x != null && '$x'.isNotEmpty).join('  ·  ');
    final episodes = _page?.episodes ?? const <Episode>[];
    final seasons = {for (final e in episodes) e.season}.toList();
    final shown = [for (final e in episodes) if (e.season == _season) e];
    return Scaffold(
      appBar: AppBar(title: Text('${facts['name'] ?? 'Untitled'}')),
      body: CustomScrollView(slivers: [
        SliverPadding(
          padding: const EdgeInsets.all(16),
          sliver: SliverList.list(children: [
            Row(crossAxisAlignment: CrossAxisAlignment.start, spacing: 16, children: [
              ClipRRect(borderRadius: BorderRadius.circular(12), child: SizedBox(width: 120, height: 180, child: Poster(facts['poster'] as String?, width: 360))),
              Expanded(
                child: Column(crossAxisAlignment: CrossAxisAlignment.start, spacing: 12, children: [
                  Text(line, style: TextStyle(color: c.onSurfaceVariant)),
                  if (_page != null && _next != null)
                    FilledButton.icon(
                      icon: const Icon(Icons.play_arrow),
                      label: Text('${last is Map ? 'Continue' : 'Play'} S${_next!.season ?? 1} E${_next!.episode ?? 1}'),
                      onPressed: () => _sources(_next!),
                    )
                  else if (last is Map && (last['pos'] as num) > 0)
                    Text('Goes on at ${clock(Duration(seconds: (last['pos'] as num).toInt()))}', style: TextStyle(color: c.primary)),
                  OutlinedButton.icon(icon: Icon(_kept ? Icons.star : Icons.star_outline), label: Text(_kept ? 'In My list' : 'Add to My list'), onPressed: _keep),
                ]),
              ),
            ]),
            const SizedBox(height: 16),
            _About('${facts['description'] ?? ''}'),
            if (_page == null) const Padding(padding: EdgeInsets.all(32), child: Center(child: CircularProgressIndicator())),
            if (seasons.length > 1)
              Wrap(spacing: 8, children: [
                for (final s in seasons)
                  ChoiceChip(
                      label: Text(s == null || s == 0 ? 'Specials' : 'Season $s'), selected: s == _season, showCheckmark: false,
                      onSelected: (_) => setState(() => _season = s)),
              ]),
          ]),
        ),
        if (episodes.isNotEmpty)
          SliverList.builder(
            itemCount: shown.length,
            itemBuilder: (context, i) {
              final e = shown[i], here = last is Map && last['ident'] == e.id;
              return ListTile(
                title: Text('${e.episode == null ? '' : '${e.episode}.  '}${e.name}', style: here ? TextStyle(color: c.primary) : null),
                subtitle: here ? Text(last['pos'] == 0 ? 'Watched' : 'Stopped at ${clock(Duration(seconds: (last['pos'] as num).toInt()))}') : null,
                trailing: const Icon(Icons.chevron_right),
                onTap: () => _sources(e),
              );
            },
          )
        else if (_page != null)
          SourceList(_page!, _page!.main, (all, n) => _play(_page!.main, sources: all, source: n)),
        const SliverSafeArea(top: false, sliver: SliverPadding(padding: EdgeInsets.only(bottom: 32))),
      ]),
    );
  }
}

class _About extends StatefulWidget {
  const _About(this.text);
  final String text;
  @override
  State<_About> createState() => _AboutState();
}

class _AboutState extends State<_About> {
  bool _whole = false;
  @override
  Widget build(BuildContext context) => widget.text.isEmpty
      ? const SizedBox()
      : InkWell(
          onTap: () => setState(() => _whole = !_whole),
          child: Padding(
              padding: const EdgeInsets.only(bottom: 12),
              child: Text(widget.text, maxLines: _whole ? null : 4, overflow: _whole ? null : TextOverflow.ellipsis)));
}

/// The sources of a film or episode as they arrive, filtered by picture size and seeders.
class SourceList extends StatefulWidget {
  const SourceList(this.page, this.ident, this.onPick, {super.key});
  final TitleInfo page;
  final String ident;
  final void Function(List<Source>, int) onPick;
  @override
  State<SourceList> createState() => _SourceListState();
}

class _SourceListState extends State<SourceList> {
  List<Source> _all = const [];
  int _waiting = 1;
  late String _size = store.get('stream_quality', 'all');

  @override
  void initState() {
    super.initState();
    findSources(addons.all, widget.page, widget.ident, some: (all, waiting) {
      _all = all;
      _waiting = waiting;
      if (mounted) WidgetsBinding.instance.addPostFrameCallback((_) => mounted ? setState(() {}) : null);
    });
    WidgetsBinding.instance.scheduleFrame();
  }

  void _tap(Source s) {
    if (s.plays) {
      widget.onPick(_all, _all.indexOf(s));
    } else if (s.page != null) {
      launchUrl(Uri.parse(s.page!), mode: LaunchMode.externalApplication);
    } else {
      toast(context, 'The player cannot open this source');
    }
  }

  @override
  Widget build(BuildContext context) {
    final c = Theme.of(context).colorScheme, least = store.get('stream_seeders', 0);
    final fit = [for (final s in _all) if (s.shared(least)) s];
    final size = fit.any((s) => s.size == _size) ? _size : 'all';
    final rows = [for (final s in fit) if (size == 'all' || s.size == size) s];
    if (size != 'all') {
      final at = {for (final (i, s) in rows.indexed) s: i};
      rows.sort((a, b) => a.seeders != b.seeders ? b.seeders - a.seeders : at[a]! - at[b]!);
    }
    final finds = addons.all.any((a) => a.serves('stream'));
    return SliverMainAxisGroup(slivers: [
      SliverPadding(
        padding: const EdgeInsets.symmetric(horizontal: 16),
        sliver: SliverList.list(children: [
          Padding(padding: const EdgeInsets.symmetric(vertical: 8), child: Text('Choose a source', style: Theme.of(context).textTheme.titleMedium)),
          if (fit.isNotEmpty)
            Wrap(spacing: 8, children: [
              for (final s in ['all', ...sizes])
                if (s == 'all' || fit.any((x) => x.size == s))
                  ChoiceChip(
                      label: Text(s == 'all' ? 'All ${fit.length}' : '$s ${fit.where((x) => x.size == s).length}'), selected: size == s, showCheckmark: false,
                      onSelected: (_) => setState(() => _size = s)),
            ]),
          Padding(
            padding: const EdgeInsets.symmetric(vertical: 8),
            child: Text(
                _waiting > 0
                    ? 'Waiting for ${plural(_waiting, 'add-on')}…'
                    : _all.isEmpty
                        ? finds ? 'None of your add-ons has a source for this title.' : 'No sources. Install an add-on that provides them.'
                        : fit.length < _all.length ? '${fit.length} of ${_all.length} have at least $least seeders' : plural(_all.length, 'source'),
                style: TextStyle(color: c.onSurfaceVariant)),
          ),
        ]),
      ),
      SliverList.builder(
        itemCount: rows.length,
        itemBuilder: (context, i) {
          final s = rows[i];
          final kind = s.direct != null ? 'Plays here' : s.torrentKey != null ? 'Torrent' : s.page != null ? 'Opens in your browser' : 'Cannot be played';
          return ListTile(
            title: Text([if (s.size != 'Other') s.size, s.head].join('  ·  '), maxLines: 1, overflow: TextOverflow.ellipsis),
            subtitle: Text('$kind\n${s.about}', maxLines: 4, overflow: TextOverflow.ellipsis),
            isThreeLine: true,
            onTap: () => _tap(s),
          );
        },
      ),
    ]);
  }
}

class AddonsPage extends StatefulWidget {
  const AddonsPage({super.key});
  @override
  State<AddonsPage> createState() => _AddonsPageState();
}

class _AddonsPageState extends State<AddonsPage> {
  final _busy = <String>{};

  Future<void> _install(String url) async {
    setState(() => _busy.add(url));
    try {
      final name = await addons.install(url);
      if (mounted) toast(context, '$name is installed');
    } on AddonError catch (e) {
      if (mounted) toast(context, e.text);
    }
    if (mounted) setState(() => _busy.remove(url));
  }

  Future<void> _ask() async {
    final text = TextEditingController();
    final url = await showDialog<String>(
      context: context,
      builder: (context) => AlertDialog(
        title: const Text('Add an add-on'),
        content: TextField(
            controller: text, autofocus: true, keyboardType: TextInputType.url, autocorrect: false,
            decoration: const InputDecoration(labelText: 'Address', helperText: 'A manifest, configure-page or stremio:// link', helperMaxLines: 2)),
        actions: [
          TextButton(onPressed: () => Navigator.pop(context), child: const Text('Cancel')),
          FilledButton(onPressed: () => Navigator.pop(context, text.text.trim()), child: const Text('Install')),
        ],
      ),
    );
    if (url != null && url.isNotEmpty) await _install(url);
  }

  @override
  Widget build(BuildContext context) => Scaffold(
        appBar: AppBar(title: const Text('Add-ons')),
        floatingActionButton: FloatingActionButton.extended(onPressed: _ask, icon: const Icon(Icons.add), label: const Text('Add by address')),
        body: ListenableBuilder(
          listenable: addons,
          builder: (context, _) {
            final have = {for (final a in addons.all) a.id};
            Widget remove(String url) => IconButton(tooltip: 'Remove', icon: const Icon(Icons.delete_outline), onPressed: () => addons.remove(url));
            Widget head(String t) => Padding(padding: const EdgeInsets.fromLTRB(16, 16, 16, 4), child: Text(t, style: Theme.of(context).textTheme.titleMedium));
            return ListView(padding: const EdgeInsets.only(bottom: 96), children: [
              if (addons.all.isNotEmpty || addons.unreachable.isNotEmpty) head('Installed'),
              for (final a in addons.all)
                ListTile(
                  title: Text(a.name),
                  subtitle: Text([a.description, Uri.parse(a.url).host].where((x) => x.isNotEmpty).join('\n'), maxLines: 4, overflow: TextOverflow.ellipsis),
                  trailing: Row(mainAxisSize: MainAxisSize.min, children: [
                    if (a.configurable)
                      IconButton(
                          tooltip: 'Configure', icon: const Icon(Icons.tune),
                          onPressed: () => launchUrl(Uri.parse(a.url.replaceFirst('/manifest.json', '/configure')), mode: LaunchMode.externalApplication)),
                    remove(a.url),
                  ]),
                ),
              for (final u in addons.unreachable) ListTile(title: const Text('Could not be reached'), subtitle: Text(Uri.parse(u).host), trailing: remove(u)),
              if (presets.any((p) => !have.contains(p.$1))) head('Suggested'),
              for (final (id, name, about, url) in presets)
                if (!have.contains(id))
                  ListTile(
                      title: Text(name), subtitle: Text(about),
                      trailing: FilledButton.tonal(onPressed: _busy.contains(url) ? null : () => _install(url), child: Text(_busy.contains(url) ? 'Installing…' : 'Install'))),
            ]);
          },
        ),
      );
}
