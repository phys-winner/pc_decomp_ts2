package port.launcher;

import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.nio.file.Files;
import java.nio.file.LinkOption;
import java.nio.file.Path;
import java.text.SimpleDateFormat;
import java.util.ArrayList;
import java.util.Collections;
import java.util.Comparator;
import java.util.Date;
import java.util.HashSet;
import java.util.List;
import java.util.Locale;
import java.util.Properties;
import java.util.UUID;
import java.util.zip.CRC32;

/** Archive profile discovery and publication. Callers must hold the game/backup guard. */
public final class SaveImport {
    private SaveImport() { }

    static final class Edition {
        final String id, profile, documents, leaf;
        Edition(String id, String profile, String vendor, String leaf) {
            this.id = id;
            this.profile = profile;
            this.documents = "Documents/" + vendor + "/" + leaf;
            this.leaf = leaf;
        }
    }

    static final Edition[] EDITIONS = {
        new Edition("legacy", "userdata", "EA Games", "The Sims 2 Legacy"),
        new Edition("castaway", "castaway-userdata", "Electronic Arts", "The Sims Castaway Stories"),
        new Edition("petstories", "petstories-userdata", "Electronic Arts", "The Sims Pet Stories"),
        new Edition("lifestories", "lifestories-userdata", "Electronic Arts", "The Sims Life Stories")
    };

    static final class Plan {
        final String edition, sourceRoot, documentRoot;
        final boolean documentsOnly;
        final List<Zip.Entry> entries = new ArrayList<>();
        final List<String> paths = new ArrayList<>();
        long bytes, newest;
        Plan(Edition edition, String sourceRoot, String documentRoot, boolean documentsOnly) {
            this.edition = edition.id;
            this.sourceRoot = sourceRoot;
            this.documentRoot = documentRoot;
            this.documentsOnly = documentsOnly;
        }
    }

    private static final class Candidate {
        final Edition edition;
        final String root, document;
        final boolean documentsOnly, canonical;
        Candidate(Edition edition, String root, String document, boolean documentsOnly, boolean canonical) {
            this.edition = edition; this.root = root; this.document = document;
            this.documentsOnly = documentsOnly; this.canonical = canonical;
        }
        int depth() { return root.isEmpty() ? 0 : root.split("/").length; }
    }

    private static String join(String[] parts, int start, int end) {
        StringBuilder result = new StringBuilder();
        for (int i = start; i < end; ++i) {
            if (result.length() > 0) result.append('/');
            result.append(parts[i]);
        }
        return result.toString();
    }

    static boolean suppressed(String path) {
        String[] components = path.split("/");
        // Callers pass file paths; a player's filename may itself contain "-qa-".
        for (int i = 0; i + 1 < components.length; ++i) {
            String s = components[i].toLowerCase(Locale.ROOT);
            if (s.equals("backups") || s.contains("-qa-")) return true;
        }
        return false;
    }

    /** Canonicalize shared Documents/vendor prefixes even when the ZIP uses different case. */
    private static String canonicalPrefix(String path, String documents) {
        String[] parts = path.split("/"), expected = documents.split("/");
        for (int i = 0; i < parts.length && i < expected.length; ++i) {
            if (!parts[i].equalsIgnoreCase(expected[i])) break;
            parts[i] = expected[i];
        }
        if (parts.length == 1 && parts[0].equalsIgnoreCase("registry.txt")) parts[0] = "registry.txt";
        if (parts.length > expected.length && join(parts, 0, expected.length).equals(documents)) {
            int child = expected.length;
            if (parts[child].equalsIgnoreCase("Neighborhoods")) parts[child] = "Neighborhoods";
            if (parts[child].equalsIgnoreCase("Downloads")) parts[child] = "Downloads";
        }
        return join(parts, 0, parts.length);
    }

    static boolean excluded(String path) {
        String[] components = path.toLowerCase(Locale.ROOT).split("/");
        for (int i = 0; i + 1 < components.length; ++i) {
            String s = components[i];
            if (s.equals("backups") || s.equals("shadercache") || s.equals("texturecache")
                    || s.equals("thumbnails") || s.equals("caches") || s.equals("cache")
                    || s.equals("temp") || s.equals("tmp") || s.equals("logs") || s.equals("crashdumps")
                    || s.contains("-qa-")) return true;
        }
        String leaf = components[components.length - 1];
        return leaf.equals("live.txt") || leaf.equals("input.txt") || leaf.equals("nodircache")
                || leaf.endsWith(".log") || leaf.endsWith(".dmp") || leaf.endsWith(".mdmp")
                || leaf.endsWith(".stackdump") || leaf.endsWith(".tmp") || leaf.endsWith(".lock")
                || leaf.endsWith(".cache") || (leaf.startsWith("crash") && leaf.endsWith(".txt"));
    }

