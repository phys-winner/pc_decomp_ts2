package port.launcher;

import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InterruptedIOException;
import java.nio.channels.FileChannel;
import java.nio.file.FileVisitResult;
import java.nio.file.Files;
import java.nio.file.LinkOption;
import java.nio.file.Path;
import java.nio.file.SimpleFileVisitor;
import java.nio.file.StandardCopyOption;
import java.nio.file.StandardOpenOption;
import java.nio.file.attribute.BasicFileAttributes;
import java.util.ArrayList;
import java.util.Collections;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.Properties;
import java.util.concurrent.TimeUnit;

/** Filesystem operations shared by the Legacy game and its launcher. */
public final class NeighborhoodBackup {
    public enum Status { COMPLETE, NO_SOURCE, LOW_SPACE }

    public static final class Manifest {
        public final long time, files, bytes;
        public final boolean previous;

        private Manifest(long time, long files, long bytes, boolean previous) {
            this.previous = previous;
            this.time = time;
            this.files = files;
            this.bytes = bytes;
        }

        private boolean matches(Manifest other) {
            return other != null && previous == other.previous && time == other.time && files == other.files && bytes == other.bytes;
        }
    }

    public static final class Progress {
        public long copied;
        public long planned;
    }

    private static final long NO_DEADLINE = Long.MAX_VALUE;
    private static final int BUFFER_SIZE = 256 * 1024;
    private static Guard held;
    private final Path profile, live, backups, mirror, manifest, pending, part, replaced, staging, ready;
    private final Path previous, rotating;
    private Properties activeDelta;

    public NeighborhoodBackup(File profile) {
        this(profile, false);
    }

    public NeighborhoodBackup(File profile, boolean castaway) {
        this.profile = profile.toPath();
        live = this.profile.resolve(castaway
                ? "Documents/Electronic Arts/The Sims Castaway Stories/Neighborhoods"
                : "Documents/EA Games/The Sims 2 Legacy/Neighborhoods");
        backups = this.profile.resolve("Backups");
        mirror = backups.resolve("Neighborhoods");
        previous = backups.resolve("Neighborhoods.previous");
        rotating = backups.resolve("Neighborhoods.rotating");
        manifest = backups.resolve("Neighborhoods.manifest");
        pending = backups.resolve("Neighborhoods.manifest.tmp");
        part = backups.resolve("Neighborhoods.copy");
        replaced = backups.resolve("Neighborhoods.replaced");
        staging = backups.resolve("Neighborhoods.restoring");
        ready = backups.resolve("Neighborhoods.restore-ready");
    }

    public NeighborhoodBackup(File profile, String edition) {
        this.profile = profile.toPath();
        String documents;
        switch (edition) {
            case "legacy": documents = "Documents/EA Games/The Sims 2 Legacy"; break;
            case "castaway": documents = "Documents/Electronic Arts/The Sims Castaway Stories"; break;
            case "petstories": documents = "Documents/Electronic Arts/The Sims Pet Stories"; break;
            case "lifestories": documents = "Documents/Electronic Arts/The Sims Life Stories"; break;
            default: throw new IllegalArgumentException("Unknown backup edition");
        }
        live = this.profile.resolve(documents + "/Neighborhoods");
        backups = this.profile.resolve("Backups");
        mirror = backups.resolve("Neighborhoods");
        previous = backups.resolve("Neighborhoods.previous");
        rotating = backups.resolve("Neighborhoods.rotating");
        manifest = backups.resolve("Neighborhoods.manifest");
        pending = backups.resolve("Neighborhoods.manifest.tmp");
        part = backups.resolve("Neighborhoods.copy");
        replaced = backups.resolve("Neighborhoods.replaced");
        staging = backups.resolve("Neighborhoods.restoring");
        ready = backups.resolve("Neighborhoods.restore-ready");
    }

    public static final class Guard implements AutoCloseable {
        private final FileChannel channel;

        private Guard(FileChannel channel) {
            this.channel = channel;
        }

