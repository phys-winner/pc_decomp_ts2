package port.launcher;

import android.app.ActivityManager;
import android.app.AlertDialog;
import android.app.ApplicationExitInfo;
import android.content.Context;
import android.content.pm.PackageInfo;
import android.content.pm.PackageManager;
import android.os.Build;
import android.system.OsConstants;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import android.widget.Toast;

import java.io.BufferedReader;
import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.IOException;
import java.io.InputStreamReader;
import java.nio.charset.StandardCharsets;
import java.text.DateFormat;
import java.util.ArrayDeque;
import java.util.Date;
import java.util.List;
import java.util.Locale;
import java.util.Properties;

/** Import and cleanup errors (Texts.failure), plus explanations of recorded launch failures. */
final class Failure extends IOException {
    static final int NOT_ZIP = 1, SPLIT = 2, NOT_FOUND = 3, UNSAFE = 4, METHOD = 5, ENCRYPTED = 6, CORRUPT = 7,
        FULL = 8, READ_ONLY = 9, IO = 10, CANCELLED = 11, REMOTE = 12, CHANGED = 13, MD5_MISMATCH = 14, ARCHIVE_EOF = 15, CRC_MISMATCH = 16, SIZE_MISMATCH = 17;

    final int code;
    final String detail;
    final long required, available;

    Failure(int code, String detail) {
        this(code, detail, -1, -1);
    }

    Failure(int code, String detail, long required, long available) {
        super("launcher failure " + code + (detail != null ? ": " + detail : ""));
        this.code = code;
        this.detail = detail;
        this.required = required;
        this.available = available;
    }

    static Failure of(Throwable error) {
        if (error instanceof Failure) return (Failure) error;
        if (error instanceof MountTransaction.Corrupt) {
            MountTransaction.Corrupt corrupt = (MountTransaction.Corrupt) error;
            return new Failure(corrupt.crcMismatch ? CRC_MISMATCH : SIZE_MISMATCH, corrupt.getMessage());
        }
        if (error instanceof java.io.EOFException) return new Failure(ARCHIVE_EOF, error.getMessage());
        if (error instanceof java.util.zip.ZipException) return new Failure(CORRUPT, error.getMessage());
        String message = error.getMessage();
        if (message != null && (message.contains("ENOSPC") || message.contains("No space left"))) return new Failure(FULL, null);
        if (message != null && (message.contains("EACCES") || message.contains("EROFS") || message.contains("Permission denied")))
            return new Failure(READ_ONLY, message);
        return new Failure(IO, message != null ? message : error.toString());
    }

    boolean damagedArchive() {
        return code == MD5_MISMATCH || code == NOT_ZIP || code == CORRUPT
            || code == ARCHIVE_EOF || code == CRC_MISMATCH || code == SIZE_MISMATCH;
    }

    String archiveReason(Context context) {
        if (code == MD5_MISMATCH && detail != null && detail.contains(":")) {
            String[] hashes = detail.split(":", 2);
            return Texts.fmt(context, Texts.ARCHIVE_MD5_REASON, hashes[0], hashes[1]);
        }
        if (code == ARCHIVE_EOF) return Texts.t(context, Texts.ARCHIVE_EOF_REASON);
        if (code == CRC_MISMATCH) return Texts.fmt(context, Texts.ARCHIVE_CRC_REASON, detail);
        if (code == SIZE_MISMATCH) return Texts.fmt(context, Texts.ARCHIVE_SIZE_REASON, detail);
        if (code == NOT_ZIP || detail == null || detail.isEmpty()) return Texts.t(context, Texts.ARCHIVE_STRUCTURE_REASON);
        return Texts.fmt(context, Texts.ARCHIVE_ENTRY_REASON, detail);
    }

    /*
     * Screenshot QA (adb shell setprop; clear each property with an empty value after testing):
     * debug.port.qa_crash launcher             Crash the launcher on resume. Clear before reopening it.
     * debug.port.qa_crash java|segv|abrt|bus   Crash the game 10 s after the first frame.
     * debug.port.qa_exit low_memory|anr|resources|unknown
     *     Override the selected game's previous outcome. Use a recorded launch of this build.
     */
    private static final String LAUNCHER_CRASH = "launcher-crash";
    private static final String SEEN = "failures-shown";
    private static final int MAX_CRASH_BYTES = 4096;
    private static boolean handlerInstalled;

    static final class Explanation {
        final String title, cause, shortCause, details, key;
        final String[] advice;
        final RendererFailure renderer;

        Explanation(String title, String cause, String shortCause, String[] advice, String details, String key,
                    RendererFailure renderer) {
            this.title = title;
            this.cause = cause;
            this.shortCause = shortCause;
            this.advice = advice;
            this.details = details;
            this.key = key;
            this.renderer = renderer;
        }

        String report(Context context) {
            return title + "\n" + cause + "\n" + Text.DETAILS.get(context) + "\n" + details;
        }
    }

    private static String property(String key) {
        try {
            return (String) Class.forName("android.os.SystemProperties").getMethod("get", String.class)
                .invoke(null, key);
        } catch (ReflectiveOperationException | RuntimeException e) {
            return "";
        }
    }

    static void qaLauncherCrash() {
        if ("launcher".equals(property("debug.port.qa_crash"))) throw new RuntimeException("QA launcher crash");
    }

    static synchronized void installLauncherHandler(Context context) {
        if (handlerInstalled) return;
        Context app = context.getApplicationContext();
        Properties version = new Properties();
        readVersion(app, version);
        Thread.UncaughtExceptionHandler previous = Thread.getDefaultUncaughtExceptionHandler();
        Object crashLock = new Object();
        boolean[] recorded = {false};
        Thread.setDefaultUncaughtExceptionHandler((thread, error) -> {
            try {
                synchronized (crashLock) {
                    if (!recorded[0]) {
                        recorded[0] = true;
                        recordLauncherCrash(app, version, thread, error);
                    }
                }
            } catch (RuntimeException e) {
                android.util.Log.w("Launcher", "launcher crash record", e);
            } finally {
                if (previous != null) previous.uncaughtException(thread, error);
            }
        });
        handlerInstalled = true;
    }

    private static void recordLauncherCrash(Context context, Properties version, Thread thread, Throwable error) {
        State.update(context, LAUNCHER_CRASH, values -> {
            values.clear();
            values.putAll(version);
            values.setProperty("time", Long.toString(System.currentTimeMillis()));
            values.setProperty("pid", Integer.toString(android.os.Process.myPid()));
            values.setProperty("thread", RendererFailure.line(thread.getName(), 100));
            /* Android wraps lifecycle errors ("Unable to resume activity ...") whose own frames are the framework's:
               the innermost cause names the launcher's code. */
            Throwable root = rootCause(error);
            values.setProperty("exception", RendererFailure.line(root.getClass().getName(), 150));
            values.setProperty("message", RendererFailure.line(root.getMessage(), 400));
            if (root != error)
                values.setProperty("wrapper", RendererFailure.line(error.getClass().getName() + ": " + error.getMessage(), 300));
            StackTraceElement[] trace = root.getStackTrace();
            StringBuilder stack = new StringBuilder();
            for (int i = 0; i < Math.min(trace.length, 15); i++) {
                if (i != 0) stack.append('\n');
                stack.append(RendererFailure.line(trace[i].toString(), 200));
            }
            values.setProperty("stack", stack.toString());
            // State writes with Properties.store; count the escaped bytes that it will actually write.
            while (storedSize(values) > MAX_CRASH_BYTES) {
                String field = values.getProperty("stack").isEmpty() ? "message" : "stack";
                String value = values.getProperty(field);
                if (value.isEmpty()) break;
                int end = value.lastIndexOf('\n');
                values.setProperty(field, value.substring(0, end >= 0 ? end : value.length() / 2));
            }
        });
    }

    private static Throwable rootCause(Throwable error) {
        Throwable root = error;
        for (int depth = 0; depth < 16 && root.getCause() != null && root.getCause() != root; depth++) root = root.getCause();
        return root;
    }

    private static int storedSize(Properties values) {
        ByteArrayOutputStream bytes = new ByteArrayOutputStream();
        try {
            values.store(bytes, null);
        } catch (IOException e) {
            throw new IllegalStateException(e);
        }
        return bytes.size();
    }

    static void recordGameCrash(Context context, String edition, Throwable error, boolean presented) {
        Throwable root = rootCause(error);
        StackTraceElement[] trace = root.getStackTrace();
        String site = trace.length == 0 ? "" : " at " + trace[0];
        StringBuilder stack = new StringBuilder();
        for (int i = 0; i < Math.min(trace.length, 15); i++) {
            if (i != 0) stack.append('\n');
            stack.append(RendererFailure.line(trace[i].toString(), 200));
        }
        State.update(context, State.launch(edition), values -> {
            values.setProperty("javaCrash", root.getClass().getName() + site);
            if (stack.length() != 0) values.setProperty("javaStack", stack.toString());
            values.setProperty("javaMessage", RendererFailure.line(root.getMessage(), 512));
            if (root != error)
                values.setProperty("javaWrapper", RendererFailure.line(error.getClass().getName() + ": " + error.getMessage(), 300));
            values.setProperty("javaPresented", presented || Launch.reachedFrame(context, edition, values) ? "1" : "0");
            values.setProperty("javaTime", Long.toString(System.currentTimeMillis()));
        });
    }

    static Explanation launcher(Context context) {
        logContext = null;
        Properties record = State.read(context, LAUNCHER_CRASH);
        String timestamp = record.getProperty("time", "");
        if (timestamp.isEmpty() || !record.containsKey("exception")) return null;
        /* An update replaces the launcher that failed: its record no longer explains anything. */
        Properties current = new Properties();
        readVersion(context, current);
        if (!current.getProperty("versionCode", "").equals(record.getProperty("versionCode", ""))) return null;
        StringBuilder details = new StringBuilder();
        addVersion(details, record);
        addTime(details, "Time", State.getLong(record, "time", 0));
        add(details, "PID", record.getProperty("pid"));
        add(details, "Thread", record.getProperty("thread"));
        add(details, "Exception", record.getProperty("exception"));
        add(details, "Message", record.getProperty("message"));
        add(details, "Wrapped in", record.getProperty("wrapper"));
        add(details, "Stack", record.getProperty("stack"));
        return explain(context, Text.LAUNCHER_TITLE, Text.LAUNCHER_SHORT, Text.LAUNCHER_CAUSE.get(context),
            details, "launcher:" + timestamp + ":" + record.getProperty("pid", ""), null, Text.REPORT);
    }

    static Explanation game(Context context, Spec spec, Spec.Distribution d) {
        logContext = null;
        Properties launch = State.read(context, State.launch(d.id));
        String build = Launch.build(context);
        if (!build.equals(launch.getProperty("build")) || !"1".equals(launch.getProperty("started"))) return null;

        long started = State.getLong(launch, "time", 0);
        long pid = State.getLong(launch, "pid", 0);
        boolean presented = Launch.reachedFrame(context, d, launch);
        String process = launch.getProperty("process", Launch.process(context, d));
        String qa = property("debug.port.qa_exit");
        boolean simulate = "low_memory".equals(qa) || "anr".equals(qa) || "resources".equals(qa) || "unknown".equals(qa);
        String key = d.id + ":" + build + ":" + started + ":" + pid + (simulate ? ":qa:" + qa : "");
        StringBuilder details = new StringBuilder();
        Properties version = new Properties();
        readVersion(context, version);
        addVersion(details, version);
        addTime(details, "Started", started);
        add(details, "Distribution", d.id);
        add(details, "Renderer", launch.getProperty("renderer"));
        add(details, "Process", process);
        if (pid > 0) add(details, "PID", pid);
        if (launch.containsKey("javaPresented")) presented = "1".equals(launch.getProperty("javaPresented"));
        add(details, "First frame presented", presented);

        if (simulate) {
            add(details, "QA override", qa);
            switch (qa) {
            case "low_memory": return memory(context, details, key, 0);
            case "anr": return anr(context, details, key);
            case "resources": return resources(context, details, key);
            default: return unexpected(context, details, key, false);
            }
        }

        String code = launch.getProperty("exit");
        if ("0".equals(code)) return null;
        RendererFailure renderer = RendererFailure.last(State.folder(context), d.id, launch, build, presented,
            spec.rendererFailureWindowMs);
        if (renderer != null) return renderer(context, spec, renderer, details, key);
        String refused = Launch.refusal(launch, build);
        if (refused != null) {
            addTime(details, "Refused", State.getLong(launch, "failedTime", 0));
            add(details, "Reason", refused);
            return explain(context, presented ? Text.GAME_TITLE : Text.REFUSED_TITLE,
                presented ? Text.STOPPED_SHORT : Text.REFUSED_SHORT, refused, details, key, null);
        }

        String javaCrash = launch.getProperty("javaCrash");
        int signal = Launch.fatalSignal(State.folder(context), d.id, pid, started);
        Exit exit = Build.VERSION.SDK_INT >= 30 && started > 0 && process != null
            ? Exit.find(context, started, (int) pid, process) : null;
        if (exit != null && exit.normal()) return null;
        /* A native end after the first frame on Vulkan with no renderer record (FTD218): the crash
           bypassed port_renderer_failed, but the driver is the likeliest cause, and the player
           should not have to find the renderer setting alone (VK155). One offer per start; a user
           quit (exit 0), an external kill and a pre-frame death keep no offer. */
        RendererFailure crashOffer = presented ? crashOffer(spec, launch, pid, started) : null;
        /* A fatal trap is exit 70 (REASON_EXIT_SELF). Any later dialog is a crash report. */
        logContext = context;
        logDistribution = d;
        logLaunch = launch;
        if (code != null) add(details, "Game exit code", code);
        if (javaCrash != null) {
            addTime(details, "Java failure", State.getLong(launch, "javaTime", 0));
            add(details, "Exception", javaCrash);
            add(details, "Message", launch.getProperty("javaMessage"));
            add(details, "Wrapped in", launch.getProperty("javaWrapper"));
            add(details, "Stack", launch.getProperty("javaStack"));
        }
        if (exit != null) {
            exit.addDetails(details);
            switch (exit.reason) {
            case ApplicationExitInfo.REASON_CRASH:
                return javaCrash(context, presented, details, key);
            case ApplicationExitInfo.REASON_CRASH_NATIVE:
                if (exit.status > 0 && exit.status <= 64) signal = exit.status;
                return nativeCrash(context, presented, signal, details, key, crashOffer);
            case ApplicationExitInfo.REASON_SIGNALED:
                if (signal == 0 && javaCrash != null) return javaCrash(context, presented, details, key);
                /* SIGKILL/SIGTERM without the engine's marker came from outside (a vendor task killer, a memory
                   manager): nothing points at the engine, the end stays unexplained. */
                if (signal == 0 && (exit.status == OsConstants.SIGKILL || exit.status == OsConstants.SIGTERM)) break;
                return nativeCrash(context, presented, signal != 0 ? signal : exit.status, details, key, crashOffer);
            case ApplicationExitInfo.REASON_ANR:
                return anr(context, details, key);
            case ApplicationExitInfo.REASON_LOW_MEMORY:
                return memory(context, details, key, exit.pss > 0 ? exit.pss : exit.rss);
            case ApplicationExitInfo.REASON_EXCESSIVE_RESOURCE_USAGE:
                return resources(context, details, key);
            default:
                break;
            }
        }
        if (javaCrash != null) return javaCrash(context, presented, details, key);
        if (signal != 0) {
            addTime(details, "Native marker modified", Launch.crashFile(State.folder(context), d.id).lastModified());
            return nativeCrash(context, presented, signal, details, key, crashOffer);
        }
        /* Between the launcher's start record and the game process writing its pid the start is still on its way. */
        boolean starting = pid <= 0 && System.currentTimeMillis() - started < 60_000;
        if (code != null || exit != null || (!presented && !starting && !stillRunning(context, pid, process)))
            return unexpected(context, details, key, presented);
        logContext = null;
        return null;
    }

