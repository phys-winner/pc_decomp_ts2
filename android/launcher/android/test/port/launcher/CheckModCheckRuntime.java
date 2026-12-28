package port.launcher;

import android.content.Context;
import java.io.File;
import java.nio.file.Files;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicInteger;

/** PC controller tests. Android scheduling/storage boundaries are replaced, the scan and State are real. */
public final class CheckModCheckRuntime {
    static volatile CountDownLatch loadEntered, loadRelease, fingerprintEntered, fingerprintRelease, scanEntered, scanRelease,
        snapshotEntered, snapshotRelease;
    static final AtomicInteger scans = new AtomicInteger(), fingerprints = new AtomicInteger();
    private static void gate(CountDownLatch entered, CountDownLatch release) {
        if (entered == null) return;
        entered.countDown();
        try { if (!release.await(10, TimeUnit.SECONDS)) throw new AssertionError("gate timeout"); }
        catch (InterruptedException e) { throw new AssertionError(e); }
    }
    static void beforeLoad() { gate(loadEntered, loadRelease); }
    static void afterFingerprint() {
        fingerprints.incrementAndGet();
        CountDownLatch entered = fingerprintEntered, release = fingerprintRelease;
        fingerprintEntered = null;
        gate(entered, release);
    }
    static void beforeScan() {
        scans.incrementAndGet();
        CountDownLatch entered = scanEntered, release = scanRelease;
        scanEntered = null;
        gate(entered, release);
    }
    static void afterScanSnapshot() {
        CountDownLatch entered = snapshotEntered, release = snapshotRelease;
        snapshotEntered = null;
        gate(entered, release);
    }
    private static void await(CountDownLatch latch) throws Exception {
        assert latch.await(10, TimeUnit.SECONDS) : "worker did not reach gate";
    }
    private static void finished(ModCheck check) throws Exception {
        long end = System.nanoTime() + TimeUnit.SECONDS.toNanos(15);
        while (check.running() && System.nanoTime() < end) Thread.sleep(5);
        assert !check.running() : "worker did not finish";
        assert check.error() == null : check.error();
    }
    private static void put(byte[] b, int at, int value) {
        for (int i = 0; i < 4; i++) b[at + i] = (byte)(value >>> (i * 8));
    }
    private static void pkg(File folder, String name, int variant) throws Exception {
        folder.mkdirs();
        byte[] b = new byte[124];
        put(b, 0, 0x46504244); put(b, 4, 1); put(b, 8, 1); put(b, 32, 7);
        put(b, 36, 1); put(b, 40, 100); put(b, 44, 24); put(b, 60, 2);
        put(b, 96, variant); put(b, 100, 0x42484156); put(b, 104, 1); put(b, 108, 1);
        put(b, 116, 96); put(b, 120, 4);
        Files.write(new File(folder, name).toPath(), b);
    }
    /** Run a UI operation while storage is deliberately blocked, without hanging a failed check. */
    private static void prompt(Runnable call, Runnable unblock) throws Exception {
        java.util.concurrent.ExecutorService ui = java.util.concurrent.Executors.newSingleThreadExecutor();
        java.util.concurrent.Future<?> result = ui.submit(call);
        boolean fast = false;
        try { result.get(300, TimeUnit.MILLISECONDS); fast = true; }
        catch (java.util.concurrent.TimeoutException blocked) { }
        finally { unblock.run(); ui.shutdown(); }
        result.get(10, TimeUnit.SECONDS);
        assert fast : "UI operation waited for report I/O or State fsync/lock";
    }
    public static void main(String[] args) throws Exception {
        File root = new File(args[0]); root.mkdirs();
        Context context = new Context(new File(root, "private"));
        android.os.Environment.root = new File(root, "external");
        AtomicInteger notices = new AtomicInteger();
        ModCheck check = new ModCheck(context, "legacy", null, notices::incrementAndGet);
        File downloads = check.downloads();
        String test = args[1];
        if (test.equals("restart")) {
            assert check.startAutomatic(); finished(check);
            assert scans.get() == 0 && ModConflicts.opens == 0 && check.report() != null
                && check.report().packages == 2 && check.problemCount() == 1 : "restart scanned unchanged Downloads";
            System.out.println("PASS process restart: report reused, scans=0, package opens=0"); return;
        }
        pkg(downloads, "a.package", 1); pkg(downloads, "b.package", 2);
        if (test.equals("load-latency")) {
            loadEntered = new CountDownLatch(1); loadRelease = new CountDownLatch(1);
            check.startAutomatic(); await(loadEntered);
            prompt(() -> { check.stamp(); check.report(); check.ignored(); check.running(); },
                () -> { loadEntered = null; loadRelease.countDown(); });
            finished(check);
        } else {
            assert check.startAutomatic(); finished(check);
        }
        assert check.report() != null && check.report().packages == 2 && check.problemCount() == 1;
        if (test.equals("seed")) {
            assert check.reportFile().isFile() : "successful scan was not saved";
            assert ModConflicts.load(check.reportFile()) != null;
        } else if (test.equals("generation") || test.equals("cancel-show")) {
            int before = scans.get();
            fingerprintEntered = new CountDownLatch(1); fingerprintRelease = new CountDownLatch(1);
            CountDownLatch entered = fingerprintEntered;
            check.onShown(); assert check.startAutomatic(); await(entered);
            if (test.equals("cancel-show")) check.cancel();
            pkg(downloads, "c.package", 3); check.onShown(); fingerprintRelease.countDown();
            finished(check);
            assert check.report().packages == 3 && scans.get() == before + 1 : "new show was overwritten by old worker";
        } else if (test.equals("scan-generation")) {
            int before = scans.get();
            snapshotEntered = new CountDownLatch(1); snapshotRelease = new CountDownLatch(1);
            CountDownLatch entered = snapshotEntered;
            assert check.startScan(); await(entered);
            pkg(downloads, "c.package", 3); check.onShown(); snapshotRelease.countDown(); finished(check);
            assert check.report().packages == 3 && scans.get() == before + 2 : "new show during full scan was lost";
        } else if (test.equals("scan-fingerprint")) {
            scanEntered = new CountDownLatch(1); scanRelease = new CountDownLatch(1);
            CountDownLatch entered = scanEntered;
            assert check.startScan(); await(entered);
            pkg(downloads, "c.package", 3); scanRelease.countDown(); finished(check);
            String stored = State.read(context, ModCheck.stateName("legacy")).getProperty("fingerprint");
            assert stored.equals(check.report().fingerprint) : "pre-scan fingerprint was committed";
            int before = scans.get(); check.onShown(); check.startAutomatic(); finished(check);
            assert scans.get() == before : "unchanged scan snapshot scanned again";
        } else if (test.equals("hide-latency")) {
            CountDownLatch locked = new CountDownLatch(1), unlock = new CountDownLatch(1);
            Thread locker = new Thread(() -> { synchronized (State.class) { gate(locked, unlock); } });
            locker.start(); await(locked);
            String key = ModConflicts.pairKey(check.report().pairs.get(0));
            prompt(() -> check.setIgnored(key, true), unlock::countDown);
            locker.join();
            long end = System.nanoTime() + TimeUnit.SECONDS.toNanos(10);
            while (!ModCheck.parseIgnored(State.read(context, ModCheck.stateName("legacy")).getProperty("ignored", "")).contains(key)
                    && System.nanoTime() < end) Thread.sleep(5);
            assert ModCheck.parseIgnored(State.read(context, ModCheck.stateName("legacy")).getProperty("ignored", "")).contains(key)
                : "async hide was not persisted";
        } else if (test.equals("hide-notice")) {
            int before = notices.get(); long stamp = check.stamp();
            String key = ModConflicts.pairKey(check.report().pairs.get(0));
            check.setIgnored(key, true);
            assert check.problemCount() == 0 && notices.get() > before && check.stamp() > stamp : "launcher warning not notified";
            try { check.ignored().clear(); throw new AssertionError("published ignored set is mutable"); }
            catch (UnsupportedOperationException expected) { }
            check.setIgnored(key, false);
            assert check.problemCount() == 1;
        }
        System.out.println("PASS controller " + test);
    }
}
