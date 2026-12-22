package org.sims2.port;

import android.content.Context;
import android.database.Cursor;
import android.provider.MediaStore;
import android.content.SharedPreferences;
import android.media.MediaScannerConnection;
import android.os.Build;
import android.util.Log;
import org.sims2.port.launcher.Launch;
import java.io.File;
import java.io.IOException;
import java.nio.file.Files;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.HashSet;
import java.util.HashMap;
import java.util.Map;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Set;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.concurrent.ScheduledExecutorService;
import java.util.concurrent.ScheduledFuture;
import java.util.concurrent.TimeUnit;

/** Hide game artwork; camera snapshots are copied by files.c to the public album. */
final class GalleryHygiene {
    private static final String[] IMAGE_FOLDERS = {
        "SC4Terrains", "Paintings", "Thumbnails", "Storytelling"
    };
    private static final File SIMS = new File("/sdcard/Sims2");
    private static final File ALBUM = new File("/sdcard/Pictures/The Sims 2");
    private static final ExecutorService WORKER = Executors.newSingleThreadExecutor();
    private static final AtomicBoolean BUSY = new AtomicBoolean();
    private static final long WALK_INTERVAL = 10 * 60 * 1000;
    private static final int SCAN_BATCH = 128;
    // Accessed only by WORKER; callbacks post their updates back to it.
    private static final Set<String> ACTIVE_SCANS = new HashSet<>();

    private static final long SCAN_TIMEOUT_MS = 60_000;
    private static final int MAX_RECONCILE_ATTEMPTS = 3;
    private static final ScheduledExecutorService TIMEOUTS = Executors.newSingleThreadScheduledExecutor(r -> {
        Thread thread = new Thread(r, "Sims2-gallery-timeout");
        thread.setDaemon(true);
        return thread;
    });
    private interface ScanFinished { void finish(Set<String> confirmed); }
    private static final class ScanState {
        final long generation;
        final Set<String> pending;
        final Set<String> confirmed = new HashSet<>();
        final ScanFinished finished;
        final boolean hidden;
        ScheduledFuture<?> alarm;
        ScanState(long generation, List<String> paths, boolean hidden, ScanFinished finished) {
            this.generation = generation;
            this.pending = new HashSet<>(paths);
            this.finished = finished;
            this.hidden = hidden;
        }
    }
    private static long nextGeneration;
    private static final Map<String, ScanState> SCANS = new HashMap<>();
    private static final Map<String, Integer> RECONCILE_ATTEMPTS = new HashMap<>();

    private static final class PendingRun {
        final Context app;
        final File profile;
        PendingRun(Context app, File profile) { this.app = app; this.profile = profile; }
    }
    private static final Map<String, PendingRun> REQUESTS = new LinkedHashMap<>();
    private static final Map<String, ScheduledFuture<?>> PUBLIC_RETRIES = new HashMap<>();
    private static int continuations;
    private static boolean partsCleaned;
    private static final int MAX_PUBLIC_ATTEMPTS = 3;
    private static final long PUBLIC_SESSION = System.currentTimeMillis() ^ System.nanoTime();
    private static final Set<String> PUBLIC_STARTED = new HashSet<>();
    private static final Set<String> PUBLIC_DIRTY = new HashSet<>();
    private static final Map<String, Map<String, String>> PUBLIC_EXHAUSTED = new HashMap<>();

    /** Process-local work only: launcher and game processes independently re-query MediaStore. */
    private static final class DataScan {
        Launch.GameDataTarget target;
        final File folder;
        int attempts;
        boolean finished, followUp, markerScanned, filesOnly;
        DataScan(Launch.GameDataTarget target) { this.target = target; this.folder = target.folder; }
    }
    private static final Map<String, DataScan> DATA_SCANS = new HashMap<>();

    /** Verified picks and replacements explicitly refresh completed process-local work. */
    static void runGameData(Context context, List<File> parts) {
        Context app = context.getApplicationContext();
        List<File> copy = new ArrayList<>(parts);
        WORKER.execute(() -> repairGameData(app, copy, true));
    }

    private static void repairGameData(Context app, List<File> parts) {
        repairGameData(app, parts, false);
    }

