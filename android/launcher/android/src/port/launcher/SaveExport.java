package port.launcher;

import java.io.File;
import java.io.FileInputStream;
import java.io.IOException;
import java.io.InputStream;
import java.nio.file.FileAlreadyExistsException;
import java.nio.file.Files;
import java.nio.file.LinkOption;
import java.nio.file.Path;
import java.nio.file.SimpleFileVisitor;
import java.nio.file.StandardOpenOption;
import java.nio.file.attribute.BasicFileAttributes;
import java.text.SimpleDateFormat;
import java.util.ArrayList;
import java.util.Collections;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.TimeZone;
import java.util.function.Function;
import java.util.zip.CRC32;
import java.util.zip.Deflater;
import java.util.zip.ZipEntry;
import java.util.zip.ZipOutputStream;

/** Read-only profile export. The caller must hold the backup/game process guard throughout export. */
final class SaveExport {
    private SaveExport() { }
    private static final LinkOption NOFOLLOW = LinkOption.NOFOLLOW_LINKS;
    private static final long MARGIN = 16L << 20;
    private static final String PART_PATTERN = "\\.sims2-saves-[0-9]{8}-[0-9]{6}(?:-[0-9]+)?\\.zip\\.part";

    interface Cancel { void check() throws IOException; }
    /** Cumulative bytes, with total covering the write and readback phases. May throw to cancel. */
    interface Progress { void update(String path, long done, long total) throws IOException; }

    static final class Source {
        final String edition;
        final File profile;
        final long files, bytes, newest;
        Source(String edition, File profile, long files, long bytes, long newest) {
            this.edition = edition; this.profile = profile;
            this.files = files; this.bytes = bytes; this.newest = newest;
        }
    }
    private static final class Item {
        final Path path;
        final String relative, name;
        final long size, modified;
        final java.nio.file.attribute.FileTime modifiedTime;
        final Object key;
        long crc;
        Item(Path path, String relative, String root, BasicFileAttributes a) {
            this.path = path; this.relative = relative; this.name = root + "/" + relative;
            size = a.size(); modifiedTime = a.lastModifiedTime(); modified = modifiedTime.toMillis(); key = a.fileKey();
        }
    }
    private static final class Snapshot {
        final Source source;
        final List<Item> items;
        Snapshot(Source source, List<Item> items) { this.source = source; this.items = items; }
    }

    private static void check(Cancel cancel) throws IOException {
        if (Thread.currentThread().isInterrupted()) throw new Failure(Failure.CANCELLED, null);
        if (cancel != null) cancel.check();
    }
    private static void progress(Progress progress, String name, long done, long total) throws IOException {
        check(null);
        if (progress != null) progress.update(name, done, total);
    }
    private static SaveImport.Edition edition(String id) {
        for (SaveImport.Edition e : SaveImport.EDITIONS) if (e.id.equals(id)) return e;
        throw new IllegalArgumentException("Unknown edition: " + id);
    }
    private static String relative(Path root, Path path) throws IOException {
        String name = root.relativize(path).toString().replace(File.separatorChar, '/');
        // A backslash in a Unix filename becomes a separator in Zip's reader.
        if (name.indexOf('\\') >= 0 || !name.equals(Install.relative(name)))
            throw new IOException("Unsafe save path: " + path);
        return name;
    }
    private static long add(long a, long b) throws IOException {
        if (b < 0 || a > Long.MAX_VALUE - b) throw new IOException("Save size overflow");
        return a + b;
    }

    /** Missing/empty profiles are omitted. Resolver maps edition IDs to the active (possibly QA) profile. */
    static List<Source> scan(File root, Function<String, File> resolver, Cancel cancel) throws IOException {
        if (root == null || resolver == null) throw new IllegalArgumentException("Missing save root or resolver");
        check(cancel);
        Path base = root.toPath().toAbsolutePath().normalize();
        if (Files.isSymbolicLink(base)) throw new IOException("Linked save root: " + base);
        List<Source> result = new ArrayList<>();
        for (SaveImport.Edition e : SaveImport.EDITIONS) {
            check(cancel);
            File file = resolver.apply(e.id);
            if (file == null) continue;
            Path path = file.toPath().toAbsolutePath().normalize();
            if (!base.equals(path.getParent())) throw new IOException("Profile outside save root: " + path);
            Snapshot snapshot = snapshot(e, path, cancel);
            if (snapshot != null) result.add(snapshot.source);
        }
        return Collections.unmodifiableList(result);
    }

