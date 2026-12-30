/// The phone's own side, in MainActivity.kt: its index of music and videos, permissions, picking a file, torrents.
library;

import 'package:flutter/services.dart';

import 'sources.dart';
import 'titles.dart';

const _channel = MethodChannel('sablja');

class Song {
  Song(Map row)
      : id = (row['_id'] as num?)?.toInt() ?? 0,
        path = '${row['_data'] ?? ''}',
        title = _known(row['title'], 'Unknown song'),
        artist = _known(row['artist'], 'Unknown artist'),
        album = _known(row['album'], 'Unknown album'),
        albumId = (row['album_id'] as num?)?.toInt() ?? 0,
        // disc 2, track 3 comes as 2003
        track = (row['track'] is num ? row['track'] as num : num.tryParse('${row['track']}'.split('/').first) ?? 0).toInt(),
        length = Duration(milliseconds: (row['duration'] as num?)?.toInt() ?? 0);
  final int id, albumId, track;
  final String path, title, artist, album;
  final Duration length;
  String get folder => path.contains('/') ? path.substring(0, path.lastIndexOf('/')) : '';
  static String _known(Object? v, String none) => v == null || v == '<unknown>' || '$v'.trim().isEmpty ? none : '$v';
}

class LocalVideo {
  LocalVideo(Map row)
      : id = (row['_id'] as num?)?.toInt() ?? 0,
        path = '${row['_data'] ?? ''}',
        length = Duration(milliseconds: (row['duration'] as num?)?.toInt() ?? 0);
  final int id;
  final String path;
  final Duration length;
  late final Title title = readTitle(path);

  /// Filmed with the phone, or sent by somebody: neither a film nor an episode.
  bool get clip =>
      !title.isEpisode &&
      (RegExp(r'/(DCIM|WhatsApp|Telegram|Snapchat|Instagram|Viber|ScreenRecord\w*)', caseSensitive: false).hasMatch(path) ||
          length < const Duration(minutes: 10));
  String get label => title.isEpisode
      ? 'S${'${title.season}'.padLeft(2, '0')}E${'${title.episode}'.padLeft(2, '0')}${title.detail.isEmpty ? '' : '  ·  ${title.detail}'}'
      : title.year > 0 ? '${title.name} (${title.year})' : title.name;
}

abstract final class Native {
  /// kind: audio or video.
  static Future<bool> permission(String kind) async => await _channel.invokeMethod<bool>('permission', kind) ?? false;
  static Future<List<Song>> songs() async => [for (final r in await _channel.invokeListMethod<Map>('songs') ?? const <Map>[]) Song(r)];
  static Future<List<LocalVideo>> videos() async =>
      [for (final r in await _channel.invokeListMethod<Map>('videos') ?? const <Map>[]) LocalVideo(r)];
  static Future<Uint8List?> picture(String what, int id, int size) => _channel.invokeMethod<Uint8List>(what, {'id': id, 'size': size});

  /// The bytes of a file the user picks; null when they pick none.
  static Future<Uint8List?> pick() => _channel.invokeMethod<Uint8List>('pick');

  static Future<List<TorrentFile>> torrentFiles(String key, String magnet) async => [
        for (final f in await _channel.invokeListMethod<Map>('torrentFiles', {'key': key, 'magnet': magnet}) ?? const <Map>[])
          TorrentFile(f['index'] as int, f['path'] as String, (f['size'] as num).toInt()),
      ];
  static Future<String> torrentPlay(int index) async => (await _channel.invokeMethod<String>('torrentPlay', index))!;
  static Future<void> torrentStop() => _channel.invokeMethod('torrentStop');
  static Future<void> torrentKick() => _channel.invokeMethod('torrentKick');

  /// (people, bytes a second)
  static Future<(int, int)> torrentFacts() async {
    final f = await _channel.invokeMapMethod<String, Object?>('torrentFacts') ?? const {};
    return ((f['peers'] as num? ?? 0).toInt(), (f['rate'] as num? ?? 0).toInt());
  }
}