    private static boolean stillRunning(Context context, long pid, String process) {
        if (pid <= 0 || process == null) return false;
        ActivityManager manager = (ActivityManager) context.getSystemService(Context.ACTIVITY_SERVICE);
        try {
            List<ActivityManager.RunningAppProcessInfo> processes = manager.getRunningAppProcesses();
            if (processes != null)
                for (ActivityManager.RunningAppProcessInfo running : processes)
                    if (running.pid == pid && process.equals(running.processName)) return true;
        } catch (RuntimeException e) {
            android.util.Log.w("Launcher", "running processes", e);
        }
        return false;
    }

    /** Keep the API 30 types and method calls out of the legacy Android path. */
    private static final class Exit {
        final long time, pss, rss;
        final int reason, status, importance;
        final String description;
        /** Android 12+ keeps debuggerd's report of a native crash: its signal, fault address and backtrace. */
        Tombstone tombstone;

        private Exit(ApplicationExitInfo exit) {
            reason = exit.getReason();
            status = exit.getStatus();
            importance = exit.getImportance();
            time = exit.getTimestamp();
            pss = exit.getPss();
            rss = exit.getRss();
            description = exit.getDescription();
            if (reason == ApplicationExitInfo.REASON_CRASH_NATIVE && Build.VERSION.SDK_INT >= 31) {
                try (java.io.InputStream trace = exit.getTraceInputStream()) {
                    tombstone = Tombstone.read(trace);
                } catch (java.io.IOException | RuntimeException e) {
                    android.util.Log.w("Launcher", "tombstone", e);
                }
            }
        }

        static Exit find(Context context, long started, int pid, String process) {
            ActivityManager manager = (ActivityManager) context.getSystemService(Context.ACTIVITY_SERVICE);
            try {
                for (ApplicationExitInfo exit : manager.getHistoricalProcessExitReasons(context.getPackageName(), pid, 16)) {
                    if (exit.getTimestamp() >= started && process.equals(exit.getProcessName())) return new Exit(exit);
                }
            } catch (RuntimeException e) {
                android.util.Log.w("Launcher", "exit reasons", e);
            }
            return null;
        }

        boolean normal() {
            switch (reason) {
            case ApplicationExitInfo.REASON_USER_REQUESTED:
            case ApplicationExitInfo.REASON_USER_STOPPED:
            case ApplicationExitInfo.REASON_PACKAGE_STATE_CHANGE:
            case ApplicationExitInfo.REASON_PACKAGE_UPDATED:
            case ApplicationExitInfo.REASON_PERMISSION_CHANGE:
                return true;
            case ApplicationExitInfo.REASON_EXIT_SELF:
                return status == 0;
            case ApplicationExitInfo.REASON_CRASH:
            case ApplicationExitInfo.REASON_CRASH_NATIVE:
            case ApplicationExitInfo.REASON_ANR:
            case ApplicationExitInfo.REASON_INITIALIZATION_FAILURE:
                return false;
            default:
                /* Android ends a background process (low memory, freezer, a dead dependency, a vendor task killer)
                   after the player left the game: nothing failed in front of them. A game on top of a sleeping
                   screen (IMPORTANCE_TOP_SLEEPING, 325) still counts as in front. */
                return importance >= ActivityManager.RunningAppProcessInfo.IMPORTANCE_SERVICE && importance != 325;
            }
        }

        void addDetails(StringBuilder details) {
            addTime(details, "Android exit time", time);
            add(details, "Android reason code", reason);
            add(details, "Android exit status", status);
            add(details, "Android importance", importance);
            add(details, "Android description", description);
            if (pss > 0) add(details, "PSS (KiB)", pss);
            if (rss > 0) add(details, "RSS (KiB)", rss);
            if (tombstone != null) tombstone.addTo(details);
        }
    }

    /** Set only while game() is building a crash explanation. Cleared once the log is attached. */
    private static Context logContext;
    private static Spec.Distribution logDistribution;
    private static Properties logLaunch;
    private static final int LOG_EXCERPT_BYTES = 24 * 1024;

    private static void ensureLog(StringBuilder details) {
        Context context = logContext;
        if (context == null) return;
        logContext = null;
        String path = logLaunch.getProperty("log", "");
        if (path.isEmpty()) {
            try {
                String hooked = PortHooks.of(context).logFile(context, logDistribution.id);
                if (hooked != null) path = hooked;
            } catch (RuntimeException e) {
                android.util.Log.w("Launcher", "log path", e);
            }
        }
        String excerpt = path.isEmpty() ? "" : logExcerpt(new File(path));
        int bytes = excerpt.getBytes(StandardCharsets.UTF_8).length;
        android.util.Log.i("Launcher", "[report] log tail bytes=" + bytes + " path=" + path);
        if (excerpt.isEmpty()) return;
        if (details.length() != 0) details.append('\n');
        details.append("Log excerpt:\n").append(excerpt);
    }

    /** Marker lines from the engine log plus the last 80 lines, capped at about 24 KiB. */
    static String logExcerpt(File file) {
        if (file == null || !file.isFile()) return "";
        StringBuilder marked = new StringBuilder();
        ArrayDeque<String> tail = new ArrayDeque<>();
        try (BufferedReader in = new BufferedReader(new InputStreamReader(new FileInputStream(file), StandardCharsets.UTF_8))) {
            String line;
            while ((line = in.readLine()) != null) {
                if (line.length() > 2000) line = line.substring(0, 2000);
                if (reportLine(line)) {
                    if (marked.length() != 0) marked.append('\n');
                    marked.append(line);
                }
                tail.addLast(line);
                if (tail.size() > 80) tail.removeFirst();
            }
        } catch (IOException e) {
            android.util.Log.w("Launcher", "log excerpt " + file, e);
            return "";
        }
        StringBuilder tailText = new StringBuilder();
        boolean first = true;
        for (String line : tail) {
            if (!first) tailText.append('\n');
            first = false;
            tailText.append(line);
        }
        /* The cap used to keep the end of the excerpt, which dropped [void] FATAL / [bt] whenever the
           last 80 lines were long. Those lines stay whole at the front; only the tail is shortened. */
        return fitExcerpt(marked.toString(), tailText.toString());
    }

    /** Marker block first, then as much of the log tail as fits in {@link #LOG_EXCERPT_BYTES}. */
    private static String fitExcerpt(String markers, String tail) {
        if (markers.isEmpty()) return suffixWithin(tail, LOG_EXCERPT_BYTES);
        byte[] markerBytes = markers.getBytes(StandardCharsets.UTF_8);
        if (markerBytes.length >= LOG_EXCERPT_BYTES) return prefixWithin(markers, LOG_EXCERPT_BYTES);
        if (tail.isEmpty()) return markers;
        int budget = LOG_EXCERPT_BYTES - markerBytes.length - 1;
        String rest = suffixWithin(tail, budget);
        return rest.isEmpty() ? markers : markers + "\n" + rest;
    }

    /** The end of {@code text}, on a line boundary, within {@code budget} UTF-8 bytes. */
    private static String suffixWithin(String text, int budget) {
        if (text.isEmpty() || budget <= 0) return "";
        byte[] utf = text.getBytes(StandardCharsets.UTF_8);
        if (utf.length <= budget) return text;
        int start = utf.length - budget;
        while (start < utf.length && (utf[start] & 0xC0) == 0x80) start++;
        String cut = new String(utf, start, utf.length - start, StandardCharsets.UTF_8);
        int newline = cut.indexOf('\n');
        return newline >= 0 && newline + 1 < cut.length() ? cut.substring(newline + 1) : cut;
    }

    /** The start of {@code text}, on a line boundary, within {@code budget} UTF-8 bytes. */
    private static String prefixWithin(String text, int budget) {
        byte[] utf = text.getBytes(StandardCharsets.UTF_8);
        if (utf.length <= budget) return text;
        int end = budget;
        while (end > 0 && (utf[end] & 0xC0) == 0x80) end--;
        String cut = new String(utf, 0, end, StandardCharsets.UTF_8);
        int newline = cut.lastIndexOf('\n');
        return newline > 0 ? cut.substring(0, newline) : cut;
    }

    private static boolean reportLine(String line) {
        return line.startsWith("[void] FATAL") || line.contains("===== state dump") || line.startsWith("[void] cur=")
            || line.startsWith("[void] x87") || line.startsWith("[void] stack") || line.startsWith("[void] last entries")
            || line.startsWith("[void] last icalls") || line.startsWith("[bt]")
            || line.startsWith("[java] uncaught");
    }

    private static Explanation javaCrash(Context context, boolean presented, StringBuilder details, String key) {
        return explain(context, Text.GAME_TITLE, Text.JAVA_SHORT, Text.JAVA_CAUSE.get(context, phase(context, presented)),
            details, key, null, Text.REPORT);
    }

    /** The renderer-failure offer for a native end after the first frame (FTD218): the game never
     *  reported a renderer failure, so the record is synthesized from the launch's renderer; only
     *  a Vulkan renderer offers (its driver is the likeliest cause; GLES has usually no successor).
     *  The player's saved choice stays until the player answers the offer. */
    private static RendererFailure crashOffer(Spec spec, Properties launch, long pid, long started) {
        String renderer = launch.getProperty("renderer", "");
        Spec.Mode mode = spec.mode(renderer);
        if (mode == null || !mode.vulkanKind()) return null;
        RendererFailure offer = new RendererFailure(pid, RendererFailure.RUNTIME, renderer, started, -1,
            "the game ended with a native crash after its first frame");
        offer.inRules = true;
        offer.answered = "1".equals(launch.getProperty(RendererFailure.ANSWERED));
        return offer;
    }

    private static Explanation nativeCrash(Context context, boolean presented, int signal, StringBuilder details,
                                           String key, RendererFailure offer) {
        Text cause;
        String name;
        if (signal == OsConstants.SIGSEGV) { cause = Text.SEGV; name = "SIGSEGV"; }
        else if (signal == OsConstants.SIGBUS) { cause = Text.BUS; name = "SIGBUS"; }
        else if (signal == OsConstants.SIGABRT) { cause = Text.ABRT; name = "SIGABRT"; }
        else if (signal == OsConstants.SIGILL) { cause = Text.ILL; name = "SIGILL"; }
        else if (signal == OsConstants.SIGFPE) { cause = Text.FPE; name = "SIGFPE"; }
        else { cause = signal > 0 ? Text.SIGNAL : Text.NATIVE_UNSPECIFIED; name = signal > 0 ? Text.SIGNAL.get(context, signal) : ""; }
        if (signal > 0) add(details, "Signal", signal);
        ensureLog(details);
        String shortCause = Text.NATIVE_SHORT.get(context) + (name.isEmpty() ? "" : " (" + name + ")");
        Text[] advice = signal == OsConstants.SIGBUS ? new Text[] {Text.BUS_ADVICE, Text.REPORT} : new Text[] {Text.REPORT};
        return new Explanation(Text.GAME_TITLE.get(context), Text.NATIVE_CAUSE.get(context, phase(context, presented),
            cause.get(context, signal)), shortCause, advice(context, advice), details.toString(), key, offer);
    }

    private static String phase(Context context, boolean presented) {
        return (presented ? Text.DURING_PLAY : Text.DURING_START).get(context);
    }

    private static Explanation memory(Context context, StringBuilder details, String key, long kib) {
        String cause = kib > 0 ? Text.MEMORY_ESTIMATE.get(context, Math.max(1, Math.round(kib / 1024.0)))
            : Text.MEMORY_CAUSE.get(context);
        return explain(context, Text.MEMORY_TITLE, Text.MEMORY_SHORT, cause, details, key, null, Text.MEMORY_ADVICE);
    }

    private static Explanation anr(Context context, StringBuilder details, String key) {
        return explain(context, Text.ANR_TITLE, Text.ANR_SHORT, Text.ANR_CAUSE.get(context), details, key, null,
            Text.ANR_ADVICE, Text.REPORT);
    }

    private static Explanation resources(Context context, StringBuilder details, String key) {
        return explain(context, Text.RESOURCES_TITLE, Text.RESOURCES_SHORT, Text.RESOURCES_CAUSE.get(context), details, key,
            null, Text.RESOURCES_ADVICE);
    }

    private static Explanation unexpected(Context context, StringBuilder details, String key, boolean presented) {
        String cause = (presented ? Text.UNEXPECTED_PLAY : Text.UNEXPECTED_CAUSE).get(context);
        if (!presented && Build.VERSION.SDK_INT < 30) cause += " " + Text.LEGACY_CAUSE.get(context);
        return explain(context, Text.UNEXPECTED_TITLE, Text.UNEXPECTED_SHORT, cause, details, key, null,
            Text.UNKNOWN_ADVICE, Text.REPORT_PLAIN);
    }

    private static Explanation renderer(Context context, Spec spec, RendererFailure record, StringBuilder details, String key) {
        Spec.Mode mode = spec.mode(record.renderer);
        String name = mode != null ? Texts.of(context, mode.title) : record.renderer;
        if (name.isEmpty()) name = "?";
        addTime(details, "Renderer failure", record.time);
        add(details, "Failed renderer", record.renderer);
        add(details, "Renderer failure kind", record.kind);
        if (record.sincePresent >= 0) add(details, "Since first frame (ms)", record.sincePresent);
        add(details, "Raw reason", record.reason);
        if (RendererFailure.RUNTIME.equals(record.kind)) {
            boolean memory = record.outOfMemory();
            return explain(context, Text.RUNTIME_TITLE, memory ? Text.RUNTIME_MEMORY_SHORT : Text.RUNTIME_DRIVER_SHORT,
                (memory ? Text.RUNTIME_MEMORY_CAUSE : Text.RUNTIME_DRIVER_CAUSE).get(context, name), details, key,
                record, memory ? Text.RUNTIME_MEMORY_ADVICE : Text.RUNTIME_DRIVER_ADVICE);
        }
        if (RendererFailure.LOST.equals(record.kind))
            return explain(context, Text.LOST_TITLE, Text.LOST_SHORT, Text.LOST_CAUSE.get(context, name), details, key,
                record, Text.RENDERER_ADVICE, Text.LOST_ADVICE, Text.REPORT);

        Text reason = rendererReason(record.reason);
        String cause = Text.RENDERER_CAUSE.get(context, name, reason.get(context));
        if (reason == Text.WINDOW)
            return explain(context, Text.RENDERER_TITLE, Text.RENDERER_SHORT, cause, details, key, record,
                Text.RENDERER_ADVICE, Text.WINDOW_ADVICE);
        if (reason == Text.DRIVER_OTHER)
            return explain(context, Text.RENDERER_TITLE, Text.RENDERER_SHORT, cause, details, key, record,
                Text.RENDERER_ADVICE, Text.REPORT);
        return explain(context, Text.RENDERER_TITLE, Text.RENDERER_SHORT, cause, details, key, record, Text.RENDERER_ADVICE);
    }

    private static Text rendererReason(String raw) {
        // The driver/GPU prefix names the backend even when the actual error is about something else.
        String reason = raw.toLowerCase(Locale.ROOT)
            .replaceFirst("^[^:]*\\bvulkan driver(?: \\([^)]*\\))?(?:\\s*:\\s*|\\s+)", "")
            .replace("the panvk library is not the one in use", "panvk identity mismatch");
        if (has(reason, "qa switch")) return Text.TEST_SWITCH;
        if (has(reason, "opengl es 3.1", "eglcreatecontext")) return Text.GLES_VERSION;
        if (has(reason, "eglgetdisplay", "eglinitialize", "eglchooseconfig", "window config")) return Text.GLES_SETUP;
        /* Not a bare "present": "present pass/program failed" is a pipeline of the renderer, not the window. */
        if (has(reason, "surface", "swapchain", "eglmakecurrent", "window")) return Text.WINDOW;
        if (has(reason, "library", "vkcreateinstance", "1.0 instance", "function", "unavailable", "libvulkan.so"))
            return Text.VULKAN_LOAD;
        if (has(reason, "no gpu", "identity", "turnip", "panvk", "not a qualcomm gpu", "not an arm gpu"))
            return Text.VULKAN_GPU;
        if (has(reason, "vkcreatedevice", "queue")) return Text.VULKAN_DEVICE;
        if (has(reason, "memory", "ring buffer", "out_of", "uniform, staging and stream buffers", "placeholder textures"))
            return Text.VIDEO_MEMORY;
        return Text.DRIVER_OTHER;
    }