    private static Snapshot snapshot(SaveImport.Edition e, Path profile, Cancel cancel) throws IOException {
        check(cancel);
        if (!Files.exists(profile, NOFOLLOW)) return null;
        if (!Files.isDirectory(profile, NOFOLLOW)) throw new IOException("Invalid save profile: " + profile);
        List<Item> items = new ArrayList<>();
        long[] bytes = {0}, newest = {0};
        boolean[] hasNeighborhood = {false};
        String marker = e.documents + "/Neighborhoods/";
        Files.walkFileTree(profile, new SimpleFileVisitor<Path>() {
            @Override public java.nio.file.FileVisitResult preVisitDirectory(Path dir, BasicFileAttributes a) throws IOException {
                check(cancel);
                if (!dir.equals(profile)) {
                    String rel = relative(profile, dir) + "/_";
                    if (SaveImport.excluded(rel) || SaveImport.suppressed(rel)) return java.nio.file.FileVisitResult.SKIP_SUBTREE;
                }
                return java.nio.file.FileVisitResult.CONTINUE;
            }
            @Override public java.nio.file.FileVisitResult visitFile(Path file, BasicFileAttributes a) throws IOException {
                check(cancel);
                if (a.isSymbolicLink()) return java.nio.file.FileVisitResult.CONTINUE;
                String rel = relative(profile, file);
                if (SaveImport.excluded(rel) || SaveImport.suppressed(rel)) return java.nio.file.FileVisitResult.CONTINUE;
                if (!a.isRegularFile()) throw new IOException("Invalid save file: " + file);
                bytes[0] = add(bytes[0], a.size());
                newest[0] = Math.max(newest[0], a.lastModifiedTime().toMillis());
                items.add(new Item(file, rel, e.profile, a));
                if (rel.length() > marker.length() && rel.regionMatches(true, 0, marker, 0, marker.length())) hasNeighborhood[0] = true;
                return java.nio.file.FileVisitResult.CONTINUE;
            }
            @Override public java.nio.file.FileVisitResult visitFileFailed(Path file, IOException error) throws IOException {
                throw new IOException("Cannot read save: " + file, error);
            }
        });
        if (!hasNeighborhood[0]) return null;
        Collections.sort(items, (a, b) -> a.name.compareTo(b.name));
        return new Snapshot(new Source(e.id, profile.toFile(), items.size(), bytes[0], newest[0]), items);
    }

