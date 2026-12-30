/// Videos on the phone: films, series by their episodes, and clips.
library;

import 'package:flutter/material.dart';

import 'app.dart';
import 'music_page.dart' show SearchField;
import 'native.dart';
import 'text.dart';
import 'video_page.dart';

class VideosPage extends StatefulWidget {
  const VideosPage({super.key});
  @override
  State<VideosPage> createState() => _VideosPageState();
}

class _VideosPageState extends State<VideosPage> {
  List<LocalVideo>? _all;
  String _trouble = '', _term = '';

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    try {
      if (!await Native.permission('video')) {
        setState(() => _trouble = 'Sablja Player may not see the videos on this phone yet.\n'
            'If the question no longer appears, allow it in the phone\'s settings under Apps, Sablja Player, Permissions.');
        return;
      }
      final found = await Native.videos();
      if (!mounted) return;
      setState(() {
        _all = found;
        _trouble = '';
      });
    } on Exception catch (e) {
      if (mounted) setState(() => _trouble = 'The videos could not be read. $e');
    }
  }

  @override
  Widget build(BuildContext context) {
    if (_all == null) {
      return _trouble.isEmpty
          ? const Center(child: CircularProgressIndicator())
          : Message(_trouble, icon: Icons.video_library_outlined, button: 'Allow', onPressed: _load);
    }
    final all = [for (final v in _all!) if (_term.isEmpty || matches('${v.title.name} ${v.path}', _term)) v];
    final shows = <String, List<LocalVideo>>{};
    for (final v in all) {
      if (v.title.isEpisode) (shows[fold(v.title.name)] ??= []).add(v);
    }
    for (final s in shows.values) {
      s.sort((a, b) => a.title.season != b.title.season ? a.title.season - b.title.season : a.title.episode - b.title.episode);
    }
    final names = shows.keys.toList()..sort();
    Widget refresh(Widget list) => RefreshIndicator(onRefresh: _load, child: list);
    return DefaultTabController(
      length: 3,
      child: Column(children: [
        SearchField('Search videos', (t) => setState(() => _term = t)),
        const TabBar(tabs: [Tab(text: 'Movies'), Tab(text: 'Series'), Tab(text: 'Clips')]),
        Expanded(
          child: TabBarView(children: [
            refresh(VideoList([for (final v in all) if (!v.title.isEpisode && !v.clip) v], 'No films on this phone.')),
            refresh(names.isEmpty
                ? const _Empty('No series on this phone. Episodes are recognised by names like Show S01E02.')
                : ListView(children: [
                    for (final n in names)
                      ListTile(
                        leading: _Still(shows[n]!.first),
                        title: Text(shows[n]!.first.title.name),
                        subtitle: Text(plural(shows[n]!.length, 'episode')),
                        onTap: () => Navigator.push(
                            context,
                            MaterialPageRoute<void>(
                                builder: (_) => Scaffold(appBar: AppBar(title: Text(shows[n]!.first.title.name)), body: VideoList(shows[n]!, '')))),
                      ),
                  ])),
            refresh(VideoList([for (final v in all) if (v.clip) v], 'No clips on this phone.')),
          ]),
        ),
      ]),
    );
  }
}

class _Empty extends StatelessWidget {
  const _Empty(this.text);
  final String text;
  @override
  Widget build(BuildContext context) =>
      ListView(children: [Padding(padding: const EdgeInsets.only(top: 80), child: Message(text, icon: Icons.video_library_outlined))]);
}

class _Still extends StatelessWidget {
  const _Still(this.video);
  final LocalVideo video;
  @override
  Widget build(BuildContext context) => ClipRRect(
      borderRadius: BorderRadius.circular(8),
      child: SizedBox(width: 96, height: 54, child: PhonePicture('still', video.id, size: 256, icon: Icons.movie_outlined)));
}

class VideoList extends StatefulWidget {
  const VideoList(this.videos, this.none, {super.key});
  final List<LocalVideo> videos;
  final String none;
  @override
  State<VideoList> createState() => _VideoListState();
}

class _VideoListState extends State<VideoList> {
  @override
  Widget build(BuildContext context) {
    if (widget.videos.isEmpty) return _Empty(widget.none);
    final places = store.progress;
    return ListView.builder(
      itemCount: widget.videos.length,
      itemBuilder: (context, i) {
        final v = widget.videos[i], p = places['file:${v.path}'];
        final where = p is! Map ? '' : p['pos'] == 0 ? '  ·  watched' : '  ·  ${(100 * (p['pos'] as num) / (p['dur'] as num)).round()}%';
        return ListTile(
          leading: _Still(v),
          title: Text(v.label, maxLines: 2, overflow: TextOverflow.ellipsis),
          subtitle: Text('${clock(v.length)}$where'),
          onTap: () async {
            await VideoPage.open(context, Show.local(widget.videos, i));
            if (mounted) setState(() {});
          },
        );
      },
    );
  }
}
