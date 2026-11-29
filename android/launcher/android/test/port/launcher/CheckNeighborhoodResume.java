package port.launcher;

import java.io.InterruptedIOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.attribute.FileTime;
import java.util.Arrays;
import java.util.List;
import java.util.stream.Stream;

/** Deterministic interruption/resume checks; run with java -ea. */
public final class CheckNeighborhoodResume {
    private static final int SIZE = 3 * 1024 * 1024;

    private static final class Fixture {
        final Path profile = Files.createTempDirectory("neighborhood-resume-");
        final Path live;
        final Path backups = profile.resolve("Backups");
        final Path mirror = backups.resolve("Neighborhoods");
        final Path part = backups.resolve("Neighborhoods.copy");
        final NeighborhoodBackup backup;

        Fixture(boolean castaway) throws Exception {
            live = Files.createDirectories(profile.resolve(castaway
                    ? "Documents/Electronic Arts/The Sims Castaway Stories/Neighborhoods"
                    : "Documents/EA Games/The Sims 2 Legacy/Neighborhoods"));
            backup = new NeighborhoodBackup(profile.toFile(), castaway);
        }

        void write(String name, int size, int seed) throws Exception {
            byte[] bytes = new byte[size];
            for (int i = 0; i < size; i++) bytes[i] = (byte) (seed + i * 31 + i / 257);
            Path path = live.resolve(name);
            Files.createDirectories(path.getParent());
            Files.write(path, bytes);
        }

        NeighborhoodBackup.Progress interrupt(long threshold) throws Exception {
            NeighborhoodBackup.Progress progress = new NeighborhoodBackup.Progress();
            try {
                backup.mirror(30_000, progress, () -> {
                    if (progress.copied > threshold) Thread.currentThread().interrupt();
                });
                throw new AssertionError("Expected interruption");
            } catch (InterruptedIOException expected) {
                Thread.interrupted();
            }
            assert Files.isDirectory(part);
            assert Files.exists(backups.resolve("Neighborhoods.manifest.tmp"));
            return progress;
        }

        NeighborhoodBackup.Progress finish() throws Exception {
            NeighborhoodBackup.Progress progress = new NeighborhoodBackup.Progress();
            assert backup.mirror(30_000, progress, () -> {}) == NeighborhoodBackup.Status.COMPLETE;
            assert progress.copied == progress.planned : "Incorrect remaining-byte plan";
            assert !Files.exists(part);
            assert !Files.exists(backups.resolve("Neighborhoods.manifest.tmp"));
            equalTrees(live, mirror);
            return progress;
        }

        long partialBytes() throws Exception {
            try (Stream<Path> entries = Files.walk(part)) {
                return entries.filter(Files::isRegularFile)
                        .filter(path -> path.toString().endsWith(".tmp"))
                        .mapToLong(path -> path.toFile().length()).sum();
            }
        }
    }

    private static void equalTrees(Path source, Path target) throws Exception {
        try (Stream<Path> entries = Files.walk(source)) {
            for (Path path : (Iterable<Path>) entries::iterator) {
                Path copy = target.resolve(source.relativize(path));
                if (Files.isDirectory(path)) assert Files.isDirectory(copy);
                else assert Arrays.equals(Files.readAllBytes(path), Files.readAllBytes(copy)) : path;
            }
        }
        try (Stream<Path> a = Files.walk(source); Stream<Path> b = Files.walk(target)) {
            assert a.count() == b.count();
        }
    }

    private static void initial(boolean castaway) throws Exception {
        Fixture f = new Fixture(castaway);
        f.write("N001/large.package", SIZE, 1);
        f.write("N001/large.package.tmp", 17, 2);
        f.write("small.package", 31, 3);
        f.write("Other/small.package", 43, 4);
        NeighborhoodBackup.Progress first = f.interrupt(512 * 1024);
        long partial = f.partialBytes();
        assert partial > 0 && partial < SIZE;
        assert f.backup.complete() == null;
        assert f.backup.generations().isEmpty();
        // Unrecognized scratch files and orphan sidecars must be removed.
        Files.write(f.part.resolve("orphan.src"), new byte[]{1});
        Files.write(f.part.resolve("orphan.tmp"), new byte[]{2});
        long total = SIZE + 17 + 31 + 43;
        assert first.planned == total;
        assert f.finish().copied == total - first.copied;
        assert f.backup.complete() != null;
    }

    private static void generations() throws Exception {
        Fixture f = new Fixture(false);
        f.write("N001/town.package", SIZE, 5);
        f.write("unchanged.package", 19, 6);
        f.finish();
        byte[] original = Files.readAllBytes(f.live.resolve("N001/town.package"));
        f.write("N001/town.package", SIZE + 1, 7);
        NeighborhoodBackup.Progress first = f.interrupt(512 * 1024);
        assert f.backup.complete() == null;
        f.backup.generations(); // An incomplete current tree must remain safe to inspect.
        assert f.finish().copied == SIZE + 1 - first.copied;
        List<NeighborhoodBackup.Manifest> versions = f.backup.generations();
        assert versions.size() == 2;
        NeighborhoodBackup.Manifest previous = null;
        for (NeighborhoodBackup.Manifest version : versions) if (version.previous) previous = version;
        assert previous != null;
        f.backup.restore(previous);
        assert Arrays.equals(original, Files.readAllBytes(f.live.resolve("N001/town.package")));
        assert Files.readAllBytes(f.live.resolve("unchanged.package")).length == 19;
    }

    private static void changedSource(boolean sizeChange) throws Exception {
        Fixture f = new Fixture(false);
        f.write("town.package", SIZE, 8);
        f.interrupt(512 * 1024);
        Path source = f.live.resolve("town.package");
        long mtime = Files.getLastModifiedTime(source).toMillis();
        f.write("town.package", sizeChange ? SIZE + 123 : SIZE, 9);
        Files.setLastModifiedTime(source, FileTime.fromMillis(sizeChange ? mtime : mtime + 10_000));
        assert f.finish().copied == Files.size(source) : "Stale partial was reused";
    }

    private static void sameNames() throws Exception {
        Fixture f = new Fixture(false);
        f.write("A/town.package", SIZE, 10);
        f.write("B/town.package", SIZE, 11);
        NeighborhoodBackup.Progress first = f.interrupt(512 * 1024);
        NeighborhoodBackup.Progress second = f.interrupt(SIZE - first.copied + 512 * 1024);
        assert second.planned == 2L * SIZE - first.copied;
        long partial = f.partialBytes();
        assert partial > 0 && partial < SIZE;
        assert f.finish().copied == 2L * SIZE - first.copied - second.copied;
    }

    public static void main(String[] args) throws Exception {
        if (!CheckNeighborhoodResume.class.desiredAssertionStatus()) throw new IllegalStateException("Use java -ea");
        initial(false);
        initial(true);
        generations();
        changedSource(true);
        changedSource(false);
        sameNames();
        System.out.println("PASS: partial resume, first-generation safety, rotation, source changes, duplicate names, Castaway");
    }
}
