/// Music: songs, albums, artists, folders and playlists of the phone, the queue, and the song that plays.
library;

import 'package:flutter/material.dart';

import 'app.dart';
import 'music.dart';
import 'native.dart';
import 'play_queue.dart';
import 'text.dart';

class MusicPage extends StatefulWidget {
  const MusicPage({super.key});
  @override
  State<MusicPage> createState() => _MusicPageState();
}

class _MusicPageState extends State<MusicPage> {
  List<Song>? _songs;
  String _trouble = '', _term = '';

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    try {
      if (!await Native.permission()) {
        setState(() => _trouble = 'Sablja Player may not read the music on this phone yet.\n'
            'If the question no longer appears, allow it in the phone\'s settings under Apps, Sablja Player, Permissions.');
        return;
      }
      final found = await Native.songs();
      music.restore(found);
      if (!mounted) return;
      setState(() {
        _songs = found;
        _trouble = '';
      });
    } on Exception catch (e) {
      if (mounted) setState(() => _trouble = 'The music could not be read. $e');
    }
  }

  Map<String, List<Song>> _by(String Function(Song) key) {
    final out = <String, List<Song>>{};
    for (final s in _songs!) {
      (out[key(s)] ??= []).add(s);
    }
    final names = out.keys.toList()..sort((a, b) => fold(a).compareTo(fold(b)));
    return {for (final n in names) n: out[n]!};
  }

  @override
  Widget build(BuildContext context) {
    if (_songs == null) {
      return _trouble.isEmpty
          ? const Center(child: CircularProgressIndicator())
          : Message(_trouble, icon: Icons.library_music_outlined, button: 'Allow', onPressed: _load);
    }
    final songs = _term.isEmpty ? _songs! : [for (final s in _songs!) if (matches('${s.title} ${s.artist} ${s.album}', _term)) s];
    bool shown(String name) => _term.isEmpty || matches(name, _term);
    int track(Song a, Song b) => a.track - b.track;
    return DefaultTabController(
      length: 7,
      child: Column(children: [
        SearchField('Search music', (t) => setState(() => _term = t)),
        const TabBar(isScrollable: true, tabAlignment: TabAlignment.start, tabs: [
          Tab(text: 'Songs'), Tab(text: 'Favourites'), Tab(text: 'Albums'), Tab(text: 'Artists'), Tab(text: 'Folders'), Tab(text: 'Playlists'), Tab(text: 'Queue'),
        ]),
        Expanded(
          child: TabBarView(children: [
            RefreshIndicator(
              onRefresh: _load,
              child: songs.isEmpty
                  ? ListView(children: [Padding(padding: const EdgeInsets.only(top: 80), child: Message(_term.isEmpty ? 'No music on this phone.' : 'Nothing found.'))])
                  : SongList(songs),
            ),
            _Favourites(songs),
            _Groups({for (final e in _by((s) => '${s.album}\n${s.albumId}').entries) if (shown('${e.key} ${e.value.first.artist}')) e.key: e.value..sort(track)},
                (n) => n.split('\n').first, (l) => '${l.first.artist}  ·  ${plural(l.length, 'song')}'),
            _Groups({for (final e in _by((s) => s.artist).entries) if (shown(e.key)) e.key: e.value}, (n) => n, (l) => plural(l.length, 'song')),
            _Groups({for (final e in _by((s) => s.folder).entries) if (shown(e.key)) e.key: e.value..sort((a, b) => fold(a.path).compareTo(fold(b.path)))},
                (n) => n.split('/').last, (l) => '${l.first.folder.replaceFirst('/storage/emulated/0/', '')}  ·  ${plural(l.length, 'song')}',
                icon: Icons.folder_outlined),
            _Playlists(_songs!),
            const QueueList(),
          ]),
        ),
      ]),
    );
  }
}

class SearchField extends StatefulWidget {
  const SearchField(this.hint, this.onChanged, {super.key, this.onSubmitted, this.trailing});
  final String hint;
  final ValueChanged<String> onChanged;
  final ValueChanged<String>? onSubmitted;
  final Widget? trailing;
  @override
  State<SearchField> createState() => _SearchFieldState();
}

