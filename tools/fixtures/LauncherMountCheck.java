package port.launcher;

import java.io.ByteArrayInputStream;
import java.io.File;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Arrays;
import java.util.Map;
import java.util.TreeMap;
import java.util.zip.CRC32;

/** Host tests execute the same staging, CRC/size checking, and publication helper as MountJob. */
public final class LauncherMountCheck {
    private static Path root;
    private static int cases;

    private static File sibling(File f, String suffix) { return new File(f.getPath() + suffix); }
    private static void require(boolean value, String message) {
        if (!value) throw new AssertionError(message);
    }
    private static void write(File f, String data) throws IOException {
        Files.createDirectories(f.toPath().getParent());
        Files.write(f.toPath(), data.getBytes(StandardCharsets.UTF_8));
    }
    private static void member(File dir, String path, String data, boolean badCrc, boolean badSize)
            throws IOException {
        byte[] bytes = data.getBytes(StandardCharsets.UTF_8);
        CRC32 crc = new CRC32(); crc.update(bytes);
        try (ByteArrayInputStream in = new ByteArrayInputStream(bytes)) {
            MountTransaction.copyChecked(in, new File(dir, path), bytes.length + (badSize ? 1 : 0),
                crc.getValue() ^ (badCrc ? 1 : 0), n -> { });
        }
    }
    private static void build(File side, File index, String version, int failure) throws IOException {
        member(side, "nested/keep.bin", version + "-keep", false, false);
        member(side, "nested/sound.bin", version + "-sound", failure == 1, failure == 2);
        // Simulates StoredArchive.writeIndex's synced temporary file and publication rename.
        File part = sibling(index, ".part");
        write(part, version + "-index");
        if (failure == 3) throw new IOException("injected index write failure");
        Files.move(part.toPath(), index.toPath());
    }
    private static Map<String, String> snapshot(File side, File index) throws IOException {
        Map<String, String> result = new TreeMap<>();
        if (side.exists()) try (java.util.stream.Stream<Path> paths = Files.walk(side.toPath())) {
            for (Path p : (Iterable<Path>) paths.filter(Files::isRegularFile)::iterator)
                result.put(side.toPath().relativize(p).toString(), Arrays.toString(Files.readAllBytes(p)));
        }
        if (index.exists()) result.put("INDEX", Arrays.toString(Files.readAllBytes(index.toPath())));
        return result;
    }
    private static void clean(File side, File index) {
        for (File f : new File[] {sibling(side, ".old"), sibling(index, ".old"),
                sibling(side, ".staging"), sibling(index, ".staging"), sibling(index, ".staging.part")})
            require(!f.exists(), "leftover " + f);
    }
    private static File[] pair(String name) throws IOException {
        File dir = Files.createDirectory(root.resolve(name)).toFile();
        File side = new File(dir, "mount-test-part"), index = new File(dir, "mount-test-part.zmi");
        return new File[] {side, index};
    }
    private static void pass(String text) { ++cases; System.out.println("PASS " + text); }