    private static void repairGameData(Context app, List<File> parts, boolean refresh) {
        for (Launch.GameDataTarget target : Launch.gameDataFolders(app, parts)) try {
            String path = target.folder.getCanonicalPath();
            boolean missingMarker = !new File(target.folder, ".nomedia").isFile();
            DataScan state = DATA_SCANS.get(path);
            if (state != null) {
                state.target = target;
                if (!refresh && !missingMarker) continue;
                if (!state.finished) { state.followUp = true; continue; }
                restartData(state);
            } else {
                state = new DataScan(target);
                DATA_SCANS.put(path, state);
            }
            dataPass(app, state);
        } catch (IOException | RuntimeException error) {
            Log.i("Sims2", "[gallery] game-data repair failed=" + error.getClass().getSimpleName());
        }
    }

    private static void restartData(DataScan state) {
        state.finished = false;
        state.markerScanned = false;
        state.filesOnly = false;
        // Failed passes keep their per-target budget until a query proves the target clean.
    }

    private static void finishData(Context app, DataScan state, boolean clean) {
        if (clean) state.attempts = 0;
        if (state.followUp) {
            state.followUp = false;
            restartData(state);
            ++continuations;
            WORKER.execute(() -> {
                try { dataPass(app, state); }
                finally { --continuations; scheduleRequests(); }
            });
        } else state.finished = true;
    }

    /** Escape SQL LIKE metacharacters, including the escape character itself. */
    private static String dataPrefix(File folder) throws IOException {
        return (folder.getCanonicalPath() + File.separator).replace("\\", "\\\\")
                .replace("%", "\\%").replace("_", "\\_") + "%";
    }

    private static List<String> indexedData(Context app, File folder) throws IOException {
        List<String> paths = new ArrayList<>();
        // Hidden files can remain in Files as MEDIA_TYPE_NONE. Only visible media rows need repair.
        try (Cursor cursor = app.getContentResolver().query(MediaStore.Files.getContentUri("external"),
                new String[]{"_data"}, "media_type IN (1,2,3) AND _data LIKE ? ESCAPE '\\'",
                new String[]{dataPrefix(folder)}, null)) {
            if (cursor == null) throw new IOException("MediaStore query unavailable");
            String prefix = folder.getCanonicalPath() + File.separator;
            while (cursor.moveToNext()) {
                String path = cursor.getString(0);
                if (path != null && path.startsWith(prefix)) paths.add(path);
            }
        }
        return paths;
    }

    private static boolean dataEligible(Context app, DataScan state) {
        return Launch.markGameData(app, state.target);
    }

    private static void dataPass(Context app, DataScan state) {
        if (state.finished) return;
        try {
            if (!dataEligible(app, state)) { finishData(app, state, false); return; }
            if (Build.VERSION.SDK_INT <= 28 && !state.markerScanned) {
                String marker = new File(state.folder, ".nomedia").getPath();
                // Android 8/9 changes existing row types when the provider indexes the marker.
                scan(app, "data:" + state.folder.getPath(), Arrays.asList(marker), true, confirmed -> {
                    state.markerScanned = confirmed.contains(marker);
                    dataQuery(app, state);
                });
            } else dataQuery(app, state);
        } catch (RuntimeException error) { dataFailure(app, state); }
    }

    private static void dataQuery(Context app, DataScan state) {
        try {
            if (!dataEligible(app, state)) { finishData(app, state, false); return; }
            List<String> paths = indexedData(app, state.folder);
            if (paths.isEmpty()) { finishData(app, state, true); return; }
            if (state.attempts >= MAX_RECONCILE_ATTEMPTS) { finishData(app, state, false); return; }
            ++state.attempts;
            if (Build.VERSION.SDK_INT >= 30 && !state.filesOnly)
                scan(app, "data:" + state.folder.getPath(), Arrays.asList(state.folder.getPath()), true,
                        ignored -> dataCompleted(app, state));
            else dataBatch(app, state, paths, 0);
        } catch (IOException | RuntimeException error) { dataFailure(app, state); }
    }

    /** Legacy and modern fallback inputs come only from the query; never walk the asset tree. */
    private static void dataBatch(Context app, DataScan state, List<String> paths, int offset) {
        if (!dataEligible(app, state)) { finishData(app, state, false); return; }
        int end = Math.min(paths.size(), offset + SCAN_BATCH);
        scan(app, "data:" + state.folder.getPath(), new ArrayList<>(paths.subList(offset, end)), true,
                ignored -> {
                    if (end < paths.size()) dataBatch(app, state, paths, end);
                    else dataCompleted(app, state);
                });
    }