class _SearchFieldState extends State<SearchField> {
  final _text = TextEditingController();
  @override
  void dispose() {
    _text.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => Padding(
        padding: const EdgeInsets.fromLTRB(16, 8, 8, 4),
        child: Row(children: [
          Expanded(
            child: TextField(
              controller: _text,
              textInputAction: TextInputAction.search,
              onChanged: (t) {
                setState(() {});
                widget.onChanged(t.trim());
              },
              onSubmitted: (t) => widget.onSubmitted?.call(t.trim()),
              decoration: InputDecoration(
                hintText: widget.hint,
                isDense: true,
                filled: true,
                prefixIcon: const Icon(Icons.search),
                border: OutlineInputBorder(borderRadius: BorderRadius.circular(28), borderSide: BorderSide.none),
                suffixIcon: _text.text.isEmpty
                    ? null
                    : IconButton(
                        tooltip: 'Clear',
                        icon: const Icon(Icons.close),
                        onPressed: () {
                          setState(_text.clear);
                          widget.onChanged('');
                          widget.onSubmitted?.call('');
                        }),
              ),
            ),
          ),
          widget.trailing ?? const SizedBox(width: 8),
        ]),
      );
}

class _Art extends StatelessWidget {
  const _Art(this.song);
  final Song song;
  @override
  Widget build(BuildContext context) =>
      ClipRRect(borderRadius: BorderRadius.circular(8), child: SizedBox.square(dimension: 48, child: PhonePicture('art', song.albumId)));
}

class SongList extends StatelessWidget {
  const SongList(this.songs, {super.key, this.playlist});
  final List<Song> songs;
  final String? playlist;

  @override
  Widget build(BuildContext context) => ListenableBuilder(
        listenable: music,
        builder: (context, _) => ListView.builder(
          itemCount: songs.length,
          itemExtent: 68,
          itemBuilder: (context, i) {
            final s = songs[i], on = music.song?.id == s.id;
            return ListTile(
              leading: _Art(s),
              title: Text(s.title, maxLines: 1, overflow: TextOverflow.ellipsis, style: on ? TextStyle(color: Theme.of(context).colorScheme.primary) : null),
              subtitle: Text('${s.artist}  ·  ${clock(s.length)}', maxLines: 1, overflow: TextOverflow.ellipsis),
              trailing: IconButton(tooltip: 'More', icon: const Icon(Icons.more_vert), onPressed: () => songMenu(context, [s], playlist: playlist, at: i)),
              onTap: () => music.playAll(songs, i),
              onLongPress: () => songMenu(context, [s], playlist: playlist, at: i),
            );
          },
        ),
      );
}

Map<String, List<int>> _lists() => {
      for (final e in store.get<Map>('playlists', const {}).entries) '${e.key}': [for (final i in e.value as List) (i as num).toInt()],
    };

Future<String?> _askName(BuildContext context) {
  final text = TextEditingController();
  return showDialog<String>(
    context: context,
    builder: (context) => AlertDialog(
      title: const Text('New playlist'),
      content: TextField(controller: text, autofocus: true, decoration: const InputDecoration(labelText: 'Name'), onSubmitted: (t) => Navigator.pop(context, t.trim())),
      actions: [
        TextButton(onPressed: () => Navigator.pop(context), child: const Text('Cancel')),
        FilledButton(onPressed: () => Navigator.pop(context, text.text.trim()), child: const Text('Create')),
      ],
    ),
  );
}

Future<void> songMenu(BuildContext context, List<Song> songs, {String? playlist, int at = 0}) async {
  final title = songs.length == 1 ? songs.first.title : plural(songs.length, 'song');
  final what = await pickFrom(context, title, [
    if (songs.length == 1) ('like', music.liked(songs.first) ? 'Take out of favourites' : 'Add to favourites'),
    ('next', 'Play next'), ('last', 'Add to queue'), ('list', 'Add to a playlist'), if (playlist != null) ('out', 'Take out of $playlist'),
  ]);
  if (what == null || !context.mounted) return;
  switch (what) {
    case 'like':
      music.like(songs.first);
    case 'next':
      music.addNext(songs);
      toast(context, 'Plays next');
    case 'last':
      music.addLast(songs);
      toast(context, 'Added to the queue');
    case 'out':
      final all = _lists();
      if (at < (all[playlist]?.length ?? 0)) all[playlist]!.remove(songs.first.id);
      store.set('playlists', all);
    case 'list':
      final all = _lists();
      var name = await pickFrom(context, 'Add to a playlist', [('\n', 'New playlist…'), for (final n in all.keys) (n, n)]);
      if (name == '\n' && context.mounted) name = await _askName(context);
      if (name == null || name.isEmpty) return;
      (all[name] ??= []).addAll([for (final s in songs) s.id]);
      store.set('playlists', all);
      if (context.mounted) toast(context, 'Added to $name');
  }
}

class _Favourites extends StatelessWidget {
  const _Favourites(this.songs);
  final List<Song> songs;
  @override
  Widget build(BuildContext context) => ListenableBuilder(
        listenable: music,
        builder: (context, _) {
          final byId = {for (final s in songs) s.id: s};
          final rows = [for (final i in music.favourites) ?byId[i]];
          return rows.isEmpty ? const Message('No favourites yet. Tap the heart of the song that plays.', icon: Icons.favorite_outline) : SongList(rows);
        },
      );
}

class _Heart extends StatelessWidget {
  const _Heart(this.song);
  final Song song;
  @override
  Widget build(BuildContext context) {
    final on = music.liked(song);
    return IconButton(
        tooltip: on ? 'Take out of favourites' : 'Add to favourites', color: on ? Theme.of(context).colorScheme.primary : null,
        icon: Icon(on ? Icons.favorite : Icons.favorite_outline), onPressed: () => music.like(song));
  }
}

class _Groups extends StatelessWidget {
  const _Groups(this.groups, this.name, this.about, {this.icon});
  final Map<String, List<Song>> groups;
  final String Function(String) name;
  final String Function(List<Song>) about;
  final IconData? icon;