    private static boolean has(String text, String... keywords) {
        for (String keyword : keywords) if (text.contains(keyword)) return true;
        return false;
    }

    private static Explanation explain(Context context, Text title, Text shortCause, String cause, StringBuilder details,
                                       String key, RendererFailure renderer, Text... advice) {
        ensureLog(details);
        return new Explanation(title.get(context), cause, shortCause.get(context), advice(context, advice),
            details.toString(), key, renderer);
    }

    private static String[] advice(Context context, Text[] lines) {
        String[] result = new String[lines.length];
        for (int i = 0; i < lines.length; i++) result[i] = lines[i].get(context);
        return result;
    }

    private static void readVersion(Context context, Properties values) {
        try {
            PackageInfo info = context.getPackageManager().getPackageInfo(context.getPackageName(), 0);
            values.setProperty("version", RendererFailure.line(info.versionName, 100));
            values.setProperty("versionCode", Long.toString(Build.VERSION.SDK_INT >= 28 ? info.getLongVersionCode() : info.versionCode));
        } catch (PackageManager.NameNotFoundException e) {
            android.util.Log.w("Launcher", "failure version", e);
        }
    }

    private static void addVersion(StringBuilder details, Properties values) {
        add(details, "Version", values.getProperty("version"));
        add(details, "Version code", values.getProperty("versionCode"));
    }

    private static void addTime(StringBuilder details, String label, long time) {
        if (time > 0) add(details, label, DateFormat.getDateTimeInstance().format(new Date(time)));
    }

    private static void add(StringBuilder text, String label, Object value) {
        if (value == null || value.toString().isEmpty()) return;
        if (text.length() != 0) text.append('\n');
        text.append(label).append(": ").append(value);
    }

    static String launcherCard(Context context, Explanation failure) {
        return Text.LAST_LAUNCHER.get(context) + " · " + failure.shortCause;
    }

    private static String seenSlot(String slot, Explanation failure) {
        int qa = failure.key.indexOf(":qa:");
        return qa < 0 ? slot : slot + "." + failure.key.substring(qa + 4);
    }

    static boolean unseen(Context context, String slot, Explanation failure) {
        return failure != null && !failure.key.equals(State.get(context, SEEN, seenSlot(slot, failure), ""));
    }

    static void shown(Context context, String slot, Explanation failure) {
        State.put(context, SEEN, seenSlot(slot, failure), failure.key);
    }

    static boolean rendererOffer(Explanation failure) {
        return failure.renderer != null && failure.renderer.inRules && !failure.renderer.answered;
    }

    static AlertDialog.Builder dialog(Context context, Ui ui, Explanation failure, String extra) {
        ScrollView scroll = new ScrollView(context);
        LinearLayout body = new LinearLayout(context);
        body.setOrientation(LinearLayout.VERTICAL);
        body.setPadding(ui.dp(24), ui.dp(12), ui.dp(24), ui.dp(12));
        scroll.addView(body);
        TextView cause = ui.label(failure.cause, 16, ui.text);
        cause.setTextIsSelectable(true);
        body.addView(cause);
        if (failure.advice.length != 0) {
            addLabel(body, ui, Text.ADVICE.get(context), 14, ui.text);
            for (String line : failure.advice) body.addView(ui.label("• " + line, 14, ui.text));
        }
        if (extra != null) addLabel(body, ui, extra, 14, ui.text);
        addLabel(body, ui, Text.DETAILS.get(context), 14, ui.muted);
        TextView details = ui.label(failure.details, 12, ui.muted);
        details.setTextIsSelectable(true);
        body.addView(details);
        return ui.dialog().setTitle(failure.title).setView(scroll)
            .setNeutralButton(Text.COPY.get(context), null);
    }

    private static void addLabel(LinearLayout body, Ui ui, String text, int size, int color) {
        TextView label = ui.label(text, size, color);
        label.setPadding(0, ui.dp(12), 0, ui.dp(2));
        body.addView(label);
    }

    /** The renderer offer's positive button. Its question above names the renderer: "Start with <renderer title>"
     *  next to Copy report and Cancel does not fit one row and stacked buttons left the dialog's screen. */
    static String start(Context context) { return Text.START.get(context); }

    static void bindCopy(AlertDialog dialog, Runnable copyReport) {
        dialog.getButton(AlertDialog.BUTTON_NEUTRAL).setOnClickListener(view -> copyReport.run());
    }

    static void copied(Context context, boolean copied) {
        Toast.makeText(context, copied ? Text.COPIED.get(context) : Texts.t(context, Texts.E_CLIPBOARD), Toast.LENGTH_SHORT).show();
    }

    // Columns follow Texts.LANGUAGES.
    private enum Text {
        RUNTIME_TITLE("The renderer stopped during play", "Рендерер остановился во время игры"),
        RUNTIME_MEMORY_SHORT("video memory ran out during play", "во время игры закончилась видеопамять"),
        RUNTIME_DRIVER_SHORT("graphics driver error during play", "ошибка видеодрайвера во время игры"),
        RUNTIME_MEMORY_CAUSE("%1$s ran out of video memory during play.", "%1$s: во время игры закончилась видеопамять."),
        RUNTIME_DRIVER_CAUSE("%1$s stopped during play because of a graphics driver error.",
            "%1$s остановился во время игры из-за ошибки видеодрайвера."),
        RUNTIME_MEMORY_ADVICE("Lower the render scale in the port settings, or choose OpenGL ES (GLES).",
            "Уменьшите масштаб рендеринга в настройках порта или выберите OpenGL ES (GLES)."),
        RUNTIME_DRIVER_ADVICE("Try OpenGL ES (GLES) or another Vulkan driver. The error code is in the technical details.",
            "Попробуйте OpenGL ES (GLES) или другой драйвер Vulkan. Код ошибки указан в технических подробностях."),
        LAUNCHER_TITLE("The launcher closed because of an error", "Лаунчер закрылся из-за ошибки",
            "Der Launcher wurde wegen eines Fehlers geschlossen", "Program uruchamiający zamknął się z powodu błędu",
            "Le lanceur s’est fermé à cause d’une erreur", "Il programma di avvio si è chiuso a causa di un errore",
            "El iniciador se cerró debido a un error", "Startprogrammet stängdes på grund av ett fel",
            "Käynnistin sulkeutui virheen vuoksi", "De launcher is gesloten door een fout",
            "Startprogrammet blev lukket på grund af en fejl", "O inicializador fechou por causa de um erro",
            "Spouštěč se zavřel kvůli chybě", "エラーによりランチャーが終了しました", "오류로 인해 런처가 종료되었습니다",
            "启动器因错误而关闭", "啟動器因錯誤而關閉", "ตัวเปิดเกมปิดลงเนื่องจากข้อผิดพลาด",
            "Startprogrammet ble lukket på grunn av en feil", "O iniciador fechou devido a um erro",
            "Az indítóprogram hiba miatt bezárult"),
        GAME_TITLE("The game closed because of an error", "Игра закрылась из-за ошибки",
            "Das Spiel wurde wegen eines Fehlers geschlossen", "Gra zamknęła się z powodu błędu",
            "Le jeu a été fermé à cause d'une erreur.", "Il gioco è chiuso a causa di un errore.",
            "El juego se cerró debido a un error.", "Spelet stängdes på grund av ett fel.",
            "Peli suljettiin virheen takia.", "Het spel is gesloten vanwege een fout.",
            "Spillet lukket på grund af en fejl", "O jogo foi encerrado por um erro.", "Hra byla kvůli chybě ukončena.",
            "ゲームはエラーで終了しました", "게임이 오류로 종료되었습니다.", "由于错误,游戏关闭",
            "這場遊戲因為錯誤而關閉", "เกมปิดเพราะความผิดพลาด", "Spillet ble stengt på grunn av en feil",
            "O jogo foi encerrado por um erro.", "A játék egy hiba miatt lezárult."),
        MEMORY_TITLE("Android closed the game: not enough memory", "Android закрыл игру: не хватило памяти",
            "Android hat das Spiel geschlossen: zu wenig Arbeitsspeicher", "Android zamknął grę: za mało pamięci",
            "Android a fermé le jeu: pas assez de mémoire", "Android ha chiuso il gioco: non c'è abbastanza memoria",
            "Android cerró el juego: no hay suficiente memoria", "Android stängde spelet: inte tillräckligt med minne",
            "Android sulki pelin: ei tarpeeksi muistia", "Android sloot het spel: niet genoeg geheugen",
            "Android lukkede spillet: ikke nok hukommelse", "Android encerrou o jogo: memória insuficiente",
            "Android ukončil hru: nedostatečná paměť", "アンドロイドはゲームを終了しました:メモリ不足", "안드로이드 게임 종료: 메모리 부족",
            "安卓关闭了游戏:没有足够的内存", "Android 關閉遊戲:記憶體不夠", "Android ปิดเกม: ความจําไม่เพียงพอ",
            "Android lukket spillet: ikke nok minne", "Android encerrou o jogo: memória insuficiente",
            "Android bezárta a játékot: nincs elég memória"),
        ANR_TITLE("The game stopped responding", "Игра перестала отвечать",
            "Das Spiel reagierte nicht mehr", "Gra przestała odpowiadać",
            "Le jeu a cessé de répondre.", "Il gioco ha smesso di rispondere.", "El juego dejó de responder.",
            "Spelet slutade svara.", "Peli lakkasi vastaamasta.", "Het spel is gestopt met reageren.",
            "Spillet holdt op med at reagere.", "O jogo parou de responder.", "Hra přestala reagovat.",
            "ゲームは反応を止めました", "게임은 응답을 멈췄습니다", "游戏停止响应",
            "遊戲停止回應.", "เกมหยุดตอบสนอง", "Spillet sluttet å svare.",
            "O jogo parou de responder.", "A játék nem reagált."),
        RESOURCES_TITLE("Android closed the game for heavy load", "Android закрыл игру из-за большой нагрузки",
            "Android hat das Spiel wegen hoher Auslastung geschlossen", "Android zamknął grę z powodu dużego obciążenia",
            "Android a fermé le jeu en raison d’une charge trop élevée",
            "Android ha chiuso il gioco per il carico eccessivo", "Android cerró el juego por un exceso de carga",
            "Android stängde spelet på grund av hög belastning", "Android sulki pelin suuren kuormituksen vuoksi",
            "Android heeft de game gesloten vanwege hoge belasting",
            "Android lukkede spillet på grund af høj belastning", "O Android fechou o jogo por excesso de carga",
            "Android ukončil hru kvůli vysoké zátěži", "処理負荷が高いためAndroidがゲームを終了しました", "부하가 너무 높아 Android가 게임을 종료했습니다",
            "Android 因负载过高关闭了游戏", "Android 因負載過高而關閉了遊戲", "Android ปิดเกมเนื่องจากมีภาระงานสูง",
            "Android lukket spillet på grunn av høy belastning",
            "O Android fechou o jogo devido a uma carga excessiva", "Az Android nagy terhelés miatt bezárta a játékot"),
        UNEXPECTED_TITLE("The last start ended unexpectedly", "Прошлый запуск неожиданно прервался",
            "Der letzte Start wurde unerwartet beendet", "Ostatnie uruchomienie zakończyło się nieoczekiwanie",
            "Le dernier départ s'est terminé de façon inattendue.", "L'ultimo inizio si è concluso inaspettatamente.",
            "El último comienzo terminó inesperadamente.", "Den sista starten slutade oväntat.",
            "Viimeinen alku päättyi yllättäen.", "Het laatste begin eindigde onverwacht.",
            "Den sidste start sluttede uventet.", "O último começo terminou inesperadamente.",
            "Poslední začátek skončil nečekaně.", "前回の起動は予期せず終了しました", "지난 실행이 예기치 않게 종료되었습니다",
            "上次启动意外中断", "上次啟動意外中斷", "การเริ่มเกมครั้งล่าสุดจบลงโดยไม่คาดคิด",
            "Den siste starten endte uventet", "O último começo terminou inesperadamente.",
            "A legutóbbi indítás váratlanul megszakadt"),
        REFUSED_TITLE("The game could not start", "Игра не смогла запуститься",
            "Das Spiel konnte nicht gestartet werden", "Nie udało się uruchomić gry",
            "Le jeu ne pouvait pas commencer.", "Il gioco non poteva iniziare.", "El juego no pudo comenzar.",
            "Spelet kunde inte börja.", "Peli ei voinut alkaa.", "Het spel kon niet beginnen.",
            "Spillet kunne ikke begynde.", "O jogo não pôde começar.", "Hra nemohla začít.",
            "ゲームを起動できませんでした", "게임을 시작할 수 없습니다", "无法启动游戏",
            "無法啟動遊戲", "ไม่สามารถเริ่มเกมได้", "Spillet kunne ikke starte.",
            "O jogo não pôde começar.", "A játék nem indult el"),
        RENDERER_TITLE("The renderer could not start", "Рендерер не запустился",
            "Der Renderer konnte nicht gestartet werden", "Nie udało się uruchomić renderera",
            "Le moteur de rendu n’a pas pu démarrer", "Impossibile avviare il motore di rendering",
            "No se pudo iniciar el motor de renderizado", "Det gick inte att starta renderaren",
            "Renderöijä ei käynnistynyt", "De renderer kon niet starten", "Renderingsmotoren kunne ikke starte",
            "Não foi possível iniciar o renderizador", "Nepodařilo se spustit vykreslování", "レンダラーを起動できませんでした",
            "렌더러를 시작할 수 없습니다", "无法启动渲染器", "無法啟動算繪引擎",
            "ไม่สามารถเริ่มตัวเรนเดอร์ได้", "Gjengiveren kunne ikke starte",
            "Não foi possível iniciar o motor de renderização", "A renderelő nem indult el"),
        LOST_TITLE("The graphics driver stopped responding", "Видеодрайвер перестал отвечать",
            "Der Grafiktreiber reagierte nicht mehr", "Sterownik graficzny przestał odpowiadać",
            "Le pilote graphique a cessé de répondre", "Il driver grafico ha smesso di rispondere",
            "El controlador gráfico dejó de responder", "Grafikdrivrutinen slutade svara",
            "Grafiikka-ajuri lakkasi vastaamasta", "Het grafische stuurprogramma reageerde niet meer",
            "Grafikdriveren holdt op med at svare", "O driver gráfico parou de responder",
            "Ovladač grafiky přestal reagovat", "グラフィックスドライバーが応答しなくなりました", "그래픽 드라이버가 응답하지 않습니다",
            "图形驱动程序停止响应", "圖形驅動程式停止回應", "ไดรเวอร์กราฟิกหยุดตอบสนอง",
            "Grafikkdriveren sluttet å svare", "O controlador gráfico deixou de responder",
            "A grafikus illesztőprogram nem válaszolt"),

