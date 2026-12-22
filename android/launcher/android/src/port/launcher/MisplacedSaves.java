package port.launcher;

import java.io.File;
import java.io.IOException;
import java.nio.file.DirectoryIteratorException;
import java.nio.file.DirectoryStream;
import java.nio.file.Files;
import java.nio.file.LinkOption;
import java.nio.file.Path;
import java.nio.file.attribute.BasicFileAttributes;
import java.util.ArrayList;
import java.util.Collections;
import java.util.List;
import java.util.Locale;

/** Read-only, bounded search. Run off the UI thread; an incomplete scan returns no results. */
final class MisplacedSaves {
    private static final int MAX_ENTRIES = 2000, MAX_DEPTH = 4;
    private static final long BUDGET_NANOS = 3_000_000_000L;
    private static final LinkOption NOFOLLOW = LinkOption.NOFOLLOW_LINKS;

    static final class Finding {
        final String edition;
        final File found, destination;
        final long modified;
        final boolean importOnly;
        boolean destinationHasSaves;
        Finding(SaveImport.Edition edition, Path found, Path root, long modified, boolean importOnly) {
            this.edition = edition.id;
            this.found = found.toFile();
            this.destination = root.resolve(edition.profile).toFile();
            this.modified = modified;
            this.importOnly = importOnly;
        }
    }

    private static final class Limit extends IOException { }
    private final long start, budget;
    private final java.util.function.LongSupplier clock;
    private final Path root;
    private final List<Finding> found = new ArrayList<>();
    private final java.util.Map<String, Boolean> destinations = new java.util.HashMap<>();

    private MisplacedSaves(Path root, long budget, java.util.function.LongSupplier clock) {
        this.root = root; this.budget = budget; this.clock = clock; this.start = clock.getAsLong();
    }

    /** root is the normal Sims2 directory even when a QA profile is active. */
    static List<Finding> scan(File root) {
        return scan(root, BUDGET_NANOS, System::nanoTime);
    }

    static List<Finding> scan(File file, long budget, java.util.function.LongSupplier clock) {
        Path root = file.toPath().toAbsolutePath().normalize();
        MisplacedSaves search = new MisplacedSaves(root, budget, clock);
        try {
            if (Files.isDirectory(root, NOFOLLOW)) search.walk(root, 0, false, null);
            for (Finding finding : search.found)
                finding.destinationHasSaves = Boolean.TRUE.equals(search.destinations.get(finding.edition));
            return Collections.unmodifiableList(search.found);
        } catch (IOException | SecurityException e) {
            // An incomplete or inaccessible tree is not a basis for a warning.
            return Collections.emptyList();
        }
    }

    private void check() throws Limit {
        if (Thread.currentThread().isInterrupted() || clock.getAsLong() - start >= budget) throw new Limit();
    }

    /** Count all entries, including files, so a folder full of files cannot stall the scan. */
    private List<Path> children(Path dir) throws IOException {
        check();
        List<Path> result = new ArrayList<>();
        try (DirectoryStream<Path> stream = Files.newDirectoryStream(dir)) {
            java.util.Iterator<Path> it = stream.iterator();
            while (it.hasNext()) {
                check();
                if (result.size() == MAX_ENTRIES) throw new Limit();
                result.add(it.next());
            }
            check();
        } catch (DirectoryIteratorException e) { throw e.getCause(); }
        return result;
    }

    private static SaveImport.Edition edition(String name) {
        for (SaveImport.Edition e : SaveImport.EDITIONS)
            if (e.profile.equalsIgnoreCase(name)) return e;
        return null;
    }

    private static boolean skip(String name) {
        String n = name.toLowerCase(Locale.ROOT);
        return n.equals("game") || n.equals("castaway") || n.equals("petstories")
            || n.equals("lifestories") || n.equals("backups") || n.contains("-qa-")
            || n.contains(".before-import-") || n.contains(".import-stage-");
    }

