package com.sablja.player;

import java.io.BufferedReader;
import java.io.Closeable;
import java.io.File;
import java.io.IOException;
import java.io.InputStreamReader;
import java.io.OutputStream;
import java.io.RandomAccessFile;
import java.net.InetAddress;
import java.net.ServerSocket;
import java.net.Socket;
import java.net.SocketTimeoutException;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.HashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

import org.libtorrent4j.AddTorrentParams;
import org.libtorrent4j.AlertListener;
import org.libtorrent4j.FileStorage;
import org.libtorrent4j.PeerInfo;
import org.libtorrent4j.PieceIndexBitfield;
import org.libtorrent4j.Priority;
import org.libtorrent4j.SessionManager;
import org.libtorrent4j.SessionParams;
import org.libtorrent4j.SettingsPack;
import org.libtorrent4j.TcpEndpoint;
import org.libtorrent4j.TorrentFlags;
import org.libtorrent4j.TorrentHandle;
import org.libtorrent4j.TorrentInfo;
import org.libtorrent4j.TorrentStatus;
import org.libtorrent4j.alerts.Alert;
import org.libtorrent4j.alerts.AlertType;
import org.libtorrent4j.swig.bitfield;
import org.libtorrent4j.swig.error_code;
import org.libtorrent4j.swig.settings_pack;
import org.libtorrent4j.swig.torrent_info;

/**
 * One torrent at a time, read by the player through a local HTTP address. A stream is not a download: only a stretch in
 * front of the player is fetched, what was watched is taken off the phone, and nothing stays after it.
 * No Android classes in here, so that tools/TorrentCheck.java can try it on a PC.
 */
public final class Torrents implements Closeable {
    private static final String[] TRACKERS = {
            "udp://tracker.opentrackr.org:1337/announce", "udp://open.demonii.com:1337/announce",
            "udp://open.stealth.si:80/announce", "udp://tracker.torrent.eu.org:451/announce",
            "udp://exodus.desync.com:6969/announce"};
    private static final long MB = 1024 * 1024;
    private static final int TRICKLE = 16 * 1024;   // bytes a second
    private static final long IDLE = 5 * 60_000_000_000L;

    // bytes; a test makes them small
    long urgent = 8 * MB;           // asked for with a deadline, in front of the place being read
    long ahead = 160 * MB;          // fetched at most in front of that place
    long margin = 32 * MB;          // wanted beyond that, but only at a trickle: who wants nothing more is sent away by the others
    long behind = 32 * MB;          // stays for a short jump back
    long spare = 160 * MB;          // what else may gather before it is taken off the phone
    long tail = 4 * MB;             // mkv and mp4 keep their seek index at the end: fetched with the start
    String listen = "0.0.0.0:0";
    boolean lookAround = true;      // for others on the same Wi-Fi and in the network at large; off in a test
    Puncher puncher;                // null: what stays is copied to a new file instead

    /** Gives the storage back what lies between two places of a file, whose size stays. */
    interface Puncher { void punch(File file, long start, long end) throws IOException; }

    private final File root;
    private final String secret = UUID.randomUUID().toString().replace("-", "");    // other apps can reach the port too
    private final Object lock = new Object();       // guards the torrent in use and its handle
    private final Map<String, CountDownLatch> removed = new HashMap<>();
    private SessionManager session;
    private ServerSocket server;
    private volatile boolean closed;
    private volatile int turn;                      // a newer wish makes everybody who waits for an older one give up

    private String key, magnet;
    private TorrentHandle handle;
    private Facts info;
    private File folder;
    private int file = -1;
    private int at;
    private long lonely;
    private int trims, tries;
    private List<TcpEndpoint> again;                // to be connected to again after a trim
    private int reach = -1;                         // the last piece wanted now, past the end of the stretch when that is full
    private boolean slow, utp;
    private long quiet = System.nanoTime();         // since when no torrent is in use