        LAUNCHER_CAUSE("An error in the launcher itself closed it. Your game files and saves are not affected.",
            "Лаунчер закрылся из-за ошибки в нём самом. Файлы игры и сохранения не пострадали.",
            "Der Launcher wurde durch einen eigenen Fehler geschlossen. Deine Spieldateien und Spielstände sind davon unberührt.",
            "Program uruchamiający zamknął się z powodu własnego błędu. Pliki gry i zapisy nie ucierpiały.",
            "Une erreur interne a fermé le lanceur. Vos fichiers de jeu et vos sauvegardes sont intacts.",
            "Un errore interno ha chiuso il programma di avvio. I file di gioco e i salvataggi sono intatti.",
            "Un error interno cerró el iniciador. Tus archivos de juego y partidas guardadas están intactos.",
            "Ett internt fel stängde startprogrammet. Dina spelfiler och sparade spel är intakta.",
            "Käynnistin sulkeutui sisäisen virheen vuoksi. Pelitiedostot ja tallennukset ovat tallella.",
            "Een interne fout heeft de launcher gesloten. Je gamebestanden en opgeslagen spellen zijn intact.",
            "En intern fejl lukkede startprogrammet. Dine spilfiler og gemte spil er intakte.",
            "Um erro interno fechou o inicializador. Seus arquivos e jogos salvos estão intactos.",
            "Spouštěč ukončila interní chyba. Herní soubory a uložené hry jsou v pořádku.",
            "ランチャー内部のエラーにより終了しました。ゲームファイルとセーブデータはそのままです。", "런처가 내부 오류로 종료되었습니다. 게임 파일과 저장 데이터는 그대로입니다.",
            "启动器因内部错误而关闭。游戏文件和存档未受影响。", "啟動器因內部錯誤而關閉。遊戲檔案與存檔未受影響。",
            "ตัวเปิดเกมปิดลงเนื่องจากข้อผิดพลาดภายใน ไฟล์เกมและข้อมูลที่บันทึกไว้ยังอยู่ครบ",
            "En intern feil lukket startprogrammet. Spillfilene og lagringene dine er intakte.",
            "Um erro interno fechou o iniciador. Os ficheiros do jogo e as gravações estão intactos.",
            "Belső hiba miatt bezárult az indítóprogram. A játékfájlok és a mentések sértetlenek."),
        JAVA_CAUSE("An error in the Android part of the port closed the game %s. This is a bug of the port, not of your game files.",
            "Игру закрыла ошибка в Android-части порта %s. Это ошибка порта, а не ваших файлов игры.",
            "Ein Fehler im Android-Teil der Portierung hat das Spiel %s geschlossen. Die Ursache liegt in der Portierung, nicht in deinen Spieldateien.",
            "Błąd w części portu odpowiedzialnej za Androida zamknął grę %s. To błąd portu, a nie plików gry.",
            "Une erreur de la partie Android du port a fermé le jeu %s. Elle provient du port lui-même, vos fichiers de jeu sont intacts.",
            "Un errore nella parte Android del port ha chiuso il gioco %s. L’errore riguarda il port e non i file di gioco.",
            "Un error en la parte Android del port cerró el juego %s. El error se produjo en el port y no afecta a tus archivos de juego.",
            "Ett fel i portningens Android-del stängde spelet %s. Felet ligger i portningen och påverkar inte dina spelfiler.",
            "Android-porttauksen virhe sulki pelin %s. Virhe on porttauksessa, ja pelitiedostot ovat kunnossa.",
            "Een fout in het Android-deel van de port heeft de game %s gesloten. De fout zit in de port en tast je gamebestanden niet aan.",
            "En fejl i porteringens Android-del lukkede spillet %s. Fejlen ligger i porteringen og påvirker ikke dine spilfiler.",
            "Um erro na parte Android do port fechou o jogo %s. O erro está no port e não afeta seus arquivos do jogo.",
            "Chyba v androidové části portu ukončila hru %s. Chyba je v portu a herní soubory jsou v pořádku.",
            "移植版のAndroid部分のエラーにより、%sにゲームが終了しました。移植版側の問題で、ゲームファイルはそのままです。",
            "포트의 Android 부분에서 오류가 발생해 %s에 게임이 종료되었습니다. 포트의 문제이며 게임 파일에는 영향이 없습니다.",
            "移植版的 Android 部分在%s发生错误，导致游戏关闭。问题出在移植版，游戏文件未受影响。", "移植版的 Android 部分在%s發生錯誤，導致遊戲關閉。問題出在移植版，遊戲檔案未受影響。",
            "ข้อผิดพลาดในส่วน Android ของพอร์ตทำให้เกมปิดลง%s ปัญหาเกิดจากพอร์ตและไม่กระทบไฟล์เกม",
            "En feil i porteringens Android-del lukket spillet %s. Feilen ligger i porteringen og påvirker ikke spillfilene dine.",
            "Um erro na parte Android da adaptação fechou o jogo %s. O erro está na adaptação e não afeta os ficheiros do jogo.",
            "A port Android-részének hibája bezárta a játékot %s. A hiba a portban van, a játékfájlok sértetlenek."),
        DURING_START("during the start", "во время запуска", "beim Start", "podczas uruchamiania",
            "pendant le démarrage", "durante l’avvio", "durante el arranque",
            "vid start", "käynnistyksen aikana", "tijdens het opstarten",
            "under opstart", "durante a inicialização", "při spuštění",
            "起動時", "시작 중", "启动时",
            "啟動時", "ระหว่างเริ่มเกม", "under oppstart",
            "durante o arranque", "indítás közben"),
        DURING_PLAY("during play", "во время игры", "beim Spielen", "podczas gry",
            "pendant le jeu", "durante la partita", "durante el juego",
            "under spelets gång", "pelin aikana", "tijdens het spel",
            "under spillet", "durante o jogo", "během hraní",
            "プレイ中", "플레이 중", "游玩时",
            "遊玩時", "ระหว่างเล่น", "under spillet",
            "durante o jogo", "játék közben"),
        NATIVE_CAUSE("The game engine crashed %1$s: %2$s.", "Движок игры аварийно завершился %1$s: %2$s.",
            "Die Spiel-Engine ist %1$s abgestürzt: %2$s.", "Silnik gry uległ awarii %1$s: %2$s.",
            "Le moteur du jeu a planté %1$s : %2$s.", "Il motore di gioco si è arrestato %1$s: %2$s.",
            "El motor del juego falló %1$s: %2$s.", "Spelmotorn kraschade %1$s: %2$s.",
            "Pelimoottori kaatui %1$s: %2$s.", "De game-engine is %1$s gecrasht: %2$s.",
            "Spilmotoren gik ned %1$s: %2$s.", "O motor do jogo travou %1$s: %2$s.", "Herní engine spadl %1$s: %2$s.",
            "ゲームエンジンが%1$sにクラッシュしました：%2$s。", "게임 엔진이 %1$s에 비정상 종료되었습니다: %2$s.", "游戏引擎在%1$s崩溃：%2$s。",
            "遊戲引擎在%1$s當機：%2$s。", "เอนจินเกมขัดข้อง%1$s: %2$s", "Spillmotoren krasjet %1$s: %2$s.",
            "O motor do jogo falhou %1$s: %2$s.", "A játékmotor összeomlott %1$s: %2$s."),
        SEGV("it accessed memory it must not (SIGSEGV)", "обращение к недопустимой памяти (SIGSEGV)",
            "unzulässiger Speicherzugriff (SIGSEGV)", "niedozwolony dostęp do pamięci (SIGSEGV)",
            "accès à une zone mémoire interdite (SIGSEGV)", "accesso a memoria non consentito (SIGSEGV)",
            "acceso a memoria no permitido (SIGSEGV)", "otillåten minnesåtkomst (SIGSEGV)",
            "luvaton muistin käyttö (SIGSEGV)", "ongeoorloofde geheugentoegang (SIGSEGV)",
            "ulovlig adgang til hukommelse (SIGSEGV)", "acesso não permitido à memória (SIGSEGV)",
            "nepovolený přístup do paměti (SIGSEGV)", "許可されていないメモリにアクセスしました（SIGSEGV）", "허용되지 않은 메모리에 접근했습니다(SIGSEGV)",
            "访问了无权访问的内存（SIGSEGV）", "存取了未獲允許的記憶體（SIGSEGV）", "เข้าถึงหน่วยความจำที่ไม่ได้รับอนุญาต (SIGSEGV)",
            "ulovlig tilgang til minne (SIGSEGV)", "acesso não autorizado à memória (SIGSEGV)",
            "tiltott memóriaterület elérése (SIGSEGV)"),
        BUS("a memory or file read failed (SIGBUS)", "ошибка чтения памяти или файла (SIGBUS)",
            "Fehler beim Lesen aus dem Speicher oder einer Datei (SIGBUS)", "błąd odczytu pamięci lub pliku (SIGBUS)",
            "erreur de lecture en mémoire ou dans un fichier (SIGBUS)",
            "lettura della memoria o di un file non riuscita (SIGBUS)",
            "falló la lectura de memoria o de un archivo (SIGBUS)",
            "det gick inte att läsa från minnet eller en fil (SIGBUS)",
            "muistin tai tiedoston luku epäonnistui (SIGBUS)",
            "lezen uit het geheugen of een bestand is mislukt (SIGBUS)",
            "læsning fra hukommelse eller en fil mislykkedes (SIGBUS)",
            "falha ao ler a memória ou um arquivo (SIGBUS)", "chyba čtení z paměti nebo souboru (SIGBUS)",
            "メモリまたはファイルの読み込みに失敗しました（SIGBUS）", "메모리 또는 파일을 읽지 못했습니다(SIGBUS)", "读取内存或文件失败（SIGBUS）",
            "讀取記憶體或檔案失敗（SIGBUS）", "อ่านหน่วยความจำหรือไฟล์ไม่สำเร็จ (SIGBUS)",
            "lesing fra minne eller fil mislyktes (SIGBUS)", "falha ao ler a memória ou um ficheiro (SIGBUS)",
            "sikertelen memória- vagy fájlolvasás (SIGBUS)"),
        ABRT("it stopped itself after detecting an internal error (SIGABRT)", "движок сам остановился, обнаружив внутреннюю ошибку (SIGABRT)",
            "die Engine hat sich nach einem internen Fehler selbst beendet (SIGABRT)", "silnik zatrzymał się po wykryciu błędu wewnętrznego (SIGABRT)",
            "Il s'est arrêté après avoir détecté une erreur interne (SIGABRT)",
            "si è fermato dopo aver rilevato un errore interno (SIGABRT)",
            "se detuvo después de detectar un error interno (SIGABRT)",
            "Den stoppade sig själv efter att ha upptäckt ett internt fel (SIGABRT)",
            "se pysähtyi itsestään sisäisen virheen havaitsemisen jälkeen (SIGABRT)",
            "het zichzelf stopte na het detecteren van een interne fout (SIGABRT)",
            "Det stoppede selv efter at have opdaget en intern fejl (SIGABRT)",
            "Parou-se após a detecção de um erro interno (SIGABRT)", "zastavil se po zjištění vnitřní chyby (SIGABRT)",
            "内部エラーが検出された後,自動停止 (SIGABRT)", "내부 오류 (SIGABRT) 를 감지한 후 스스로 멈췄습니다.", "在检测内部错误后,它自行停止 (SIGABRT)",
            "在發現內部錯誤後,它自動停止 (SIGABRT)", "มันหยุดตัวเองหลังจากพบความผิดพลาดภายใน (SIGABRT)",
            "Den stoppet seg selv etter å ha oppdaget en intern feil (SIGABRT).",
            "Parou-se após a detecção de um erro interno (SIGABRT)", "a belső hiba észlelése után megállt (SIGABRT)"),
        ILL("the processor met an instruction it does not support (SIGILL)", "процессор встретил неподдерживаемую инструкцию (SIGILL)",
            "der Prozessor hat einen nicht unterstützten Befehl erhalten (SIGILL)", "procesor napotkał nieobsługiwaną instrukcję (SIGILL)",
            "le processeur a suivi une instruction qu'il ne prend pas en charge (SIGILL)",
            "il processore ha soddisfatto un'istruzione che non supporta (SIGILL)",
            "el procesador cumplió una instrucción que no admite (SIGILL)",
            "Processorn uppfyllde en instruktion som den inte stöder (SIGILL)",
            "käsittelijä on täyttänyt se ei tukevan ohjeen (SIGILL)",
            "de verwerker voldoet aan een instructie die hij niet ondersteunt (SIGILL)",
            "databehandleren har opfyldt en instruktion, som den ikke understøtter (SIGILL)",
            "O processador cumpriu uma instrução que não suporta (SIGILL)",
            "zpracovatel splnil pokyn, který nepodporuje (SIGILL)", "プロセッサがサポートしていない指示を満たした (SIGILL)",
            "프로세서는 지원하지 않는 명령 (SIGILL) 를 충족시켰습니다.", "处理器符合它不支持的指示 (SIGILL)", "處理者遵守它不支持的指示 (SIGILL)",
            "ผู้ประมวลผลตอบสนองคําสั่งที่มันไม่สนับสนุน (SIGILL)",
            "databehandleren oppfylte en instruksjon den ikke støtter (SIGILL)",
            "O processador cumpriu uma instrução que não suporta (SIGILL)",
            "a feldolgozó teljesítette a nem támogatott utasítást (SIGILL)"),
        FPE("an arithmetic error (SIGFPE)", "арифметическая ошибка (SIGFPE)", "Rechenfehler (SIGFPE)", "błąd arytmetyczny (SIGFPE)",
            "une erreur arithmétique (SIGFPE)", "un errore aritmetico (SIGFPE)", "un error aritmético (SIGFPE)",
            "ett aritmetiskt fel (SIGFPE)", "aritmeettinen virhe (SIGFPE)", "een wiskundige fout (SIGFPE)",
            "en aritmetisk fejl (SIGFPE)", "um erro aritmético (SIGFPE)", "aritmetická chyba (SIGFPE)",
            "演算エラー（SIGFPE）", "산술 오류(SIGFPE)", "数学错误 (SIGFPE)",
            "數學錯誤 (SIGFPE)", "ความผิดพลาดทางการคณิตศาสตร์ (SIGFPE)", "en aritmetisk feil (SIGFPE)",
            "um erro aritmético (SIGFPE)", "aritmetikai hiba (SIGFPE)"),
        SIGNAL("signal %d", "сигнал %d", "Signal %d", "sygnał %d",
            "signal %d", "segnale %d", "señal %d",
            "Signal %d", "signaali %d", "signaal %d",
            "signal %d", "sinal %d", "signál %d",
            "信号%d", "신호 %d", "信号%d",
            "訊號 %d", "สัญญาณ %d", "signal %d",
            "sinal %d", "%d. jelzés"),
        NATIVE_UNSPECIFIED("Android did not report a signal", "Android не сообщил сигнал",
            "Android hat kein Signal gemeldet", "Android nie podał sygnału",
            "Android n'a pas signalé de signal", "Android non ha segnalato un segnale", "Android no reportó una señal",
            "Android rapporterade ingen signal.", "Android ei ilmoittanut signaalia",
            "Android heeft geen signaal gemeld", "Android rapporterede ikke et signal", "O Android não relatou um sinal",
            "Android nevyhlásil signál.", "Androidは信号を報告しなかった", "안드로이드는 신호를 보고하지 않았습니다.",
            "安卓没有报告信号", "Android 沒有報到訊息", "แอนดรอยด์ไม่แจ้งสัญญาณ",
            "Android rapporterte ikke et signal", "O Android não relatou um sinal", "Az Android nem jelentett jelet."),
        MEMORY_CAUSE("Android ended the game because the device ran out of free memory. This is not a bug of the game.",
            "Android завершил игру, потому что на устройстве закончилась свободная память. Это не ошибка игры.",
            "Android hat das Spiel beendet, weil der freie Arbeitsspeicher aufgebraucht war. Das ist kein Fehler des Spiels.",
            "Android zamknął grę, bo zabrakło wolnej pamięci. To nie jest błąd gry.",
            "Android a fermé le jeu car l’appareil n’avait plus de mémoire disponible. Le jeu fonctionne normalement.",
            "Android ha chiuso il gioco perché il dispositivo ha esaurito la memoria libera. Il gioco non è in errore.",
            "Android cerró el juego porque el dispositivo se quedó sin memoria disponible. El juego funciona correctamente.",
            "Android stängde spelet eftersom enhetens lediga minne tog slut. Det beror inte på ett fel i spelet.",
            "Android sulki pelin, koska laitteen vapaa muisti loppui. Tämä ei johdu pelivirheestä.",
            "Android heeft de game gesloten omdat het beschikbare geheugen op was. De game zelf werkt correct.",
            "Android lukkede spillet, fordi enheden løb tør for ledig hukommelse. Det skyldes ikke en fejl i spillet.",
            "O Android fechou o jogo porque o dispositivo ficou sem memória livre. Isso não é um erro do jogo.",
            "Android ukončil hru, protože v zařízení došla volná paměť. Nejde o chybu hry.",
            "端末の空きメモリが不足したため、Androidがゲームを終了しました。ゲームの不具合ではありません。",
            "기기의 여유 메모리가 부족해 Android가 게임을 종료했습니다. 게임 자체의 오류는 아닙니다.", "设备的可用内存耗尽，Android 因此关闭了游戏。这不是游戏本身的故障。",
            "裝置的可用記憶體已用盡，因此 Android 關閉了遊戲。這並非遊戲本身的錯誤。",
            "Android ปิดเกมเพราะอุปกรณ์เหลือหน่วยความจำไม่พอ ปัญหานี้ไม่ได้เกิดจากตัวเกม",
            "Android lukket spillet fordi enheten gikk tom for ledig minne. Det skyldes ingen feil i spillet.",
            "O Android fechou o jogo porque o dispositivo ficou sem memória livre. Isto não é um erro do jogo.",
            "Az Android bezárta a játékot, mert elfogyott az eszköz szabad memóriája. Ez nem a játék hibája."),
        MEMORY_ESTIMATE("Android ended the game because the device ran out of free memory (the game used about %s MB). This is not a bug of the game.",
            "Android завершил игру, потому что на устройстве закончилась свободная память (игра занимала около %s МБ). Это не ошибка игры.",
            "Android hat das Spiel beendet, weil der freie Arbeitsspeicher aufgebraucht war (das Spiel belegte etwa %s MB). Das ist kein Fehler des Spiels.",
            "Android zamknął grę, bo zabrakło wolnej pamięci (gra zajmowała około %s MB). To nie jest błąd gry.",
            "Android a fermé le jeu car l’appareil n’avait plus de mémoire disponible (le jeu utilisait environ %s Mo). Le jeu fonctionne normalement.",
            "Android ha chiuso il gioco perché il dispositivo ha esaurito la memoria libera (il gioco utilizzava circa %s MB). Il gioco non è in errore.",
            "Android cerró el juego porque el dispositivo se quedó sin memoria disponible (el juego usaba unos %s MB). El juego funciona correctamente.",
            "Android stängde spelet eftersom enhetens lediga minne tog slut (spelet använde cirka %s MB). Det beror inte på ett fel i spelet.",
            "Android sulki pelin, koska laitteen vapaa muisti loppui (peli käytti noin %s Mt). Tämä ei johdu pelivirheestä.",
            "Android heeft de game gesloten omdat het beschikbare geheugen op was (de game gebruikte ongeveer %s MB). De game zelf werkt correct.",
            "Android lukkede spillet, fordi enheden løb tør for ledig hukommelse (spillet brugte ca. %s MB). Det skyldes ikke en fejl i spillet.",
            "O Android fechou o jogo porque o dispositivo ficou sem memória livre (o jogo estava usando cerca de %s MB). Isso não é um erro do jogo.",
            "Android ukončil hru, protože v zařízení došla volná paměť (hra využívala asi %s MB). Nejde o chybu hry.",
            "端末の空きメモリが不足したため、Androidがゲームを終了しました（ゲームの使用量は約%s MB）。ゲームの不具合ではありません。",
            "기기의 여유 메모리가 부족해 Android가 게임을 종료했습니다(게임이 약 %s MB 사용). 게임 자체의 오류는 아닙니다.",
            "设备的可用内存耗尽，Android 因此关闭了游戏（游戏使用了约 %s MB）。这不是游戏本身的故障。",
            "裝置的可用記憶體已用盡，因此 Android 關閉了遊戲（遊戲使用約 %s MB）。這並非遊戲本身的錯誤。",
            "Android ปิดเกมเพราะอุปกรณ์เหลือหน่วยความจำไม่พอ (เกมใช้ประมาณ %s MB) ปัญหานี้ไม่ได้เกิดจากตัวเกม",
            "Android lukket spillet fordi enheten gikk tom for ledig minne (spillet brukte omtrent %s MB). Det skyldes ingen feil i spillet.",
            "O Android fechou o jogo porque o dispositivo ficou sem memória livre (o jogo usava cerca de %s MB). Isto não é um erro do jogo.",
            "Az Android bezárta a játékot, mert elfogyott az eszköz szabad memóriája (a játék körülbelül %s MB-ot használt). Ez nem a játék hibája."),
        ANR_CAUSE("The game did not respond for several seconds, so Android closed it.",
            "Игра несколько секунд не отвечала, и Android её закрыл.",
            "Das Spiel hat mehrere Sekunden lang nicht reagiert, deshalb hat Android es geschlossen.",
            "Gra nie odpowiadała przez kilka sekund, więc Android ją zamknął.",
            "Le jeu n'a pas répondu pendant plusieurs secondes, alors Android l'a fermé.",
            "Il gioco non ha risposto per diversi secondi, quindi Android lo ha chiuso.",
            "El juego no respondió durante varios segundos, por lo que Android lo cerró.",
            "Spelet svarade inte i flera sekunder, så Android stängde det.",
            "Peli ei vastannut muutaman sekunnin ajan, joten Android sulki sen.",
            "Het spel reageerde niet gedurende enkele seconden, dus Android sloot het af.",
            "Spillet svarede ikke i flere sekunder, så Android lukkede det.",
            "O jogo não respondeu por vários segundos, por isso o Android fechou.",
            "Hra na několik sekund nereagovala, takže Android ji uzavřel.", "ゲームが数秒間応答しなかったため、Androidがゲームを終了しました。",
            "게임이 몇 초 동안 응답하지 않아 Android가 게임을 종료했습니다.", "游戏数秒未响应，Android 因此将其关闭。", "遊戲數秒未回應，因此 Android 將其關閉。",
            "เกมไม่ตอบสนองเป็นเวลาหลายวินาที Android จึงปิดเกม",
            "Spillet reagerte ikke i flere sekunder, så Android stengte det.",
            "O jogo não respondeu por vários segundos, por isso o Android fechou.",
            "A játék több másodpercig nem válaszolt, ezért az Android bezárta."),
        RESOURCES_CAUSE("Android closed the game because it used too much processor time or memory in the background.",
            "Android закрыл игру, потому что она слишком сильно нагружала процессор или память в фоне.",
            "Android hat das Spiel geschlossen, weil es im Hintergrund zu viel Rechenleistung oder Arbeitsspeicher beansprucht hat.",
            "Android zamknął grę, bo w tle zużywała zbyt dużo czasu procesora lub pamięci.",
            "Android a fermé le jeu parce qu'il utilisait trop de temps de processeur ou de mémoire en arrière-plan.",
            "Android ha chiuso il gioco perché usava troppo tempo di processore o memoria in background.",
            "Android cerró el juego porque utilizó demasiado tiempo de procesador o memoria en segundo plano.",
            "Android stängde spelet eftersom det använde för mycket processortid eller minne i bakgrunden.",
            "Android sulki pelin, koska se käytti liikaa prosessori-aikaa tai muistia taustalla.",
            "Android sloot het spel omdat het te veel processortijd of geheugen in de achtergrond gebruikte.",
            "Android lukkede spillet, fordi det brugte for meget processortid eller hukommelse i baggrunden.",
            "O Android fechou o jogo porque usava muito tempo de processador ou memória em segundo plano.",
            "Android hru uzavřel, protože v pozadí používal příliš mnoho procesorového času nebo paměti.",
            "バックグラウンドでのCPUまたはメモリの使用量が多すぎたため、Androidがゲームを終了しました。", "게임이 백그라운드에서 CPU 시간 또는 메모리를 너무 많이 사용해 Android가 종료했습니다.",
            "游戏在后台占用过多处理器时间或内存，Android 因此将其关闭。", "遊戲在背景使用過多處理器時間或記憶體，因此 Android 將其關閉。",
            "Android ปิดเกมเพราะเกมใช้เวลาประมวลผลหรือหน่วยความจำมากเกินไปขณะทำงานเบื้องหลัง",
            "Android lukket spillet fordi det brukte for mye prosessortid eller minne i bakgrunnen.",
            "O Android fechou o jogo porque usava muito tempo de processador ou memória em segundo plano.",
            "Az Android bezárta a játékot, mert túl sok processzoridőt vagy memóriát használt a háttérben."),
        UNEXPECTED_CAUSE("The last start ended before the main menu appeared, and Android did not report why.",
            "Прошлый запуск завершился до появления главного меню, и Android не сообщил причину.",
            "Der letzte Start endete, bevor das Hauptmenü erschien. Android hat den Grund dafür nicht gemeldet.",
            "Ostatnie uruchomienie zakończyło się przed wyświetleniem menu głównego, a Android nie podał przyczyny.",
            "Le dernier démarrage s'est terminé avant l'apparition du menu principal, et Android n'a pas indiqué pourquoi.",
            "L'ultima partita è finita prima che apparisse il menu principale, e Android non ha segnalato il perché.",
            "El último inicio terminó antes de que apareciera el menú principal, y Android no informó por qué.",
            "Den sista start avslutades innan huvudmenyn dök upp, och Android rapporterade inte varför.",
            "Viimeinen käynnistys päättyi ennen kuin päämenuu ilmestyi, eikä Android ilmoittanut miksi.",
            "De laatste start eindigde voordat het hoofdmenu verscheen, en Android meldde niet waarom.",
            "Den sidste start sluttede før hovedmenuen dukkede op, og Android rapporterede ikke hvorfor.",
            "O último começo terminou antes que o menu principal aparecesse, e o Android não relatou o porquê.",
            "Poslední start skončil předtím, než se objevil hlavní menu, a Android nehlásil proč.",
            "前回はメインメニューが表示される前に起動が中断されました。Androidから理由は報告されませんでした。",
            "지난 실행은 메인 메뉴가 표시되기 전에 종료되었으며 Android는 이유를 보고하지 않았습니다.", "上次启动在主菜单显示之前中断，Android 未报告原因。", "上次啟動在主選單顯示之前中斷，Android 未回報原因。",
            "การเริ่มเกมครั้งล่าสุดหยุดลงก่อนเมนูหลักปรากฏ และ Android ไม่ได้รายงานสาเหตุ",
            "Den siste starten endte før hovedmenyen dukket opp, og Android rapporterte ikke hvorfor.",
            "O último começo terminou antes que o menu principal aparecesse, e o Android não relatou o porquê.",
            "A legutóbbi indítás a főmenü megjelenése előtt megszakadt. Az Android nem közölte az okát."),
        UNEXPECTED_PLAY("The game ended unexpectedly during play, and Android did not report why.",
            "Игра неожиданно завершилась во время игры, и Android не сообщил причину.",
            "Das Spiel wurde beim Spielen unerwartet beendet. Android hat den Grund dafür nicht gemeldet.",
            "Gra zakończyła się nieoczekiwanie w trakcie rozgrywki, a Android nie podał przyczyny.",
            "Le jeu s'est terminé de façon inattendue pendant le jeu, et Android n'a pas signalé pourquoi.",
            "Il gioco si è concluso inaspettatamente durante il gioco, e Android non ha riferito il motivo.",
            "El juego terminó inesperadamente durante el juego, y Android no informó por qué.",
            "Spelet slutade oväntat under spelet, och Android rapporterade inte varför.",
            "Peli päättyi yllättäen pelin aikana, eikä Android ilmoittanut, miksi.",
            "Het spel eindigde onverwacht tijdens het spel, en Android meldde niet waarom.",
            "Spillet sluttede uventet under spillet, og Android rapporterede ikke hvorfor.",
            "O jogo terminou inesperadamente durante o jogo, e o Android não relatou o porquê.",
            "Hra se během hry nečekaně skončila a Android o tom neřekl.", "プレイ中にゲームが予期せず終了しました。Androidから理由は報告されませんでした。",
            "플레이 중 게임이 예기치 않게 종료되었으며 Android는 이유를 보고하지 않았습니다.", "游戏在游玩期间意外退出，Android 未报告原因。", "遊戲在遊玩期間意外結束，Android 未回報原因。",
            "เกมปิดลงโดยไม่คาดคิดระหว่างเล่น และ Android ไม่ได้รายงานสาเหตุ",
            "Spillet endte uventet under spillet, og Android rapporterte ikke hvorfor.",
            "O jogo terminou inesperadamente durante o jogo, e o Android não relatou o porquê.",
            "A játék játék közben váratlanul bezárult. Az Android nem közölte az okát."),
        LEGACY_CAUSE("Android 10 and older do not keep this reason.", "Android 10 и более ранние версии не сохраняют причину.",
            "Android 10 und ältere Versionen speichern diesen Grund nicht.", "Android 10 i starsze wersje nie zapisują tej przyczyny.",
            "Android 10 et les versions antérieures ne conservent pas la raison de cet arrêt.",
            "Android 10 e versioni precedenti non registrano il motivo di questa chiusura.",
            "Android 10 y las versiones anteriores no guardan el motivo de este cierre.",
            "Android 10 och äldre sparar inte orsaken till att spelet stängdes.",
            "Android 10 ja sitä vanhemmat versiot eivät tallenna sulkemisen syytä.",
            "Android 10 en oudere versies registreren de reden voor deze afsluiting niet.",
            "Android 10 og ældre versioner registrerer ikke årsagen til denne lukning.",
            "O Android 10 e as versões anteriores não registram o motivo desse encerramento.",
            "Android 10 a starší verze důvod tohoto ukončení neukládají.", "Android 10以前では、終了した理由が記録されません。",
            "Android 10 및 이전 버전은 종료 원인을 저장하지 않습니다.", "Android 10 及更早版本不会记录这次退出的原因。", "Android 10 及更早版本不會記錄本次結束的原因。",
            "Android 10 และรุ่นเก่ากว่าไม่บันทึกสาเหตุที่เกมปิดลง",
            "Android 10 og eldre lagrer ikke årsaken til at spillet ble lukket.",
            "O Android 10 e as versões anteriores não registam o motivo deste encerramento.",
            "Az Android 10 és a korábbi verziók nem rögzítik a bezárás okát."),
        RENDERER_CAUSE("%1$s could not start on this device: %2$s", "Не удалось запустить %1$s на этом устройстве: %2$s",
            "%1$s konnte auf diesem Gerät nicht starten: %2$s", "Nie udało się uruchomić renderera %1$s na tym urządzeniu: %2$s",
            "Impossible de démarrer %1$s sur cet appareil : %2$s",
            "Impossibile avviare %1$s su questo dispositivo: %2$s",
            "No se pudo iniciar %1$s en este dispositivo: %2$s",
            "Det gick inte att starta %1$s på den här enheten: %2$s",
            "Kohdetta %1$s ei voitu käynnistää tällä laitteella: %2$s",
            "%1$s kon niet worden gestart op dit apparaat: %2$s", "%1$s kunne ikke starte på denne enhed: %2$s",
            "Não foi possível iniciar %1$s neste dispositivo: %2$s",
            "Na tomto zařízení se nepodařilo spustit %1$s: %2$s", "この端末では%1$sを起動できませんでした：%2$s",
            "이 기기에서 %1$s을(를) 시작할 수 없습니다: %2$s", "无法在此设备上启动 %1$s：%2$s", "無法在這部裝置上啟動 %1$s：%2$s",
            "ไม่สามารถเริ่ม %1$s บนอุปกรณ์นี้ได้: %2$s", "Kunne ikke starte %1$s på denne enheten: %2$s",
            "Não foi possível iniciar %1$s neste dispositivo: %2$s", "A(z) %1$s nem indítható ezen az eszközön: %2$s"),
        LOST_CAUSE("While the game ran with %s, the graphics driver stopped responding and the GPU was reset.",
            "Во время игры с %s видеодрайвер перестал отвечать, и графический процессор был сброшен.",
            "Beim Spielen mit %s hat der Grafiktreiber nicht mehr reagiert und die GPU wurde zurückgesetzt.",
            "Podczas gry z rendererem %s sterownik graficzny przestał odpowiadać, a układ graficzny został zresetowany.",
            "Le jeu utilisait %s lorsque le pilote graphique a cessé de répondre et que le GPU a été réinitialisé.",
            "Durante l’esecuzione del gioco con %s, il driver grafico ha smesso di rispondere e la GPU è stata reimpostata.",
            "Mientras el juego usaba %s, el controlador gráfico dejó de responder y se reinició la GPU.",
            "När spelet kördes med %s slutade grafikdrivrutinen svara och GPU:n återställdes.",
            "Grafiikka-ajuri lakkasi vastaamasta, kun peli käytti renderöijää %s, ja GPU nollattiin.",
            "Terwijl de game met %s draaide, reageerde het grafische stuurprogramma niet meer en werd de GPU gereset.",
            "Mens spillet kørte med %s, holdt grafikdriveren op med at svare, og GPU’en blev nulstillet.",
            "Enquanto o jogo usava %s, o driver gráfico parou de responder e a GPU foi reiniciada.",
            "Při použití vykreslování %s přestal ovladač grafiky reagovat a GPU se resetovalo.",
            "%sでゲームの実行中にグラフィックスドライバーが応答しなくなり、GPUがリセットされました。",
            "%s을(를) 사용해 게임을 실행하는 동안 그래픽 드라이버가 응답하지 않아 GPU가 재설정되었습니다.", "游戏使用 %s 运行时，图形驱动程序停止响应，GPU 已重置。",
            "遊戲使用 %s 執行時，圖形驅動程式停止回應，GPU 已重設。", "ขณะเล่นเกมด้วย %s ไดรเวอร์กราฟิกหยุดตอบสนองและ GPU ถูกรีเซ็ต",
            "Mens spillet kjørte med %s, sluttet grafikkdriveren å svare og GPU-en ble tilbakestilt.",
            "Enquanto o jogo usava %s, o controlador gráfico deixou de responder e o GPU foi reinicializado.",
            "A(z) %s használata közben a grafikus illesztőprogram nem válaszolt, ezért a GPU alaphelyzetbe állt."),