        @Override public void close() throws IOException {
            synchronized (NeighborhoodBackup.class) {
                if (held != this) return;
                try { channel.close(); }
                finally { held = null; }
            }
        }
    }

    /** The game retains this lock for the native engine's lifetime. Process exit releases it. */
    public static synchronized Guard tryLock(File filesDir) throws IOException {
        if (held != null) return null;
        FileChannel channel = FileChannel.open(new File(filesDir, "neighborhoods.lock").toPath(),
                StandardOpenOption.CREATE, StandardOpenOption.WRITE);
        try {
            if (channel.tryLock() != null) return held = new Guard(channel);
        } catch (IOException | RuntimeException failure) {
            channel.close();
            throw failure;
        }
        channel.close();
        return null;
    }

    public Manifest complete() {
        return complete(false);
    }

    /** Complete generations in restore order. The generation identity travels with its manifest. */
    public java.util.List<Manifest> generations() {
        ArrayList<Manifest> result = new ArrayList<>();
        Manifest current = complete(false), older = complete(true);
        if (current != null) result.add(current);
        if (older != null) result.add(older);
        result.sort((a, b) -> Long.compare(b.time, a.time));
        return Collections.unmodifiableList(result);
    }

    private Manifest complete(boolean older) {
        Path mirror = older ? previous.resolve("Neighborhoods") : this.mirror;
        Path manifest = older ? previous.resolve("manifest") : this.manifest;
        try {
            checkDirectories(mirror);
            if (!isDirectory(mirror) || (!older && exists(pending))
                    || !Files.isRegularFile(manifest, LinkOption.NOFOLLOW_LINKS)
                    || Files.size(manifest) > 1024) return null;
            Properties data = new Properties();
            try (FileInputStream in = new FileInputStream(manifest.toFile())) {
                data.load(in);
            }
            long time = Long.parseLong(data.getProperty("time"));
            long files = Long.parseLong(data.getProperty("files"));
            long bytes = Long.parseLong(data.getProperty("bytes"));
            if (time <= 0 || files < 0 || bytes < 0) return null;
            Manifest result = new Manifest(time, files, bytes, older);
            if (older) verifyGeneration(result, restoreSources(true));
            return result;
        } catch (IOException | IllegalArgumentException failure) {
            return null;
        }
    }

    /** Session state: <profile>/Backups/Neighborhoods.session.properties; running or clean. */
    private Path sessionMarker() {
        return backups.resolve("Neighborhoods.session.properties");
    }

    /** Read the existing recovery record's profile even if its target package is now missing. */
    public boolean hasLoadFailure(File state) throws IOException {
        Path record = new File(state, "neighborhood-recovery.properties").toPath();
        if (!exists(record)) return false;
        if (!Files.isRegularFile(record, LinkOption.NOFOLLOW_LINKS) || Files.size(record) > 8192)
            throw new IOException("Invalid neighborhood recovery record");
        Properties data = new Properties();
        try (FileInputStream in = new FileInputStream(record.toFile())) {
            data.load(in);
        }
        String failedProfile = data.getProperty("profile");
        return failedProfile != null && new File(failedProfile).getCanonicalFile()
                .equals(profile.toFile().getCanonicalFile());
    }

    /** Null permits mirroring. Failure records take priority so exactly one reason is logged. */
    public String holdReason(boolean loadFailure) throws IOException {
        if (loadFailure) return "load failure recorded";
        checkDirectories(backups);
        Path marker = sessionMarker();
        if (!exists(marker)) return null; // First session of this profile.
        if (Files.isRegularFile(marker, LinkOption.NOFOLLOW_LINKS) && Files.size(marker) <= 1024) {
            Properties data = new Properties();
            try (FileInputStream in = new FileInputStream(marker.toFile())) {
                data.load(in);
            } catch (IllegalArgumentException invalid) {
                return "previous session did not end cleanly";
            }
            if ("clean".equals(data.getProperty("state"))) return null;
        }
        return "previous session did not end cleanly";
    }

    /** Call under the process guard, after deciding whether to refresh the backup. */
    public void beginSession() throws IOException {
        writeSession("running");
    }