    /** Re-query, even for null hidden-path callbacks; preserved markers can skip a modern subtree. */
    private static void dataCompleted(Context app, DataScan state) {
        try {
            if (indexedData(app, state.folder).isEmpty()) { finishData(app, state, true); return; }
        } catch (IOException | RuntimeException error) {
            Log.i("Sims2", "[gallery] game-data query failed=" + error.getClass().getSimpleName());
        }
        state.filesOnly = true;
        dataRetry(app, state);
    }

    private static void dataFailure(Context app, DataScan state) {
        // Query/eligibility exceptions are bounded too, including a repeatedly unavailable provider.
        if (state.attempts < MAX_RECONCILE_ATTEMPTS) ++state.attempts;
        dataRetry(app, state);
    }

    private static void dataRetry(Context app, DataScan state) {
        if (state.attempts >= MAX_RECONCILE_ATTEMPTS) {
            Log.i("Sims2", "[gallery] game-data rows unresolved; retry next start");
            finishData(app, state, false);
            return;
        }
        TIMEOUTS.schedule(() -> WORKER.execute(() -> dataPass(app, state)),
                2L << (state.attempts - 1), TimeUnit.SECONDS);
    }

    private static String publicRetryKey(File file) {
        return "public_retry:" + file.getAbsolutePath() + "\n" + file.lastModified() + ":" + file.length();
    }

    private static boolean changedExhausted(Map<String, String> exhausted) {
        boolean changed = false;
        for (String path : new HashSet<>(exhausted.keySet())) {
            if (!exhausted.get(path).equals(publicRetryKey(new File(path)))) {
                exhausted.remove(path);
                changed = true;
            }
        }
        return changed;
    }

    private static int publicAttempts(SharedPreferences prefs, String key) {
        return prefs.getLong(key + ":session", 0) == PUBLIC_SESSION
                ? (int)prefs.getLong(key + ":attempts", 0) : 0;
    }

    private static boolean stagingPart(String name) {
        if (name.length() <= 6 || !name.startsWith(".") || !name.endsWith(".part")) return false;
        String image = name.substring(1, name.length() - 5).toLowerCase(Locale.ROOT);
        return image.startsWith("snapshot_") && image.endsWith(".jpg") && image.length() > 13;
    }

    static void run(Context context, File profile) {
        if (profile == null) return;
        synchronized (REQUESTS) {
            REQUESTS.put(profile.getAbsolutePath(), new PendingRun(context.getApplicationContext(), profile));
            if (!BUSY.compareAndSet(false, true)) return;
        }
        WORKER.execute(GalleryHygiene::drainRequests);
    }

    private static void scheduleRequests() {
        if (!ACTIVE_SCANS.isEmpty() || continuations != 0) return;
        synchronized (REQUESTS) {
            if (REQUESTS.isEmpty() || !BUSY.compareAndSet(false, true)) return;
        }
        WORKER.execute(GalleryHygiene::drainRequests);
    }

    private static void drainRequests() {
        if (!ACTIVE_SCANS.isEmpty() || continuations != 0) { BUSY.set(false); return; }
        PendingRun request;
        synchronized (REQUESTS) {
            if (REQUESTS.isEmpty()) { BUSY.set(false); return; }
            String key = REQUESTS.keySet().iterator().next();
            request = REQUESTS.remove(key);
        }
        try { clean(request.app, request.profile); }
        finally { BUSY.set(false); scheduleRequests(); }
    }

    private static boolean albumSafe() throws IOException {
        return ALBUM.getCanonicalPath().equals(
                new File(new File("/sdcard/Pictures").getCanonicalFile(), "The Sims 2").getPath());
    }

    private static void cleanParts(long now) throws IOException {
        if (!albumSafe()) return;
        File[] files = ALBUM.listFiles();
        if (files == null) return;
        for (File file : files) {
            String name = file.getName();
            if (stagingPart(name) && !Files.isSymbolicLink(file.toPath())
                    && file.isFile() && inside(file, ALBUM) && file.lastModified() > 0
                    && now - file.lastModified() > WALK_INTERVAL) file.delete();
        }
    }

    private static boolean inside(File file, File root) throws IOException {
        return file.getCanonicalPath().startsWith(root.getCanonicalPath() + File.separator);
    }

