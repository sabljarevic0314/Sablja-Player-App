/// The phone's own side, in MainActivity.kt: its index of music, permissions, picking files, torrents.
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

/// A video the user added to Movies, Series or Clips. It stays where it is on the phone; only its address is kept.
class LocalVideo {
  LocalVideo(this.row);
  final Map<String, dynamic> row;
  String get uri => '${row['uri']}';
  String get kind => '${row['kind'] ?? 'movie'}';

  /// What gives the right to read it: itself, or the folder it was added with.
  String get grant => '${row['grant'] ?? uri}';
  late final Title title = readTitle('${row['name'] ?? ''}');

  /// The series it belongs to: by its name, else by its folder.
  String get show => title.isEpisode && title.name.isNotEmpty ? title.name : '${row['folder'] ?? ''}'.isEmpty ? title.name : '${row['folder']}';
  String get label => title.isEpisode
      ? 'S${'${title.season}'.padLeft(2, '0')}E${'${title.episode}'.padLeft(2, '0')}${title.detail.isEmpty ? '' : '  ·  ${title.detail}'}'
      : title.year > 0 ? '${title.name} (${title.year})' : title.name;
}

abstract final class Native {
  /// May the app read the music on the phone?
  static Future<bool> permission() async => await _channel.invokeMethod<bool>('permission') ?? false;
  static Future<List<Song>> songs() async => [for (final r in await _channel.invokeListMethod<Map>('songs') ?? const <Map>[]) Song(r)];

  /// Videos the user picks, or those of a folder: {uri, name, folder, grant}.
  static Future<List<Map<String, dynamic>>> pickVideos({bool folder = false}) async => [
        for (final r in await _channel.invokeListMethod<Map>(folder ? 'pickFolder' : 'pickVideos') ?? const <Map>[]) r.cast<String, dynamic>(),
      ];
  static Future<void> forget(String grant) => _channel.invokeMethod('forget', grant);

  /// An open file, for the player to read and close.
  static Future<int> openVideo(String uri) async => (await _channel.invokeMethod<int>('openVideo', uri))!;

  /// Keep Wi-Fi at full speed.
  static Future<void> wifi(bool on) => _channel.invokeMethod('wifi', on);

  static Future<Uint8List?> picture(String what, Object id, int size) => _channel.invokeMethod<Uint8List>(what, {'id': id, 'size': size});

  /// The bytes of a file the user picks; null when they pick none.
  static Future<Uint8List?> pick() => _channel.invokeMethod<Uint8List>('pick');

  static Future<List<TorrentFile>> torrentFiles(String key, String magnet) async => [
        for (final f in await _channel.invokeListMethod<Map>('torrentFiles', {'key': key, 'magnet': magnet}) ?? const <Map>[])
          TorrentFile(f['index'] as int, f['path'] as String, (f['size'] as num).toInt()),
      ];
  static Future<void> torrentWarm() => _channel.invokeMethod('torrentWarm');
  static Future<String> torrentPlay(int index) async => (await _channel.invokeMethod<String>('torrentPlay', index))!;
  static Future<void> torrentStop() => _channel.invokeMethod('torrentStop');
  static Future<void> torrentKick() => _channel.invokeMethod('torrentKick');

  /// (people, bytes a second)
  static Future<(int, int)> torrentFacts() async {
    final f = await _channel.invokeMapMethod<String, Object?>('torrentFacts') ?? const {};
    return ((f['peers'] as num? ?? 0).toInt(), (f['rate'] as num? ?? 0).toInt());
  }
}
