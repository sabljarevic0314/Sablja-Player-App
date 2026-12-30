/// The order in which songs play. No sound in here.
library;

import 'dart:math';

enum Repeat { off, all, one }

class PlayQueue<T extends Object> {
  PlayQueue([this._random]);
  final Random? _random;
  List<T> _rows = [];
  List<T> _plain = []; // the order before shuffling
  int at = -1;
  bool shuffled = false;
  Repeat repeat = Repeat.off;

  List<T> get rows => List.unmodifiable(_rows);
  int get length => _rows.length;
  T? get now => at >= 0 && at < _rows.length ? _rows[at] : null;

  void fill(List<T> rows, int start) {
    _rows = [...rows];
    _plain = [...rows];
    at = rows.isEmpty ? -1 : start.clamp(0, rows.length - 1);
    if (shuffled && rows.isNotEmpty) {
      final first = _rows.removeAt(at);
      _rows.shuffle(_random);
      _rows.insert(0, first);
      at = 0;
    }
  }

  void shuffle(bool on) {
    if (on == shuffled) return;
    shuffled = on;
    final song = now;
    if (song == null) return;
    if (on) {
      _plain = [..._rows];
      final rest = _rows.sublist(at + 1)..shuffle(_random);
      _rows = [..._rows.sublist(0, at + 1), ...rest];
    } else {
      _rows = [..._plain];
      at = max(0, _rows.indexWhere((x) => identical(x, song)));
    }
  }

  /// What comes by itself after the song in use; -1: nothing.
  int get following => _rows.isEmpty
      ? -1
      : repeat == Repeat.one
          ? at
          : at + 1 < _rows.length ? at + 1 : repeat == Repeat.all ? 0 : -1;

  /// Where the Next button leads; it leaves a song that repeats.
  int step(int by) {
    if (_rows.isEmpty) return -1;
    final to = at + by;
    if (to >= 0 && to < _rows.length) return to;
    return repeat == Repeat.off ? -1 : to % _rows.length;
  }

  void playNext(List<T> songs) {
    _rows.insertAll(at + 1, songs);
    final here = now == null ? -1 : _plain.indexWhere((x) => identical(x, now));
    _plain.insertAll(here + 1, songs);
    if (at < 0) at = 0;
  }

  void add(List<T> songs) {
    _rows.addAll(songs);
    _plain.addAll(songs);
    if (at < 0 && _rows.isNotEmpty) at = 0;
  }

  /// Not the one in use.
  void removeAt(int i) {
    if (i == at) return;
    final gone = _rows.removeAt(i);
    _plain.removeWhere((x) => identical(x, gone));
    if (i < at) at--;
  }

  void move(int from, int to) {
    final song = now;
    _rows.insert(to, _rows.removeAt(from));
    at = _rows.indexWhere((x) => identical(x, song));
    if (!shuffled) _plain = [..._rows];
  }
}
