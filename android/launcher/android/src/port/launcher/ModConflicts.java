package port.launcher;

import java.io.BufferedInputStream;
import java.io.BufferedOutputStream;
import java.io.ByteArrayInputStream;
import java.io.DataInputStream;
import java.io.DataOutputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.RandomAccessFile;
import java.nio.charset.StandardCharsets;
import java.nio.file.AtomicMoveNotSupportedException;
import java.nio.file.DirectoryStream;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardCopyOption;
import java.nio.file.attribute.BasicFileAttributes;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Collection;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.TimeoutException;

/** Mod conflict scan over a Downloads folder: an independent implementation of the documented
 *  rules of HCDU / HCDU Plus. Pairs use case-insensitive relative-path order for display;
 *  this is not a prediction of the game's load order. Resources with an equal (type, group, instance, resource) key in
 *  adjacent files conflict, group 0xFFFFFFFF is local and ignored by that rule, and the listed
 *  STR sources are always skipped. OBJDs also clash on an equal non-zero GUID (any group); the
 *  "Maxis GUID" and "Group/Filename" rules of HCDU Plus are not implemented. Content is never
 *  used to find conflicts, only to grade them (our addition): a pair whose conflicting
 *  resources all carry equal content (stored bytes, or decoded bytes when only the QFS/RefPack
 *  wrapping differs), or whose files are byte-identical, is DUPLICATE; GUID clashes and the
 *  behaviour-ish types (BHAV, BCON, GLOB, OBJD, OBJf, TTAB, SLOT) are BEHAVIOUR; the rest is
 *  COSMETIC. Parsing reads only the header, the index and the OBJD name/GUID prefix; names and
 *  contents are read afterwards, only for resources that end up in a report. Four worker
 *  threads parse packages, results are merged in display order; a binary cache keyed by path +
 *  size + mtime (versioned, atomic, ignored when damaged) lets unchanged packages stay closed
 *  on later scans. Every validation failure turns a package into a Bad entry: no exception, no
 *  huge allocation, no endless walk (folder depth is capped). Pure Java 8, no Android classes,
 *  so the same class runs in host checks. */
final class ModConflicts {
    static final int DUPLICATE = 0, COSMETIC = 1, BEHAVIOUR = 2;
    /** Package file opens (parse or report reads) since the last reset; tests watch this to
     *  prove that unchanged, cached packages are not opened again. */
    static int opens;

    interface Progress { boolean cancelled(); void progress(int done, int total); }
    static final class Cancelled extends Exception { }
    static final class Detail { int type, group, instance, resource, guidValue; boolean guid, same; String name = ""; }
    static final class Pair { String earlier, later; int severity; boolean sameFile; int total; final List<Detail> details = new ArrayList<>(); }
    static final class Bad { final String file, reason; Bad(String file, String reason) { this.file = file; this.reason = reason; } }
    static final class Report { long finished, tookMs; int packages; String fingerprint = ""; final List<Pair> pairs = new ArrayList<>(); final List<Bad> bad = new ArrayList<>(); }

    private static final int GROUP_LOCAL = 0xFFFFFFFF, OBJD = 0x4F424A44, STR = 0x53545223, MAGIC_DBPF = 0x46504244;
    private static final int[] COMPARED = {0x42434F4E, 0x42484156, 0x474C4F42, 0xEBCF3E27, 0x856DDBAC, 0x4F424A44,
        0x4F424A66, 0x534C4F54, 0x53545223, 0x54544142, 0x54544173, 0x00000000};
    private static final String[] NAMES = {"BCON", "BHAV", "GLOB", "GZPS", "IMG", "OBJD", "OBJf", "SLOT", "STR#", "TTAB", "TTAs", "UI"};
    private static final int[] BEHAVIOUR_TYPES = {0x42434F4E, 0x42484156, 0x474C4F42, 0x4F424A44, 0x4F424A66, 0x534C4F54, 0x54544142};
    private static final int MAX_DEPTH = 32, MAX_DETAILS = 200, MAX_INDEX_BYTES = 1 << 28, SORT_BUCKETS = 16;
    private static final byte[] CACHE_MAGIC = {'S', '2', 'M', 'C'}, REPORT_MAGIC = {'S', '2', 'M', 'R'};
    private static final int CACHE_VERSION = 2, REPORT_VERSION = 2;

    static void opened() { synchronized (ModConflicts.class) { opens++; } }

    static String fingerprint(File downloads, Progress p) throws IOException, Cancelled {
        List<Found> files = new ArrayList<>();
        if (downloads != null && downloads.isDirectory()) listInto(downloads.toPath(), downloads.toPath(), 0, files, p);
        files.sort((x, y) -> comparePaths(x.path, y.path));
        return fingerprintOf(files, p);
    }

