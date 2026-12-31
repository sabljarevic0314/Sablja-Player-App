library;

import 'package:flutter/material.dart';
import 'package:url_launcher/url_launcher.dart';

import 'app.dart';
import 'sources.dart';
import 'text.dart';

class SettingsPage extends StatelessWidget {
  const SettingsPage({super.key});

  @override
  Widget build(BuildContext context) => ListenableBuilder(
        listenable: store,
        builder: (context, _) {
          Widget choice<T extends Object>(String title, String key, T usual, List<(T, String)> rows, [String? about]) {
            final now = store.get<T>(key, usual);
            final text = rows.where((r) => r.$1 == now).firstOrNull?.$2 ?? '$now';
            return ListTile(
              title: Text(title),
              subtitle: Text(about == null ? text : '$text\n$about'),
              onTap: () async {
                final v = await pickFrom<T>(context, title, rows, now: now);
                if (v != null) store.set(key, v);
              },
            );
          }

          Widget head(String text) => Padding(
              padding: const EdgeInsets.fromLTRB(16, 20, 16, 4),
              child: Text(text, style: Theme.of(context).textTheme.titleSmall?.copyWith(color: Theme.of(context).colorScheme.primary)));
          final tongues = [('', 'As the video has it'), for (final l in languages.keys) (l, l)];
          return ListView(padding: const EdgeInsets.only(bottom: 24), children: [
            head('Look'),
            choice('Colours', 'theme', 'Black', const [('Black', 'Neon on black'), ('White', 'The same on white')]),
            head('Videos and streams'),
            choice('Sound language', 'audio_lang', '', tongues),
            choice('Subtitle language', 'sub_lang', '', tongues, 'Also taken from a subtitle add-on when the video has none'),
            choice('Subtitle size', 'sub_size', 100, const [(70, 'Small'), (100, 'Usual'), (130, 'Large'), (170, 'Very large'), (220, 'Huge')], 'Finer steps are in the player: Subtitles, Size and position'),
            choice('Subtitle height', 'sub_up', 3, const [(0, 'At the very bottom'), (3, 'Usual'), (10, 'Higher'), (20, 'Much higher')]),
            head('Streaming'),
            choice('Picture size shown first', 'stream_quality', 'all', [('all', 'All sources'), for (final s in sizes.take(4)) (s, s)],
                'In the list of sources. A larger picture takes much more mobile data'),
            choice('Least number of seeders', 'stream_seeders', 0, [for (final n in seederChoices) (n, n == 0 ? 'Any' : 'At least $n')]),
            head('Storage'),
            const _Storage(),
            head('About'),
            ListTile(
              title: const Text('Sablja Player $appVersion for Android'),
              subtitle: const Text('github.com/sabljarevic0314/Sablja-Player-App'),
              onTap: () => launchUrl(Uri.parse('https://github.com/sabljarevic0314/Sablja-Player-App'), mode: LaunchMode.externalApplication),
            ),
            ListTile(title: const Text('Licences'), onTap: () => showLicensePage(context: context, applicationName: 'Sablja Player', applicationVersion: appVersion)),
          ]);
        },
      );
}

class _Storage extends StatefulWidget {
  const _Storage();
  @override
  State<_Storage> createState() => _StorageState();
}

class _StorageState extends State<_Storage> {
  late Future<int> _size = posters.size();

  @override
  Widget build(BuildContext context) => FutureBuilder(
        future: _size,
        builder: (context, s) => ListTile(
          title: Text('Posters: ${((s.data ?? 0) / 1e6).toStringAsFixed(1)} MB'),
          subtitle: const Text('At most 40 MB. What a stream keeps on the phone is deleted when you leave it.'),
          trailing: TextButton(
              onPressed: () async {
                await posters.clear();
                if (mounted) setState(() => _size = posters.size());
              },
              child: const Text('Delete')),
        ),
      );
}