    /** Normal engine exit, or a background transition serialized with a completed native save. */
    public void finishSession() throws IOException {
        writeSession("clean");
    }

    private void writeSession(String state) throws IOException {
        checkDirectories(backups);
        Files.createDirectories(backups);
        Path temp = backups.resolve("Neighborhoods.session.properties.tmp");
        if (exists(temp) && !Files.isRegularFile(temp, LinkOption.NOFOLLOW_LINKS))
            throw new IOException("Invalid neighborhood session path");
        Properties data = new Properties();
        data.setProperty("state", state);
        try (FileOutputStream out = new FileOutputStream(temp.toFile())) {
            data.store(out, null);
            out.getFD().sync();
        }
        move(temp, sessionMarker());
    }

    public Status mirror(long timeoutMillis, Progress progress, Runnable update) throws IOException {
        long deadline = System.nanoTime() + TimeUnit.MILLISECONDS.toNanos(timeoutMillis);
        checkDirectories(backups);
        deleteTree(rotating);
        checkDirectories(live);
        if (!isDirectory(live)) return Status.NO_SOURCE;
        checkDirectories(mirror);
        Map<Path, BasicFileAttributes> source = scan(live, deadline);
        Map<Path, BasicFileAttributes> existing = scan(mirror, deadline);
        ArrayList<Path> obsolete = new ArrayList<>();
        for (Map.Entry<Path, BasicFileAttributes> item : existing.entrySet()) {
            checkTime(deadline);
            BasicFileAttributes original = source.get(item.getKey());
            if (original == null || original.isDirectory() != item.getValue().isDirectory()
                    || (!item.getValue().isDirectory() && !item.getValue().isRegularFile()))
                obsolete.add(item.getKey());
        }
        long files = 0, bytes = 0;
        ArrayList<Path> changed = new ArrayList<>();
        for (Map.Entry<Path, BasicFileAttributes> item : source.entrySet()) {
            checkTime(deadline);
            BasicFileAttributes original = item.getValue();
            if (original.isDirectory()) continue;
            requireRegular(live.resolve(item.getKey()), original);
            files++;
            bytes += original.size();
            BasicFileAttributes copy = existing.get(item.getKey());
            if (copy != null && copy.isRegularFile() && copy.size() == original.size()
                    && copy.lastModifiedTime().equals(original.lastModifiedTime())) continue;
            changed.add(item.getKey());
            progress.planned += original.size();
        }
        // Scratch directories have a suffix distinct from file temps and sidecars.
        Map<Path, Boolean> retained = new LinkedHashMap<>();
        for (Path path : changed) {
            Path temp = part;
            if (path.getParent() != null)
                for (Path directory : path.getParent()) temp = temp.resolve(directory.toString() + ".dir");
            temp = temp.resolve(path.getFileName().toString() + ".tmp");
            Path sidecar = temp.resolveSibling(temp.getFileName().toString() + ".src");
            BasicFileAttributes original = source.get(path);
            boolean valid = false;
            checkDirectories(temp.getParent());
            if (Files.isRegularFile(temp, LinkOption.NOFOLLOW_LINKS)
                    && Files.isRegularFile(sidecar, LinkOption.NOFOLLOW_LINKS) && Files.size(sidecar) <= 1024) {
                Properties data = new Properties();
                try (FileInputStream in = new FileInputStream(sidecar.toFile())) {
                    data.load(in);
                    long length = Files.size(temp);
                    valid = Long.toString(original.size()).equals(data.getProperty("size"))
                            && Long.toString(original.lastModifiedTime().toMillis()).equals(data.getProperty("mtime"))
                            && length <= original.size()
                            // Only a cleanly interrupted copy records its synced length; a killed copy restarts.
                            && Long.toString(length).equals(data.getProperty("length"));
                    if (valid) progress.planned -= length;
                } catch (IOException | IllegalArgumentException invalid) {
                    // A torn or malformed sidecar cannot authorize a resume.
                }
            }
            if (valid) {
                retained.put(temp, true);
                retained.put(sidecar, true);
                for (Path dir = temp.getParent(); !dir.equals(part); dir = dir.getParent()) retained.put(dir, true);
            }
        }
        ArrayList<Path> scratch = new ArrayList<>(scan(part, deadline).keySet());
        Collections.reverse(scratch);
        for (Path path : scratch) if (!retained.containsKey(part.resolve(path))) Files.delete(part.resolve(path));
        if (retained.isEmpty()) Files.deleteIfExists(part); // Keeps the unchanged early return reachable.
        Path space = isDirectory(backups) ? backups : profile;
        Manifest previous = complete();
        if (previous != null && previous.files == files && previous.bytes == bytes && changed.isEmpty()
                && obsolete.isEmpty() && !exists(part) && source.keySet().equals(existing.keySet())) return Status.COMPLETE;

        if (progress.planned > space.toFile().getUsableSpace() / 2) return Status.LOW_SPACE;

        Files.createDirectories(backups);
        if (previous != null) {
            long oldFiles = 0, oldBytes = 0;
            for (BasicFileAttributes old : existing.values())
                if (!old.isDirectory()) { oldFiles++; oldBytes += old.size(); }
            if (oldFiles == previous.files && oldBytes == previous.bytes) rotate(previous, existing, source, deadline);
            else if (complete(true) == null) deleteTree(this.previous); // Neither generation is restorable: rebuild.
        }
        activeDelta = delta();
        if (activeDelta != null) {
            // Retries may discover additional source files. Publish their exclusion before I/O.
            for (Path path : source.keySet())
                if (!activeDelta.containsKey("entry." + path)) activeDelta.setProperty("added." + path, "true");
            store(this.previous.resolve("delta.tmp"), activeDelta);
            move(this.previous.resolve("delta.tmp"), this.previous.resolve("delta"));
        }
        // Withdraw the old manifest before touching its tree. The pending file survives interruption.
        if (exists(manifest)) move(manifest, pending);
        else if (!exists(pending)) Files.createFile(pending);
        Files.createDirectories(mirror);
        Collections.reverse(obsolete); // Children precede their parent directories.
        for (Path path : obsolete) {
            checkTime(deadline);
            preserve(path);
            Files.deleteIfExists(mirror.resolve(path));
        }
        for (Map.Entry<Path, BasicFileAttributes> item : source.entrySet()) {
            checkTime(deadline);
            if (item.getValue().isDirectory()) Files.createDirectories(mirror.resolve(item.getKey()));
        }
        update.run();
        byte[] buffer = new byte[BUFFER_SIZE];
        Files.createDirectories(part);
        for (Path path : changed)
            copy(live.resolve(path), mirror.resolve(path), source.get(path), buffer, deadline, progress, update);
        deleteTree(part);
        checkTime(deadline);
        writeManifest(files, bytes);
        return Status.COMPLETE;
    }

