package port.launcher;

import android.content.Context;
import android.os.Handler;
import android.os.Looper;
import java.io.File;
import java.io.IOException;
import java.text.SimpleDateFormat;
import java.util.Calendar;
import java.util.Collections;
import java.util.Date;
import java.util.LinkedHashSet;
import java.util.Locale;
import java.util.Properties;
import java.util.Set;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.LinkedBlockingQueue;
import java.util.concurrent.ThreadPoolExecutor;
import java.util.concurrent.TimeUnit;

/** Mod-conflict checking for one edition. Whenever the launcher screen is shown, the profile's
 *  Downloads folder is fingerprinted in the background ({@link ModConflicts#fingerprint}); a
 *  fingerprint that differs from the stored one triggers a silent {@link ModConflicts#scan}.
 *  The report, the fingerprint, the scan cache and the pairs the player hides stay in the
 *  launcher's private files, one set per edition. Nothing here ever runs on the UI thread, only
 *  one run exists at a time, and cancelling loses nothing: the next launcher show repeats it. */
final class ModCheck {
    interface Listener { void onChanged(); }

    private static final String REPORT_SUFFIX = ".report", CACHE_SUFFIX = ".cache";

    private final Context context;
    private final String edition;
    private final String qa;
    private final File downloads;
    private final Handler handler = new Handler(Looper.getMainLooper());
    private final Listener listener;
    private final ExecutorService worker = new ThreadPoolExecutor(0, 1, 30, TimeUnit.SECONDS, new LinkedBlockingQueue<>(), job -> {
        Thread thread = new Thread(job, "launcher-mods"); thread.setDaemon(true); return thread;
    });
    private volatile boolean running, cancelled;
    private volatile int done, total;
    private volatile long stamp;             // bumped on each run start and finish or ignore change
    private long showGeneration, cancelGeneration = -1;
    private boolean settled;
    /** Published once: readers never take a disk lock or see half of a worker update. */
    private static final class Snapshot {
        final ModConflicts.Report report;
        final String fingerprint, error;
        final Set<String> ignored;
        final boolean loaded;
        Snapshot(ModConflicts.Report report, String fingerprint, String error, Set<String> ignored, boolean loaded) {
            this.report = report; this.fingerprint = fingerprint; this.error = error;
            this.ignored = ignored; this.loaded = loaded;
        }
    }
    private volatile Snapshot state = new Snapshot(null, "", null, Collections.emptySet(), false);

    ModCheck(Context context, String edition, String qa, Listener listener) {
        this.context = context.getApplicationContext();
        this.edition = edition;
        this.qa = qa;
        this.listener = listener;
        File root = new File(android.os.Environment.getExternalStorageDirectory(), "Sims2");
        this.downloads = downloadsFolder(root, edition, qa);
    }

    String edition() { return edition; }

    File downloads() { return downloads; }

    /** The profile's Downloads folder, or null when this edition has no known mods folder. */
    static File downloadsFolder(File root, String editionId, String qa) {
        SaveImport.Edition e = edition(editionId);
        if (e == null) return null;
        return new File(SaveImport.profile(root, editionId, qa), e.documents + "/Downloads");
    }

    /** An edition without mod support shows nothing anywhere. */
    static boolean supported(String editionId) { return edition(editionId) != null; }

    private static SaveImport.Edition edition(String id) {
        for (SaveImport.Edition e : SaveImport.EDITIONS) if (e.id.equals(id)) return e;
        return null;
    }

    /* ------------------------------------------------------------- runs */

    /** Fingerprint first, scan only on a change; called on every launcher show. One fingerprint
     *  run per show: settled ends the notify loop (ModCheckScreen/launcher line), onShown() arms
     *  the next show, so mods added while the launcher was in the background are noticed. */
    synchronized boolean startAutomatic() {
        if (settled || running()) return false;
        run(true);
        return true;
    }

    /** The launcher screen is shown again: forget that nothing changed. */
    synchronized void onShown() { showGeneration++; settled = false; }

    /** A full scan now (the settings button); the report screen shows the progress. */
    synchronized boolean startScan() {
        if (running()) return false;
        run(false);
        return true;
    }