    /** What is known about the torrent, copied: libtorrent4j's own object points into memory that goes with the torrent. */
    private static final class Facts {
        final torrent_info meta;                    // a copy of our own, to put it in again
        final int len, pieces;
        final String[] paths;
        final long[] offsets, sizes;
        final boolean[] pads;
        final byte[][] hashes;                      // null for the newer kind, which has none for whole pieces

        Facts(TorrentInfo ti) {
            meta = new torrent_info(ti.swig());
            FileStorage fs = ti.files();
            int n = fs.numFiles();
            len = ti.pieceLength();
            pieces = ti.numPieces();
            paths = new String[n];
            offsets = new long[n];
            sizes = new long[n];
            pads = new boolean[n];
            for (int i = 0; i < n; i++) {
                paths[i] = fs.filePath(i);
                offsets[i] = fs.fileOffset(i);
                sizes[i] = fs.fileSize(i);
                pads[i] = fs.padFileAt(i);
            }
            hashes = ti.hasV1() ? new byte[pieces][] : null;
            for (int p = 0; hashes != null && p < pieces; p++) hashes[p] = hex(ti.hashForPiece(p).toHex());
        }

        boolean right(int piece, byte[] data) {
            if (hashes == null) return true;
            try {
                return Arrays.equals(MessageDigest.getInstance("SHA-1").digest(data), hashes[piece]);
            } catch (java.security.NoSuchAlgorithmException e) {
                return true;
            }
        }

        private static byte[] hex(String s) {
            byte[] out = new byte[s.length() / 2];
            for (int i = 0; i < out.length; i++) out[i] = (byte) Integer.parseInt(s.substring(2 * i, 2 * i + 2), 16);
            return out;
        }
    }

    public Torrents(File root) {
        this.root = root;
        wipe(root);                                 // what a killed app left behind
    }

    /** Find the way into the network before it is needed: that takes seconds of its own. */
    public void warm() throws IOException {
        synchronized (lock) {
            begin();
            quiet = System.nanoTime();
        }
    }

    /** The app ends now: the files go at once, without waiting for anybody. What is still open goes with the process. */
    public void vanish() { wipe(root); }

    private static void wipe(File f) {
        File[] inside = f.listFiles();
        if (inside != null) for (File x : inside) wipe(x);
        f.delete();
    }

    private void begin() throws IOException {
        if (closed) throw new IOException("Closed");
        if (session != null) {
            if (session.isPaused()) session.resume();
            return;
        }
        SettingsPack s = new SettingsPack();
        s.listenInterfaces(listen);
        s.setEnableDht(lookAround);
        s.setEnableLsd(lookAround);
        s.setBoolean(settings_pack.bool_types.enable_upnp.swigValue(), false);
        s.setBoolean(settings_pack.bool_types.enable_natpmp.swigValue(), false);
        // start quickly: ask every tracker at once, connect to many, give up early on slow ones
        s.setBoolean(settings_pack.bool_types.announce_to_all_trackers.swigValue(), true);
        s.setBoolean(settings_pack.bool_types.announce_to_all_tiers.swigValue(), true);
        s.setBoolean(settings_pack.bool_types.strict_end_game_mode.swigValue(), false);
        s.setBoolean(settings_pack.bool_types.smooth_connects.swigValue(), false);
        s.setBoolean(settings_pack.bool_types.close_redundant_connections.swigValue(), false);
        s.setInteger(settings_pack.int_types.connection_speed.swigValue(), 100);
        s.setInteger(settings_pack.int_types.torrent_connect_boost.swigValue(), 100);
        s.setInteger(settings_pack.int_types.peer_connect_timeout.swigValue(), 7);
        s.setInteger(settings_pack.int_types.request_timeout.swigValue(), 10);
        s.setInteger(settings_pack.int_types.min_reconnect_time.swigValue(), 1);
        s.setInteger(settings_pack.int_types.request_queue_time.swigValue(), 1);
        // it stalls at times, also with the last blocks of a piece; switched on for a torrent nobody can be reached for otherwise
        s.setBoolean(settings_pack.bool_types.enable_outgoing_utp.swigValue(), false);
        s.setInteger(settings_pack.int_types.max_failcount.swigValue(), 6);
        s.connectionsLimit(200);
        SessionParams p = new SessionParams(s);
        p.setDefaultDiskIO();                       // on threads of its own; a piece may count as had before it is in the file
        SessionManager m = new SessionManager(false);
        m.addListener(new AlertListener() {
            @Override public int[] types() { return new int[]{AlertType.TORRENT_REMOVED.swig()}; }
            @Override public void alert(Alert<?> a) {
                CountDownLatch gone;
                String k = ((org.libtorrent4j.alerts.TorrentRemovedAlert) a).swig().getInfo_hashes().get_best().to_hex();
                synchronized (removed) { gone = removed.remove(k); }
                if (gone != null) gone.countDown();
            }
        });
        m.start(p);
        session = m;
        server = new ServerSocket(0, 16, InetAddress.getByName("127.0.0.1"));
        daemon("torrent-server", this::accept);
        daemon("torrent-keeper", this::keep);
    }