    private static File[] directories(File parent, File profile) throws IOException {
        if (Files.isSymbolicLink(parent.toPath()) || !inside(parent, profile)) return new File[0];
        File[] children = parent.listFiles();
        List<File> result = new ArrayList<>();
        if (children != null) for (File child : children)
            if (!Files.isSymbolicLink(child.toPath()) && child.isDirectory()
                    && inside(child, profile)) result.add(child);
        return result.toArray(new File[0]);
    }

    private static void mark(File parent, File profile, Set<String> pending,
            SharedPreferences prefs) throws IOException {
        for (File folder : directories(parent, profile)) {
            for (String name : IMAGE_FOLDERS) if (name.equalsIgnoreCase(folder.getName())) {
                File marker = new File(folder, ".nomedia");
                if (inside(marker, profile)) {
                    boolean created = marker.createNewFile();
                    // Also reconcile markers created by native CreateDirectory or an interrupted run.
                    if (created || prefs.getLong("reconciled:" + folder.getPath(), 0) == 0)
                        pending.add(folder.getPath());
                }
                break;
            }
        }
    }

    private static boolean image(File file) {
        String name = file.getName().toLowerCase(Locale.ROOT);
        return name.endsWith(".jpg") || name.endsWith(".jpeg") || name.endsWith(".png")
                || name.endsWith(".bmp") || name.endsWith(".gif") || name.endsWith(".webp")
                || name.endsWith(".heic") || name.endsWith(".heif") || name.endsWith(".tif")
                || name.endsWith(".tiff") || name.endsWith(".dng") || name.endsWith(".ico") || name.endsWith(".cur");
    }

    private static void finishScan(String id, ScanState state) {
        if (SCANS.get(id) != state) return;
        SCANS.remove(id);
        ACTIVE_SCANS.remove(id);
        if (state.alarm != null) state.alarm.cancel(false);
        Set<String> confirmed = new HashSet<>(state.confirmed);
        ++continuations;
        WORKER.execute(() -> {
            try { state.finished.finish(confirmed); }
            finally { --continuations; scheduleRequests(); }
        });
    }

    private static void expireScan(String id, long generation) {
        ScanState state = SCANS.get(id);
        if (state != null && state.generation == generation) {
            Log.i("Sims2", "[gallery] scan callback timeout");
            finishScan(id, state);
        }
    }

    private static void scan(Context app, String id, List<String> paths, boolean hidden, ScanFinished finished) {
        ScanState state = new ScanState(++nextGeneration, paths, hidden, finished);
        ACTIVE_SCANS.add(id);
        SCANS.put(id, state);
        state.alarm = TIMEOUTS.schedule(() -> WORKER.execute(() -> expireScan(id, state.generation)),
                SCAN_TIMEOUT_MS, TimeUnit.MILLISECONDS);
        try {
            MediaScannerConnection.scanFile(app, paths.toArray(new String[0]), null, (path, uri) ->
                    WORKER.execute(() -> {
                        if (SCANS.get(id) != state || !state.pending.remove(path)) return;
                        if (state.hidden || uri != null) state.confirmed.add(path);
                        if (state.pending.isEmpty()) finishScan(id, state);
                    }));
        } catch (RuntimeException error) {
            finishScan(id, state); // Pending work survives and retries are bounded.
            Log.i("Sims2", "[gallery] scan failed=" + error.getClass().getSimpleName());
        }
    }