        TEST_SWITCH("a test switch (debug.s2.renderer_fail) simulated the failure.", "сбой вызван тестовым переключателем (debug.s2.renderer_fail).",
            "ein Testschalter (debug.s2.renderer_fail) hat den Fehler simuliert.", "przełącznik testowy (debug.s2.renderer_fail) zasymulował awarię.",
            "un paramètre de test (debug.s2.renderer_fail) a simulé la panne.",
            "un’opzione di test (debug.s2.renderer_fail) ha simulato il guasto.",
            "una opción de prueba (debug.s2.renderer_fail) simuló el fallo.",
            "en testinställning (debug.s2.renderer_fail) simulerade felet.",
            "testiasetus (debug.s2.renderer_fail) simuloi vian.",
            "een testinstelling (debug.s2.renderer_fail) heeft de fout gesimuleerd.",
            "en testindstilling (debug.s2.renderer_fail) simulerede fejlen.",
            "uma opção de teste (debug.s2.renderer_fail) simulou a falha.",
            "testovací nastavení (debug.s2.renderer_fail) simulovalo selhání.",
            "テスト設定（debug.s2.renderer_fail）で障害が再現されました。", "테스트 설정(debug.s2.renderer_fail)이 오류를 재현했습니다.",
            "测试开关（debug.s2.renderer_fail）模拟了此次故障。", "測試開關（debug.s2.renderer_fail）模擬了這次故障。",
            "การตั้งค่าทดสอบ (debug.s2.renderer_fail) ได้จำลองการขัดข้องนี้",
            "en testinnstilling (debug.s2.renderer_fail) simulerte feilen.",
            "uma opção de teste (debug.s2.renderer_fail) simulou a falha.",
            "Egy tesztbeállítás (debug.s2.renderer_fail) szimulálta a hibát."),
        GLES_VERSION("the graphics driver does not offer OpenGL ES 3.1, which this renderer needs.",
            "видеодрайвер не поддерживает OpenGL ES 3.1, а он нужен этому рендереру.",
            "der Grafiktreiber unterstützt das erforderliche OpenGL ES 3.1 nicht.", "sterownik graficzny nie obsługuje OpenGL ES 3.1, którego wymaga ten renderer.",
            "ce moteur de rendu requiert OpenGL ES 3.1, qui n’est pas pris en charge par le pilote graphique.",
            "il motore di rendering richiede OpenGL ES 3.1, che il driver grafico non supporta.",
            "el controlador gráfico no admite OpenGL ES 3.1, que requiere este motor de renderizado.",
            "grafikdrivrutinen stöder inte OpenGL ES 3.1, som den här renderaren behöver.",
            "grafiikka-ajuri ei tue OpenGL ES 3.1:tä, jonka tämä renderöijä vaatii.",
            "het grafische stuurprogramma ondersteunt OpenGL ES 3.1 niet, terwijl deze renderer het nodig heeft.",
            "grafikdriveren understøtter ikke OpenGL ES 3.1, som denne renderingsmotor kræver.",
            "o driver gráfico não oferece suporte ao OpenGL ES 3.1, exigido por este renderizador.",
            "ovladač grafiky nepodporuje OpenGL ES 3.1, které toto vykreslování vyžaduje.",
            "このレンダラーに必要なOpenGL ES 3.1にグラフィックスドライバーが対応していません。", "그래픽 드라이버가 이 렌더러에 필요한 OpenGL ES 3.1을 지원하지 않습니다.",
            "图形驱动程序不支持此渲染器所需的 OpenGL ES 3.1。", "圖形驅動程式不支援此算繪引擎所需的 OpenGL ES 3.1。",
            "ไดรเวอร์กราฟิกไม่รองรับ OpenGL ES 3.1 ซึ่งตัวเรนเดอร์นี้ต้องใช้",
            "grafikkdriveren støtter ikke OpenGL ES 3.1, som denne gjengiveren krever.",
            "o controlador gráfico não suporta o OpenGL ES 3.1, necessário para este motor de renderização.",
            "a grafikus illesztőprogram nem támogatja a renderelőhöz szükséges OpenGL ES 3.1-et."),
        GLES_SETUP("the graphics driver refused to set up OpenGL ES.", "видеодрайвер отказался инициализировать OpenGL ES.",
            "der Grafiktreiber konnte OpenGL ES nicht initialisieren.", "sterownik graficzny odmówił zainicjowania OpenGL ES.",
            "le pilote graphique a refusé d’initialiser OpenGL ES.",
            "il driver grafico non ha inizializzato OpenGL ES.",
            "el controlador gráfico se negó a inicializar OpenGL ES.",
            "grafikdrivrutinen kunde inte initiera OpenGL ES.", "grafiikka-ajuri ei alustanut OpenGL ES:ää.",
            "het grafische stuurprogramma weigerde OpenGL ES te initialiseren.",
            "grafikdriveren kunne ikke initialisere OpenGL ES.",
            "o driver gráfico se recusou a inicializar o OpenGL ES.",
            "ovladač grafiky odmítl inicializovat OpenGL ES.", "グラフィックスドライバーがOpenGL ESの初期化を拒否しました。",
            "그래픽 드라이버가 OpenGL ES 초기화를 거부했습니다.", "图形驱动程序拒绝初始化 OpenGL ES。", "圖形驅動程式拒絕初始化 OpenGL ES。",
            "ไดรเวอร์กราฟิกปฏิเสธการเริ่มต้น OpenGL ES", "grafikkdriveren kunne ikke initialisere OpenGL ES.",
            "o controlador gráfico recusou-se a inicializar o OpenGL ES.",
            "a grafikus illesztőprogram nem inicializálta az OpenGL ES-t."),
        WINDOW("the driver refused to draw into the game's window.", "драйвер отказался выводить изображение в окно игры.",
            "der Treiber konnte kein Bild im Spielfenster anzeigen.", "sterownik odmówił wyświetlenia obrazu w oknie gry.",
            "le pilote a refusé d’afficher le jeu dans sa fenêtre.",
            "il driver si è rifiutato di disegnare nella finestra di gioco.",
            "el controlador se negó a dibujar en la ventana del juego.", "drivrutinen vägrade rita i spelfönstret.",
            "ajuri kieltäytyi piirtämästä peli-ikkunaan.",
            "het stuurprogramma weigerde in het gamevenster te tekenen.", "driveren nægtede at tegne i spilvinduet.",
            "o driver se recusou a desenhar na janela do jogo.", "ovladač odmítl vykreslovat do okna hry.",
            "ドライバーがゲームのウィンドウへの描画を拒否しました。", "드라이버가 게임 창에 그리기를 거부했습니다.", "驱动程序拒绝在游戏窗口中绘制。",
            "驅動程式拒絕在遊戲視窗中繪圖。", "ไดรเวอร์ปฏิเสธการวาดภาพในหน้าต่างเกม", "driveren nektet å tegne i spillvinduet.",
            "o controlador recusou-se a desenhar na janela do jogo.",
            "az illesztőprogram nem tudott rajzolni a játék ablakába."),
        VULKAN_LOAD("the Vulkan driver could not be loaded or lacks functions the game needs.",
            "драйвер Vulkan не загрузился или в нём нет функций, нужных игре.",
            "der Vulkan-Treiber konnte nicht geladen werden oder ihm fehlen Funktionen, die das Spiel braucht.",
            "nie udało się wczytać sterownika Vulkan lub brakuje w nim funkcji potrzebnych grze.",
            "le pilote Vulkan n’a pas pu être chargé ou ne fournit pas certaines fonctions requises par le jeu.",
            "impossibile caricare il driver Vulkan oppure mancano funzioni necessarie per il gioco.",
            "no se pudo cargar el controlador Vulkan o le faltan funciones necesarias para el juego.",
            "Vulkan-drivrutinen kunde inte läsas in eller saknar funktioner som spelet behöver.",
            "Vulkan-ajuria ei voitu ladata tai siitä puuttuu pelin tarvitsemia toimintoja.",
            "het Vulkan-stuurprogramma kon niet worden geladen of mist functies die de game nodig heeft.",
            "Vulkan-driveren kunne ikke indlæses eller mangler funktioner, som spillet kræver.",
            "não foi possível carregar o driver Vulkan ou faltam funções necessárias para o jogo.",
            "ovladač Vulkan nelze načíst nebo postrádá funkce, které hra potřebuje.",
            "Vulkanドライバーを読み込めなかったか、ゲームに必要な機能がありません。", "Vulkan 드라이버를 불러올 수 없거나 게임에 필요한 기능이 없습니다.",
            "无法加载 Vulkan 驱动程序，或驱动程序缺少游戏所需功能。", "無法載入 Vulkan 驅動程式，或驅動程式缺少遊戲所需功能。",
            "ไม่สามารถโหลดไดรเวอร์ Vulkan หรือไดรเวอร์ไม่มีฟังก์ชันที่เกมต้องใช้",
            "Vulkan-driveren kunne ikke lastes inn eller mangler funksjoner spillet trenger.",
            "não foi possível carregar o controlador Vulkan ou faltam funções necessárias para o jogo.",
            "a Vulkan-illesztőprogram nem tölthető be, vagy hiányoznak a játékhoz szükséges funkciók."),
        VULKAN_GPU("the chosen Vulkan driver does not support this GPU.", "выбранный драйвер Vulkan не поддерживает этот графический процессор.",
            "der gewählte Vulkan-Treiber unterstützt diese GPU nicht.", "wybrany sterownik Vulkan nie obsługuje tego układu graficznego.",
            "le pilote Vulkan sélectionné ne prend pas en charge ce GPU.",
            "il driver Vulkan selezionato non supporta questa GPU.",
            "el controlador Vulkan seleccionado no admite esta GPU.",
            "den valda Vulkan-drivrutinen stöder inte den här grafikprocessorn.",
            "valittu Vulkan-ajuri ei tue tätä grafiikkasuoritinta.",
            "het gekozen Vulkan-stuurprogramma ondersteunt deze GPU niet.",
            "den valgte Vulkan-driver understøtter ikke denne GPU.",
            "o driver Vulkan escolhido não oferece suporte a esta GPU.",
            "zvolený ovladač Vulkan nepodporuje tento grafický procesor.", "選択したVulkanドライバーはこのGPUに対応していません。",
            "선택한 Vulkan 드라이버가 이 GPU를 지원하지 않습니다.", "所选 Vulkan 驱动程序不支持此 GPU。", "選取的 Vulkan 驅動程式不支援此 GPU。",
            "ไดรเวอร์ Vulkan ที่เลือกไม่รองรับ GPU นี้", "den valgte Vulkan-driveren støtter ikke denne GPU-en.",
            "o controlador Vulkan selecionado não suporta este GPU.",
            "a kiválasztott Vulkan-illesztőprogram nem támogatja ezt a GPU-t."),
        VULKAN_DEVICE("the Vulkan driver refused to create a device for the game.", "драйвер Vulkan отказался создать устройство для игры.",
            "der Vulkan-Treiber konnte kein Grafikgerät für das Spiel erstellen.", "sterownik Vulkan odmówił utworzenia urządzenia graficznego dla gry.",
            "le pilote Vulkan a refusé de créer un périphérique pour le jeu.",
            "il driver Vulkan ha rifiutato di creare un dispositivo per il gioco.",
            "el controlador Vulkan se negó a crear un dispositivo para el juego.",
            "Vulkan-drivrutinen vägrade att skapa en enhet för spelet.",
            "Vulkan-ajuri kieltäytyi luomasta laitetta pelille.",
            "het Vulkan-stuurprogramma weigerde een apparaat voor de game aan te maken.",
            "Vulkan-driveren nægtede at oprette en enhed til spillet.",
            "o driver Vulkan se recusou a criar um dispositivo para o jogo.",
            "ovladač Vulkan odmítl vytvořit zařízení pro hru.", "Vulkanドライバーがゲーム用デバイスの作成を拒否しました。",
            "Vulkan 드라이버가 게임용 장치 생성을 거부했습니다.", "Vulkan 驱动程序拒绝为游戏创建设备。", "Vulkan 驅動程式拒絕為遊戲建立裝置。",
            "ไดรเวอร์ Vulkan ปฏิเสธการสร้างอุปกรณ์ให้เกม", "Vulkan-driveren nektet å opprette en enhet for spillet.",
            "o controlador Vulkan recusou-se a criar um dispositivo para o jogo.",
            "a Vulkan-illesztőprogram nem hozott létre eszközt a játékhoz."),
        VIDEO_MEMORY("there was not enough graphics memory.", "не хватило видеопамяти.",
            "es war nicht genug Grafikspeicher verfügbar.", "zabrakło pamięci graficznej.",
            "Il n'y avait pas assez de mémoire graphique.", "Non c'era abbastanza memoria grafica.",
            "No había suficiente memoria gráfica.", "Det fanns inte tillräckligt med grafikminne.",
            "Ei ollut tarpeeksi graafista muistia.", "Er was niet genoeg grafische geheugen.",
            "Der var ikke nok grafisk hukommelse.", "Não havia memória gráfica suficiente.",
            "Neměla dostatek grafické paměti.", "グラフィックメモリが不足していました", "그래픽 메모리가 충분하지 않았습니다.",
            "没有足够的图形内存.", "沒有足夠的圖形記憶體.", "มันไม่มีความจําจอพอ",
            "Det var ikke nok grafisk minne.", "Não havia memória gráfica suficiente.",
            "Nem volt elég grafikus memória."),
        DRIVER_OTHER("the graphics driver reported an error.", "видеодрайвер сообщил об ошибке.",
            "der Grafiktreiber hat einen Fehler gemeldet.", "sterownik graficzny zgłosił błąd.",
            "le pilote graphique a signalé une erreur.", "il driver grafico ha segnalato un errore.",
            "el controlador gráfico indicó un error.", "grafikdrivrutinen rapporterade ett fel.",
            "grafiikka-ajuri ilmoitti virheestä.", "het grafische stuurprogramma meldde een fout.",
            "grafikdriveren rapporterede en fejl.", "o driver gráfico relatou um erro.",
            "ovladač grafiky ohlásil chybu.", "グラフィックスドライバーからエラーが報告されました。", "그래픽 드라이버가 오류를 보고했습니다.",
            "图形驱动程序报告了错误。", "圖形驅動程式回報了錯誤。", "ไดรเวอร์กราฟิกรายงานข้อผิดพลาด",
            "grafikkdriveren rapporterte en feil.", "o controlador gráfico comunicou um erro.",
            "a grafikus illesztőprogram hibát jelzett."),