    /** Publish a durable reverse-delta inventory before withdrawing current. Only changed
     * old files move to the delta; unchanged files remain shared with current. On retry
     * current is incomplete, so this inventory and all already preserved files survive.
     */
    private void rotate(Manifest expected, Map<Path, BasicFileAttributes> entries,
            Map<Path, BasicFileAttributes> source, long deadline) throws IOException {
        Files.createDirectory(rotating);
        Files.createDirectory(rotating.resolve("Neighborhoods"));
        Properties index = new Properties();
        long files = 0, bytes = 0;
        for (Map.Entry<Path, BasicFileAttributes> item : entries.entrySet()) {
            checkTime(deadline);
            BasicFileAttributes attr = item.getValue();
            if (!attr.isDirectory()) {
                requireRegular(mirror.resolve(item.getKey()), attr);
                files++;
                bytes += attr.size();
            }
            index.setProperty("entry." + item.getKey(), attr.isDirectory() ? "D" : Long.toString(attr.size()));
        }
        if (files != expected.files || bytes != expected.bytes)
            throw new IOException("Backup contents differ from its manifest");
        // Recording the original inventory also excludes additions on interrupted retries.
        for (Path path : source.keySet())
            if (!entries.containsKey(path)) index.setProperty("added." + path, "true");
        store(rotating.resolve("delta"), index);
        Properties data = new Properties();
        data.setProperty("time", Long.toString(expected.time));
        data.setProperty("files", Long.toString(expected.files));
        data.setProperty("bytes", Long.toString(expected.bytes));
        store(rotating.resolve("manifest"), data);
        checkTime(deadline);
        deleteTree(previous); // Current is still complete throughout rotation.
        move(rotating, previous);
    }