    private static BasicFileAttributes attributes(Item item) throws IOException {
        try {
            BasicFileAttributes a = Files.readAttributes(item.path, BasicFileAttributes.class, NOFOLLOW);
            if (!a.isRegularFile() || a.size() != item.size || !a.lastModifiedTime().equals(item.modifiedTime)
                    || (item.key != null && a.fileKey() != null && !item.key.equals(a.fileKey())))
                throw new IOException("Save changed: " + item.path);
            return a;
        } catch (IOException e) {
            throw new IOException("Save changed or disappeared: " + item.path, e);
        }
    }
    private static void recheck(List<Snapshot> snapshots, Cancel cancel) throws IOException {
        for (Snapshot before : snapshots) {
            Snapshot after = snapshot(edition(before.source.edition), before.source.profile.toPath(), cancel);
            if (after == null || after.items.size() != before.items.size() || after.source.bytes != before.source.bytes)
                throw new IOException("Save profile changed: " + before.source.profile);
            for (int i = 0; i < before.items.size(); i++) {
                Item a = before.items.get(i), b = after.items.get(i);
                if (!a.relative.equals(b.relative) || a.size != b.size || !a.modifiedTime.equals(b.modifiedTime)
                        || (a.key != null && b.key != null && !a.key.equals(b.key)))
                    throw new IOException("Save changed: " + a.path);
            }
        }
    }
    private static byte[] timestamp(Item item) throws IOException {
        // 0x5455 preserves UTC seconds for ordinary ZIP readers. NTFS 0x000A
        // also preserves milliseconds and dates outside the 32-bit Unix range.
        long millis = item.modified, epoch = 116444736000000000L;
        if (millis <= -11644473600000L || millis > (Long.MAX_VALUE - epoch) / 10000)
            throw new IOException("Unsupported save timestamp: " + item.path);
        long ticks = millis * 10000 + epoch, seconds = Math.floorDiv(millis, 1000);
        if (seconds < 0 || seconds > 0xffffffffL) seconds = 1;
        java.nio.ByteBuffer extra = java.nio.ByteBuffer.allocate(45).order(java.nio.ByteOrder.LITTLE_ENDIAN);
        extra.putShort((short)0x5455).putShort((short)5).put((byte)1).putInt((int)seconds);
        extra.putShort((short)0x000a).putShort((short)32).putInt(0).putShort((short)1).putShort((short)24)
            .putLong(ticks).putLong(ticks).putLong(ticks);
        return extra.array();
    }
    private static void stale(Path downloads, Cancel cancel) throws IOException {
        try (java.nio.file.DirectoryStream<Path> stream = Files.newDirectoryStream(downloads)) {
            for (Path path : stream) {
                check(cancel);
                if (path.getFileName().toString().matches(PART_PATTERN) && Files.isRegularFile(path, NOFOLLOW))
                    Files.delete(path);
            }
        } catch (java.nio.file.DirectoryIteratorException e) { throw e.getCause(); }
    }
    private static String name(long now, TimeZone zone) {
        SimpleDateFormat fmt = new SimpleDateFormat("yyyyMMdd-HHmmss", Locale.ROOT);
        fmt.setTimeZone(zone);
        return "sims2-saves-" + fmt.format(new java.util.Date(now));
    }