    private synchronized void run(boolean skipUnchanged) {
        cancelled = false;
        running = true;
        done = total = 0;
        stamp++;
        final long generation = showGeneration;
        worker.execute(() -> {
            try {
                android.os.Process.setThreadPriority(android.os.Process.THREAD_PRIORITY_BACKGROUND);
                load();
                String live = ModConflicts.fingerprint(downloads, progress());
                if (cancelled) return;
                Snapshot current = state;
                if (!skipUnchanged || !live.equals(current.fingerprint) || (current.report == null && !live.isEmpty())) {
                    ModConflicts.Report scanned = ModConflicts.scan(downloads, cacheFile(), progress());
                    if (cancelled) return;
                    // A restart may trust a fingerprint only after its complete report is on disk.
                    ModConflicts.save(scanned, reportFile());
                    store(scanned.fingerprint, null, scanned);
                }
            } catch (ModConflicts.Cancelled cancelledRun) {
                /* repeats next time the launcher is shown */
            } catch (IOException | RuntimeException e) {
                String reason = e.getMessage() == null ? e.toString() : e.getMessage();
                try { store(null, reason, state.report); }
                catch (IOException failure) { publishError(reason); }
                Work.warn("mod check " + edition + ": " + e, e);
            } finally {
                synchronized (ModCheck.this) {
                    stamp++;
                    boolean again = generation != showGeneration && cancelGeneration != showGeneration;
                    settled = !cancelled && !again;
                    if (again) run(true); else running = false;
                }
                if (!cancelled) notifyChanged();
            }
        });
    }

    /** The game is starting: stop quietly, the next launcher show computes everything again. */
    synchronized void cancel() { cancelled = true; cancelGeneration = showGeneration; }

    boolean running() { return running; }

    /** Changes when a run starts and when it ends; the report screen rebuilds on every change,
     *  so a scan that starts and finishes between two ticks can never be missed. */
    synchronized long stamp() { return stamp; }

    int done() { return done; }

    int total() { return total; }

    private ModConflicts.Progress progress() {
        return new ModConflicts.Progress() {
            @Override public boolean cancelled() { return cancelled; }
            @Override public void progress(int doneCount, int totalCount) { done = doneCount; total = totalCount; }
        };
    }

    /* ------------------------------------------------------------ storage */

    static String stateName(String edition) { return "modcheck-" + edition; }

    File reportFile() { return new File(State.folder(context), stateName(edition) + REPORT_SUFFIX); }

    private File cacheFile() { return new File(State.folder(context), stateName(edition) + CACHE_SUFFIX); }

    private void load() {
        if (state.loaded) return;
        Properties values = State.read(context, stateName(edition));
        Set<String> ignored = Collections.unmodifiableSet(parseIgnored(values.getProperty("ignored", "")));
        String fingerprint = values.getProperty("fingerprint", "");
        String error = values.getProperty("error", "");
        ModConflicts.Report report = ModConflicts.load(reportFile());
        // A crash between the report rename and the property write must cause a fresh scan.
        if (report != null && !fingerprint.equals(report.fingerprint)) report = null;
        synchronized (this) {
            state = new Snapshot(report, fingerprint, error.isEmpty() ? null : error, ignored, true);
        }
    }

    /** Called only by the serial worker; no storage or report I/O runs under this controller's monitor. */
    private void store(String fingerprint, String errorText, ModConflicts.Report report) throws IOException {
        if (!State.update(context, stateName(edition), values -> {
            if (fingerprint != null) values.setProperty("fingerprint", fingerprint);
            values.setProperty("ignored", encodeIgnored(state.ignored));
            if (errorText == null) values.remove("error"); else values.setProperty("error", errorText);
            if (report != null) values.setProperty("checked", Long.toString(report.finished));
            else values.remove("checked");
        })) throw new IOException("cannot save mod check state");
        synchronized (this) {
            Snapshot current = state;
            state = new Snapshot(report, fingerprint == null ? current.fingerprint : fingerprint,
                errorText, current.ignored, true);
        }
    }