    private void walk(Path dir, int depth, boolean profile, List<Path> listed) throws IOException {
        if (depth >= MAX_DEPTH) return;
        for (Path child : listed != null ? listed : children(dir)) {
            check();
            String name = child.getFileName().toString();
            if (skip(name) || !Files.isDirectory(child, NOFOLLOW)) continue;
            SaveImport.Edition e = edition(name);
            // Inside a recognised profile inspect only an immediately nested profile,
            // never its Documents, Downloads, caches, or other potentially huge trees.
            if (profile && e == null) continue;
            int childDepth = depth + 1;
            List<Path> profileChildren = null;
            if (e != null) {
                // Reuse this listing for nested-profile discovery: each directory
                // is enumerated at most once during a scan.
                profileChildren = children(child);
                long modified = hasSaves(child, e, profileChildren);
                boolean importOnly = false;
                if (childDepth > 1 && modified == Long.MIN_VALUE) {
                    modified = hasDocumentsOnly(child, e, profileChildren);
                    importOnly = modified != Long.MIN_VALUE;
                }
                if (childDepth > 1 && modified != Long.MIN_VALUE) found.add(new Finding(e, child, root, modified, importOnly));
                if (childDepth == 1 && name.equals(e.profile)) destinations.put(e.id, modified != Long.MIN_VALUE);
            }
            walk(child, childDepth, e != null, profileChildren);
        }
    }

    /** Locate the edition's known Documents path without following symlinks. */
    private long hasSaves(Path profile, SaveImport.Edition edition, List<Path> profileChildren) throws IOException {
        Path dir = profile;
        List<Path> listed = profileChildren;
        for (String part : (edition.documents + "/Neighborhoods").split("/")) {
            Path next = null;
            for (Path child : listed != null ? listed : children(dir)) {
                if (child.getFileName().toString().equalsIgnoreCase(part)
                        && Files.isDirectory(child, NOFOLLOW)) {
                    // Ambiguous case variants are not safe to advise about.
                    if (next != null) return Long.MIN_VALUE;
                    next = child;
                }
            }
            if (next == null) return Long.MIN_VALUE;
            dir = next;
            listed = null;
        }
        return saveFile(profile, dir);
    }

    /** A direct documents-only leaf can be normalized by archive import, not by moving the profile. */
    private long hasDocumentsOnly(Path profile, SaveImport.Edition edition, List<Path> listed) throws IOException {
        Path leaf = null;
        for (Path child : listed) if (child.getFileName().toString().equalsIgnoreCase(edition.leaf)
                && Files.isDirectory(child, NOFOLLOW)) {
            if (leaf != null) return Long.MIN_VALUE;
            leaf = child;
        }
        if (leaf == null) return Long.MIN_VALUE;
        Path neighborhoods = null;
        for (Path child : children(leaf)) if (child.getFileName().toString().equalsIgnoreCase("Neighborhoods")
                && Files.isDirectory(child, NOFOLLOW)) {
            if (neighborhoods != null) return Long.MIN_VALUE;
            neighborhoods = child;
        }
        return neighborhoods == null ? Long.MIN_VALUE : saveFile(profile, neighborhoods);
    }

    /** Only a real, exportable file qualifies; empty Neighborhoods folders do not. */
    private long saveFile(Path profile, Path dir) throws IOException {
        java.util.ArrayDeque<Path> pending = new java.util.ArrayDeque<>();
        pending.add(dir);
        while (!pending.isEmpty()) {
            for (Path child : children(pending.removeFirst())) {
                check();
                String relative = profile.relativize(child).toString().replace(File.separatorChar, '/');
                BasicFileAttributes a = Files.readAttributes(child, BasicFileAttributes.class, NOFOLLOW);
                if (a.isDirectory()) {
                    if (!SaveImport.excluded(relative + "/_")) {
                        // Also bound memory on a very wide Neighborhoods tree.
                        if (pending.size() == MAX_ENTRIES) throw new Limit();
                        pending.addLast(child);
                    }
                } else if (a.isRegularFile() && !SaveImport.excluded(relative)) {
                    return Files.getLastModifiedTime(profile, NOFOLLOW).toMillis();
                }
            }
        }
        return Long.MIN_VALUE;
    }
}