  @override
  Widget build(BuildContext context) {
    final names = groups.keys.toList();
    if (names.isEmpty) return const Message('Nothing here.');
    return ListView.builder(
      itemCount: names.length,
      itemExtent: 68,
      itemBuilder: (context, i) {
        final songs = groups[names[i]]!;
        return ListTile(
          leading: icon == null ? _Art(songs.first) : SizedBox.square(dimension: 48, child: Icon(icon)),
          title: Text(name(names[i]), maxLines: 1, overflow: TextOverflow.ellipsis),
          subtitle: Text(about(songs), maxLines: 1, overflow: TextOverflow.ellipsis),
          onTap: () => _open(context, name(names[i]), songs),
          onLongPress: () => songMenu(context, songs),
        );
      },
    );
  }
}

void _open(BuildContext context, String title, List<Song> songs, {String? playlist}) =>
    Navigator.push(context, MaterialPageRoute<void>(builder: (_) => _GroupPage(title, songs, playlist)));

class _GroupPage extends StatelessWidget {
  const _GroupPage(this.title, this.songs, this.playlist);
  final String title;
  final List<Song> songs;
  final String? playlist;

  @override
  Widget build(BuildContext context) => Scaffold(
        appBar: AppBar(title: Text(title), actions: [
          IconButton(tooltip: 'More', icon: const Icon(Icons.more_vert), onPressed: songs.isEmpty ? null : () => songMenu(context, songs)),
        ]),
        body: ListenableBuilder(
          listenable: store,
          builder: (context, _) {
            final byId = {for (final s in songs) s.id: s};
            final rows = playlist == null ? songs : [for (final i in _lists()[playlist] ?? const <int>[]) ?byId[i]];
            return rows.isEmpty ? const Message('No songs in here.') : SongList(rows, playlist: playlist);
          },
        ),
        floatingActionButton: songs.isEmpty
            ? null
            : FloatingActionButton.extended(onPressed: () => music.playAll(songs), icon: const Icon(Icons.play_arrow), label: const Text('Play all')),
        bottomNavigationBar: const SafeArea(child: MusicBar()),
      );
}

class _Playlists extends StatelessWidget {
  const _Playlists(this.all);
  final List<Song> all;

  @override
  Widget build(BuildContext context) => ListenableBuilder(
        listenable: store,
        builder: (context, _) {
          final lists = _lists();
          final byId = {for (final s in all) s.id: s};
          return ListView(children: [
            ListTile(
              leading: const SizedBox.square(dimension: 48, child: Icon(Icons.add)),
              title: const Text('New playlist'),
              onTap: () async {
                final name = await _askName(context);
                if (name != null && name.isNotEmpty) store.set('playlists', {name: <int>[], ..._lists()});
              },
            ),
            for (final e in lists.entries)
              ListTile(
                leading: const SizedBox.square(dimension: 48, child: Icon(Icons.queue_music)),
                title: Text(e.key),
                subtitle: Text(plural(e.value.where(byId.containsKey).length, 'song')),
                onTap: () => _open(context, e.key, [for (final i in e.value) ?byId[i]], playlist: e.key),
                trailing: IconButton(
                  tooltip: 'Delete playlist',
                  icon: const Icon(Icons.delete_outline),
                  onPressed: () async {
                    final yes = await pickFrom(context, 'Delete ${e.key}? The songs stay on the phone.', [(true, 'Delete'), (false, 'Keep')]);
                    if (yes ?? false) store.set('playlists', _lists()..remove(e.key));
                  },
                ),
              ),
          ]);
        },
      );
}

class QueueList extends StatelessWidget {
  const QueueList({super.key});