    private synchronized void publishError(String reason) {
        Snapshot current = state;
        state = new Snapshot(current.report, current.fingerprint, reason, current.ignored, current.loaded);
    }

    void setIgnored(String key, boolean hidden) {
        synchronized (this) {
            Snapshot current = state;
            Set<String> next = new LinkedHashSet<>(current.ignored);
            if (hidden) next.add(key); else next.remove(key);
            state = new Snapshot(current.report, current.fingerprint, current.error,
                Collections.unmodifiableSet(next), current.loaded);
            stamp++;
        }
        notifyChanged();
        worker.execute(() -> State.update(context, stateName(edition),
            values -> values.setProperty("ignored", encodeIgnored(state.ignored))));
    }

    /** Keys contain a newline (ModConflicts.pairKey), so they are joined with a NUL: POSIX file
     *  names cannot contain one, and Properties escapes it on disk. */
    private static final String KEY_SEPARATOR = "\u0000";

    static String encodeIgnored(java.util.Set<String> keys) {
        StringBuilder out = new StringBuilder();
        for (String key : keys) {
            if (out.length() > 0) out.append(KEY_SEPARATOR);
            out.append(key);
        }
        return out.toString();
    }

    static Set<String> parseIgnored(String stored) {
        Set<String> result = new LinkedHashSet<>();
        for (String key : stored.split(KEY_SEPARATOR)) if (!key.isEmpty()) result.add(key);
        return result;
    }

    /* ------------------------------------------------------------- state */

    ModConflicts.Report report() { return state.report; }

    Set<String> ignored() { return state.ignored; }

    String error() { return state.error; }

    boolean noMods() {
        if (downloads == null) return true;
        Snapshot current = state;
        ModConflicts.Report r = current.report;
        if (r != null) return r.packages == 0 && r.bad.isEmpty();
        return current.loaded && !running() && current.fingerprint.isEmpty();
    }

    /** Pairs the player has not hidden that matter (severity COSMETIC or worse), plus damaged files. */
    int problemCount() {
        Snapshot current = state;
        ModConflicts.Report r = current.report;
        if (r == null) return 0;
        int problems = r.bad.size();
        for (ModConflicts.Pair pair : r.pairs)
            if (pair.severity >= ModConflicts.COSMETIC && !current.ignored.contains(ModConflicts.pairKey(pair))) ++problems;
        return problems;
    }

    /** The settings button's second line: what the last check found, or the running progress. */
    String statusLine(Context context) {
        if (running()) return ModCheckTexts.fmt(context, ModCheckTexts.PROGRESS, done(), total());
        Snapshot current = state;
        ModConflicts.Report r = current.report;
        if (r == null) return "";
        Locale locale = Locale.forLanguageTag(Texts.language(context));
        return ModCheckTexts.fmt(context, ModCheckTexts.LAST, timeText(context, r.finished)) + " "
            + String.format(locale, ModCheckTexts.pluralText(Texts.index(Texts.language(context)),
                ModCheckTexts.MODS, r.packages), r.packages) + " · "
            + String.format(locale, ModCheckTexts.pluralText(Texts.index(Texts.language(context)),
                ModCheckTexts.CONFLICTS, problemCount()), problemCount());
    }

    static String timeText(Context context, long millis) {
        Locale locale = Locale.forLanguageTag(Texts.language(context));
        Calendar now = Calendar.getInstance(), then = Calendar.getInstance();
        then.setTimeInMillis(millis);
        boolean sameDay = now.get(Calendar.YEAR) == then.get(Calendar.YEAR)
            && now.get(Calendar.DAY_OF_YEAR) == then.get(Calendar.DAY_OF_YEAR);
        String pattern = sameDay ? "HH:mm" : now.get(Calendar.YEAR) == then.get(Calendar.YEAR) ? "d MMM, HH:mm" : "yyyy-MM-dd";
        return new SimpleDateFormat(pattern, locale).format(new Date(millis));
    }

    private void notifyChanged() {
        if (listener == null) return;
        handler.post(listener::onChanged);
    }
}
