package com.sablja.player;

import java.io.File;
import java.io.IOException;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URI;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Arrays;
import java.util.List;
import java.util.Map;
import java.util.Random;

import org.libtorrent4j.SessionManager;
import org.libtorrent4j.SessionParams;
import org.libtorrent4j.SettingsPack;
import org.libtorrent4j.TorrentBuilder;
import org.libtorrent4j.TorrentHandle;
import org.libtorrent4j.TorrentInfo;

/**
 * Tries Torrents.java on a PC: a second session shares two small random files, and they are read as the player would.
 * tools\check_torrents.ps1 runs it.
 */
public final class TorrentCheck {
    static int failed;

    static void check(String what, boolean ok) {
        System.out.println((ok ? "ok    " : "FAIL  ") + what);
        if (!ok) failed++;
    }

    static byte[] get(String url, String range, int[] code) throws IOException {
        HttpURLConnection c = (HttpURLConnection) URI.create(url).toURL().openConnection();
        c.setReadTimeout(8_000);
        if (range != null) c.setRequestProperty("Range", range);
        code[0] = c.getResponseCode();
        if (code[0] >= 400) return new byte[0];
        try (InputStream in = c.getInputStream()) { return in.readAllBytes(); }
    }

    static int filesIn(File f) {
        File[] in = f.listFiles();
        if (in == null) return f.isFile() ? 1 : 0;
        int n = 0;
        for (File x : in) n += filesIn(x);
        return n;
    }

    public static void main(String[] a) throws Exception {
        for (boolean holes : new boolean[]{true, false}) {
            System.out.println(holes ? "--- watched parts are punched out" : "--- what stays is copied");
            run(Path.of(a[0]).resolve(holes ? "a" : "b"), holes);
        }
        System.out.println(failed == 0 ? "all fine" : failed + " failed");
        Runtime.getRuntime().halt(failed == 0 ? 0 : 1);
    }

    static void run(Path dir, boolean holes) throws Exception {
        Path share = Files.createDirectories(dir.resolve("seed/show"));
        byte[] one = new byte[3_000_123], two = new byte[24_000_777];
        new Random(1).nextBytes(one);
        new Random(2).nextBytes(two);
        Files.write(share.resolve("Show S01E01.mkv"), one);
        Files.write(share.resolve("Show S01E02.mkv"), two);
        TorrentInfo ti = new TorrentInfo(new TorrentBuilder().path(share.toFile()).pieceSize(64 * 1024)
                .flags(TorrentBuilder.V1_ONLY).generate().entry().bencode());
        SettingsPack sp = new SettingsPack();
        sp.listenInterfaces("127.0.0.1:0");
        sp.setEnableDht(false);
        sp.setEnableLsd(false);
        SessionManager seeder = new SessionManager(false);
        seeder.start(new SessionParams(sp));
        seeder.download(ti, share.getParent().toFile());
        boolean seeds = false;
        for (int i = 0; i < 100 && !seeds; i++) {
            Thread.sleep(50);
            TorrentHandle h = seeder.find(ti.infoHash());
            seeds = h != null && h.status().isSeeding();
        }
        check("the seeder shares", seeds);

        Torrents t = new Torrents(dir.resolve("play").toFile());
        t.urgent = 256 * 1024;
        t.ahead = 1024 * 1024;
        t.behind = 512 * 1024;
        t.spare = 1024 * 1024;
        t.tail = 128 * 1024;
        t.margin = 256 * 1024;
        t.listen = "127.0.0.1:0";
        t.lookAround = false;           // another run of this check on the same PC would be found
        long[] given = {0};
        // a PC has no such holes: zeros in their place, which must never reach the player
        if (holes) t.puncher = (f, start, end) -> {
            try (java.io.RandomAccessFile x = new java.io.RandomAccessFile(f, "rw")) {
                x.seek(start);
                x.write(new byte[(int) (end - start)]);
                given[0] += end - start;
            }
        };
        String hash = ti.infoHash().toHex(), magnet = "magnet:?xt=urn:btih:" + hash + "&x.pe=127.0.0.1:" + seeder.swig().listen_port();
        try {
            long began = System.nanoTime();
            List<Map<String, Object>> files = t.files(hash, magnet, 20_000);
            check("both files are told (" + (System.nanoTime() - began) / 1_000_000 + " ms)", files.size() == 2);
            int first = -1, second = -1;
            for (Map<String, Object> f : files) {
                if (f.get("path").toString().endsWith("E01.mkv")) first = (int) f.get("index");
                if (f.get("path").toString().endsWith("E02.mkv")) second = (int) f.get("index");
            }
            int[] code = {0};
            String url = t.play(second);
            byte[] end = get(url, "bytes=" + (two.length - 1000) + "-", code);
            check("the end, asked for first", code[0] == 206 && Arrays.equals(end, Arrays.copyOfRange(two, two.length - 1000, two.length)));
            began = System.nanoTime();
            boolean start = Arrays.equals(get(url, "bytes=0-899999", code), Arrays.copyOf(two, 900_000));
            check("the first part (" + (System.nanoTime() - began) / 1_000_000 + " ms)", start);
            int least = 99;
            for (int i = 0; i < 30; i++) {
                Thread.sleep(100);
                least = Math.min(least, (int) t.facts().get("peers"));
            }
            check("people stay while the stretch ahead is full", least > 0);
            began = System.nanoTime();
            byte[] all = get(url, null, code);
            long ms = (System.nanoTime() - began) / 1_000_000;
            check("the whole film, byte for byte (" + ms + " ms, " + all.length / Math.max(1, ms) / 1000 + " MB/s)", Arrays.equals(all, two) && code[0] == 200);
            for (int i = 0; i < 40 && (int) t.facts().get("trims") == 0; i++) Thread.sleep(100);
            check("watched parts were given back, " + t.facts().get("trims") + " times", (int) t.facts().get("trims") > 0 && (!holes || given[0] > 0));
            check("a jump back to what was given back", Arrays.equals(get(url, "bytes=100000-300000", code), Arrays.copyOfRange(two, 100000, 300001)));
            check("the last bytes, as bytes=-500", Arrays.equals(get(url, "bytes=-500", code), Arrays.copyOfRange(two, two.length - 500, two.length)));
            get(url, "bytes=99999999-", code);
            check("a place outside the file is refused", code[0] == 416);
            get(url.replaceFirst("/[0-9a-f]{32}/", "/00000000000000000000000000000000/"), null, code);
            check("nobody without the secret gets in", code[0] == 404);
            check("same torrent, next episode", t.files(hash, magnet, 5000).size() == 2);
            check("the other episode, byte for byte", Arrays.equals(get(t.play(first), null, code), one));
            t.stop();
            check("nothing stays after it", filesIn(dir.resolve("play").toFile()) == 0);
            String nobody = "0000000000000000000000000000000000000001";
            Thread waiter = new Thread(() -> {
                try {
                    t.files(nobody, "magnet:?xt=urn:btih:" + nobody, 60_000);
                } catch (IOException e) {
                    // expected
                }
            });
            waiter.start();
            Thread.sleep(500);
            t.stop();
            waiter.join(3000);
            check("waiting ends when it is not wanted any more", !waiter.isAlive());
        } catch (Exception e) {
            e.printStackTrace();
            failed++;
        } finally {
            t.close();
            seeder.stop();
        }
    }
}