    static Report scan(File downloads, File cache, Progress p) throws IOException, Cancelled {
        long start = System.currentTimeMillis();
        List<Found> files = new ArrayList<>();
        if (downloads != null && downloads.isDirectory()) listInto(downloads.toPath(), downloads.toPath(), 0, files, p);
        files.sort((x, y) -> comparePaths(x.path, y.path));
        Map<String, CacheEntry> cached = readCache(cache);
        Set<String> livePaths = new HashSet<>();
        for (Found f : files) livePaths.add(f.path);
        cached.keySet().retainAll(livePaths); // renamed/deleted files must not retain a second folder snapshot
        livePaths.clear();
        PackageData[] data = new PackageData[files.size()];
        ExecutorService pool = Executors.newFixedThreadPool(4, runnable -> {
            Thread thread = new Thread(runnable, "ModConflicts"); thread.setDaemon(true); return thread;
        });
        try {
            List<Future<PackageData>> futures = new ArrayList<>();
            for (Found f : files) {
                CacheEntry hit = cached.remove(f.path);
                futures.add(hit != null && hit.size == f.size && hit.mtime == f.mtime
                    ? CompletableFuture.completedFuture(hit.data) : pool.submit(() -> parse(f)));
            }
            for (int i = 0; i < data.length; i++) {
                while (true) {
                    check(p);
                    try { data[i] = futures.get(i).get(50, TimeUnit.MILLISECONDS); break; }
                    catch (TimeoutException again) { }
                    catch (InterruptedException | java.util.concurrent.ExecutionException stopped) { throw new IOException("interrupted while parsing"); }
                }
                if (p != null) p.progress(i + 1, data.length);
            }
        } finally { pool.shutdownNow(); }
        cached.clear();
        Report r = new Report();
        r.fingerprint = fingerprintOf(files, p);
        r.packages = files.size();
        for (PackageData d : data) if (d.bad != null) r.bad.add(new Bad(d.path, d.bad));
        Map<Long, Reads> reads = collect(data, r, p);
        readDetails(downloads, data, reads.values(), p);
        r.pairs.sort((x, y) -> {
            int c = Integer.compare(y.severity, x.severity);
            if (c != 0) return c;
            c = comparePaths(x.earlier, y.earlier);
            return c != 0 ? c : comparePaths(x.later, y.later);
        });
        r.finished = System.currentTimeMillis();
        r.tookMs = r.finished - start;
        writeCache(cache, files, data);
        return r;
    }

    static void save(Report r, File file) throws IOException {
        File tmp = new File(file.getPath() + ".tmp");
        try (DataOutputStream out = new DataOutputStream(new BufferedOutputStream(new FileOutputStream(tmp), 1 << 16))) {
            out.write(REPORT_MAGIC); out.writeInt(REPORT_VERSION);
            out.writeLong(r.finished); out.writeLong(r.tookMs); out.writeInt(r.packages);
            writeString(out, r.fingerprint == null ? "" : r.fingerprint);
            out.writeInt(r.bad.size());
            for (Bad b : r.bad) { writeString(out, b.file); writeString(out, b.reason); }
            out.writeInt(r.pairs.size());
            for (Pair pair : r.pairs) {
                writeString(out, pair.earlier); writeString(out, pair.later);
                out.writeInt(pair.severity); out.writeBoolean(pair.sameFile); out.writeInt(pair.total);
                out.writeInt(pair.details.size());
                for (Detail d : pair.details) {
                    out.writeInt(d.type); out.writeInt(d.group); out.writeInt(d.instance); out.writeInt(d.resource);
                    out.writeBoolean(d.guid); out.writeInt(d.guidValue); writeString(out, d.name); out.writeBoolean(d.same);
                }
            }
        }
        moveAtomically(tmp, file);
    }

    static Report load(File file) {
        try (DataInputStream in = new DataInputStream(new BufferedInputStream(new FileInputStream(file)))) {
            byte[] magic = new byte[4];
            in.readFully(magic);
            if (!Arrays.equals(magic, REPORT_MAGIC) || in.readInt() != REPORT_VERSION) return null;
            Report r = new Report();
            r.finished = in.readLong(); r.tookMs = in.readLong(); r.packages = in.readInt();
            r.fingerprint = readString(in);
            int bad = in.readInt();
            if (bad < 0 || bad > 1 << 16) return null;
            for (int i = 0; i < bad; i++) r.bad.add(new Bad(readString(in), readString(in)));
            int pairs = in.readInt();
            if (pairs < 0 || pairs > 1 << 20) return null;
            for (int i = 0; i < pairs; i++) {
                Pair pair = new Pair();
                pair.earlier = readString(in); pair.later = readString(in);
                pair.severity = in.readInt(); pair.sameFile = in.readBoolean(); pair.total = in.readInt();
                int details = in.readInt();
                if (details < 0 || details > 1 << 16) return null;
                for (int k = 0; k < details; k++) {
                    Detail d = new Detail();
                    d.type = in.readInt(); d.group = in.readInt(); d.instance = in.readInt(); d.resource = in.readInt();
                    d.guid = in.readBoolean(); d.guidValue = in.readInt(); d.name = readString(in); d.same = in.readBoolean();
                    pair.details.add(d);
                }
                r.pairs.add(pair);
            }
            return r;
        } catch (Throwable damaged) {
            return null;
        }
    }

