package port.launcher;

import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.nio.file.Files;
import java.util.zip.CRC32;

/** Publishes a sidecar/index pair only after both have been staged and validated.
 *  Rename failures restore the old pair. After process death, recovery restores an incomplete
 *  swap or keeps a complete new pair; this is not power-loss atomicity or a CHOICES transaction. */
final class MountTransaction {
    interface Builder { void build(File sidecar, File index) throws IOException; }
    interface Progress { void update(int bytes) throws IOException; }
    interface Rename { boolean move(File from, File to); }

    static final class Corrupt extends IOException {
        final boolean crcMismatch;
        Corrupt(String path, boolean crcMismatch) {
            super(path);
            this.crcMismatch = crcMismatch;
        }
    }

    private final File sidecar, index, stagedSidecar, stagedIndex, oldSidecar, oldIndex;
    private final Rename rename;

    MountTransaction(File sidecar, File index) {
        this(sidecar, index, File::renameTo);
    }

    MountTransaction(File sidecar, File index, Rename rename) {
        this.rename = rename;
        this.sidecar = sidecar;
        this.index = index;
        stagedSidecar = sibling(sidecar, ".staging");
        stagedIndex = sibling(index, ".staging");
        oldSidecar = sibling(sidecar, ".old");
        oldIndex = sibling(index, ".old");
    }

    private static File sibling(File file, String suffix) { return new File(file.getPath() + suffix); }

    boolean recover() throws IOException {
        boolean found = stagedSidecar.exists() || stagedIndex.exists() || oldSidecar.exists()
            || oldIndex.exists() || sibling(stagedIndex, ".part").exists();
        boolean complete = sidecar.isDirectory() && index.isFile()
            && !stagedSidecar.exists() && !stagedIndex.exists();
        if (!complete && (oldSidecar.exists() || oldIndex.exists())) {
            // A backup may be absent because its live file has not yet been moved aside.
            restore(oldSidecar, sidecar);
            restore(oldIndex, index);
        } else if (!complete && !oldSidecar.exists() && !oldIndex.exists()) {
            // First mount interrupted between the two publish renames: no old pair to restore.
            if (sidecar.exists() && !index.exists() && stagedIndex.exists()) delete(sidecar);
        }
        delete(stagedSidecar);
        delete(stagedIndex);
        delete(sibling(stagedIndex, ".part"));
        delete(oldSidecar);
        delete(oldIndex);
        return found;
    }

    void run(Builder builder) throws IOException {
        recover();
        if (!stagedSidecar.mkdirs()) throw new IOException("cannot create " + stagedSidecar);
        try {
            builder.build(stagedSidecar, stagedIndex);
            if (!stagedSidecar.isDirectory() || !stagedIndex.isFile())
                throw new IOException("incomplete staged mount " + index);
            boolean movedSidecar = false, movedIndex = false, installedSidecar = false, installedIndex = false;
            try {
                if (sidecar.exists()) { move(sidecar, oldSidecar); movedSidecar = true; }
                if (index.exists()) { move(index, oldIndex); movedIndex = true; }
                move(stagedSidecar, sidecar); installedSidecar = true;
                move(stagedIndex, index); installedIndex = true;
            } catch (IOException failure) {
                try {
                    if (installedIndex) delete(index);
                    if (installedSidecar) delete(sidecar);
                    if (movedSidecar) restore(oldSidecar, sidecar);
                    if (movedIndex) restore(oldIndex, index);
                } catch (IOException rollback) { failure.addSuppressed(rollback); }
                throw failure;
            }
        } catch (IOException | RuntimeException failure) {
            try { delete(stagedSidecar); delete(stagedIndex); delete(sibling(stagedIndex, ".part")); }
            catch (IOException cleanup) { failure.addSuppressed(cleanup); }
            throw failure;
        }
        // Publication has succeeded: cleanup must not prevent the caller from recording CHOICES.
        // Recovery retries any leftover backup deletion on the next launch/mount.
        try { delete(oldSidecar); delete(oldIndex); } catch (IOException ignored) { }
    }

    static void copyChecked(InputStream in, File out, long size, long expectedCrc, Progress progress)
            throws IOException {
        File parent = out.getParentFile();
        if (!parent.isDirectory() && !parent.mkdirs()) throw new IOException("cannot create " + parent);
        CRC32 crc = new CRC32();
        long written = 0;
        byte[] buffer = new byte[1 << 20];
        try (FileOutputStream stream = new FileOutputStream(out)) {
            for (int n; (n = in.read(buffer)) != -1;) {
                if (n == 0) continue;
                progress.update(n);
                stream.write(buffer, 0, n);
                crc.update(buffer, 0, n);
                written += n;
            }
            stream.getFD().sync();
        }
        if (written != size) throw new Corrupt(out.getPath(), false);
        if (crc.getValue() != expectedCrc) throw new Corrupt(out.getPath(), true);
    }

    private void restore(File old, File live) throws IOException {
        if (old.exists()) { delete(live); move(old, live); }
    }

    private void move(File from, File to) throws IOException {
        if (to.exists() || !rename.move(from, to)) throw new IOException("cannot rename " + from + " to " + to);
    }

    private static void delete(File file) throws IOException {
        if (!file.exists()) return;
        if (file.isDirectory() && !Files.isSymbolicLink(file.toPath())) {
            File[] children = file.listFiles();
            if (children == null) throw new IOException("cannot list " + file);
            for (File child : children) delete(child);
        }
        if (!file.delete()) throw new IOException("cannot delete " + file);
    }
}