  @override
  Widget build(BuildContext context) => ListenableBuilder(
        listenable: music,
        builder: (context, _) {
          final rows = music.queued.rows;
          if (rows.isEmpty) return const Message('The queue is empty. Tap a song to start.', icon: Icons.queue_music);
          return ReorderableListView.builder(
            itemCount: rows.length,
            onReorderItem: music.move,
            itemBuilder: (context, i) {
              final s = rows[i].song, on = i == music.queued.at;
              return ListTile(
                key: ObjectKey(rows[i]),
                leading: _Art(s),
                title: Text(s.title, maxLines: 1, overflow: TextOverflow.ellipsis, style: on ? TextStyle(color: Theme.of(context).colorScheme.primary) : null),
                subtitle: Text(s.artist, maxLines: 1, overflow: TextOverflow.ellipsis),
                trailing: on
                    ? Icon(Icons.graphic_eq, color: Theme.of(context).colorScheme.primary)
                    : IconButton(tooltip: 'Take out', icon: const Icon(Icons.close), onPressed: () => music.removeAt(i)),
                onTap: () => music.jump(i),
              );
            },
          );
        },
      );
}

void _openPlayer(BuildContext context) => showModalBottomSheet<void>(
    context: context, isScrollControlled: true, useSafeArea: true, showDragHandle: true, builder: (_) => const NowPlaying());

class _Progress extends StatelessWidget {
  const _Progress();
  @override
  Widget build(BuildContext context) => ValueListenableBuilder(
        valueListenable: music.position,
        builder: (context, p, _) => LinearProgressIndicator(
            minHeight: 2, backgroundColor: Theme.of(context).colorScheme.outline, color: Theme.of(context).colorScheme.secondary,
            value: music.length > Duration.zero ? (p.inMilliseconds / music.length.inMilliseconds).clamp(0, 1) : 0),
      );
}

/// The song that plays, very small at the top of the other sections.
class SmallBar extends StatelessWidget {
  const SmallBar({super.key});

  @override
  Widget build(BuildContext context) => ListenableBuilder(
        listenable: music,
        builder: (context, _) {
          final s = music.song, c = Theme.of(context).colorScheme;
          if (s == null) return const SizedBox();
          Widget button(String tip, IconData icon, VoidCallback what) => IconButton(
              tooltip: tip, iconSize: 20, icon: Icon(icon), onPressed: what,
              style: IconButton.styleFrom(padding: EdgeInsets.zero, fixedSize: const Size(48, 36), minimumSize: Size.zero, tapTargetSize: MaterialTapTargetSize.shrinkWrap));
          return Material(
            color: c.surfaceContainerHigh,
            child: InkWell(
              onTap: () => _openPlayer(context),
              child: Column(mainAxisSize: MainAxisSize.min, children: [
                Row(children: [
                  const SizedBox(width: 12),
                  Icon(Icons.music_note, size: 16, color: c.primary),
                  const SizedBox(width: 6),
                  Expanded(child: Text('${s.title}  ·  ${s.artist}', maxLines: 1, overflow: TextOverflow.ellipsis, style: Theme.of(context).textTheme.bodySmall)),
                  button(music.playing ? 'Pause' : 'Play', music.playing ? Icons.pause : Icons.play_arrow, music.playing ? music.pause : music.play),
                  button('Next', Icons.skip_next, music.skipToNext),
                ]),
                const _Progress(),
              ]),
            ),
          );
        },
      );
}

/// The song that plays, below the Music section.
class MusicBar extends StatelessWidget {
  const MusicBar({super.key});