    static String typeName(int type) {
        for (int i = 0; i < COMPARED.length; i++) if (COMPARED[i] == type) return NAMES[i];
        return hex8(type);
    }

    static String text(Report r, Set<String> ignored) {
        StringBuilder b = new StringBuilder();
        b.append("Mods conflict report: ").append(r.packages).append(" packages, ").append(r.pairs.size())
            .append(" conflicting pairs, fingerprint ").append(r.fingerprint);
        if (!r.bad.isEmpty()) b.append(", ").append(r.bad.size()).append(" unreadable");
        b.append('\n');
        for (Pair pair : r.pairs) {
            if (ignored != null && ignored.contains(pairKey(pair))) continue;
            b.append('\n').append(pair.earlier).append(" <-> ").append(pair.later).append(" (")
                .append(pair.severity == DUPLICATE ? "DUPLICATE" : pair.severity == COSMETIC ? "COSMETIC" : "BEHAVIOUR")
                .append(", ").append(pair.total).append(pair.sameFile ? " resources, byte-identical files" : " resources").append(")\n");
            for (Detail d : pair.details) {
                b.append('\t').append(typeName(d.type)).append(" 0x").append(hex8(d.instance)).append(' ').append(d.name)
                    .append(" (group 0x").append(hex8(d.group)).append(')');
                if (d.guid) b.append(" [guid 0x").append(hex8(d.guidValue)).append(']');
                if (d.same) b.append(" [identical]");
                b.append('\n');
            }
        }
        for (Bad bad : r.bad) b.append('\n').append(bad.file).append(": ").append(bad.reason).append('\n');
        return b.toString();
    }

    static String pairKey(Pair p) {
        return p.earlier.toLowerCase(Locale.ROOT) + "\n" + p.later.toLowerCase(Locale.ROOT);
    }

    private static final class Found {
        final String path; final Path file; final long size, mtime;
        Found(String path, Path file, long size, long mtime) { this.path = path; this.file = file; this.size = size; this.mtime = mtime; }
    }

    /** Keys of one package, primitive arrays only: packed (type, group) / (instance, resource),
     *  stored offset and size of the resource, and the OBJD GUID (0 for other types). */
    private static final class PackageData {
        final String path;
        String bad;
        long[] keyHi, keyLo;
        int[] off, size, guid;
        int n;
        PackageData(String path) { this(path, 16); }
        PackageData(String path, int capacity) {
            this.path = path;
            keyHi = new long[capacity]; keyLo = new long[capacity];
            off = new int[capacity]; size = new int[capacity]; guid = new int[capacity];
        }
        void append(long hi, long lo, int at, int len, int newGuid) {
            if (n == keyHi.length) {
                keyHi = Arrays.copyOf(keyHi, n * 2); keyLo = Arrays.copyOf(keyLo, n * 2);
                off = Arrays.copyOf(off, n * 2); size = Arrays.copyOf(size, n * 2); guid = Arrays.copyOf(guid, n * 2);
            }
            keyHi[n] = hi; keyLo[n] = lo; this.off[n] = at; this.size[n] = len; this.guid[n] = newGuid; n++;
        }
    }

    private static final class CacheEntry {
        final long size, mtime; final PackageData data;
        CacheEntry(long size, long mtime, PackageData data) { this.size = size; this.mtime = mtime; this.data = data; }
    }

    /** One reported pair plus where to read its details: file indices and their entry indices. */
    private static final class Reads {
        final Pair pair; final int f1, f2; final List<long[]> rows = new ArrayList<>();
        Reads(Pair pair, int f1, int f2) { this.pair = pair; this.f1 = f1; this.f2 = f2; }
    }

    private static void listInto(Path root, Path dir, int depth, List<Found> found, Progress p) throws IOException, Cancelled {
        if (depth >= MAX_DEPTH) return;
        check(p);
        List<Path> children = new ArrayList<>();
        try (DirectoryStream<Path> stream = Files.newDirectoryStream(dir)) { for (Path child : stream) children.add(child); }
        catch (IOException unreadable) { return; }
        for (Path child : children) {
            String name = child.getFileName().toString();
            if (name.startsWith(".")) continue;
            BasicFileAttributes attrs;
            try { attrs = Files.readAttributes(child, BasicFileAttributes.class, java.nio.file.LinkOption.NOFOLLOW_LINKS); }
            catch (IOException vanished) { continue; }
            if (attrs.isSymbolicLink()) {
                try { attrs = Files.readAttributes(child, BasicFileAttributes.class); }
                catch (IOException brokenLink) { continue; }
            }
            if (attrs.isDirectory()) listInto(root, child, depth + 1, found, p);
            else if (name.toLowerCase(Locale.ROOT).endsWith(".package")) {
                found.add(new Found(root.relativize(child).toString().replace('\\', '/'), child, attrs.size(), attrs.lastModifiedTime().toMillis()));
                check(p);
            }
        }
    }