    private static String under(String name, String root) {
        if (root.isEmpty()) return name;
        if (name.length() <= root.length() || !name.regionMatches(true, 0, root, 0, root.length())
                || name.charAt(root.length()) != '/') return null;
        return name.substring(root.length() + 1);
    }

    /** Discovers one preferred source per edition, without reading or changing any files. */
    static List<Plan> find(Zip zip) throws IOException {
        List<String> names = new ArrayList<>();
        for (Zip.Entry entry : zip.entries) {
            String clean = Install.relative(entry.name);
            if (clean == null) throw new Failure(Failure.UNSAFE, entry.name);
            names.add(clean);
        }
        List<Plan> plans = new ArrayList<>();
        for (Edition edition : EDITIONS) {
            List<Candidate> candidates = new ArrayList<>();
            for (int entryIndex = 0; entryIndex < names.size(); ++entryIndex) {
                String name = names.get(entryIndex);
                if (zip.entries.get(entryIndex).directory() || suppressed(name)) continue;
                String[] parts = name.split("/");
                for (int i = 0; i + 2 < parts.length; ++i) {
                    if (!parts[i].equalsIgnoreCase(edition.leaf) || !parts[i + 1].equalsIgnoreCase("Neighborhoods")
                            || excluded(join(parts, i + 2, parts.length))) continue;
                    String doc = join(parts, 0, i + 1);
                    boolean full = i >= 2 && parts[i - 2].equalsIgnoreCase("Documents")
                            && edition.documents.split("/")[1].equalsIgnoreCase(parts[i - 1]);
                    String root = full ? join(parts, 0, i - 2) : doc;
                    boolean canonical = full && i >= 3 && parts[i - 3].equalsIgnoreCase(edition.profile);
                    boolean duplicate = false;
                    for (Candidate old : candidates) if (old.root.equalsIgnoreCase(root) && old.document.equalsIgnoreCase(doc)) duplicate = true;
                    if (!duplicate) candidates.add(new Candidate(edition, root, doc, !full, canonical));
                }
            }
            if (candidates.isEmpty()) continue;
            Collections.sort(candidates, Comparator.<Candidate>comparingInt(c -> c.canonical ? 0 : 1)
                    .thenComparingInt(Candidate::depth).thenComparing(c -> c.root, String.CASE_INSENSITIVE_ORDER));
            Candidate c = candidates.get(0);
            Plan plan = new Plan(edition, c.root, c.document, c.documentsOnly);
            HashSet<String> targets = new HashSet<>();
            java.util.Map<String, String> spellings = new java.util.HashMap<>();
            for (int i = 0; i < names.size(); ++i) {
                Zip.Entry entry = zip.entries.get(i);
                String path = names.get(i);
                if (entry.directory() || suppressed(path)) continue;
                String relative = under(path, c.root);
                if (relative == null || relative.isEmpty() || excluded(relative)) continue;
                // An unnamed wrapper can contain both game files and profiles. Never import
                // sibling game parts or another named profile into this edition's profile.
                if (!c.documentsOnly && !c.canonical) {
                    String first = relative.split("/", 2)[0].toLowerCase(Locale.ROOT);
                    boolean unrelated = first.equals("game") || first.equals("castaway")
                        || first.equals("petstories") || first.equals("lifestories")
                        || first.equals("base") || first.matches("ep[1-9][0-9]*|sp[1-9][0-9]*");
                    for (Edition other : EDITIONS) if (first.equals(other.profile)) unrelated = true;
                    if (unrelated) continue;
                }
                if (c.documentsOnly) relative = edition.documents + "/" + relative;
                else {
                    String doc = under(path, c.document);
                    if (doc != null) relative = edition.documents + "/" + doc;
                    // A profile-content archive containing multiple editions must not merge them.
                    else if (relative.regionMatches(true, 0, "Documents/", 0, 10)) {
                        boolean other = false;
                        for (Edition e : EDITIONS) if (e != edition && under(relative, e.documents) != null) other = true;
                        if (other) continue;
                    }
                }
                relative = canonicalPrefix(relative, edition.documents);
                if (entry.encrypted()) throw new Failure(Failure.ENCRYPTED, entry.name);
                if (!Zip.supported(entry.method)) throw new Failure(Failure.METHOD, Zip.methodName(entry.method));
                if (!targets.add(relative.toLowerCase(Locale.ROOT))) throw new Failure(Failure.UNSAFE, entry.name);
                String[] components = relative.split("/");
                for (int n = 1; n <= components.length; ++n) {
                    String name = join(components, 0, n), key = name.toLowerCase(Locale.ROOT);
                    String old = spellings.putIfAbsent(key, name);
                    if (old != null && !old.equals(name)) throw new Failure(Failure.UNSAFE, entry.name);
                }
                if (Long.MAX_VALUE - plan.bytes < entry.size) throw new Failure(Failure.CORRUPT, entry.name);
                plan.entries.add(entry); plan.paths.add(relative); plan.bytes += entry.size;
                plan.newest = Math.max(plan.newest, entry.time);
            }
            plans.add(plan);
        }
        return plans;
    }