    private static void daemon(String name, Runnable work) {
        Thread t = new Thread(work, name);
        t.setDaemon(true);
        t.start();
    }

    private void utp(boolean on) {
        if (utp == on) return;
        utp = on;
        session.applySettings(new SettingsPack().setBoolean(settings_pack.bool_types.enable_outgoing_utp.swigValue(), on));
    }

    private TorrentHandle add(boolean[] have, List<TcpEndpoint> people) throws IOException {
        AddTorrentParams p = AddTorrentParams.parseMagnetUri(magnet);
        LinkedHashSet<String> trackers = new LinkedHashSet<>(p.getTrackers());
        trackers.addAll(Arrays.asList(TRACKERS));
        p.setTrackers(new ArrayList<>(trackers));
        // not auto-managed: libtorrent would start a paused one again by itself
        p.setFlags(p.getFlags().or_(TorrentFlags.SEQUENTIAL_DOWNLOAD)
                .and_(TorrentFlags.AUTO_MANAGED.inv()).and_(TorrentFlags.PAUSED.inv()));
        folder.mkdirs();
        p.setSavePath(folder.getAbsolutePath());
        if (info != null) {
            p.setTorrentInfo(new TorrentInfo(info.meta));
            p.piecePriorities(wanted());
        } else {
            p.setDownloadLimit((int) (4 * MB));     // until it is known which file is meant
        }
        if (people != null) {
            people.addAll(p.peers());               // some links name a few themselves
            p.peers(people);
        }
        if (have != null) {
            bitfield bits = new bitfield(have.length, false);
            for (int i = 0; i < have.length; i++) if (have[i]) bits.set_bit(i);
            p.swig().set_have_pieces(bits);
        }
        error_code e = new error_code();
        TorrentHandle h = new TorrentHandle(session.swig().add_torrent(p.swig(), e));
        if (e.failed() || !h.isValid()) throw new IOException("The torrent could not be opened: " + e.message());
        return h;
    }

    private void remove(TorrentHandle h) {
        if (h == null || !h.isValid()) return;
        CountDownLatch gone = new CountDownLatch(1);
        synchronized (removed) { removed.put(h.swig().info_hashes().get_best().to_hex(), gone); }
        session.swig().remove_torrent(h.swig());
        try {
            gone.await(5, TimeUnit.SECONDS);
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
        }
    }

    /** The torrent's files, once somebody who shares it has told them: [{index, path, size}]. Blocks. */
    public List<Map<String, Object>> files(String id, String link, long timeoutMs) throws IOException {
        int mine;
        synchronized (lock) {
            mine = ++turn;
            begin();
            if (!id.equals(key) || handle == null) {
                drop();
                utp(false);
                key = id;
                magnet = link;
                folder = new File(root, id.replaceAll("[^a-zA-Z0-9]", "_"));
                handle = add(null, null);
            }
            handle.resume();
            lonely = System.nanoTime();
        }
        long end = System.nanoTime() + timeoutMs * 1_000_000;
        while (true) {
            synchronized (lock) {
                if (mine != turn || closed) throw new IOException("Not wanted any more");
                if (info == null && handle.status().hasMetadata()) info = new Facts(handle.torrentFile());
                if (info != null) {
                    List<Map<String, Object>> out = new ArrayList<>();
                    for (int i = 0; i < info.sizes.length; i++) {
                        if (info.sizes[i] <= 0 || info.pads[i]) continue;
                        Map<String, Object> f = new HashMap<>();
                        f.put("index", i);
                        f.put("path", info.paths[i].replace('\\', '/'));
                        f.put("size", info.sizes[i]);
                        out.add(f);
                    }
                    return out;
                }
            }
            if (System.nanoTime() > end) throw new IOException("Nobody who shares this torrent could be reached.");
            pause(150);
        }
    }