    private static int comparePaths(String a, String b) {
        int c = a.compareToIgnoreCase(b);
        if (c != 0) return c;
        c = a.length() - b.length();
        return c != 0 ? c : a.compareTo(b);
    }

    private static String fingerprintOf(List<Found> files, Progress p) throws IOException, Cancelled {
        if (files.isEmpty()) return "";
        MessageDigest sha;
        try { sha = MessageDigest.getInstance("SHA-256"); }
        catch (NoSuchAlgorithmException gone) { throw new IllegalStateException(gone); }
        for (Found f : files) {
            sha.update(f.path.getBytes(StandardCharsets.UTF_8));
            sha.update((byte)'\n');
            sha.update(Long.toString(f.size).getBytes(StandardCharsets.US_ASCII));
            sha.update((byte)'\n');
            sha.update(Long.toString(f.mtime).getBytes(StandardCharsets.US_ASCII));
            sha.update((byte)'\n');
            check(p);
        }
        return hex(sha.digest());
    }

    private static PackageData parse(Found f) throws IOException {
        PackageData d = new PackageData(f.path);
        opened();
        try (RandomAccessFile raf = new RandomAccessFile(f.file.toFile(), "r")) {
            long length = raf.length();
            if (length == 0) { d.bad = "size 0"; return d; }
            byte[] h = new byte[64];
            int headLen = (int)Math.min(64, length);
            raf.readFully(h, 0, headLen);
            if (length < 48 || (u32(h, 8) >= 1 && headLen < 64)) { d.bad = "truncated header"; return d; }
            if (u32(h, 0) != MAGIC_DBPF) { d.bad = "not DBPF"; return d; }
            int major = u32(h, 4);
            if (major != 1) { d.bad = "unsupported major " + major; return d; }
            int indexMajor = u32(h, 32);
            if (indexMajor != 7) { d.bad = "unsupported index major " + indexMajor; return d; }
            int minor = u32(h, 8);
            long count = u32(h, 36) & 0xFFFFFFFFL, indexOffset = u32(h, 40) & 0xFFFFFFFFL, indexSize = u32(h, 44) & 0xFFFFFFFFL;
            int indexMinor = minor >= 1 ? u32(h, 60) : 0;
            if (indexMinor > 2) { d.bad = "unsupported index minor " + indexMinor; return d; }
            int entrySize = indexMinor >= 2 ? 24 : 20;
            long indexEnd = indexOffset + count * entrySize;
            if (indexOffset < 48 || indexEnd > length) { d.bad = "index out of bounds"; return d; }
            if (indexSize != 0 && count * entrySize > indexSize) { d.bad = "index size mismatch"; return d; }
            if (count == 0) return d;
            if (count * entrySize > MAX_INDEX_BYTES) { d.bad = "index too large"; return d; }
            byte[] index = new byte[(int)(count * entrySize)];
            raf.seek(indexOffset);
            raf.readFully(index, 0, index.length);
            HashMap<Long, HashSet<Long>> seen = new HashMap<>();
            for (long e = 0; e < count; e++) {
                int at = (int)e * entrySize;
                int t = u32(index, at), g = u32(index, at + 4), i = u32(index, at + 8);
                int r = entrySize == 24 ? u32(index, at + 12) : 0;
                long off = u32(index, at + entrySize - 8) & 0xFFFFFFFFL, size = u32(index, at + entrySize - 4) & 0xFFFFFFFFL;
                if ((off == 0 && size != 0) || off + size > length) { d.bad = "entry out of bounds"; return d; }
                if (!compared(t) || (t == STR && (i == 0x7B || i == (int)0xFF648785L || (i == 1 && g == 0x7FC078F3)))) continue;
                if (g == GROUP_LOCAL && t != OBJD) continue;
                long hi = ((t & 0xFFFFFFFFL) << 32) | (g & 0xFFFFFFFFL), lo = ((i & 0xFFFFFFFFL) << 32) | (r & 0xFFFFFFFFL);
                if (!seen.computeIfAbsent(hi, k -> new HashSet<>()).add(lo)) continue;
                int guid = 0;
                if (t == OBJD) {
                    byte[] prefix = prefix(raf, off, size, 0x60);
                    if (prefix.length >= 0x60) guid = u32(prefix, 0x5C);
                }
                d.append(hi, lo, (int)off, (int)size, guid);
            }
            return d;
        }
    }