    private static void store(Path path, Properties data) throws IOException {
        try (FileOutputStream out = new FileOutputStream(path.toFile())) {
            data.store(out, null);
            out.getFD().sync();
        }
    }

    private Properties delta() throws IOException {
        Path path = previous.resolve("delta");
        checkDirectories(previous);
        if (!Files.isRegularFile(path, LinkOption.NOFOLLOW_LINKS)) return null;
        Properties data = new Properties();
        try (FileInputStream in = new FileInputStream(path.toFile())) { data.load(in); }
        return data;
    }

    private Path deltaPath(String name) throws IOException {
        Path path = mirror.getFileSystem().getPath(name);
        if (path.isAbsolute() || path.getRoot() != null || path.toString().isEmpty() || !path.normalize().equals(path)
                || path.startsWith("..")) throw new IOException("Invalid delta path");
        return path;
    }

    private void preserve(Path path) throws IOException {
        Properties index = activeDelta;
        if (index == null || !index.containsKey("entry." + path)
                || "D".equals(index.getProperty("entry." + path))) return;
        Path target = previous.resolve("Neighborhoods").resolve(path);
        checkDirectories(target.getParent());
        if (exists(target)) return; // Already preserved by this interrupted pass.
        Path old = mirror.resolve(path);
        if (!Files.isRegularFile(old, LinkOption.NOFOLLOW_LINKS))
            throw new IOException("Missing previous-generation file: " + path);
        Files.createDirectories(target.getParent());
        move(old, target);
    }

    /** A null source denotes a directory, including an empty directory removed by this pass. */
    private Map<Path, Path> restoreSources(boolean older) throws IOException {
        Map<Path, Path> result = new LinkedHashMap<>();
        Properties index = older ? delta() : null;
        Path tree = older ? previous.resolve("Neighborhoods") : mirror;
        if (index == null) {
            for (Map.Entry<Path, BasicFileAttributes> item : scan(tree, NO_DEADLINE).entrySet()) {
                if (!item.getValue().isDirectory()) requireRegular(tree.resolve(item.getKey()), item.getValue());
                result.put(item.getKey(), item.getValue().isDirectory() ? null : tree.resolve(item.getKey()));
            }
        } else {
            ArrayList<String> names = new ArrayList<>(index.stringPropertyNames());
            Collections.sort(names);
            for (String key : names) {
                if (!key.startsWith("entry.")) continue;
                Path path = deltaPath(key.substring(6));
                if ("D".equals(index.getProperty(key))) { result.put(path, null); continue; }
                Path file = tree.resolve(path);
                if (!exists(file)) file = mirror.resolve(path);
                checkDirectories(file.getParent());
                if (!Files.isRegularFile(file, LinkOption.NOFOLLOW_LINKS)
                        || Files.size(file) != Long.parseLong(index.getProperty(key)))
                    throw new IOException("Previous generation is incomplete: " + path);
                result.put(path, file);
            }
        }
        return result;
    }

    private static void verifyGeneration(Manifest expected, Map<Path, Path> sources) throws IOException {
        long files = 0, bytes = 0;
        for (Path path : sources.values()) if (path != null) { files++; bytes += Files.size(path); }
        if (files != expected.files || bytes != expected.bytes)
            throw new IOException("Backup contents differ from its manifest");
    }

