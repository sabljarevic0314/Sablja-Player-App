/// Videos the user added: movies, series by their episodes, and clips. Nothing is looked for on the phone by itself.
library;

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import 'app.dart';
import 'music_page.dart' show SearchField;
import 'native.dart';
import 'text.dart';
import 'video_page.dart';

const _kinds = [('movie', 'Movies'), ('series', 'Series'), ('clip', 'Clips')];

List<LocalVideo> _added() => [for (final r in store.maps('videos')) LocalVideo(r)];

void _drop(List<LocalVideo> gone) {
  final uris = {for (final v in gone) v.uri};
  final left = [for (final v in _added()) if (!uris.contains(v.uri)) v];
  final needed = {for (final v in left) v.grant};
  for (final g in {for (final v in gone) v.grant}.difference(needed)) {
    Native.forget(g).catchError((Object _) {});
  }
  store.set('videos', [for (final v in left) v.row]);
}

class VideosPage extends StatefulWidget {
  const VideosPage({super.key});
  @override
  State<VideosPage> createState() => _VideosPageState();
}

class _VideosPageState extends State<VideosPage> {
  String _term = '';

  Future<void> _add(BuildContext context, (String, String) to) async {
    final what = await pickFrom(context, 'Add to ${to.$2}', const [('files', 'Choose videos'), ('folder', 'Choose a folder')]);
    if (what == null) return;
    try {
      final found = await Native.pickVideos(folder: what == 'folder');
      final have = {for (final v in _added()) v.uri};
      final fresh = [for (final r in found) if (!have.contains(r['uri'])) {...r, 'kind': to.$1}];
      if (fresh.isNotEmpty) store.set('videos', [...store.maps('videos'), ...fresh]);
      if (context.mounted && (found.isNotEmpty || what == 'folder')) {
        toast(context, fresh.isNotEmpty ? '${plural(fresh.length, 'video')} added to ${to.$2}' : found.isEmpty ? 'There are no videos in this folder' : 'Already added');
      }
    } on PlatformException catch (e) {
      if (context.mounted) toast(context, e.message ?? 'This could not be added');
    }
  }

  @override
  Widget build(BuildContext context) => DefaultTabController(
        length: _kinds.length,
        child: ListenableBuilder(
          listenable: store,
          builder: (context, _) {
            final all = [for (final v in _added()) if (_term.isEmpty || matches('${v.show} ${v.row['name']}', _term)) v];
            List<LocalVideo> of(String kind) => [for (final v in all) if (v.kind == kind) v];
            final movies = of('movie')..sort((a, b) => fold(a.label).compareTo(fold(b.label)));
            final shows = <String, List<LocalVideo>>{};
            for (final v in of('series')) {
              (shows[fold(v.show)] ??= []).add(v);
            }
            final names = shows.keys.toList()..sort();
            Widget none(String what) => Message(_term.isEmpty ? 'No $what yet. Tap Add to choose them on this phone.' : 'Nothing found.', icon: Icons.video_library_outlined);
            return Column(children: [
              SearchField('Search videos', (t) => setState(() => _term = t)),
              TabBar(tabs: [for (final k in _kinds) Tab(text: k.$2)]),
              Expanded(
                child: Stack(children: [
                  TabBarView(children: [
                    movies.isEmpty ? none('movies') : VideoList(movies),
                    names.isEmpty
                        ? none('series')
                        : ListView(padding: const EdgeInsets.only(bottom: 88), children: [
                            for (final n in names)
                              ListTile(
                                leading: _Still(shows[n]!.first),
                                title: Text(shows[n]!.first.show, maxLines: 2, overflow: TextOverflow.ellipsis),
                                subtitle: Text(plural(shows[n]!.length, 'episode')),
                                trailing: IconButton(tooltip: 'More', icon: const Icon(Icons.more_vert), onPressed: () => _menu(context, shows[n]!, shows[n]!.first.show)),
                                onTap: () => Navigator.push(context, MaterialPageRoute<void>(builder: (_) => _ShowPage(n))),
                              ),
                          ]),
                    of('clip').isEmpty ? none('clips') : VideoList(of('clip').reversed.toList()),
                  ]),
                  Positioned(
                    right: 16,
                    bottom: 16,
                    child: Builder(
                        builder: (context) => FloatingActionButton.extended(
                            heroTag: null, icon: const Icon(Icons.add), label: const Text('Add'),
                            onPressed: () => _add(context, _kinds[DefaultTabController.of(context).index]))),
                  ),
                ]),
              ),
            ]);
          },
        ),
      );
}

Future<void> _menu(BuildContext context, List<LocalVideo> videos, String title) async {
  final what = await pickFrom(context, title, [
    for (final (kind, name) in _kinds) if (kind != videos.first.kind) (kind, 'Move to $name'),
    ('out', 'Take out of the list (stays on the phone)'),
  ]);
  if (what == null) return;
  if (what == 'out') return _drop(videos);
  final uris = {for (final v in videos) v.uri};
  store.set('videos', [for (final r in store.maps('videos')) uris.contains(r['uri']) ? {...r, 'kind': what} : r]);
}

class _ShowPage extends StatelessWidget {
  const _ShowPage(this.name);
  final String name;

  @override
  Widget build(BuildContext context) => ListenableBuilder(
        listenable: store,
        builder: (context, _) {
          final rows = [for (final v in _added()) if (v.kind == 'series' && fold(v.show) == name) v]
            ..sort((a, b) => a.title.season != b.title.season
                ? a.title.season - b.title.season
                : a.title.episode != b.title.episode ? a.title.episode - b.title.episode : '${a.row['name']}'.compareTo('${b.row['name']}'));
          return Scaffold(
              appBar: AppBar(title: Text(rows.isEmpty ? '' : rows.first.show)),
              body: rows.isEmpty ? const Message('Nothing here any more.') : VideoList(rows));
        },
      );
}

class _Still extends StatelessWidget {
  const _Still(this.video);
  final LocalVideo video;
  @override
  Widget build(BuildContext context) => ClipRRect(
      borderRadius: BorderRadius.circular(8),
      child: SizedBox(width: 96, height: 54, child: PhonePicture('still', video.uri, size: 256, icon: Icons.movie_outlined)));
}

class VideoList extends StatefulWidget {
  const VideoList(this.videos, {super.key});
  final List<LocalVideo> videos;
  @override
  State<VideoList> createState() => _VideoListState();
}

class _VideoListState extends State<VideoList> {
  @override
  Widget build(BuildContext context) {
    final places = store.progress;
    return ListView.builder(
      padding: const EdgeInsets.only(bottom: 88),
      itemCount: widget.videos.length,
      itemBuilder: (context, i) {
        final v = widget.videos[i], p = places['file:${v.uri}'];
        return ListTile(
          leading: _Still(v),
          title: Text(v.label, maxLines: 2, overflow: TextOverflow.ellipsis),
          subtitle: p is! Map
              ? null
              : Text('${clock(Duration(seconds: (p['dur'] as num).toInt()))}  ·  ${p['pos'] == 0 ? 'watched' : '${(100 * (p['pos'] as num) / (p['dur'] as num)).round()}%'}'),
          trailing: IconButton(tooltip: 'More', icon: const Icon(Icons.more_vert), onPressed: () => _menu(context, [v], v.label)),
          onTap: () async {
            await VideoPage.open(context, Show.local(widget.videos, i));
            if (mounted) setState(() {});
          },
        );
      },
    );
  }
}