    /** Resource rule over all keys (adjacent files only), then the OBJD GUID rule the same way. */
    private static Map<Long, Reads> collect(PackageData[] data, Report r, Progress p) throws Cancelled {
        Map<Long, Pair> byFiles = new HashMap<>();
        Map<Long, Reads> reads = new HashMap<>();
        // Count partitions once, then sort one at a time instead of retaining six full-index arrays.
        int[] totals = new int[SORT_BUCKETS], guidTotals = new int[SORT_BUCKETS];
        for (PackageData d : data) if (d.bad == null) for (int e = 0; e < d.n; e++) {
            if ((int)d.keyHi[e] != GROUP_LOCAL) totals[bucket(d.keyHi[e], d.keyLo[e])]++;
            if (d.guid[e] != 0) guidTotals[bucket(d.guid[e], 0)]++;
        }
        for (int bucket = 0; bucket < SORT_BUCKETS; bucket++) {
            int total = totals[bucket];
            if (total > 0) {
                long[] hi = new long[total], lo = new long[total], pay = new long[total];
                int k = 0;
                for (int f = 0; f < data.length; f++)
                    for (int e = 0; data[f].bad == null && e < data[f].n; e++)
                        if ((int)data[f].keyHi[e] != GROUP_LOCAL && bucket(data[f].keyHi[e], data[f].keyLo[e]) == bucket) { hi[k] = data[f].keyHi[e]; lo[k] = data[f].keyLo[e]; pay[k] = ((long)f << 32) | e; k++; }
                sortTriples(hi, lo, pay);
                int s = 0;
                while (s < total) {
                    int e = s + 1;
                    while (e < total && hi[e] == hi[s] && lo[e] == lo[s]) e++;
                    for (int m = s; m + 1 < e; m++)
                        add(data, byFiles, reads, r, (int)(pay[m] >>> 32), (int)pay[m], (int)(pay[m + 1] >>> 32), (int)pay[m + 1], false, 0);
                    s = e;
                }
                check(p);
            }
        }
        for (int bucket = 0; bucket < SORT_BUCKETS; bucket++) {
            int guids = guidTotals[bucket];
            if (guids > 0) {
                long[] hi = new long[guids], lo = new long[guids], pay = new long[guids];
                int k = 0;
                for (int f = 0; f < data.length; f++)
                    for (int e = 0; data[f].bad == null && e < data[f].n; e++)
                        if (data[f].guid[e] != 0 && bucket(data[f].guid[e], 0) == bucket) { hi[k] = data[f].guid[e] & 0xFFFFFFFFL; lo[k] = 0; pay[k] = ((long)f << 32) | e; k++; }
                sortTriples(hi, lo, pay);
                int s = 0;
                while (s < guids) {
                    int e = s + 1;
                    while (e < guids && hi[e] == hi[s]) e++;
                    int previous = s;
                    for (int m = s + 1; m < e; m++) {
                        if ((pay[previous] >>> 32) == (pay[m] >>> 32)) continue;
                        add(data, byFiles, reads, r, (int)(pay[previous] >>> 32), (int)pay[previous], (int)(pay[m] >>> 32), (int)pay[m], true, (int)hi[s]);
                        previous = m;
                    }
                    s = e;
                }
            }
        }
        return reads;
    }

    private static void add(PackageData[] data, Map<Long, Pair> byFiles, Map<Long, Reads> reads, Report r,
                            int f1, int e1, int f2, int e2, boolean guid, int guidValue) {
        long key = ((long)f1 << 32) | f2;
        Pair pair = byFiles.get(key);
        if (pair == null) {
            pair = new Pair();
            pair.earlier = data[f1].path;
            pair.later = data[f2].path;
            byFiles.put(key, pair);
            r.pairs.add(pair);
        }
        PackageData d = data[f1];
        int t = (int)(d.keyHi[e1] >>> 32), g = (int)d.keyHi[e1], i = (int)(d.keyLo[e1] >>> 32), rr = (int)d.keyLo[e1];
        pair.severity = Math.max(pair.severity, guid || isBehaviour(t) ? BEHAVIOUR : COSMETIC);
        if (guid) for (Detail x : pair.details)
            if (x.type == t && x.group == g && x.instance == i && x.resource == rr) { x.guid = true; x.guidValue = guidValue; return; }
        if (pair.details.size() < MAX_DETAILS) {
            Detail x = new Detail();
            x.type = t; x.group = g; x.instance = i; x.resource = rr;
            x.guid = guid; x.guidValue = guid ? guidValue : 0;
            pair.details.add(x);
            Reads rd = reads.get(key);
            if (rd == null) { rd = new Reads(pair, f1, f2); reads.put(key, rd); }
            rd.rows.add(new long[] {e1, e2});
        }
        pair.total++;
    }