    /** Canonical name; QA names are intent-only, never derived from an archive. */
    public static File profile(File root, String edition, String requested) {
        Edition e = null;
        for (Edition item : EDITIONS) if (item.id.equals(edition)) e = item;
        if (e == null) throw new IllegalArgumentException("Unknown edition");
        if (requested != null && !requested.matches("userdata-qa-[A-Za-z0-9_-]{1,64}"))
            throw new IllegalArgumentException("Invalid QA profile");
        return new File(root, requested == null ? e.profile : e.profile.substring(0, e.profile.length() - "userdata".length()) + requested);
    }

    static String backupName(File profile, long time) {
        return profile.getName() + ".before-import-" + new SimpleDateFormat("yyyyMMdd-HHmmss", Locale.ROOT).format(new Date(time));
    }

    private static boolean exists(Path path) throws IOException {
        try {
            Files.readAttributes(path, java.nio.file.attribute.BasicFileAttributes.class, LinkOption.NOFOLLOW_LINKS);
            return true;
        } catch (java.nio.file.NoSuchFileException missing) { return false; }
    }
    private static void directory(Path path) throws IOException {
        if (Files.isSymbolicLink(path) || !Files.isDirectory(path, LinkOption.NOFOLLOW_LINKS))
            throw new IOException("Invalid profile directory: " + path);
    }
    /** Old shared-storage file systems refuse to set times; the contents are still valid. */
    private static void modified(Path file, java.nio.file.attribute.FileTime time) {
        try { Files.setLastModifiedTime(file, time); } catch (IOException | SecurityException ignored) { }
    }

    /** Deletes an unpublished copy made by this class; best effort, links are never followed. */
    private static void discard(Path stage) {
        try {
            if (!exists(stage) || Files.isSymbolicLink(stage)) return;
            Files.walkFileTree(stage, new java.nio.file.SimpleFileVisitor<Path>() {
                @Override public java.nio.file.FileVisitResult visitFile(Path p, java.nio.file.attribute.BasicFileAttributes a) throws IOException {
                    Files.delete(p); return java.nio.file.FileVisitResult.CONTINUE;
                }
                @Override public java.nio.file.FileVisitResult postVisitDirectory(Path p, IOException e) throws IOException {
                    if (e != null) throw e;
                    Files.delete(p); return java.nio.file.FileVisitResult.CONTINUE;
                }
            });
        } catch (IOException | SecurityException ignored) { }
    }

    /** Copies left by a killed import. Call only when the profile has no receipt. */
    private static void discardStale(Path profile) throws IOException {
        String name = java.util.regex.Pattern.quote(profile.getFileName().toString()) + "\\.import-stage-[0-9a-f-]{36}";
        List<Path> stale = new ArrayList<>();
        try (java.nio.file.DirectoryStream<Path> siblings = Files.newDirectoryStream(profile.getParent())) {
            for (Path p : siblings) if (p.getFileName().toString().matches(name)) stale.add(p);
        } catch (java.nio.file.DirectoryIteratorException e) { throw e.getCause(); }
        for (Path p : stale) discard(p);
    }

    /** Frees the space of copies left by a killed import. The caller holds the game/import guard;
     *  a profile whose receipt still exists is left to recover(). */
    public static void sweep(File file) throws IOException {
        Path profile = file.toPath().toAbsolutePath().normalize();
        if (!exists(profile.getParent()) || exists(receipt(profile))) return;
        directory(profile.getParent());
        discardStale(profile);
    }

    private static Path receipt(Path profile) { return profile.resolveSibling(profile.getFileName() + ".import-pending"); }

