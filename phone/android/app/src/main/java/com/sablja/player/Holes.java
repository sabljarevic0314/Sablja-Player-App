package com.sablja.player;

import java.io.File;
import java.io.IOException;

/** Holes in files: cpp/holes.c. */
final class Holes {
    private Holes() { }

    static void punch(File file, long start, long end) throws IOException {
        int trouble;
        try {
            System.loadLibrary("holes");
            trouble = give(file.getPath(), start, end - start);
        } catch (UnsatisfiedLinkError e) {
            throw new IOException(e);
        }
        if (trouble != 0) throw new IOException("No hole: error " + trouble);
    }

    private static native int give(String path, long start, long length);
}