    /** Caller serializes exports, holds the game guard, and passes available bytes on downloads. */
    static File export(List<Source> chosen, File downloads, long now, TimeZone zone, long freeBytes, Progress callback) throws IOException {
        if (chosen == null || chosen.isEmpty() || downloads == null || zone == null) throw new IllegalArgumentException("No save selection");
        check(null);
        Path folder = downloads.toPath().toAbsolutePath().normalize();
        if (!Files.exists(folder, NOFOLLOW)) Files.createDirectories(folder);
        if (!Files.isDirectory(folder, NOFOLLOW)) throw new IOException("Invalid downloads directory: " + folder);
        List<Snapshot> snapshots = new ArrayList<>();
        Set<String> editions = new HashSet<>();
        long raw = 0;
        for (Source source : chosen) {
            check(null);
            if (source == null || !editions.add(source.edition)) throw new IllegalArgumentException("Duplicate save edition");
            Snapshot snap = snapshot(edition(source.edition), source.profile.toPath().toAbsolutePath().normalize(),
                    () -> progress(callback, "", 0, 0));
            if (snap == null) throw new IOException("Save profile disappeared or has no neighborhoods: " + source.profile);
            raw = add(raw, snap.source.bytes); snapshots.add(snap);
        }
        long required = add(add(raw, raw / 100 + (raw % 100 == 0 ? 0 : 1)), MARGIN);
        stale(folder, () -> progress(callback, "", 0, 0));
        if (freeBytes < required) throw new Failure(Failure.FULL, null, required, freeBytes);
        long total = add(raw, raw), done = 0;
        String stem = name(now, zone);
        Path part = folder.resolve("." + stem + ".zip.part");
        boolean created = false;
        try {
            Map<String, Item> expected = new java.util.LinkedHashMap<>();
            // CREATE_NEW avoids clobbering anything, including a foreign symlink.
            try (java.nio.channels.FileChannel channel = java.nio.channels.FileChannel.open(part,
                    StandardOpenOption.CREATE_NEW, StandardOpenOption.WRITE, NOFOLLOW)) {
                created = true;
                try (ZipOutputStream out = new ZipOutputStream(java.nio.channels.Channels.newOutputStream(channel), java.nio.charset.StandardCharsets.UTF_8)) {
                    out.setLevel(Deflater.BEST_SPEED);
                    byte[] buffer = new byte[256 * 1024];
                    for (Snapshot snap : snapshots) for (Item item : snap.items) {
                        progress(callback, item.name, done, total);
                        attributes(item);
                        ZipEntry entry = new ZipEntry(item.name);
                        // Keep the DOS date in range; the explicit UTC and NTFS
                        // fields carry the true date even outside the DOS range.
                        entry.setTime(item.modified < 315619200000L || item.modified > 2114294400000L
                                ? 946684800000L : item.modified);
                        entry.setExtra(timestamp(item));
                        out.putNextEntry(entry);
                        CRC32 crc = new CRC32(); long count = 0;
                        try (InputStream in = Files.newInputStream(item.path, StandardOpenOption.READ, NOFOLLOW)) {
                            for (int n; (n = in.read(buffer)) != -1;) {
                                if (n > item.size - count) throw new IOException("Save changed: " + item.path);
                                out.write(buffer, 0, n); crc.update(buffer, 0, n); count += n; done += n;
                                progress(callback, item.name, done, total);
                            }
                        } catch (IOException error) {
                            if (error instanceof Failure) throw error;
                            throw new IOException("Cannot export save: " + item.path + ": " + error.getMessage(), error);
                        }
                        if (count != item.size) throw new IOException("Save changed: " + item.path);
                        attributes(item);
                        out.closeEntry();
                        item.crc = crc.getValue();
                        if (expected.put(item.name, item) != null) throw new IOException("Duplicate save path: " + item.name);
                    }
                    out.finish(); out.flush(); channel.force(true);
                }
            }
            try (FileInputStream file = new FileInputStream(part.toFile()); Zip zip = new Zip(file.getChannel())) {
                if (zip.entries.size() != expected.size()) throw new IOException("Export entry count mismatch");
                Set<String> seen = new HashSet<>();
                byte[] buffer = new byte[256 * 1024];
                for (Zip.Entry entry : zip.entries) {
                    Item item = expected.get(entry.name);
                    if (item == null || !seen.add(entry.name) || entry.size != item.size || entry.crc != item.crc
                            || !entry.timeKnown || Math.abs(entry.time - item.modified) > 2000)
                        throw new IOException("Export entry mismatch: " + entry.name);
                    CRC32 crc = new CRC32(); long count = 0;
                    progress(callback, entry.name, done, total);
                    try (InputStream in = zip.open(entry)) {
                        for (int n; (n = in.read(buffer)) != -1;) {
                            if (n > item.size - count) throw new IOException("Export size mismatch: " + entry.name);
                            crc.update(buffer, 0, n); count += n; done += n;
                            progress(callback, entry.name, done, total);
                        }
                    }
                    if (count != item.size || crc.getValue() != item.crc) throw new IOException("Export CRC mismatch: " + entry.name);
                }
                List<SaveImport.Plan> plans = SaveImport.find(zip);
                if (plans.size() != snapshots.size()) throw new IOException("Exported profiles cannot be imported");
                Map<String, Snapshot> byEdition = new HashMap<>();
                for (Snapshot snap : snapshots) byEdition.put(snap.source.edition, snap);
                for (SaveImport.Plan plan : plans) {
                    Snapshot snap = byEdition.remove(plan.edition);
                    if (snap == null || plan.entries.size() != snap.items.size()) throw new IOException("Exported profile is incomplete: " + plan.edition);
                    Set<String> paths = new HashSet<>(plan.paths);
                    for (Item item : snap.items) if (!paths.remove(item.relative)) throw new IOException("Exported save path changes on import: " + item.name);
                    if (!paths.isEmpty()) throw new IOException("Exported profile paths are ambiguous: " + plan.edition);
                }
                if (!byEdition.isEmpty()) throw new IOException("Exported profile missing");
            }
            recheck(snapshots, () -> progress(callback, "", total, total));
            progress(callback, "", total, total); // final cancellation point before publishing
            for (int suffix = 1; ; suffix++) {
                String targetName = stem + (suffix == 1 ? "" : "-" + suffix) + ".zip";
                Path target = folder.resolve(targetName);
                if (Files.exists(target, NOFOLLOW)) continue;
                try {
                    Files.move(part, target);
                    created = false;
                    return target.toFile();
                } catch (FileAlreadyExistsException occupied) { /* Try the next name. */ }
            }
        } finally {
            if (created) Files.deleteIfExists(part);
        }
    }
}