    /** Finishes publication if a restore stopped between the two directory renames. */
    public void recoverRestore() throws IOException {
        if (!isDirectory(backups)) return;
        checkDirectories(backups);
        if (exists(ready)) {
            checkDirectories(ready);
            checkDirectories(live);
            if (!exists(live)) {
                Files.createDirectories(live.getParent());
                move(ready, live);
            } else {
                deleteTree(ready);
            }
        }
        deleteTree(staging);
        deleteTree(part);
        deleteTree(rotating);
    }

    public void restore(Manifest expected) throws IOException {
        activeDelta = null;
        Manifest current = expected == null ? null : complete(expected.previous);
        if (expected == null || !expected.matches(current)) throw new IOException("Backup is incomplete or has changed");
        recoverRestore();
        checkDirectories(live);
        Map<Path, Path> entries = restoreSources(expected.previous);
        verifyGeneration(current, entries);
        if (current.bytes > backups.toFile().getUsableSpace()) throw new IOException("Not enough free space to restore neighborhoods");
        Files.createDirectories(live.getParent());
        Files.createDirectory(staging);
        try {
            Progress progress = new Progress();
            byte[] buffer = new byte[BUFFER_SIZE];
            Files.createDirectory(part);
            for (Map.Entry<Path, Path> item : entries.entrySet()) {
                Path target = staging.resolve(item.getKey());
                if (item.getValue() == null) Files.createDirectories(target);
                else {
                    Files.createDirectories(target.getParent());
                    copy(item.getValue(), target, Files.readAttributes(item.getValue(), BasicFileAttributes.class,
                            LinkOption.NOFOLLOW_LINKS), buffer, NO_DEADLINE, progress, () -> {});
                }
            }
            Files.delete(part);
            if (exists(live)) deleteTree(replaced);
            move(staging, ready);
            if (exists(live)) move(live, replaced);
            move(ready, live);
        } catch (IOException failure) {
            try {
                if (exists(ready) && !exists(live) && exists(replaced)) move(replaced, live);
                if (exists(live)) deleteTree(ready);
                deleteTree(staging);
                deleteTree(part);
            } catch (IOException cleanup) {
                failure.addSuppressed(cleanup);
            }
            throw failure;
        }
    }

    private void copy(Path source, Path target, BasicFileAttributes original, byte[] buffer, long deadline,
            Progress progress, Runnable update) throws IOException {
        // A real save named <file>.tmp lives outside this scratch tree.
        Path relative = (target.startsWith(mirror) ? mirror : staging).relativize(target);
        Path temp = part;
        if (relative.getParent() != null)
            for (Path directory : relative.getParent()) temp = temp.resolve(directory.toString() + ".dir");
        Files.createDirectories(temp);
        temp = temp.resolve(relative.getFileName().toString() + ".tmp");
        Path sidecar = temp.resolveSibling(temp.getFileName().toString() + ".src");
        Properties data = new Properties();
        data.setProperty("size", Long.toString(original.size()));
        data.setProperty("mtime", Long.toString(original.lastModifiedTime().toMillis()));
        try {
            long offset = exists(temp) ? Files.size(temp) : 0;
            // No sidecar yet: only a clean interruption below authorizes a resume, and a killed copy
            // never matches an older sidecar's length. One durable write less for every file.
            try (FileInputStream in = new FileInputStream(source.toFile());
                    FileOutputStream out = new FileOutputStream(temp.toFile(), true)) {
                try {
                    checkTime(deadline);
                    // FileInputStream's channel positions without reading the skipped prefix.
                    in.getChannel().position(offset);
                    int read;
                    while ((read = in.read(buffer)) != -1) {
                        checkTime(deadline);
                        out.write(buffer, 0, read);
                        progress.copied += read;
                        update.run();
                    }
                    checkTime(deadline);
                    BasicFileAttributes now = Files.readAttributes(source, BasicFileAttributes.class, LinkOption.NOFOLLOW_LINKS);
                    if (Files.size(temp) != original.size() || now.size() != original.size()
                            || !now.lastModifiedTime().equals(original.lastModifiedTime()))
                        throw new IOException("Save changed while it was copied: " + source);
                    Files.setLastModifiedTime(temp, original.lastModifiedTime());
                    out.flush();
                    out.getFD().sync();
                } catch (InterruptedIOException interrupted) {
                    out.flush();
                    out.getFD().sync();
                    data.setProperty("length", Long.toString(Files.size(temp)));
                    store(sidecar, data);
                    throw interrupted;
                }
            }
            checkTime(deadline);
            if (target.startsWith(mirror)) preserve(mirror.relativize(target));
            move(temp, target);
            Files.deleteIfExists(sidecar);
            if (target.startsWith(mirror)) return; // mirror() deletes the whole scratch tree at its end.
            // Restore still requires Files.delete(part) to see an empty scratch root.
            for (Path dir = temp.getParent(); !dir.equals(part); dir = dir.getParent()) {
                try (java.nio.file.DirectoryStream<Path> entries = Files.newDirectoryStream(dir)) {
                    if (entries.iterator().hasNext()) break;
                }
                Files.delete(dir);
            }
        } catch (InterruptedIOException interrupted) {
            throw interrupted;
        } catch (IOException failure) {
            try {
                Files.deleteIfExists(temp);
                Files.deleteIfExists(sidecar);
            } catch (IOException cleanup) { failure.addSuppressed(cleanup); }
            throw failure;
        }
    }