    /** Names and content equality, only for reported resources: one open per involved file. */
    private static void readDetails(File downloads, PackageData[] data, Collection<Reads> reads, Progress p) throws IOException, Cancelled {
        for (Reads rd : reads) {
            check(p);
            Pair pair = rd.pair;
            // Hash partitions do not define the detail display order.
            List<Integer> order = new ArrayList<>();
            for (int k = 0; k < pair.details.size(); k++) order.add(k);
            order.sort((x, y) -> {
                PackageData d = data[rd.f1];
                int a = (int)rd.rows.get(x)[0], b = (int)rd.rows.get(y)[0];
                int c = Long.compare(d.keyHi[a], d.keyHi[b]);
                return c != 0 ? c : Long.compare(d.keyLo[a], d.keyLo[b]);
            });
            List<Detail> sorted = new ArrayList<>();
            List<long[]> rows = new ArrayList<>();
            for (int k : order) { sorted.add(pair.details.get(k)); rows.add(rd.rows.get(k)); }
            pair.details.clear(); pair.details.addAll(sorted);
            rd.rows.clear(); rd.rows.addAll(rows);
            boolean allSame = true;
            int severity = pair.severity;
            try (RandomAccessFile a = open(downloads, data[rd.f1].path); RandomAccessFile b = open(downloads, data[rd.f2].path)) {
                for (int k = 0; k < pair.details.size(); k++) {
                    Detail d = pair.details.get(k);
                    PackageData first = data[rd.f1], second = data[rd.f2];
                    int e1 = (int)rd.rows.get(k)[0], e2 = (int)rd.rows.get(k)[1];
                    d.name = nameOf(prefix(a, Integer.toUnsignedLong(first.off[e1]), Integer.toUnsignedLong(first.size[e1]), 64));
                    boolean same = sameResource(a, first, e1, b, second, e2);
                    d.same = same;
                    if (!same) allSame = false;
                    severity = Math.max(severity, d.guid || isBehaviour(d.type) ? BEHAVIOUR : COSMETIC);
                }
            }
            pair.severity = severity;
            if (allSame) {
                if (byteIdentical(new File(downloads, data[rd.f1].path), new File(downloads, data[rd.f2].path))) {
                    pair.severity = DUPLICATE;
                    pair.sameFile = true;
                } else if (pair.details.size() == pair.total) pair.severity = DUPLICATE;
            }
        }
    }

    private static RandomAccessFile open(File downloads, String path) throws IOException {
        opened();
        return new RandomAccessFile(new File(downloads, path), "r");
    }

    /** A bounded stored range. Closing its buffer never closes the caller's package. */
    private static InputStream range(RandomAccessFile raf, long off, long size) throws IOException {
        return range(raf, off, size, 1 << 16);
    }

    private static InputStream range(RandomAccessFile raf, long off, long size, int buffer) throws IOException {
        raf.seek(off);
        return new BufferedInputStream(new InputStream() {
            long left = size;
            @Override public int read() throws IOException {
                if (left == 0) return -1;
                int value = raf.read();
                if (value < 0) throw new java.io.EOFException();
                left--; return value;
            }
            @Override public int read(byte[] b, int at, int n) throws IOException {
                if (left == 0) return -1;
                int got = raf.read(b, at, (int)Math.min(left, n));
                if (got < 0) throw new java.io.EOFException();
                left -= got; return got;
            }
        }, Math.max(1, (int)Math.min(size, buffer)));
    }

    private static InputStream content(RandomAccessFile raf, long off, long size) throws IOException {
        InputStream in = range(raf, off, size);
        byte[] h = new byte[9];
        if (size >= h.length && fill(in, h) == h.length) {
            int sig = (h[4] & 255) | ((h[5] & 255) << 8);
            long stored = Integer.toUnsignedLong(u32(h, 0));
            if ((sig == 0xFB10 || sig == 0xFB11) && stored >= 9 && stored <= size) {
                int plain = ((h[6] & 255) << 16) | ((h[7] & 255) << 8) | (h[8] & 255);
                return new QfsInput(in, stored - 9, plain);
            }
        }
        return range(raf, off, size);
    }

    private static byte[] prefix(RandomAccessFile raf, long off, long size, int limit) throws IOException {
        byte[] raw = new byte[(int)Math.min(size, limit)];
        raf.seek(off); raf.readFully(raw);
        if (raw.length < 9) return raw;
        int sig = (raw[4] & 255) | ((raw[5] & 255) << 8);
        long stored = Integer.toUnsignedLong(u32(raw, 0));
        if ((sig != 0xFB10 && sig != 0xFB11) || stored < 9 || stored > size) return raw;
        int plain = ((raw[6] & 255) << 16) | ((raw[7] & 255) << 8) | (raw[8] & 255);
        byte[] decoded = new byte[Math.min(plain, limit)];
        // A short prefix needs neither a 64 KiB input buffer nor a full back-reference history.
        try {
            int n = fill(new QfsInput(range(raf, off + 9, stored - 9, limit * 2 + 16), stored - 9, plain, limit), decoded);
            return n == decoded.length ? decoded : Arrays.copyOf(decoded, n);
        } catch (IOException damaged) { return raw; }
    }

    private static boolean sameResource(RandomAccessFile a, PackageData x, int e1,
                                        RandomAccessFile b, PackageData y, int e2) throws IOException {
        long ao = Integer.toUnsignedLong(x.off[e1]), an = Integer.toUnsignedLong(x.size[e1]);
        long bo = Integer.toUnsignedLong(y.off[e2]), bn = Integer.toUnsignedLong(y.size[e2]);
        if (an == bn && equalStreams(range(a, ao, an), range(b, bo, bn))) return true;
        try { return equalStreams(content(a, ao, an), content(b, bo, bn)); }
        catch (IOException damaged) { return false; } // raw bytes already differ
    }

