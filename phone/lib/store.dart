/// Settings, My list and where things stopped: one small JSON file.
library;

import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter/foundation.dart';

class Store extends ChangeNotifier {
  Store(this._file) {
    try {
      final data = jsonDecode(_file.readAsStringSync());
      if (data is Map<String, dynamic>) _values = data;
    } on Object {
      // the first start, or a damaged file: the usual settings
    }
  }

  final File _file;
  Map<String, dynamic> _values = {};
  Timer? _later;

  T get<T>(String key, T usual) {
    final v = _values[key];
    return v is T ? v : usual;
  }

  List<Map<String, dynamic>> maps(String key) => [for (final x in get<List>(key, const [])) if (x is Map) Map<String, dynamic>.from(x)];

  /// quiet: nobody needs to redraw, as for the place in a film every few seconds.
  void set(String key, Object? value, {bool quiet = false}) {
    _values[key] = value;
    _later ??= Timer(const Duration(milliseconds: 600), flush);
    if (!quiet) notifyListeners();
  }

  void flush() {
    _later?.cancel();
    _later = null;
    try {
      final fresh = File('${_file.path}.new')..writeAsStringSync(jsonEncode(_values), flush: true);
      fresh.renameSync(_file.path);
    } on FileSystemException catch (e) {
      debugPrint('Settings were not saved: $e');
    }
  }

  // ---- videos and streams: where they stopped. pos 0: seen to the end
  Map<String, dynamic> get progress => get<Map>('progress', const {}).cast<String, dynamic>();

  void note(String id, String part, String label, Duration at, Duration of) {
    if (id.isEmpty || of <= Duration.zero) return;
    final left = of - at;
    final done = left < const Duration(minutes: 2) && left.inMilliseconds < of.inMilliseconds * .07 || left.inMilliseconds < of.inMilliseconds * .03;
    final all = {...progress}..remove(id);
    all[id] = {'ident': part, 'label': label, 'pos': done ? 0 : at.inSeconds, 'dur': of.inSeconds};
    while (all.length > 1000) {
      all.remove(all.keys.first);
    }
    set('progress', all, quiet: true);
  }
}