    /** The address at which the player reads this file. */
    public String play(int index) throws IOException {
        synchronized (lock) {
            if (info == null || index < 0 || index >= info.sizes.length) throw new IOException("Choose the source again.");
            file = index;
            at = first();
            reach = until();
            slow = false;
            handle.prioritizePieces(wanted());
            handle.setDownloadLimit(0);
            handle.resume();
            handle.clearPieceDeadlines();
            want(at);
            for (int p = tailFrom(); p <= last(); p++) handle.setPieceDeadline(p, 2000);
            return "http://127.0.0.1:" + server.getLocalPort() + "/" + secret + "/" + key + "/" + index;
        }
    }

    /** Nobody watches any more: the torrent goes, with everything it has on the phone. */
    public void stop() {
        synchronized (lock) {
            turn++;
            drop();
        }
    }

    private void drop() {
        remove(handle);
        handle = null;
        info = null;
        again = null;
        file = -1;
        key = null;
        if (folder != null) wipe(folder);
        folder = null;
        quiet = System.nanoTime();
    }

    /** The player waits for data: look for more people now. */
    public void kick() {
        synchronized (lock) {
            if (handle == null) return;
            handle.resume();
            handle.forceReannounce();
            handle.forceDHTAnnounce();
        }
    }

    /** peers, seeds and rate (bytes a second) of the torrent in use; empty without one. */
    public Map<String, Object> facts() {
        Map<String, Object> out = new HashMap<>();
        synchronized (lock) {
            if (handle == null) return out;
            TorrentStatus s = handle.status();
            out.put("peers", s.numPeers());
            out.put("seeds", s.numSeeds());
            out.put("rate", (long) s.downloadPayloadRate());
            out.put("trims", trims);
        }
        return out;
    }

    @Override public void close() {
        synchronized (lock) {
            closed = true;
            turn++;
            drop();
            if (session != null) session.stop();
            session = null;
            try {
                if (server != null) server.close();
            } catch (IOException ignored) { }
            wipe(root);
        }
    }

    // ---- which pieces; all of these with the lock held and a file chosen

    private long offset() { return info.offsets[file]; }
    private long size() { return info.sizes[file]; }
    private int first() { return (int) (offset() / info.len); }
    private int last() { return (int) ((offset() + size() - 1) / info.len); }
    private int tailFrom() { return (int) ((offset() + Math.max(0, size() - tail)) / info.len); }
    private int until() { return (int) Math.min(last(), at + Math.max(2, ahead / info.len)); }

    private Priority[] wanted() {
        Priority[] out = Priority.array(Priority.IGNORE, info.pieces);
        if (file < 0) return out;
        for (int p = at; p <= Math.max(reach, until()); p++) out[p] = Priority.DEFAULT;
        for (int p = tailFrom(); p <= last(); p++) out[p] = Priority.DEFAULT;
        return out;
    }

    private void want(int piece) {
        at = piece;
        if (reach < until()) reach = until();
        int n = (int) Math.max(2, Math.min(urgent, ahead) / info.len);
        for (int p = piece; p <= Math.min(last(), piece + n); p++)
            if (!handle.havePiece(p)) handle.setPieceDeadline(p, 500 + 250 * (p - piece));
    }