    private void writeManifest(long files, long bytes) throws IOException {
        Properties data = new Properties();
        data.setProperty("time", Long.toString(System.currentTimeMillis()));
        data.setProperty("files", Long.toString(files));
        data.setProperty("bytes", Long.toString(bytes));
        if (!Files.isRegularFile(pending, LinkOption.NOFOLLOW_LINKS)) throw new IOException("Invalid manifest path");
        try (FileOutputStream out = new FileOutputStream(pending.toFile())) {
            data.store(out, null);
            out.getFD().sync();
        }
        move(pending, manifest);
    }

    private static Map<Path, BasicFileAttributes> scan(Path root, long deadline) throws IOException {
        Map<Path, BasicFileAttributes> entries = new LinkedHashMap<>();
        checkTime(deadline);
        if (!exists(root)) return entries;
        Files.walkFileTree(root, new SimpleFileVisitor<Path>() {
            @Override public FileVisitResult preVisitDirectory(Path path, BasicFileAttributes attrs) throws IOException {
                if (path.equals(root)) return FileVisitResult.CONTINUE;
                return visitFile(path, attrs);
            }

            @Override public FileVisitResult visitFile(Path path, BasicFileAttributes attrs) throws IOException {
                checkTime(deadline);
                entries.put(root.relativize(path), attrs);
                return FileVisitResult.CONTINUE;
            }
        });
        return entries;
    }

    private static void deleteTree(Path path) throws IOException {
        ArrayList<Path> entries = new ArrayList<>(scan(path, NO_DEADLINE).keySet());
        Collections.reverse(entries);
        for (Path entry : entries) Files.delete(path.resolve(entry));
        Files.deleteIfExists(path);
    }

    private void checkDirectories(Path path) throws IOException {
        for (Path dir = path; dir.startsWith(profile); dir = dir.getParent())
            if (exists(dir) && !isDirectory(dir)) throw new IOException("Invalid directory: " + dir);
    }

    private static void checkTime(long deadline) throws InterruptedIOException {
        if (Thread.currentThread().isInterrupted() || (deadline != NO_DEADLINE && System.nanoTime() - deadline >= 0))
            throw new InterruptedIOException("Neighborhood backup timed out or was cancelled");
    }

    private static void requireRegular(Path path, BasicFileAttributes attrs) throws IOException {
        if (!attrs.isRegularFile()) throw new IOException("Invalid save file: " + path);
    }

    private static boolean exists(Path path) {
        return Files.exists(path, LinkOption.NOFOLLOW_LINKS);
    }

    private static boolean isDirectory(Path path) {
        return Files.isDirectory(path, LinkOption.NOFOLLOW_LINKS);
    }

    private static void move(Path from, Path to) throws IOException {
        Files.move(from, to, StandardCopyOption.ATOMIC_MOVE, StandardCopyOption.REPLACE_EXISTING);
    }
}
