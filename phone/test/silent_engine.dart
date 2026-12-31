/// The desktop's libmpv for the tests, without sound: a test must never be heard on the PC it runs on.
library;

import 'dart:io';

import 'package:media_kit/media_kit.dart';

/// Call this before any player is made. mpv then plays into nothing (ao=null), at the usual speed.
void startSilentEngine() {
  NativePlayer.test = true;
  MediaKit.ensureInitialized(libmpv: File('../engine/libmpv-2.dll').absolute.path);
}

/// Settings may still be on their way to the file, and Windows deletes nothing that is open.
Future<void> removeAll(Directory dir) async {
  for (var i = 0; dir.existsSync(); i++) {
    try {
      return dir.deleteSync(recursive: true);
    } on FileSystemException {
      if (i == 40) rethrow;
      await Future<void>.delayed(const Duration(milliseconds: 50));
    }
  }
}