        REPORT("If it happens again, press “Copy report” and send the text to the port's developer.",
            "Если это повторится, нажмите «Скопировать отчёт» и отправьте текст разработчику порта.",
            "Wenn es wieder passiert, wähle „Bericht kopieren“ und sende den Text an den Entwickler der Portierung.",
            "Jeśli to się powtórzy, wybierz „Kopiuj raport” i wyślij tekst twórcy portu.",
            "Si le problème se reproduit, appuyez sur « Copier le rapport » et envoyez le texte au développeur du port.",
            "Se succede di nuovo, premi «Copia rapporto» e invia il testo allo sviluppatore del port.",
            "Si vuelve a ocurrir, pulsa «Copiar informe» y envía el texto al desarrollador del port.",
            "Om det händer igen trycker du på ”Kopiera rapport” och skickar texten till portningens utvecklare.",
            "Jos ongelma toistuu, valitse ”Kopioi raportti” ja lähetä teksti porttauksen kehittäjälle.",
            "Klik bij herhaling op ‘Rapport kopiëren’en stuur de tekst naar de ontwikkelaar van de port.",
            "Hvis det sker igen, skal du vælge »Kopiér rapport« og sende teksten til porteringens udvikler.",
            "Se acontecer novamente, toque em “Copiar relatório” e envie o texto ao desenvolvedor do port.",
            "Pokud se to stane znovu, zvolte „Kopírovat hlášení“ a odešlete text vývojáři portu.",
            "再発した場合は「レポートをコピー」を押し、コピーされたテキストを移植版の開発者に送ってください。", "문제가 다시 발생하면 ‘보고서 복사’를 눌러 포트 개발자에게 텍스트를 보내 주세요.",
            "如果问题再次出现，请点击“复制报告”，然后将文本发送给移植版的开发者。", "如果問題再次發生，請點選「複製報告」，再將文字傳送給移植版的開發者。",
            "หากเกิดขึ้นอีก ให้แตะ “คัดลอกรายงาน” แล้วส่งข้อความให้นักพัฒนาพอร์ต",
            "Hvis det skjer igjen, velger du «Kopier rapport» og sender teksten til utvikleren av porteringen.",
            "Se voltar a acontecer, toque em «Copiar relatório» e envie o texto ao programador da adaptação.",
            "Ha újra előfordul, válaszd a „Jelentés másolása” lehetőséget, és küldd el a szöveget a port fejlesztőjének."),
        REPORT_PLAIN("“Copy report” copies the details for the port's developer.",
            "Кнопка «Скопировать отчёт» копирует подробности для разработчика порта.",
            "„Bericht kopieren“ kopiert die Details für den Entwickler der Portierung.",
            "„Kopiuj raport” kopiuje szczegóły dla twórcy portu.",
            "« Copier le rapport » copie les détails à transmettre au développeur du port.",
            "«Copia rapporto» copia i dettagli da inviare allo sviluppatore del port.",
            "«Copiar informe» copia los detalles para el desarrollador del port.",
            "”Kopiera rapport” kopierar detaljerna till portningens utvecklare.",
            "”Kopioi raportti” kopioi tiedot porttauksen kehittäjälle.",
            "‘Rapport kopiëren’kopieert de details voor de ontwikkelaar van de port.",
            "»Kopiér rapport« kopierer oplysningerne til porteringens udvikler.",
            "“Copiar relatório” copia os detalhes para o desenvolvedor do port.",
            "„Kopírovat hlášení“ zkopíruje podrobnosti pro vývojáře portu.", "「レポートをコピー」で、移植版の開発者に送る詳細情報をコピーできます。",
            "‘보고서 복사’를 누르면 포트 개발자에게 보낼 세부 정보가 복사됩니다.", "点击“复制报告”可复制详细信息，以便发送给移植版的开发者。", "點選「複製報告」可複製詳細資訊，以便傳送給移植版的開發者。",
            "“คัดลอกรายงาน” จะคัดลอกรายละเอียดเพื่อส่งให้นักพัฒนาพอร์ต",
            "«Kopier rapport» kopierer opplysningene til utvikleren av porteringen.",
            "«Copiar relatório» copia os detalhes para o programador da adaptação.",
            "A „Jelentés másolása” a port fejlesztőjének szánt részleteket másolja."),
        MEMORY_ADVICE("Close other apps or restart the device, then lower the render scale or the texture quality in the game's options.",
            "Закройте другие приложения или перезагрузите устройство, затем уменьшите масштаб рендера или качество текстур в настройках игры.",
            "Schließe andere Apps oder starte das Gerät neu. Verringere danach in den Spieloptionen die Renderauflösung oder die Texturqualität.",
            "Zamknij inne aplikacje lub uruchom urządzenie ponownie, a potem zmniejsz skalę renderowania lub jakość tekstur w opcjach gry.",
            "Fermez d'autres applications ou redémarrez l'appareil, puis abaissez l'échelle de rendu ou la qualité de texture dans les options du jeu.",
            "Chiudere altre app o riavviare il dispositivo, quindi abbassare la scala di rendering o la qualità della texture nelle opzioni del gioco.",
            "Cierra otras aplicaciones o reinicie el dispositivo, luego baja la escala de renderización o la calidad de la textura en las opciones del juego.",
            "Stäng andra appar eller starta om enheten, sen sänk skalan eller texturkvaliteten i spelets alternativ.",
            "Sulje muut sovellukset tai käynnistä laite uudelleen, ja laske sitten pelin vaihtoehdoissa esitysasteen tai tekstuurin laatu.",
            "Sluit andere apps of start het apparaat opnieuw en verlaag de renderscale of de textuurkwaliteit in de game.",
            "Luk andre apps eller genstart enheden, og sænk derefter renderskalaen eller teksturkvaliteten i spilets muligheder.",
            "Feche outros aplicativos ou reinicie o dispositivo, depois abaixe a escala de renderização ou a qualidade da textura nas opções do jogo.",
            "Zavři další aplikace nebo restartuj zařízení, pak sníž měřítko zobrazení nebo kvalitu textury v možnostich hry.",
            "他のアプリを閉じるか デバイスを再起動する 後にゲームのオプションのレンダリングスケールやテクスチャの質を下げます",
            "다른 앱을 닫거나 장치를 다시 시작해서 게임의 옵션의 렌더 스케일이나 텍스처 품질을 낮추십시오.", "关闭其他应用或重启设备，然后在游戏选项中降低渲染比例或纹理质量。",
            "請關閉其他應用程式或重新啟動裝置，再到遊戲選項降低算繪比例或材質品質。",
            "ปิดแอปอื่นหรือรีสตาร์ตอุปกรณ์ แล้วลดสเกลการเรนเดอร์หรือคุณภาพพื้นผิวในตัวเลือกเกม",
            "Sluk andre apper eller starte enheten på nytt, og senk deretter renderskalaen eller teksturkvaliteten i spillets alternativer.",
            "Feche outras aplicações ou reinicie o dispositivo. Depois reduza a escala de renderização ou a qualidade das texturas nas opções do jogo.",
            "Zárja be más alkalmazásokat, vagy indítsa újra a készüléket, majd csökkentse a renderezés méretét vagy a játék minőségét."),
        ANR_ADVICE("On slow storage this can happen while the game loads. Keep the screen on and do not switch apps during loading.",
            "На медленной памяти так бывает во время загрузки. Не выключайте экран и не переключайтесь на другие приложения, пока игра загружается.",
            "Bei langsamem Speicher kann das beim Laden passieren. Lass den Bildschirm an und wechsle beim Laden nicht zu anderen Apps.",
            "Przy wolnym nośniku może się to zdarzyć podczas wczytywania. Zostaw ekran włączony i nie przełączaj aplikacji w trakcie wczytywania.",
            "Avec un stockage lent, cela peut se produire pendant le chargement du jeu. Laissez l’écran allumé et ne changez pas d’application pendant le chargement.",
            "Su un’unità di archiviazione lenta può accadere durante il caricamento del gioco. Lascia lo schermo acceso e non passare a un’altra app durante il caricamento.",
            "Con un almacenamiento lento, esto puede ocurrir al cargar el juego. Mantén la pantalla encendida y evita cambiar de aplicación durante la carga.",
            "Med långsam lagring kan detta hända när spelet laddas. Låt skärmen vara på och byt inte app under laddningen.",
            "Hidas tallennustila voi aiheuttaa tämän pelin latautuessa. Pidä näyttö päällä äläkä vaihda sovellusta latauksen aikana.",
            "Bij trage opslag kan dit gebeuren terwijl de game laadt. Houd het scherm aan en wissel tijdens het laden niet van app.",
            "På en enhed med langsom lagring kan det ske, mens spillet indlæses. Hold skærmen tændt, og skift ikke app under indlæsningen.",
            "Isso pode ocorrer durante o carregamento em um dispositivo com armazenamento lento. Mantenha a tela ligada e evite trocar de aplicativo enquanto o jogo carrega.",
            "U pomalého úložiště se to může stát při načítání hry. Nechte obrazovku zapnutou a při načítání nepřepínejte aplikace.",
            "ストレージが遅い場合はゲームの読み込み中に起こることがあります。読み込みが終わるまで画面をオンにしたまま、他のアプリに切り替えないでください。",
            "저장장치가 느리면 게임을 불러오는 중에 이 문제가 발생할 수 있습니다. 불러오기가 끝날 때까지 화면을 켜 두고 다른 앱으로 전환하지 마세요.",
            "存储速度较慢时，游戏加载期间可能会出现此问题。请在加载时保持屏幕开启，避免切换应用。", "儲存裝置速度較慢時，遊戲載入期間可能會發生此情況。載入時請讓螢幕保持開啟，並避免切換應用程式。",
            "หากพื้นที่จัดเก็บข้อมูลทำงานช้า ปัญหานี้อาจเกิดขึ้นขณะโหลดเกม เปิดหน้าจอไว้และอย่าสลับแอประหว่างโหลด",
            "Med treg lagring kan dette skje mens spillet lastes inn. Hold skjermen på, og unngå å bytte app under innlasting.",
            "Isto pode acontecer ao carregar o jogo a partir de armazenamento lento. Mantenha o ecrã ligado e evite mudar de aplicação durante o carregamento.",
            "Lassú tárhely esetén ez játékbetöltés közben fordulhat elő. Hagyd bekapcsolva a kijelzőt, és betöltés közben ne válts másik alkalmazásra."),
        RESOURCES_ADVICE("Keep the game open in the foreground while it loads.", "Не сворачивайте игру, пока она загружается.",
            "Lass das Spiel beim Laden im Vordergrund.", "Podczas wczytywania pozostaw grę na pierwszym planie.",
            "Gardez le jeu au premier plan pendant son chargement.",
            "Tieni il gioco in primo piano durante il caricamento.",
            "Mantén el juego abierto en primer plano durante la carga.",
            "Låt spelet vara öppet i förgrunden medan det laddas.", "Pidä peli etualalla latauksen ajan.",
            "Houd de game op de voorgrond terwijl deze laadt.",
            "Lad spillet være åbent i forgrunden, mens det indlæses.",
            "Mantenha o jogo aberto em primeiro plano enquanto ele carrega.",
            "Během načítání nechte hru otevřenou v popředí.", "読み込み中はゲームを前面で表示したままにしてください。",
            "게임을 불러오는 동안 게임 화면을 앞에 띄워 두세요.", "加载期间请让游戏保持在前台。", "載入期間請讓遊戲保持在前景。",
            "เปิดเกมไว้เบื้องหน้าระหว่างโหลด", "La spillet være åpent i forgrunnen mens det lastes inn.",
            "Mantenha o jogo aberto em primeiro plano durante o carregamento.", "Betöltés közben hagyd a játékot megnyitva az előtérben."),
        RENDERER_ADVICE("Choose another renderer in the list below.", "Выберите другой рендерер в списке ниже.",
            "Wähle einen anderen Renderer aus der Liste unten.", "Wybierz inny renderer z listy poniżej.",
            "Choisissez un autre moteur de rendu dans la liste ci-dessous.",
            "Scegli un altro motore di rendering dall’elenco qui sotto.",
            "Elige otro motor de renderizado en la lista de abajo.", "Välj en annan renderare i listan nedan.",
            "Valitse toinen renderöijä alla olevasta luettelosta.", "Kies een andere renderer uit de lijst hieronder.",
            "Vælg en anden renderingsmotor på listen nedenfor.", "Escolha outro renderizador na lista abaixo.",
            "Ze seznamu níže vyberte jiný způsob vykreslování.", "下の一覧から別のレンダラーを選んでください。", "아래 목록에서 다른 렌더러를 선택하세요.",
            "请在下方列表中选择另一款渲染器。", "請在下方清單中選取另一個算繪引擎。", "เลือกตัวเรนเดอร์อื่นในรายการด้านล่าง",
            "Velg en annen gjengiver i listen nedenfor.", "Escolha outro motor de renderização na lista abaixo.",
            "Válassz másik renderelőt az alábbi listából."),
        WINDOW_ADVICE("Try again: this can happen if the screen turned off or another app opened during the start.",
            "Попробуйте ещё раз: так бывает, если во время запуска выключился экран или открылось другое приложение.",
            "Versuch es erneut: Das kann passieren, wenn beim Start der Bildschirm ausgeht oder sich eine andere App öffnet.",
            "Spróbuj ponownie: może się tak zdarzyć, gdy podczas uruchamiania zgaśnie ekran lub otworzy się inna aplikacja.",
            "Essayez à nouveau: cela peut se produire si l'écran est éteint ou si une autre application est ouverte pendant le démarrage.",
            "Prova di nuovo: questo può accadere se lo schermo si spegne o se durante l'avvio viene aperta un'altra app.",
            "Intente de nuevo: esto puede ocurrir si la pantalla se apaga o se abre otra aplicación durante el inicio.",
            "Försök igen: detta kan hända om skärmen stängs av eller en annan app öppnas under start.",
            "Yritä uudestaan: tämä voi tapahtua, jos näytö on sammutettu tai toinen sovellus avataan käynnistyksen aikana.",
            "Probeer het nog eens: dit kan gebeuren als het scherm is uitgeschakeld of een andere app tijdens het starten wordt geopend.",
            "Prøv igen: Dette kan ske, hvis skærmen er slukket eller en anden app åbnes under start.",
            "Tente novamente: isso pode acontecer se a tela estiver desligada ou se outro aplicativo estiver aberto durante o início.",
            "Zkuste to znovu: může se to stát, pokud se při spuštění vypne obrazovka nebo se otevře jiná aplikace.",
            "もう一度お試しください。起動中に画面が消えたり、別のアプリが開いたりすると、この問題が起きることがあります。",
            "다시 시도하세요. 시작 중에 화면이 꺼지거나 다른 앱이 열리면 이런 문제가 발생할 수 있습니다.", "请重试。如果启动时屏幕熄灭或打开了其他应用，可能会发生此问题。",
            "請重試。如果啟動時螢幕熄滅或開啟了其他應用程式，可能會發生此問題。", "ลองใหม่อีกครั้ง ปัญหานี้อาจเกิดขึ้นหากหน้าจอปิดหรือมีแอปอื่นเปิดขึ้นระหว่างเริ่มเกม",
            "Prøv igjen: dette kan skje hvis skjermen er slått av eller en annen app åpnes under start.",
            "Tente novamente: isso pode acontecer se a tela estiver desligada ou se outro aplicativo estiver aberto durante o início.",
            "Próbáld újra. Ez akkor fordulhat elő, ha indítás közben kikapcsolt a kijelző vagy megnyílt egy másik alkalmazás."),
        LOST_ADVICE("Overheating, low memory or a driver bug can cause this.", "Причиной может быть перегрев, нехватка памяти или ошибка драйвера.",
            "Mögliche Ursachen sind Überhitzung, Speichermangel oder ein Treiberfehler.", "Przyczyną może być przegrzanie, brak pamięci lub błąd sterownika.",
            "Une surchauffe, un manque de mémoire ou un défaut du pilote peuvent provoquer ce problème.",
            "Il surriscaldamento, la memoria insufficiente o un errore del driver possono causare questo problema.",
            "El sobrecalentamiento, la falta de memoria o un error del controlador pueden causar este problema.",
            "Överhettning, minnesbrist eller ett drivrutinsfel kan orsaka detta.",
            "Tämän voivat aiheuttaa ylikuumeneminen, muistin loppuminen tai ajurivirhe.",
            "Oververhitting, onvoldoende geheugen of een fout in het stuurprogramma kan dit veroorzaken.",
            "Overophedning, hukommelsesmangel eller en driverfejl kan være årsagen.",
            "Superaquecimento, falta de memória ou um erro no driver podem causar isso.",
            "Příčinou může být přehřátí, nedostatek paměti nebo chyba ovladače.", "過熱、メモリ不足、ドライバーの不具合などが原因として考えられます。",
            "과열, 메모리 부족 또는 드라이버 오류가 원인일 수 있습니다.", "过热、内存不足或驱动程序错误都可能导致此问题。", "過熱、記憶體不足或驅動程式錯誤都可能導致此問題。",
            "ความร้อนสูง หน่วยความจำไม่พอ หรือข้อผิดพลาดของไดรเวอร์อาจทำให้เกิดปัญหานี้",
            "Overoppheting, for lite minne eller en driverfeil kan føre til dette.",
            "O sobreaquecimento, a falta de memória ou um erro no controlador podem causar este problema.",
            "Túlmelegedés, kevés szabad memória vagy illesztőprogram-hiba okozhatja ezt."),
        BUS_ADVICE("Check that the game files were not moved or deleted and that the storage is not full.",
            "Проверьте, что файлы игры не перемещены и не удалены, а память устройства не заполнена.",
            "Prüfe, ob alle Spieldateien noch am selben Ort sind und das Gerät noch freien Speicherplatz hat.",
            "Sprawdź, czy pliki gry są na swoim miejscu i czy na urządzeniu jest wolne miejsce.",
            "Vérifiez que les fichiers de jeu n'ont pas été déplacés ou supprimés et que le stockage n'est pas plein.",
            "Verificare che i file di gioco non siano stati spostati o cancellati e che la memoria non sia piena.",
            "Compruebe si los archivos del juego no se han movido o eliminado y si el almacenamiento no está lleno.",
            "Kontrollera att spelfilerna inte har flyttats eller raderats och att lagringen inte är full.",
            "Tarkista, ettei pelitiedostoja ole siirretty tai poistettu ja että tallennus ei ole täynnä.",
            "Controleer of de spelbestanden niet zijn verplaatst of verwijderd en of de opslagruimte niet vol is.",
            "Tjek, at spilfilerne ikke er flyttet eller slettet, og at lagringen ikke er fuld.",
            "Verifique se os arquivos do jogo não foram movidos ou excluídos e se o armazenamento não está cheio.",
            "Zkontrolujte, že soubory hry nebyly přemístěny nebo odstraněny a že úložiště není plná.",
            "ゲームファイルが移動または削除されていないか、ストレージに空きがあるか確認してください。", "게임 파일이 이동되거나 삭제되지 않았는지, 저장 공간이 충분한지 확인하세요.",
            "请检查游戏文件是否被移动或删除，以及存储空间是否充足。", "請檢查遊戲檔案是否遭到移動或刪除，以及儲存空間是否充足。",
            "ตรวจสอบว่าไฟล์เกมไม่ได้ถูกย้ายหรือลบ และมีพื้นที่จัดเก็บข้อมูลเพียงพอ",
            "Sjekk at spillfilene ikke ble flyttet eller slettet og at lagringen ikke er full.",
            "Verifique se os ficheiros do jogo continuam no mesmo local e se há espaço livre no armazenamento.",
            "Ellenőrizd, hogy a játékfájlok a helyükön vannak-e, és van-e szabad tárhely."),
        UNKNOWN_ADVICE("If it happens again, choose another renderer in the list below.", "Если это повторится, выберите другой рендерер в списке ниже.",
            "Wenn es wieder passiert, wähle einen anderen Renderer aus der Liste unten.",
            "Jeśli to się powtórzy, wybierz inny renderer z listy poniżej.",
            "Si le problème se reproduit, choisissez un autre moteur de rendu dans la liste ci-dessous.",
            "Se succede di nuovo, scegli un altro motore di rendering dall’elenco qui sotto.",
            "Si vuelve a ocurrir, elige otro motor de renderizado en la lista de abajo.",
            "Om det händer igen väljer du en annan renderare i listan nedan.",
            "Jos ongelma toistuu, valitse toinen renderöijä alla olevasta luettelosta.",
            "Kies bij herhaling een andere renderer uit de lijst hieronder.",
            "Hvis det sker igen, skal du vælge en anden renderingsmotor på listen nedenfor.",
            "Se acontecer novamente, escolha outro renderizador na lista abaixo.",
            "Pokud se to stane znovu, vyberte ze seznamu níže jiný způsob vykreslování.",
            "再発した場合は、下の一覧から別のレンダラーを選んでください。", "문제가 다시 발생하면 아래 목록에서 다른 렌더러를 선택하세요.", "如果问题再次出现，请在下方列表中选择另一款渲染器。",
            "如果問題再次發生，請在下方清單中選取另一個算繪引擎。", "หากเกิดขึ้นอีก ให้เลือกตัวเรนเดอร์อื่นในรายการด้านล่าง",
            "Hvis det skjer igjen, velger du en annen gjengiver i listen nedenfor.",
            "Se voltar a acontecer, escolha outro motor de renderização na lista abaixo.",
            "Ha újra előfordul, válassz másik renderelőt az alábbi listából."),