    /**
     * Let only the stretch in front of the player be fetched. Once that is complete a little more is wanted, slowly:
     * people who share a torrent send away who wants nothing, and finding them again takes longer than the film has left.
     */
    private void aim() {
        PieceIndexBitfield held = handle.status(TorrentHandle.QUERY_PIECES).pieces();
        int end = last(), full = until(), missing = at, had = held.size();
        while (missing < end && missing < had && held.getBit(missing)) missing++;
        slow(missing > full);
        reach = (int) Math.min(end, Math.max(full, missing) + (missing > full ? Math.max(2, margin / info.len) : 0));
        // libtorrent carries priorities out later, and now and then undoes them: looked at each time
        Priority[] w = wanted();
        if (!Arrays.equals(w, handle.piecePriorities())) handle.prioritizePieces(w);
    }

    private void slow(boolean on) {
        if (slow == on) return;
        slow = on;
        handle.setDownloadLimit(on ? TRICKLE : 0);
    }

    private void keep() {
        for (int round = 0; !closed; round++) {
            pause(500);
            synchronized (lock) {
                try {
                    long now = System.nanoTime();
                    if (handle == null) {           // nothing goes on in the background when nobody watches
                        if (session != null && now - quiet > IDLE && !session.isPaused()) session.pause();
                        continue;
                    }
                    TorrentStatus s = handle.status();
                    if (s.numPeers() > 0) lonely = now;
                    else if (now - lonely > 12_000_000_000L) {
                        lonely = now;
                        utp(true);                  // some can be reached only in this way
                        kick();
                    }
                    if (file < 0) continue;
                    aim();
                    // the first call often comes too early: the others have not noticed yet that the old connection is gone
                    if (again != null) {
                        if (s.numPeers() * 2 < again.size() && tries++ < 6) for (TcpEndpoint who : again) handle.swig().connect_peer(who.swig());
                        else again = null;
                    }
                    if (round % 4 == 0) trim();
                } catch (RuntimeException | IOException e) {
                    // tried again in a moment
                }
            }
        }
    }

    /**
     * Give back the parts already watched. libtorrent cannot forget a piece it has, and must not offer to others what is
     * gone: so the torrent is taken out and put in again with only the pieces that stay, and with the people it had.
     */
    private void trim() throws IOException {
        int len = info.len, from = (int) Math.max(first(), at - behind / len), t = tailFrom(), end = last(), to = Math.max(until(), reach);
        PieceIndexBitfield held = handle.status(TorrentHandle.QUERY_PIECES).pieces();
        boolean[] had = new boolean[info.pieces], have = new boolean[had.length];
        long extra = 0;
        for (int p = 0; p < Math.min(held.size(), had.length); p++) {
            had[p] = held.getBit(p);
            if (had[p] && !(p >= from && p <= to) && !(p >= t && p <= end)) extra += len;
        }
        // Best while there is plenty in front of the player: the people have to be connected to again
        int near = at;
        while (near < Math.min(end, until()) && had[near]) near++;
        boolean calm = near >= Math.min(end, at + (until() - at) / 2);
        if (extra <= spare || (!calm && extra <= 2 * spare)) return;
        List<TcpEndpoint> people = new ArrayList<>();
        for (PeerInfo p : handle.peerInfo()) {
            try {
                String who = p.ip().replaceFirst("^\\w+://", "");
                int colon = who.lastIndexOf(':');
                people.add(new TcpEndpoint(who.substring(0, colon).replaceAll("[\\[\\]]", ""), Integer.parseInt(who.substring(colon + 1))));
            } catch (RuntimeException e) {
                // an address of another kind
            }
        }
        remove(handle);
        long out = System.nanoTime();
        try {
            if (puncher == null) throw new IOException("No holes here");
            keepInPlace(had, have, from, to, t, end);
        } catch (IOException e) {
            Arrays.fill(have, false);
            keepCopy(had, have, from, to, t, end);
        }
        trims++;
        slow = false;
        // whoever has not noticed yet that the old connection is gone refuses the new one, and is then not asked for a while
        pause(Math.max(0, 300 - (System.nanoTime() - out) / 1_000_000));
        handle = add(have, people);
        again = people;
        tries = 0;
    }