    private static void reconcile(Context app, File profile, SharedPreferences prefs,
            String pendingKey, Set<String> pending) throws IOException {
        // Only one bounded batch per pass. Persist before calling the asynchronous service.
        for (String path : new HashSet<>(pending)) {
            if (ACTIVE_SCANS.contains(path)
                    || RECONCILE_ATTEMPTS.getOrDefault(path, 0) >= MAX_RECONCILE_ATTEMPTS) continue;
            File folder = new File(path);
            if (Files.isSymbolicLink(folder.toPath())) continue;
            if (!inside(folder, profile)) continue;
            if (!folder.isDirectory()) {
                pending.remove(path);
                prefs.edit().putStringSet(pendingKey, pending).apply();
                continue;
            }
            File boundary = profile;
            File marker = new File(folder, ".nomedia");
            if (!inside(marker, boundary)) continue;
            if (!marker.isFile()) {
                marker.createNewFile();
            }
            List<String> scans = new ArrayList<>();
            String cursorKey = "cursor:" + path;
            String cursor = prefs.getString(cursorKey, "");
            String nextCursor = cursor;
            boolean more = false;
            if (Build.VERSION.SDK_INT < 30) {
                scans.add(marker.getPath());
                File[] files = folder.listFiles();
                if (files == null) continue;
                Arrays.sort(files, (a, b) -> a.getPath().compareTo(b.getPath()));
                for (File file : files) {
                    String position = file.getName();
                    if (position.compareTo(cursor) <= 0 || !image(file)
                            || Files.isSymbolicLink(file.toPath()) || !file.isFile()
                            || !inside(file, boundary)) continue;
                    if (scans.size() == SCAN_BATCH) { more = true; break; }
                    scans.add(file.getPath());
                    nextCursor = position;
                }
            } else scans.add(folder.getPath());
            final String completedCursor = nextCursor;
            final boolean hasMore = more;
            RECONCILE_ATTEMPTS.put(path, RECONCILE_ATTEMPTS.getOrDefault(path, 0) + 1);
            scan(app, path, scans, true, confirmed -> {
                Set<String> remaining = new HashSet<>(prefs.getStringSet(pendingKey, new HashSet<>()));
                String failedKey = "reconcile_failed:" + path;
                boolean allConfirmed = confirmed.size() == scans.size();
                boolean failedPass = !allConfirmed || prefs.getLong(failedKey, 0) != 0;
                SharedPreferences.Editor edit = prefs.edit();
                // The cursor records attempted enumeration, never acknowledgement. A failed
                // batch keeps the folder pending, but must not starve images in later batches.
                if (hasMore) edit.putString(cursorKey, completedCursor).putLong(failedKey, failedPass ? 1 : 0);
                else {
                    edit.remove(cursorKey).remove(failedKey);
                    if (!failedPass) {
                        remaining.remove(path);
                        edit.putLong("reconciled:" + path, System.currentTimeMillis());
                    }
                }
                edit.putStringSet(pendingKey, remaining).apply();
                if (!failedPass) RECONCILE_ATTEMPTS.remove(path);
                try { reconcile(app, profile, prefs, pendingKey, remaining); }
                catch (IOException | RuntimeException error) {
                    Log.i("Sims2", "[gallery] reconciliation error=" + error.getClass().getSimpleName());
                }
            });
            break;
        }
    }