    public static void main(String[] args) throws Exception {
        root = new File(args[0]).toPath();
        Files.createDirectories(root);
        File[] pair = pair("normal"); File side = pair[0], index = pair[1];
        MountTransaction tx = new MountTransaction(side, index);
        tx.run((s, i) -> build(s, i, "old", 0));
        Map<String, String> old = snapshot(side, index);
        require(old.size() == 3, "first mount files"); clean(side, index);
        pass("first mount publishes complete pair");
        write(new File(side, "obsolete.bin"), "remove on remount");
        tx.run((s, i) -> build(s, i, "new", 0));
        require(!new File(side, "obsolete.bin").exists(), "obsolete sidecar member survived");
        require(!old.equals(snapshot(side, index)), "remount did not replace pair");
        clean(side, index); old = snapshot(side, index);
        pass("remount replaces both outputs and removes obsolete files");
        for (int failure = 1; failure <= 3; ++failure) {
            final int injected = failure;
            try { tx.run((s, i) -> build(s, i, "bad", injected)); throw new AssertionError("accepted failure"); }
            catch (MountTransaction.Corrupt expected) { require(failure != 3, "wrong exception"); }
            catch (IOException expected) { require(failure == 3, "wrong exception: " + expected); }
            require(old.equals(snapshot(side, index)), "failure changed old pair"); clean(side, index);
        }
        pass("CRC, size, and staged index-write failures preserve old bytes");
        for (int failAt = 1; failAt <= 4; ++failAt) {
            final int target = failAt; final int[] moves = {0};
            MountTransaction failing = new MountTransaction(side, index,
                (from, to) -> ++moves[0] != target && from.renameTo(to));
            try { failing.run((s, i) -> build(s, i, "bad", 0)); throw new AssertionError("rename accepted"); }
            catch (IOException expected) { }
            require(old.equals(snapshot(side, index)), "rename " + failAt + " changed old pair");
            clean(side, index);
        }
        pass("all four remount rename failures roll back both outputs");
        for (int step = 0; step <= 4; ++step) {
            File[] files = pair("crash-" + step); File s = files[0], i = files[1];
            MountTransaction recovery = new MountTransaction(s, i);
            recovery.run((a, b) -> build(a, b, "old", 0));
            Map<String, String> before = snapshot(s, i);
            File ss = sibling(s, ".staging"), si = sibling(i, ".staging");
            require(ss.mkdir(), "stage mkdir"); build(ss, si, "new", 0);
            if (step >= 1) Files.move(s.toPath(), sibling(s, ".old").toPath());
            if (step >= 2) Files.move(i.toPath(), sibling(i, ".old").toPath());
            if (step >= 3) Files.move(ss.toPath(), s.toPath());
            if (step >= 4) Files.move(si.toPath(), i.toPath());
            require(recovery.recover(), "did not find leftovers");
            if (step < 4) require(before.equals(snapshot(s, i)), "crash " + step + " did not restore old pair");
            else require(new String(Files.readAllBytes(i.toPath()), StandardCharsets.UTF_8).equals("new-index"),
                "completed swap did not retain new index");
            clean(s, i); require(!recovery.recover(), "recovery not idempotent");
        }
        pass("process death at each swap boundary restores old or retains complete new pair");
        File[] stagedOnly = pair("staging-only");
        MountTransaction staging = new MountTransaction(stagedOnly[0], stagedOnly[1]);
        staging.run((s, i) -> build(s, i, "old", 0));
        Map<String, String> before = snapshot(stagedOnly[0], stagedOnly[1]);
        member(sibling(stagedOnly[0], ".staging"), "partial", "partial", false, false);
        write(sibling(stagedOnly[1], ".staging.part"), "partial index");
        staging.recover(); require(before.equals(snapshot(stagedOnly[0], stagedOnly[1])), "staging altered live");
        clean(stagedOnly[0], stagedOnly[1]);
        pass("staging-only leftovers are discarded without touching old pair");
        for (int failAt = 1; failAt <= 2; ++failAt) {
            File[] empty = pair("first-failure-" + failAt); final int[] moves = {0}; final int target = failAt;
            try {
                new MountTransaction(empty[0], empty[1], (a, b) -> ++moves[0] != target && a.renameTo(b))
                    .run((s, i) -> build(s, i, "new", 0));
                throw new AssertionError("first rename failure accepted");
            } catch (IOException expected) { }
            require(!empty[0].exists() && !empty[1].exists(), "first failure published half pair");
            clean(empty[0], empty[1]);
        }
        File[] half = pair("first-crash");
        build(half[0], sibling(half[1], ".staging"), "new", 0);
        new MountTransaction(half[0], half[1]).recover();
        require(!half[0].exists() && !half[1].exists(), "first crash left half pair");
        pass("first-mount rename failures and interrupted half publication leave no live pair");
        File[] emptySide = pair("stored-only");
        new MountTransaction(emptySide[0], emptySide[1]).run((s, i) -> write(i, "stored index"));
        require(emptySide[0].isDirectory() && emptySide[1].isFile(), "empty sidecar mount failed");
        pass("stored-only archive publishes an empty sidecar with its index");
        System.out.println("PASS mount transaction: " + cases + " scenario groups");
    }
}