    /** The whole pieces of this file that stay, read and found right; [start, end) of each is given to use. */
    private interface Use { void piece(long start, byte[] data) throws IOException; }

    private void staying(RandomAccessFile in, boolean[] had, boolean[] have, int from, int to, int t, int end, Use use) throws IOException {
        byte[] data = new byte[info.len];
        for (int p = from; p <= end; p++) {
            if (!had[p] || (p > to && p < t)) continue;
            long start = (long) p * info.len - offset();
            if (start < 0 || start + info.len > size() || start + info.len > in.length()) continue;     // part of another file as well
            in.seek(start);
            in.readFully(data);
            if (!info.right(p, data)) continue;          // not written yet when the torrent was taken out
            use.piece(start, data);
            have[p] = true;
        }
    }

    private void keepInPlace(boolean[] had, boolean[] have, int from, int to, int t, int end) throws IOException {
        File path = path();
        long[] at = {0};
        try (RandomAccessFile f = new RandomAccessFile(path, "rw")) {
            staying(f, had, have, from, to, t, end, (start, data) -> {
                if (start > at[0]) puncher.punch(path, at[0], start);
                at[0] = start + data.length;
            });
            f.setLength(size());
        }
        if (at[0] < size()) puncher.punch(path, at[0], size());
        others(folder, path);
    }

    /** An episode watched before, and libtorrent's odds and ends. */
    private static void others(File in, File but) {
        File[] all = in.listFiles();
        if (all != null) for (File x : all) {
            if (x.isDirectory()) others(x, but);
            else if (!x.equals(but)) x.delete();
        }
    }

    private void keepCopy(boolean[] had, boolean[] have, int from, int to, int t, int end) {
        File path = path(), fresh = new File(folder, "trim.tmp");
        try (RandomAccessFile in = new RandomAccessFile(path, "r"); RandomAccessFile out = new RandomAccessFile(fresh, "rw")) {
            out.setLength(size());
            staying(in, had, have, from, to, t, end, (start, data) -> {
                out.seek(start);
                out.write(data);
            });
        } catch (IOException e) {
            fresh.delete();
            Arrays.fill(have, false);
        }
        others(folder, fresh);
        path.getParentFile().mkdirs();
        if (fresh.exists() && !fresh.renameTo(path)) {
            fresh.delete();
            Arrays.fill(have, false);
        }
    }

    private File path() { return new File(folder, info.paths[file]); }

    // ---- the local address

    private void accept() {
        while (!closed) {
            try {
                Socket s = server.accept();
                daemon("torrent-reader", () -> serve(s));
            } catch (IOException e) {
                if (closed) return;
                pause(50);
            }
        }
    }

    private static final Pattern RANGE = Pattern.compile("bytes=(\\d*)-(\\d*)");