    /** Roll back an interrupted swap. Never removes either old profile or staged content. */
    public static boolean recover(File file) throws IOException {
        Path profile = file.toPath().toAbsolutePath().normalize(), parent = profile.getParent(), record = receipt(profile);
        if (!exists(record)) return false;
        directory(parent);
        if (Files.isSymbolicLink(record) || !Files.isRegularFile(record, LinkOption.NOFOLLOW_LINKS) || Files.size(record) > 4096)
            throw new IOException("Invalid import receipt: " + record);
        Properties props = new Properties();
        try (InputStream in = new FileInputStream(record.toFile())) { props.load(in); }
        String backup = props.getProperty("backup", ""), stage = props.getProperty("stage", "");
        String base = profile.getFileName().toString();
        if (!backup.matches(java.util.regex.Pattern.quote(base) + "\\.before-import-[0-9]{8}-[0-9]{6}(?:-[0-9]+)?")
                || !stage.matches(java.util.regex.Pattern.quote(base) + "\\.import-stage-[0-9a-f-]{36}"))
            throw new IOException("Invalid import receipt names");
        Path old = parent.resolve(backup), staged = parent.resolve(stage);
        String hadValue = props.getProperty("had", "");
        if (!hadValue.equals("true") && !hadValue.equals("false")) throw new IOException("Invalid import receipt state");
        boolean had = hadValue.equals("true"), hasOld = exists(old), hasStage = exists(staged), hasProfile = exists(profile);
        if (hasOld) directory(old);
        if (hasStage) directory(staged);
        if (hasProfile) directory(profile);
        // A profile appearing while the old one is renamed is not the staged publication.
        // Do not discard the receipt or replace either tree when another writer intervened.
        if ((!had && hasOld) || (hasProfile && hasStage && (!had || hasOld)))
            throw new IOException("Ambiguous interrupted profile import");
        if (!hasProfile && hasOld) Files.move(old, profile);
        else if (!hasProfile && had) throw new IOException("Missing both profile and backup");
        Files.delete(record);
        return true;
    }

    private static long treeSize(Path root) throws IOException {
        if (!exists(root)) return 0;
        directory(root);
        final long[] size = {0};
        Files.walkFileTree(root, new java.nio.file.SimpleFileVisitor<Path>() {
            @Override public java.nio.file.FileVisitResult preVisitDirectory(Path p, java.nio.file.attribute.BasicFileAttributes a) throws IOException {
                if (a.isSymbolicLink()) throw new IOException("Linked profile directory: " + p);
                return java.nio.file.FileVisitResult.CONTINUE;
            }
            @Override public java.nio.file.FileVisitResult visitFile(Path p, java.nio.file.attribute.BasicFileAttributes a) throws IOException {
                if (!a.isRegularFile() || Long.MAX_VALUE - size[0] < a.size()) throw new IOException("Invalid profile file: " + p);
                size[0] += a.size(); return java.nio.file.FileVisitResult.CONTINUE;
            }
        });
        return size[0];
    }

    private static void copyTree(Path source, Path target, String skip, Progress progress) throws IOException {
        if (!exists(source)) return;
        directory(source);
        HashSet<String> copied = new HashSet<>();
        Files.walkFileTree(source, new java.nio.file.SimpleFileVisitor<Path>() {
            private Path output(Path p) throws IOException {
                String rel = source.relativize(p).toString().replace(File.separatorChar, '/');
                if (rel.isEmpty()) return target;
                String canonical = canonicalPrefix(rel, skip);
                if (!copied.add(canonical.toLowerCase(Locale.ROOT))) throw new IOException("Ambiguous profile path: " + p);
                return target.resolve(canonical);
            }
            @Override public java.nio.file.FileVisitResult preVisitDirectory(Path p, java.nio.file.attribute.BasicFileAttributes a) throws IOException {
                if (a.isSymbolicLink()) throw new IOException("Linked profile directory: " + p);
                String rel = source.relativize(p).toString().replace(File.separatorChar, '/');
                if (rel.equalsIgnoreCase(skip)) return java.nio.file.FileVisitResult.SKIP_SUBTREE;
                Files.createDirectories(output(p));
                return java.nio.file.FileVisitResult.CONTINUE;
            }
            @Override public java.nio.file.FileVisitResult visitFile(Path p, java.nio.file.attribute.BasicFileAttributes a) throws IOException {
                if (!a.isRegularFile()) throw new IOException("Invalid profile file: " + p);
                Path out = output(p);
                try (FileInputStream in = new FileInputStream(p.toFile()); FileOutputStream o = new FileOutputStream(out.toFile())) {
                    byte[] buffer = new byte[256 * 1024];
                    for (int n; (n = in.read(buffer)) != -1;) {
                        if (progress != null) progress.copied(source.relativize(p).toString(), 0);
                        o.write(buffer, 0, n);
                    }
                    o.getFD().sync();
                }
                modified(out, a.lastModifiedTime());
                return java.nio.file.FileVisitResult.CONTINUE;
            }
        });
    }