    private static boolean equalStreams(InputStream a, InputStream b) throws IOException {
        byte[] x = new byte[1 << 16], y = new byte[1 << 16];
        while (true) {
            int n = fill(a, x), m = fill(b, y);
            if (n != m) return false;
            if (n == 0) return true;
            for (int i = 0; i < n; i++) if (x[i] != y[i]) return false;
        }
    }

    private static boolean byteIdentical(File a, File b) throws IOException {
        if (a.length() != b.length()) return false;
        opened();
        try (BufferedInputStream in1 = new BufferedInputStream(new FileInputStream(a));
             BufferedInputStream in2 = new BufferedInputStream(new FileInputStream(b))) {
            byte[] x = new byte[1 << 16], y = new byte[1 << 16];
            while (true) {
                int n = fill(in1, x), m = fill(in2, y);
                if (n != m) return false;
                if (n == 0) return true;
                for (int i = 0; i < n; i++) if (x[i] != y[i]) return false;
            }
        }
    }

    private static int fill(InputStream in, byte[] b) throws IOException {
        int n = 0;
        while (n < b.length) {
            int read = in.read(b, n, b.length - n);
            if (read < 0) break;
            n += read;
        }
        return n;
    }

    private static void sortTriples(long[] a, long[] b, long[] c) {
        long[] ta = new long[a.length], tb = new long[b.length], tc = new long[c.length];
        sortTriples(a, b, c, ta, tb, tc, 0, a.length);
    }

    private static void sortTriples(long[] a, long[] b, long[] c, long[] ta, long[] tb, long[] tc, int from, int to) {
        if (to - from < 2) return;
        int mid = (from + to) >>> 1;
        sortTriples(a, b, c, ta, tb, tc, from, mid);
        sortTriples(a, b, c, ta, tb, tc, mid, to);
        int i = from, j = mid, k = from;
        while (i < mid && j < to) {
            boolean left = a[i] < a[j] || (a[i] == a[j] && (b[i] < b[j] || (b[i] == b[j] && c[i] <= c[j])));
            ta[k] = left ? a[i] : a[j]; tb[k] = left ? b[i] : b[j]; tc[k] = left ? c[i] : c[j];
            if (left) i++; else j++;
            k++;
        }
        while (i < mid) { ta[k] = a[i]; tb[k] = b[i]; tc[k] = c[i]; i++; k++; }
        while (j < to) { ta[k] = a[j]; tb[k] = b[j]; tc[k] = c[j]; j++; k++; }
        System.arraycopy(ta, from, a, from, to - from);
        System.arraycopy(tb, from, b, from, to - from);
        System.arraycopy(tc, from, c, from, to - from);
    }

    /** RefPack's largest back-reference is 131072 bytes; retain only that history. */
    private static final class QfsInput extends InputStream {
        final InputStream in;
        final byte[] history;
        long stored;
        int left, produced, literals, copies, offset;
        boolean stop;
        QfsInput(InputStream in, long stored, int plain) { this(in, stored, plain, 1 << 17); }
        QfsInput(InputStream in, long stored, int plain, int limit) {
            this.in = in; this.stored = stored; left = plain;
            int bytes = 1; while (bytes < Math.min(limit, 1 << 17)) bytes <<= 1;
            history = new byte[bytes];
        }
        private int next() throws IOException {
            if (stored-- <= 0) throw new IOException("truncated QFS");
            int value = in.read();
            if (value < 0) throw new IOException("truncated QFS");
            return value;
        }
        @Override public int read() throws IOException {
            if (left == 0) return -1;
            if (literals == 0 && copies == 0) {
                if (stop) throw new IOException("short QFS output");
                int c = next();
                if (c < 0x80) {
                    literals = c & 3; copies = ((c & 0x1C) >> 2) + 3;
                    offset = ((c & 0x60) << 3) + next() + 1;
                } else if (c < 0xC0) {
                    int c1 = next(); literals = c1 >> 6; copies = (c & 0x3F) + 4;
                    offset = ((c1 & 0x3F) << 8) + next() + 1;
                } else if (c < 0xE0) {
                    int c1 = next(), c2 = next(); literals = c & 3;
                    copies = ((c & 0x0C) << 6) + next() + 5;
                    offset = ((c & 0x10) << 12) + (c1 << 8) + c2 + 1;
                } else if (c < 0xFC) literals = ((c & 0x1F) << 2) + 4;
                else { literals = c & 3; stop = true; }
                if (literals + copies > left) throw new IOException("long QFS output");
                if (literals == 0 && copies == 0) throw new IOException("short QFS output");
            }
            int value;
            if (literals > 0) { value = next(); literals--; }
            else {
                if (offset > produced) throw new IOException("bad QFS offset");
                value = history[(produced - offset) & (history.length - 1)] & 255; copies--;
            }
            history[produced++ & (history.length - 1)] = (byte)value;
            left--; return value;
        }
    }