  @override
  Widget build(BuildContext context) => ListenableBuilder(
        listenable: music,
        builder: (context, _) {
          final s = music.song;
          if (s == null) return const SizedBox();
          final c = Theme.of(context).colorScheme;
          return Material(
            color: c.surfaceContainerHigh,
            child: InkWell(
              onTap: () => _openPlayer(context),
              child: Column(mainAxisSize: MainAxisSize.min, children: [
                const _Progress(),
                ListTile(
                  dense: true,
                  leading: _Art(s),
                  title: Text(s.title, maxLines: 1, overflow: TextOverflow.ellipsis),
                  subtitle: Text(s.artist, maxLines: 1, overflow: TextOverflow.ellipsis),
                  trailing: Row(mainAxisSize: MainAxisSize.min, children: [
                    _Heart(s),
                    IconButton(
                        tooltip: music.playing ? 'Pause' : 'Play',
                        icon: Icon(music.playing ? Icons.pause : Icons.play_arrow),
                        onPressed: music.playing ? music.pause : music.play),
                    IconButton(tooltip: 'Next', icon: const Icon(Icons.skip_next), onPressed: music.skipToNext),
                  ]),
                ),
              ]),
            ),
          );
        },
      );
}

class NowPlaying extends StatelessWidget {
  const NowPlaying({super.key});

  @override
  Widget build(BuildContext context) => SafeArea(
        top: false, // the sheet itself only keeps clear of the top: the phone's own buttons would cover these
        child: DefaultTabController(
          length: 2,
          child: Column(children: [
            const TabBar(tabs: [Tab(text: 'Playing'), Tab(text: 'Queue')]),
            Expanded(child: TabBarView(children: [ListenableBuilder(listenable: music, builder: (context, _) => _now(context)), const QueueList()])),
          ]),
        ),
      );

  Widget _now(BuildContext context) {
    final s = music.song, c = Theme.of(context).colorScheme;
    if (s == null) return const SizedBox();
    return Padding(
      padding: const EdgeInsets.all(24),
      child: Column(spacing: 12, children: [
        Expanded(
          child: Center(
            child: AspectRatio(
              aspectRatio: 1,
              child: ClipRRect(borderRadius: BorderRadius.circular(20), child: PhonePicture('art', s.albumId, size: 720)),
            ),
          ),
        ),
        Text(s.title, style: Theme.of(context).textTheme.titleLarge, maxLines: 2, textAlign: TextAlign.center, overflow: TextOverflow.ellipsis),
        Text('${s.artist}  ·  ${s.album}', style: TextStyle(color: c.onSurfaceVariant), maxLines: 1, overflow: TextOverflow.ellipsis),
        Row(mainAxisAlignment: MainAxisAlignment.spaceEvenly, children: [
          _Heart(s),
          TextButton.icon(
              icon: const Icon(Icons.tune), label: Text(music.speed == 1 ? 'Speed and EQ' : '${_times(music.speed)} and EQ'),
              onPressed: () => showModalBottomSheet<void>(
                  // sliders that go up and down: the sheet must not follow the finger
                  context: context, isScrollControlled: true, useSafeArea: true, enableDrag: false, builder: (_) => const SoundPanel())),
          IconButton(tooltip: 'Add to a playlist', icon: const Icon(Icons.playlist_add), onPressed: () => songMenu(context, [s])),
        ]),
        ValueListenableBuilder(valueListenable: music.position, builder: (_, p, _) => SeekBar(p, music.length, music.seek)),
        Row(mainAxisAlignment: MainAxisAlignment.spaceEvenly, children: [
          IconButton(
              tooltip: 'Shuffle', isSelected: music.queued.shuffled, color: music.queued.shuffled ? c.primary : null,
              icon: const Icon(Icons.shuffle), onPressed: music.toggleShuffle),
          IconButton(tooltip: 'Previous', iconSize: 36, icon: const Icon(Icons.skip_previous), onPressed: music.skipToPrevious),
          IconButton.filled(
              tooltip: music.playing ? 'Pause' : 'Play', iconSize: 44,
              icon: Icon(music.playing ? Icons.pause : Icons.play_arrow), onPressed: music.playing ? music.pause : music.play),
          IconButton(tooltip: 'Next', iconSize: 36, icon: const Icon(Icons.skip_next), onPressed: music.skipToNext),
          IconButton(
              tooltip: 'Repeat: ${music.queued.repeat.name}', color: music.queued.repeat == Repeat.off ? null : c.primary,
              icon: Icon(music.queued.repeat == Repeat.one ? Icons.repeat_one : Icons.repeat), onPressed: music.nextRepeat),
        ]),
      ]),
    );
  }
}

String _times(double speed) => '${speed.toStringAsFixed(2).replaceFirst(RegExp(r'0$'), '')}×';

/// Speed and equaliser of the music.
class SoundPanel extends StatelessWidget {
  const SoundPanel({super.key});