        ADVICE("What you can do:", "Что можно сделать:", "Was du tun kannst:", "Co możesz zrobić:",
            "Ce que vous pouvez faire:", "Cosa puoi fare:", "Lo que puedes hacer:",
            "Vad du kan göra:", "Mitä voit tehdä:", "Wat je kunt doen:",
            "Hvad du kan gøre:", "O que você pode fazer:", "Co můžete udělat:",
            "対処方法", "해결 방법", "可尝试的操作：",
            "可嘗試的操作：", "สิ่งที่ทำได้:", "Hva du kan gjøre:",
            "O que você pode fazer:", "Amit megpróbálhatsz:"),
        DETAILS("Technical details", "Технические подробности", "Technische Details", "Szczegóły techniczne",
            "Détails techniques", "Dettagli tecnici", "Detalles técnicos",
            "Tekniska uppgifter", "Tekniset tiedot", "Technische gegevens",
            "Tekniske oplysninger", "Detalhes técnicos", "Technické podrobnosti",
            "技術的な詳細", "기술 세부 사항", "技术细节",
            "技术细节", "รายละเอียดทางเทคนิค", "Tekniske detaljer",
            "Detalhes técnicos", "Technikai részletek"),
        COPY("Copy report", "Скопировать отчёт", "Bericht kopieren", "Kopiuj raport",
            "Copier le rapport", "Copia rapporto", "Copiar informe",
            "Kopiera rapport", "Kopioi raportti", "Rapport kopiëren",
            "Kopiér rapport", "Copiar relatório", "Kopírovat hlášení",
            "レポートをコピー", "보고서 복사", "复制报告",
            "複製報告", "คัดลอกรายงาน", "Kopier rapport",
            "Copiar relatório", "Jelentés másolása"),
        COPIED("Copied", "Скопировано", "Kopiert", "Skopiowano",
            "Copié", "Copiato", "Copiado",
            "Kopierat", "Kopioitu", "Gekopieerd",
            "Kopieret", "Copiado", "Zkopírováno",
            "コピーしました", "복사됨", "已复制",
            "已複製", "คัดลอกแล้ว", "Kopiert",
            "Copiado", "Másolva"),
        START("Start", "Запустить", "Starten", "Uruchom",
            "Démarrer", "Avvia", "Iniciar",
            "Starta", "Käynnistä", "Starten",
            "Start", "Iniciar", "Spustit",
            "起動", "시작", "启动",
            "啟動", "เริ่มเกม", "Start",
            "Iniciar", "Indítás"),
        LAST_LAUNCHER("Last launcher failure", "Последний сбой лаунчера", "Letzter Launcher-Fehler", "Ostatnia awaria programu uruchamiającego",
            "Dernière panne du lanceur", "Ultimo errore del programma di avvio", "Último fallo del iniciador",
            "Senaste felet i startprogrammet", "Käynnistimen viimeisin virhe",
            "Laatste fout in de launcher", "Seneste fejl i startprogrammet", "Última falha do inicializador",
            "Poslední chyba spouštěče", "前回のランチャーエラー", "최근 런처 오류",
            "上次启动器故障", "上次啟動器故障", "ข้อผิดพลาดล่าสุดของตัวเปิดเกม",
            "Siste feil i startprogrammet", "Última falha do iniciador", "Az indítóprogram legutóbbi hibája"),
        LAUNCHER_SHORT("error in the launcher", "ошибка лаунчера", "Fehler im Launcher", "błąd programu uruchamiającego",
            "erreur du lanceur", "errore nel programma di avvio", "error del iniciador",
            "fel i startprogrammet", "käynnistimen virhe", "fout in de launcher",
            "fejl i startprogrammet", "erro no inicializador", "chyba spouštěče",
            "ランチャーエラー", "런처 오류", "启动器错误",
            "啟動器錯誤", "ข้อผิดพลาดของตัวเปิดเกม", "feil i startprogrammet",
            "erro no iniciador", "hiba az indítóprogramban"),
        JAVA_SHORT("error in the port", "ошибка порта", "Fehler in der Portierung", "błąd portu",
            "erreur du port", "errore del port", "error del port",
            "fel i portningen", "porttausvirhe", "fout in de port",
            "fejl i porteringen", "erro no port", "chyba v portu",
            "移植版のエラー", "포트 오류", "移植版错误",
            "移植版錯誤", "ข้อผิดพลาดของพอร์ต", "feil i porteringen",
            "erro na adaptação", "hiba a portban"),
        NATIVE_SHORT("engine crash", "сбой движка", "Absturz der Spiel-Engine", "awaria silnika",
            "plantage du moteur", "arresto anomalo del motore", "fallo del motor",
            "spelmotorn kraschade", "pelimoottori kaatui", "game-engine gecrasht",
            "spilmotoren gik ned", "falha no motor do jogo", "pád herního enginu",
            "エンジンのクラッシュ", "엔진 비정상 종료", "引擎崩溃",
            "引擎當機", "เอนจินเกมขัดข้อง", "spillmotoren krasjet",
            "falha no motor do jogo", "a játékmotor összeomlott"),
        MEMORY_SHORT("not enough memory", "не хватило памяти", "zu wenig Arbeitsspeicher", "za mało pamięci",
            "pas assez de mémoire", "non abbastanza memoria", "No hay suficiente memoria.",
            "Inte tillräckligt med minne", "ei riittävästi muistia", "niet genoeg geheugen",
            "ikke nok hukommelse", "Não há memória suficiente", "nedostatečná paměť",
            "記憶力不足", "기억력이 부족하다", "没有足够的记忆",
            "記憶力不足", "ความจําไม่พอ", "ikke nok minne",
            "Não há memória suficiente", "Nincs elég memória."),
        ANR_SHORT("not responding", "игра не отвечала", "Spiel reagierte nicht", "gra nie odpowiadała",
            "ne répondait plus", "non rispondeva", "no respondía",
            "svarade inte", "ei vastannut", "reageerde niet",
            "svarede ikke", "não respondia", "hra nereagovala",
            "応答なし", "응답 없음", "无响应",
            "沒有回應", "ไม่ตอบสนอง", "svarte ikke",
            "não respondia", "nem válaszolt"),
        RESOURCES_SHORT("heavy load", "большая нагрузка", "hohe Auslastung", "duże obciążenie",
            "charge trop élevée", "carico eccessivo", "carga elevada",
            "hög belastning", "suuri kuormitus", "hoge belasting",
            "høj belastning", "carga excessiva", "vysoká zátěž",
            "高負荷", "높은 부하", "负载过高",
            "負載過高", "ภาระงานสูง", "høy belastning",
            "carga excessiva", "nagy terhelés"),
        UNEXPECTED_SHORT("reason unknown", "причина неизвестна", "Ursache unbekannt", "nieznana przyczyna",
            "raison inconnue", "ragione sconosciuta", "razón desconocida",
            "Anledningen okänd", "Syynä ei tiedetä", "reden onbekend",
            "grund ukendt", "Razão desconhecida", "důvod neznámý",
            "原因不明", "이유는 알려지지 않았습니다.", "原因未知",
            "原因未知", "เหตุผลไม่ทราบ", "grunn ukjent",
            "Razão desconhecida", "az ok nem ismert"),
        REFUSED_SHORT("could not start", "игра не запустилась", "Start fehlgeschlagen", "gra się nie uruchomiła",
            "n'a pas pu commencer", "non poteva iniziare", "no pudo comenzar",
            "kunde inte starta", "ei voinut aloittaa", "kon niet beginnen",
            "kunne ikke starte", "Não pôde começar", "nemohl začít",
            "起動できませんでした", "시작할 수 없었어요", "无法启动",
            "沒有開始", "ไม่สามารถเริ่ม", "kunne ikke starte",
            "Não pôde começar", "Nem lehetett elkezdeni."),
        STOPPED_SHORT("game stopped", "игра остановилась", "Spiel beendet", "gra została zatrzymana",
            "jeu arrêté", "Il gioco si è fermato", "el juego se detuvo",
            "Spelet stoppades", "pelaaminen pysähtyi", "spel gestopt",
            "spil stoppet", "jogo parou", "Hra se zastavila",
            "ゲーム停止", "게임 중단", "游戏停止",
            "遊戲停止", "เกมหยุด", "Spillet stoppet",
            "jogo parou", "A játék megállt"),
        RENDERER_SHORT("renderer did not start", "рендерер не запустился", "Renderer konnte nicht starten", "renderer się nie uruchomił",
            "le rendu n'a pas démarré", "il renderer non è stato avviato", "el renderizado no se inició",
            "Renderer inte startat", "ei käynnistetty", "de renderer is niet gestart",
            "renderer ikke startet", "o renderizado não foi iniciado", "renderer nezačal",
            "レンダラーを起動できなかった", "렌더러 시작 실패", "渲染器未能启动",
            "算繪引擎未能啟動", "ตัวเรนเดอร์ไม่เริ่มทำงาน", "Renderer ikke startet",
            "o motor de renderização não arrancou", "a renderer nem indult"),
        LOST_SHORT("graphics driver stopped responding", "видеодрайвер перестал отвечать", "Grafiktreiber reagierte nicht mehr", "sterownik graficzny przestał odpowiadać",
            "le pilote graphique a cessé de répondre", "il driver grafico ha smesso di rispondere",
            "el controlador gráfico dejó de responder", "grafikdrivrutinen slutade svara",
            "grafiikka-ajuri lakkasi vastaamasta", "het grafische stuurprogramma reageerde niet meer",
            "grafikdriveren holdt op med at svare", "o driver gráfico parou de responder",
            "ovladač grafiky přestal reagovat", "グラフィックスドライバーが応答しなくなりました", "그래픽 드라이버가 응답하지 않습니다",
            "图形驱动程序停止响应", "圖形驅動程式停止回應", "ไดรเวอร์กราฟิกหยุดตอบสนอง",
            "grafikkdriveren sluttet å svare", "o controlador gráfico deixou de responder",
            "a grafikus illesztőprogram nem válaszolt");

        private final String[] words;

        Text(String... words) { this.words = words; }

        String get(Context context, Object... args) {
            int column = Texts.column(context);
            String value = words[column < words.length ? column : 0];
            return args.length == 0 ? value : String.format(Locale.ROOT, value, args);
        }
    }
}