    private static int bucket(long hi, long lo) {
        long mixed = hi ^ Long.rotateLeft(lo * 0x9E3779B97F4A7C15L, 23);
        mixed ^= mixed >>> 32; mixed ^= mixed >>> 16;
        return (int)mixed & 15;
    }

    private static String nameOf(byte[] b) {
        StringBuilder s = new StringBuilder();
        for (int k = 0; k < b.length && k < 64; k++) {
            int c = b[k] & 0xFF;
            if (c == 0) break;
            if ((c >= 0x20 && c < 0x7F) || c >= 0xA0) s.append((char)c);
        }
        return s.toString();
    }

    private static void writeCache(File cache, List<Found> files, PackageData[] data) {
        if (cache == null) return;
        File tmp = new File(cache.getPath() + ".tmp");
        int n = 0;
        for (PackageData d : data) if (d.bad == null) n++;
        try (DataOutputStream out = new DataOutputStream(new BufferedOutputStream(new FileOutputStream(tmp), 1 << 16))) {
            out.write(CACHE_MAGIC);
            out.writeInt(CACHE_VERSION);
            out.writeInt(n);
            for (int i = 0; i < data.length; i++) {
                PackageData d = data[i];
                if (d.bad != null) continue;
                writeString(out, files.get(i).path);
                out.writeLong(files.get(i).size);
                out.writeLong(files.get(i).mtime);
                out.writeInt(d.n);
                for (int e = 0; e < d.n; e++) {
                    out.writeLong(d.keyHi[e]); out.writeLong(d.keyLo[e]);
                    out.writeInt(d.off[e]); out.writeInt(d.size[e]); out.writeInt(d.guid[e]);
                }
            }
        } catch (IOException bestEffort) {
            tmp.delete();
            return;
        }
        try { moveAtomically(tmp, cache); } catch (IOException bestEffort) { tmp.delete(); }
    }

    private static Map<String, CacheEntry> readCache(File cache) {
        Map<String, CacheEntry> map = new HashMap<>();
        if (cache == null || !cache.isFile()) return map;
        try (DataInputStream in = new DataInputStream(new BufferedInputStream(new FileInputStream(cache)))) {
            byte[] magic = new byte[4];
            in.readFully(magic);
            if (!Arrays.equals(magic, CACHE_MAGIC) || in.readInt() != CACHE_VERSION) return map;
            int n = in.readInt();
            if (n < 0 || n > 1 << 22) return map;
            for (int i = 0; i < n; i++) {
                String path = readString(in);
                long size = in.readLong(), mtime = in.readLong();
                int k = in.readInt();
                if (k < 0 || k > 1 << 24) return map;
                PackageData d = new PackageData(path, k);
                for (int e = 0; e < k; e++) {
                    long hi = in.readLong(), lo = in.readLong();
                    d.append(hi, lo, in.readInt(), in.readInt(), in.readInt());
                }
                map.put(path, new CacheEntry(size, mtime, d));
            }
        } catch (Throwable damaged) {
            return new HashMap<>();
        }
        return map;
    }

    private static void moveAtomically(File from, File to) throws IOException {
        try { Files.move(from.toPath(), to.toPath(), StandardCopyOption.REPLACE_EXISTING, StandardCopyOption.ATOMIC_MOVE); }
        catch (AtomicMoveNotSupportedException elsewhere) { Files.move(from.toPath(), to.toPath(), StandardCopyOption.REPLACE_EXISTING); }
    }

    private static void writeString(DataOutputStream out, String s) throws IOException {
        byte[] b = s.getBytes(StandardCharsets.UTF_8);
        out.writeInt(b.length);
        out.write(b);
    }

    private static String readString(DataInputStream in) throws IOException {
        int n = in.readInt();
        if (n < 0 || n > 1 << 16) throw new java.io.EOFException("string too long");
        byte[] b = new byte[n];
        in.readFully(b);
        return new String(b, StandardCharsets.UTF_8);
    }

    private static void check(Progress p) throws Cancelled {
        if (p != null && p.cancelled()) throw new Cancelled();
    }

    private static boolean compared(int t) {
        for (int c : COMPARED) if (c == t) return true;
        return false;
    }

    private static boolean isBehaviour(int t) {
        for (int c : BEHAVIOUR_TYPES) if (c == t) return true;
        return false;
    }

    private static int u32(byte[] b, int at) {
        return (b[at] & 0xFF) | ((b[at + 1] & 0xFF) << 8) | ((b[at + 2] & 0xFF) << 16) | ((b[at + 3] & 0xFF) << 24);
    }

    private static String hex8(int v) {
        StringBuilder b = new StringBuilder(8);
        for (int i = 7; i >= 0; i--) b.append("0123456789ABCDEF".charAt((v >>> (i * 4)) & 15));
        return b.toString();
    }

    private static String hex(byte[] d) {
        StringBuilder b = new StringBuilder(d.length * 2);
        for (byte x : d) { b.append("0123456789abcdef".charAt((x >> 4) & 15)).append("0123456789abcdef".charAt(x & 15)); }
        return b.toString();
    }
}