    private void serve(Socket socket) {
        try (Socket s = socket) {
            s.setSoTimeout(10_000);
            BufferedReader in = new BufferedReader(new InputStreamReader(s.getInputStream(), StandardCharsets.ISO_8859_1));
            String line = in.readLine(), range = null;
            if (line == null) return;
            String[] ask = line.split(" ");
            for (String h; (h = in.readLine()) != null && !h.isEmpty(); )
                if (h.toLowerCase(Locale.ROOT).startsWith("range:")) range = h.substring(6).trim();
            OutputStream out = s.getOutputStream();
            String[] parts = ask.length > 1 ? ask[1].split("/") : new String[0];
            long size, base;
            int len, mine;
            synchronized (lock) {
                if (parts.length < 4 || !parts[1].equals(secret) || !parts[2].equals(key) || info == null || !parts[3].equals("" + file)) {
                    say(out, "404 Not Found", "Content-Length: 0\r\n");
                    return;
                }
                size = size();
                base = offset();
                len = info.len;
                mine = file;
            }
            long from = 0, to = size - 1;
            boolean partial = range != null;
            if (partial) {
                Matcher m = RANGE.matcher(range);
                boolean fine = m.matches() && !(m.group(1).isEmpty() && m.group(2).isEmpty());
                if (fine && m.group(1).isEmpty()) from = Math.max(0, size - Long.parseLong(m.group(2)));
                else if (fine) {
                    from = Long.parseLong(m.group(1));
                    if (!m.group(2).isEmpty()) to = Math.min(to, Long.parseLong(m.group(2)));
                }
                if (!fine || from > to) {
                    say(out, "416 Range Not Satisfiable", "Content-Range: bytes */" + size + "\r\nContent-Length: 0\r\n");
                    return;
                }
            }
            String status = partial ? "206 Partial Content" : "200 OK";
            String head = "Content-Type: application/octet-stream\r\nAccept-Ranges: bytes\r\nContent-Length: " + (to - from + 1) + "\r\n"
                    + (partial ? "Content-Range: bytes " + from + "-" + to + "/" + size + "\r\n" : "");
            if (ask[0].equals("HEAD")) {
                say(out, status, head);
                return;
            }
            synchronized (lock) {
                if (handle != null) handle.clearPieceDeadlines();       // what was wanted before a seek can wait
            }
            boolean told = false;
            while (from <= to) {
                int piece = (int) ((base + from) / len);
                byte[] data = piece(parts[2], mine, piece, s, base, size, len);
                if (data == null) return;
                if (!told) say(out, status, head);
                told = true;
                int skip = (int) (base + from - Math.max(base, (long) piece * len));
                int n = (int) Math.min(data.length - skip, to - from + 1);
                out.write(data, skip, n);
                from += n;
            }
            out.flush();
        } catch (IOException | RuntimeException e) {
            // the player went elsewhere
        }
    }

    private static void say(OutputStream out, String status, String headers) throws IOException {
        out.write(("HTTP/1.1 " + status + "\r\n" + headers + "Connection: close\r\n\r\n").getBytes(StandardCharsets.ISO_8859_1));
    }

    /** Has the player dropped this request? It does so at every seek. */
    private static boolean gone(Socket s) {
        try {
            s.setSoTimeout(1);
            return s.getInputStream().read() < 0;
        } catch (SocketTimeoutException e) {
            return false;
        } catch (IOException e) {
            return true;
        }
    }

    /** The part of a piece that belongs to the file, once it is here; null when nobody waits for it any more. */
    private byte[] piece(String name, int mine, int piece, Socket s, long base, long size, int len) {
        long end = System.nanoTime() + 240_000_000_000L, asked = 0, came = 0;
        boolean fresh = true;
        while (System.nanoTime() < end && !gone(s)) {
            byte[] data = null;
            Facts facts;
            synchronized (lock) {
                if (closed || !name.equals(key) || mine != file) return null;
                facts = info;
                try {
                    boolean here = handle.havePiece(piece);
                    if (here && came == 0) {
                        came = System.nanoTime();
                        handle.flushCache();
                    }
                    if (!here) slow(false);
                    if (fresh || (!here && System.nanoTime() - asked > 1_000_000_000L)) {
                        fresh = false;
                        want(piece);                // again and again: a seek elsewhere clears the deadlines
                        asked = System.nanoTime();
                    }
                    if (here) {
                        long start = Math.max(base, (long) piece * len), stop = Math.min(base + size, (long) (piece + 1) * len);
                        byte[] read = new byte[(int) (stop - start)];
                        try (RandomAccessFile f = new RandomAccessFile(path(), "r")) {
                            f.seek(start - base);
                            f.readFully(read);
                        }
                        data = read;
                    }
                } catch (IOException | RuntimeException e) {
                    // the file is not there yet
                }
            }
            // looked at outside the lock; one not written yet would show as green blocks
            if (data != null) {
                boolean whole = data.length == len && facts.hashes != null;
                // one that cannot be checked, as it belongs to another file too, is given a moment to be written
                if (whole ? facts.right(piece, data) : System.nanoTime() - came > 300_000_000L) return data;
                pause(50);
            }
            pause(15);
        }
        return null;
    }

    private static void pause(long ms) {
        try {
            Thread.sleep(ms);
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
        }
    }
}