    private static void clean(Context app, File profile) {
        if (!ACTIVE_SCANS.isEmpty()) return;
        SharedPreferences prefs = app.getSharedPreferences("gallery_hygiene", Context.MODE_PRIVATE);
        String key = "last_scan:" + profile.getAbsolutePath();
        String pendingKey = "pending:" + profile.getAbsolutePath();
        String walkKey = "walk:" + profile.getAbsolutePath();
        long scanTime = System.currentTimeMillis();
        try {
            if (!inside(profile, SIMS)) throw new IOException("Profile outside Sims2");
            Set<String> pending = new HashSet<>(prefs.getStringSet(pendingKey, new HashSet<>()));
            long lastWalk = prefs.getLong(walkKey, 0);
            boolean fullWalk = lastWalk == 0 || scanTime < lastWalk || scanTime - lastWalk >= WALK_INTERVAL;
            if (!partsCleaned || fullWalk) { cleanParts(scanTime); partsCleaned = true; }
            if (fullWalk) {
                repairGameData(app, Launch.gameDataFolders(app));
                RECONCILE_ATTEMPTS.clear();
                for (String publisher : new String[]{"EA Games", "Electronic Arts"}) {
                    File publisherDir = new File(profile, "Documents/" + publisher);
                    for (File game : directories(publisherDir, profile)) {
                        mark(game, profile, pending, prefs);
                        for (File neighborhood : directories(new File(game, "Neighborhoods"), profile))
                            mark(neighborhood, profile, pending, prefs);
                    }
                }
                prefs.edit().putStringSet(pendingKey, pending).putLong(walkKey, scanTime).apply();
            }
            reconcile(app, profile, prefs, pendingKey, pending);
            if (!albumSafe()) return;
            // Directory mtime changes on publication. Avoid album enumeration on idle pauses.
            String albumKey = "album_mtime:" + profile.getAbsolutePath();
            long albumTime = ALBUM.lastModified();
            String albumWalkKey = albumKey + ":checked";
            long lastAlbumWalk = prefs.getLong(albumWalkKey, 0);
            if (ACTIVE_SCANS.contains(key)) return;
            boolean firstPublicPass = PUBLIC_STARTED.add(profile.getAbsolutePath());
            Map<String, String> exhausted = PUBLIC_EXHAUSTED.computeIfAbsent(profile.getAbsolutePath(), p -> new HashMap<>());
            boolean changedFailure = changedExhausted(exhausted);
            if (!firstPublicPass && !changedFailure && !PUBLIC_DIRTY.contains(profile.getAbsolutePath()) && albumTime == prefs.getLong(albumKey, -1) && scanTime >= lastAlbumWalk
                    && scanTime - lastAlbumWalk < WALK_INTERVAL) return;
            Set<String> scannedNames = new HashSet<>(prefs.getStringSet(key + ":names", new HashSet<>()));
            List<String> snapshots = new ArrayList<>();
            Map<String, String> snapshotStamps = new HashMap<>();
            Map<String, String> snapshotRetryKeys = new HashMap<>();
            File[] files = ALBUM.listFiles();
            if (files == null) return;
            for (File file : files) {
                String name = file.getName().toLowerCase(Locale.ROOT);
                if (!name.startsWith("snapshot_") || !name.endsWith(".jpg")) continue;
                // No time cutoff: clocks can change. The stamp also covers deletion and re-export.
                String stamp = file.getName() + "\n" + file.lastModified() + ":" + file.length();
                String retryKey = publicRetryKey(file);
                if (!scannedNames.contains(stamp) && publicAttempts(prefs, retryKey) < MAX_PUBLIC_ATTEMPTS
                        && file.isFile() && inside(file, ALBUM)) {
                    exhausted.remove(file.getPath());
                    snapshots.add(file.getPath());
                    snapshotStamps.put(file.getPath(), stamp);
                    snapshotRetryKeys.put(file.getPath(), retryKey);
                }
            }
            if (snapshots.isEmpty()) {
                PUBLIC_DIRTY.remove(profile.getAbsolutePath());
                ScheduledFuture<?> retry = PUBLIC_RETRIES.remove(profile.getAbsolutePath());
                if (retry != null) retry.cancel(false);
                prefs.edit().putLong(albumKey, albumTime).putLong(key, scanTime)
                        .putLong(albumWalkKey, scanTime).apply();
                return;
            }
            // Persist each attempt before the asynchronous call, including calls that time out.
            SharedPreferences.Editor attempts = prefs.edit();
            for (String retryKey : snapshotRetryKeys.values()) attempts
                    .putLong(retryKey + ":session", PUBLIC_SESSION)
                    .putLong(retryKey + ":attempts", publicAttempts(prefs, retryKey) + 1);
            attempts.apply();
            scan(app, key, snapshots, false, confirmed -> {
                Set<String> names = new HashSet<>(prefs.getStringSet(key + ":names", new HashSet<>()));
                for (String path : confirmed) names.add(snapshotStamps.get(path));
                SharedPreferences.Editor edit = prefs.edit().putStringSet(key + ":names", names);
                boolean retryable = false;
                for (String path : snapshots) {
                    if (confirmed.contains(path)) exhausted.remove(path);
                    else if (publicAttempts(prefs, snapshotRetryKeys.get(path)) < MAX_PUBLIC_ATTEMPTS) retryable = true;
                    else exhausted.put(path, snapshotRetryKeys.get(path));
                }
                if (retryable) PUBLIC_DIRTY.add(profile.getAbsolutePath());
                else PUBLIC_DIRTY.remove(profile.getAbsolutePath());
                // Exhausted files stay unacknowledged, but cannot hold the album watermark back.
                if (!retryable) edit.putLong(key, scanTime).putLong(albumKey, albumTime)
                        .putLong(albumWalkKey, scanTime);
                edit.apply();
                String retryKey = profile.getAbsolutePath();
                if (retryable) {
                    if (!PUBLIC_RETRIES.containsKey(retryKey)) PUBLIC_RETRIES.put(retryKey,
                            TIMEOUTS.schedule(() -> WORKER.execute(() -> {
                                PUBLIC_RETRIES.remove(retryKey);
                                run(app, profile);
                            }), SCAN_TIMEOUT_MS, TimeUnit.MILLISECONDS));
                } else {
                    ScheduledFuture<?> retry = PUBLIC_RETRIES.remove(retryKey);
                    if (retry != null) retry.cancel(false);
                }
            });
            Log.i("Sims2", "[gallery] pending folders=" + pending.size() + ", snapshots scanned=" + snapshots.size());
        } catch (IOException | RuntimeException error) {
            Log.i("Sims2", "[gallery] error=" + error.getClass().getSimpleName());
        }
    }
}