  @override
  Widget build(BuildContext context) => SafeArea(
        top: false,
        child: ListenableBuilder(
          listenable: music,
          builder: (context, _) {
            final text = Theme.of(context).textTheme;
            return SingleChildScrollView(
              padding: const EdgeInsets.fromLTRB(16, 8, 8, 16),
              child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
                Row(children: [
                  Expanded(child: Text('Speed: ${_times(music.speed)}', style: text.titleMedium)),
                  if (music.speed != 1) TextButton(onPressed: () => music.tune(speed: 1), child: const Text('Normal')),
                  IconButton(tooltip: 'Close', icon: const Icon(Icons.close), onPressed: () => Navigator.pop(context)),
                ]),
                Slider(min: .5, max: 2, divisions: 30, value: music.speed, onChanged: (v) => music.tune(speed: (v * 20).round() / 20)),
                SwitchListTile(
                    contentPadding: const EdgeInsets.only(right: 8), dense: true, title: const Text('Slower also sounds deeper'),
                    value: music.deeper, onChanged: (v) => music.tune(deeper: v)),
                const SizedBox(height: 8),
                Text('Equaliser', style: text.titleMedium),
                const SizedBox(height: 8),
                SingleChildScrollView(
                  scrollDirection: Axis.horizontal,
                  child: Row(spacing: 8, children: [
                    for (final MapEntry(:key, :value) in eqPresets.entries)
                      ChoiceChip(
                          label: Text(key), showCheckmark: false, selected: [for (var i = 0; i < value.length; i++) value[i] == music.eq[i]].every((x) => x),
                          onSelected: (_) => music.tune(eq: [...value])),
                  ]),
                ),
                const SizedBox(height: 8),
                SizedBox(
                  height: 210,
                  child: Row(children: [
                    for (final (i, hz) in eqBands.indexed)
                      Expanded(
                        child: Column(children: [
                          Text(music.eq[i] > 0 ? '+${music.eq[i]}' : '${music.eq[i]}', style: text.labelSmall),
                          Expanded(
                            child: RotatedBox(
                              quarterTurns: 3,
                              child: SliderTheme(
                                data: SliderTheme.of(context).copyWith(overlayShape: const RoundSliderOverlayShape(overlayRadius: 16), trackHeight: 4),
                                child: Slider(
                                    min: -12, max: 12, divisions: 24, value: music.eq[i].toDouble(), semanticFormatterCallback: (v) => '$hz hertz, ${v.round()}',
                                    onChanged: (v) => music.tune(eq: [...music.eq]..[i] = v.round())),
                              ),
                            ),
                          ),
                          Text(hz < 1000 ? '$hz' : '${hz ~/ 1000}k', style: text.labelSmall),
                        ]),
                      ),
                  ]),
                ),
              ]),
            );
          },
        ),
      );
}

/// Follows the finger, and jumps when it is lifted.
class SeekBar extends StatefulWidget {
  const SeekBar(this.at, this.of, this.onSeek, {super.key, this.onTouch});
  final Duration at, of;
  final ValueChanged<Duration> onSeek;
  final VoidCallback? onTouch;
  @override
  State<SeekBar> createState() => _SeekBarState();
}

class _SeekBarState extends State<SeekBar> {
  double? _held;

  @override
  Widget build(BuildContext context) {
    final most = widget.of.inMilliseconds.toDouble();
    final at = _held ?? widget.at.inMilliseconds.toDouble();
    return Row(children: [
      Text(clock(Duration(milliseconds: at.round()))),
      Expanded(
        child: SizedBox(
          height: 48, // a slider takes all the height it is offered: over a video that was the whole screen, with every tap on it
          child: Slider(
          value: most <= 0 ? 0 : at.clamp(0, most),
          max: most <= 0 ? 1 : most,
          onChanged: most <= 0
              ? null
              : (v) {
                  widget.onTouch?.call();
                  setState(() => _held = v);
                },
          onChangeEnd: (v) {
            setState(() => _held = null);
            widget.onSeek(Duration(milliseconds: v.round()));
          },
          ),
        ),
      ),
      Text(clock(widget.of)),
    ]);
  }
}