    interface Progress { void copied(String path, long bytes) throws IOException; }

    /** Publish one plan. Caller holds neighborhoods.lock and verifies all game processes stopped. */
    static File apply(Zip zip, Plan plan, File destination, File backup, Progress progress) throws IOException {
        File parent = destination.getAbsoluteFile().getParentFile();
        return apply(zip, plan, destination, backup, parent.getUsableSpace(), progress);
    }

    /** The explicit space value permits deterministic low-space tests. */
    static File apply(Zip zip, Plan plan, File destination, File backup, long free, Progress progress) throws IOException {
        Path profile = destination.toPath().toAbsolutePath().normalize(), parent = profile.getParent();
        directory(parent);
        recover(destination);
        discardStale(profile);
        if (exists(profile)) directory(profile);
        Path old = backup.toPath().toAbsolutePath().normalize();
        if (!old.getParent().equals(parent) || !old.getFileName().toString().matches(
                java.util.regex.Pattern.quote(profile.getFileName().toString()) + "\\.before-import-[0-9]{8}-[0-9]{6}(?:-[0-9]+)?") || exists(old))
            throw new IOException("Invalid or occupied backup name: " + old);
        long existing = plan.documentsOnly ? treeSize(profile) : 0;
        if (plan.bytes > Long.MAX_VALUE - existing - (64L << 20)) throw new IOException("Profile size overflow");
        long required = plan.bytes + existing + (64L << 20);
        if (free < required) throw new Failure(Failure.FULL, null, required, free);
        Path staged = parent.resolve(profile.getFileName() + ".import-stage-" + UUID.randomUUID());
        Files.createDirectory(staged);
        Path record = receipt(profile);
        boolean recorded = false;
        try {
        if (plan.documentsOnly) {
            Edition e = null;
            for (Edition item : EDITIONS) if (item.id.equals(plan.edition)) e = item;
            if (e == null) throw new IOException("Unknown edition");
            copyTree(profile, staged, e.documents, progress);
        }
        for (int i = 0; i < plan.entries.size(); ++i) {
            Zip.Entry entry = plan.entries.get(i);
            String path = plan.paths.get(i);
            Path out = staged.resolve(path).normalize();
            if (!out.startsWith(staged)) throw new Failure(Failure.UNSAFE, path);
            Files.createDirectories(out.getParent());
            CRC32 crc = new CRC32(); long count = 0;
            try (InputStream in = zip.open(entry); FileOutputStream o = new FileOutputStream(out.toFile())) {
                byte[] buffer = new byte[256 * 1024];
                for (int n; (n = in.read(buffer)) != -1;) {
                    if (n > entry.size - count) throw new Failure(Failure.SIZE_MISMATCH, path);
                    o.write(buffer, 0, n); crc.update(buffer, 0, n); count += n;
                    if (progress != null) progress.copied(path, n);
                }
                o.getFD().sync();
            }
            if (count != entry.size) throw new Failure(Failure.SIZE_MISMATCH, path);
            if (crc.getValue() != entry.crc) throw new Failure(Failure.CRC_MISMATCH, path);
            if (entry.timeKnown) modified(out, java.nio.file.attribute.FileTime.fromMillis(entry.time));
        }
        if (progress != null) progress.copied("", 0); // Last cancellation point before publication.
        Properties properties = new Properties();
        properties.setProperty("backup", old.getFileName().toString());
        properties.setProperty("stage", staged.getFileName().toString());
        properties.setProperty("had", Boolean.toString(exists(profile)));
        Path temp = parent.resolve(record.getFileName() + "." + UUID.randomUUID());
        try (FileOutputStream out = new FileOutputStream(temp.toFile())) {
            properties.store(out, null); out.getFD().sync();
        }
        Files.move(temp, record);
        recorded = true;
        } finally { if (!recorded) discard(staged); }
        boolean had = exists(profile);
        try {
            if (had) Files.move(profile, old);
            Files.move(staged, profile);
        } catch (IOException | RuntimeException failure) {
            try { recover(destination); } catch (IOException | RuntimeException rollback) { failure.addSuppressed(rollback); }
            throw failure;
        }
        // Publication succeeded. A retained receipt is harmless and is cleared on recovery.
        try { Files.delete(record); } catch (IOException ignored) { }
        return old.toFile();
    }
}
