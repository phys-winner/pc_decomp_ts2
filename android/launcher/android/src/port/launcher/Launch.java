package port.launcher;

import android.app.Activity;
import android.app.ActivityManager;
import android.content.ActivityNotFoundException;
import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.graphics.drawable.GradientDrawable;
import android.os.Build;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.system.ErrnoException;
import android.system.Os;
import android.view.Gravity;
import android.widget.FrameLayout;
import android.widget.TextView;
import java.io.File;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Properties;
import java.util.regex.Pattern;

/** The hand-over between the launcher and the game. The launcher records each start in
 *  files/launcher/launch-<distribution>.properties and starts the distribution's activity by name
 *  (the launcher's process never loads the game's classes, whose static blocks load its native
 *  library); the game's activity calls {@link #attach} first (paths, options and update in the
 *  PORT_* environment for native code), {@link #failed} when it refuses to start (files, access,
 *  preparation), {@link #firstFrame} once the game shows a picture, and {@link #exited} when the
 *  game ends. When the selected renderer fails the game calls {@link #rendererFailed} (or the native
 *  renderer_failure.h) instead of switching renderers: the launcher offers the next one of its list. A start
 *  that never reached its first frame without saying why tells the launcher the renderer may have failed. */
public final class Launch {
    public static final String EXTRA_DISTRIBUTION = "launcher.distribution", EXTRA_RENDERER = "renderer",
        EXTRA_SKIP_INTRO = "skipIntro", EXTRA_PLAY = "launcher.play";
    /** The choices an earlier launcher of the game may hand over (adopt). */
    private static final Pattern ADOPTABLE = Pattern.compile("(part|option|intro|renderer)\\.[a-z0-9_.]+|last");

    private Activity activity;
    private final Spec spec;
    private final Spec.Distribution distribution;
    private boolean reached;
    private static volatile boolean migrated;
    private static volatile String monitoredEdition;

    /** The distribution this process attached, or null before {@link #attach}. SessionLog reads it
     *  when the activity intent has no launcher.distribution extra. */
    public static String currentEdition() { return monitoredEdition; }

    /** A verified edition boundary and the single installation part which owns it. */
    public static final class GameDataTarget {
        public final String distribution, partId, relative;
        public final File part, folder;
        GameDataTarget(String distribution, String partId, File part, String relative, File folder) {
            this.distribution = distribution; this.partId = partId; this.part = part;
            this.relative = relative; this.folder = folder;
        }
    }

    public static List<File> gameDataFolders(Context context) {
        return Install.gameDataRoots(context, Spec.get(context));
    }

    public static List<GameDataTarget> gameDataFolders(Context context, List<File> candidates) {
        return Install.verifiedGameData(context, Spec.get(context), candidates);
    }

    public static boolean markGameData(Context context, GameDataTarget target) {
        return Install.revalidateGameData(context, Spec.get(context), target);
    }
    /** SystemClock.elapsedRealtime of this process's first presented frame (firstFrame); 0: none yet. */
    private static volatile long presentedAt;

    private Launch(Activity activity, Spec spec, Spec.Distribution distribution) {
        this.activity = activity;
        this.spec = spec;
        this.distribution = distribution;
    }

    /* ----------------------------------------------------------- the game */

    /** For the game's activity, before it starts native code. */
    public static Launch attach(Activity activity) {
        Spec spec = Spec.get(activity);
        migrate(activity, PortHooks.of(activity));
        Spec.Distribution d = distributionOf(activity, spec);
        Launch launch = new Launch(activity, spec, d);
        monitor(activity.getApplicationContext(), d, launch.renderer());
        launch.environment();
        return launch;
    }

    /** The distribution the launcher started this activity for; started by a tool (am start) or by the
     *  game's own restart: the distribution of this activity's class. */
    private static Spec.Distribution distributionOf(Activity activity, Spec spec) {
        String id = activity.getIntent() != null ? activity.getIntent().getStringExtra(EXTRA_DISTRIBUTION) : null;
        Spec.Distribution d = id != null ? spec.distribution(id) : null;
        if (d == null) {
            for (Spec.Distribution each : spec.distributions)
                if (each.activity.equals(activity.getClass().getName()) || taskActivity(each).equals(activity.getClass().getName())) { d = each; break; }
        }
        return d != null ? d : spec.distributions.get(0);
    }

    private static synchronized void monitor(Context context, Spec.Distribution distribution, String renderer) {
        String edition = distribution.id;
        File dir = State.folder(context);
        String pid = Integer.toString(android.os.Process.myPid());
        String build = build(context);
        Properties record = State.read(context, State.launch(edition));
        if (!build.equals(record.getProperty("build")) || !pid.equals(record.getProperty("pid", pid)))
            recordStart(dir, edition, build, renderer);
        boolean first = monitoredEdition == null;
        monitoredEdition = edition;
        if (first) {
            Thread.UncaughtExceptionHandler previous = Thread.getDefaultUncaughtExceptionHandler();
            Thread.setDefaultUncaughtExceptionHandler((thread, error) -> {
                try {
                    Failure.recordGameCrash(context, monitoredEdition, error, presentedAt != 0);
                } finally {
                    if (previous != null) previous.uncaughtException(thread, error);
                }
            });
        }
        String process = process(context, distribution);
        State.update(dir, State.launch(edition), values -> {
            values.setProperty("pid", pid);
            if (process != null) values.setProperty("process", process);
        });
    }

    public void recordRenderer(String renderer) {
        State.put(activity, State.launch(distribution.id), "renderer", renderer);
        set("PORT_RENDERER", renderer);
    }

    public String distribution() { return distribution.id; }

    public String archiveProblem() {
        return archiveUnavailable ? Texts.t(activity, Texts.ARCHIVE_UNAVAILABLE) : null;
    }

    /** Shown immediately, including when a full disk prevents durable outcome recording. */
    public static void backupNotice(Context context, NeighborhoodBackup backup) {
        String status = backup.lastOutcome().getProperty("status", "");
        final int text = "low-space".equals(status) ? Texts.BACKUP_LOW_SPACE
            : "partial".equals(status) ? Texts.BACKUP_PARTIAL
            : "held".equals(status) ? Texts.BACKUP_HELD
            : "failed".equals(status) ? Texts.BACKUP_FAILED : -1;
        if (text < 0) return;
        new Handler(Looper.getMainLooper()).post(() -> android.widget.Toast.makeText(context,
            text == Texts.BACKUP_FAILED ? Texts.fmt(context, text, Texts.t(context, Texts.BACKUP_FAILED_REASON)) : Texts.t(context, text),
            android.widget.Toast.LENGTH_LONG).show());
    }

    /** The launcher's language tag for the game's own messages. */
    public String language() { return language(activity); }

    public static String language(Context context) { return Texts.language(context); }

    /** The language the player picked in the launcher as a BCP 47 tag, or null when the launcher follows
     *  the system. A port whose game text has one fixed language can show its in-game words in that language
     *  unless the player picked another one. */
    public String chosenLanguage() {
        String chosen = State.read(activity, State.CHOICES).getProperty("language", "");
        return chosen.isEmpty() ? null : chosen;
    }

    /** A configured edition limit is visible both in the list and at an explicit activity handoff. */
    public static String rendererProblem(Context context, String edition, String renderer) {
        Spec spec = Spec.get(context); Spec.Distribution d = spec.distribution(edition);
        return d == null ? null : Renderers.editionProblem(context, spec, d, renderer);
    }

    private boolean rendererResolved;
    private String resolvedRenderer;
    /** A launch freezes its renderer. Direct activity starts read the same global choice. */
    public String renderer() {
        if (rendererResolved) return resolvedRenderer;
        rendererResolved = true;
        String override = activity.getIntent().getStringExtra(EXTRA_RENDERER);
        if (override != null || !spec.sharedEditionSettings) return resolvedRenderer = override;
        String chosen = Renderers.explicitChoice(activity, spec, distribution, PortHooks.of(activity));
        return resolvedRenderer = Renderers.effective(spec.defaultMode,
            Renderers.evaluate(activity, spec, distribution, Gpu.get(activity), false, false, true),
            chosen == null ? spec.defaultMode : chosen, chosen != null);
    }

    private List<String> availableLanguages;
    private String gameLanguage(String requested) {
        if (availableLanguages == null) availableLanguages = DbpfLanguages.available(activity, spec, distribution);
        return EditionChoices.language(DbpfLanguages.resolveSystem(requested), availableLanguages);
    }
    /** Same data-fallback notice as the launcher, without changing shared language intent. */
    public String gameLanguageNotice() {
        for(Spec.Option option:spec.options(distribution.id))if(EditionChoices.LANGUAGE.equals(EditionChoices.optionKey(option))){
            String requested=DbpfLanguages.resolveSystem(option(activity,option)),used=gameLanguage(requested);
            if(availableLanguages.isEmpty())return Texts.t(activity,Texts.GAME_LANGUAGE_UNCHECKED);
            if(requested.equals(used))return null;
            int a=option.choices.indexOf(requested),b=option.choices.indexOf(used);
            return Texts.fmt(activity,Texts.GAME_LANGUAGE_FALLBACK,Texts.of(activity,distribution.title),
                a<0?requested:Texts.of(activity,option.choiceTitles.get(a)),b<0?used:Texts.of(activity,option.choiceTitles.get(b)));
        }return null;
    }

    public boolean mightNeedTextureConversion() {
        Spec.Mode mode = spec.mode(renderer() != null ? renderer() : spec.defaultMode);
        return mode != null && distribution.readsCache(mode) && Boolean.FALSE.equals(
              TextureFormats.supports(textureCaps(activity, mode, Gpu.get(activity)), spec.formats(distribution)));
    }

    /** Intent-only QA override, never saved: only debuggable APKs or a "-dev" versionName honour it. */
    public static boolean qaNoBc(Context context) {
        if (!(context instanceof Activity) || !qaBuild(context)) return false;
        Intent intent = ((Activity)context).getIntent();
        return intent != null && intent.getBooleanExtra("qa_no_bc", false);
    }

    /** Optional intent-only QA profile for every edition; never persisted, so a QA start from the
     *  launcher cannot write the player's own saves. */
    public static void forwardQaProfile(Context context, Intent target) {
        if (!(context instanceof Activity) || !qaBuild(context)) return;
        Intent source = ((Activity)context).getIntent();
        String requested = source == null ? null : source.getStringExtra("userdata");
        if (requested != null && requested.matches("userdata-qa-[A-Za-z0-9_-]{1,64}")) target.putExtra("userdata", requested);
    }

    private static boolean qaBuild(Context context) {
        if ((context.getApplicationInfo().flags & android.content.pm.ApplicationInfo.FLAG_DEBUGGABLE) != 0) return true;
        try {
            String version = context.getPackageManager().getPackageInfo(context.getPackageName(), 0).versionName;
            return version != null && version.contains("-dev");
        } catch (android.content.pm.PackageManager.NameNotFoundException missing) {
            return false;
        }
    }

    static Long textureCaps(Context context, Spec.Mode mode, Gpu gpu) {
        if (mode == null) return null;
        Long caps = mode.vulkanKind() ? TextureFormats.vulkan(Probe.report(context), mode.driverKey())
            : gpu == null ? null : gpu.formats;
        // BC1 through BC7 occupy bits 0..15. Preserve ETC2/ASTC and an unknown report.
        return caps == null || !qaNoBc(context) ? caps : Long.valueOf(caps & ~0xffffL);
    }

    /** A part's folder (the game reads it by path). */
    public File folder(String part) {
        Spec.Part p = distribution.part(part);
        return p == null ? null : Install.folder(activity, spec, distribution, p);
    }

    /** Stored entries are virtual files; compressed entries must still exist in the sidecar.
     * Read the small index once on the preparation worker, never scan the data tree. */
    public java.util.Map<String,Long> mountedGameFiles(String part) throws java.io.IOException {
        Spec.Part p = distribution.part(part);
        if (p == null || Install.mount(activity, distribution, p).isEmpty()) return null;
        return StoredArchive.files(Install.archiveIndex(activity, distribution, p));
    }

    /** A distribution's configured folder, also available to installation checks in game hooks. */
    public static File folder(Context context, String distribution, String part) {
        Spec spec = Spec.get(context);
        Spec.Distribution d = spec.distribution(distribution);
        Spec.Part p = d != null ? d.part(part) : null;
        return p == null ? null : Install.folder(context, spec, d, p);
    }

    /** An option of port.json as the player set it, else its default. */
    public String option(String key) {
        String value = option(activity, key);
        Spec.Option option = spec.option(key);
        if (option != null && EditionChoices.LANGUAGE.equals(EditionChoices.optionKey(option)))
            return gameLanguage(value);
        return value;
    }

    public static String option(Context context, String key) {
        Spec spec = Spec.get(context);
        for (Spec.Option o : spec.options) if (o.key.equals(key)) return option(context, o);
        return null;
    }

    static String option(Context context, Spec.Option option) {
        if (option.arm64Only && !android.os.Process.is64Bit()) return "0";
        String saved = State.get(context, State.CHOICES, EditionChoices.optionKey(option), null);
        if (saved != null) return saved;
        if (!option.defaultOffGpu.isEmpty()) {
            String renderer = Gpu.get(context).renderer;
            if (gpuDefaultOff(option, renderer, renderer.isEmpty() ? Probe.report(context) : null)) return "0";
        }
        if (option.defaultMinRamGiB <= 0) return option.value;
        ActivityManager manager = (ActivityManager)context.getSystemService(Context.ACTIVITY_SERVICE);
        ActivityManager.MemoryInfo memory = new ActivityManager.MemoryInfo();
        if (manager != null) manager.getMemoryInfo(memory);
        return memoryDefault(option, memory.totalMem);
    }

    // Use the physical GPU for both renderers, including app-local Vulkan drivers.
    // Match a whole model token (a driver may append a core count).
    static boolean gpuDefaultOff(Spec.Option option, String renderer, Map<String, String> report) {
        if (renderer.isEmpty() && report != null) renderer = report.getOrDefault("stock.device", "");
        String name = renderer.trim();
        for (String model : option.defaultOffGpu)
            if (name.regionMatches(true, 0, model, 0, model.length()) &&
                    (name.length() == model.length() || Character.isWhitespace(name.charAt(model.length())))) return true;
        return false;
    }

    static String memoryDefault(Spec.Option option, long totalMem) {
        return totalMem >= option.defaultMinRamGiB * (1L << 30) ? "1" : "0";
    }

    public boolean skipIntro() {
        return "1".equals(State.get(activity, State.CHOICES, EditionChoices.introKey(spec, distribution), distribution.introDefault ? "1" : "0"));
    }

    private boolean archiveUnavailable;

    /** PORT_* variables for the game's native code (native/port_env.h): no JNI names involved. */
    private void environment() {
        set("S2_QA_NO_BC", qaNoBc(activity) ? "1" : "0");
        set("PORT_CRASH_JOURNAL", crashFile(State.folder(activity), distribution.id).getAbsolutePath());
        /* native/replacements/renderer_failure.h writes the failed renderer's record here (RendererFailure). */
        set("PORT_RENDERER_FAILURE", RendererFailure.file(State.folder(activity), distribution.id).getAbsolutePath());
        set("PORT_NATIVE_LIBRARY_DIR", activity.getApplicationInfo().nativeLibraryDir);
        set("PORT_CACHE_DIR", activity.getCacheDir().getAbsolutePath());
        set("PORT_DISTRIBUTION", distribution.id);
        set("PORT_VERSION_NAME", Updates.installedName(activity));
        set("PORT_VERSION_CODE", Long.toString(Updates.installedCode(activity)));
        set("PORT_LANGUAGE", Texts.language(activity));
        String mode = renderer();
        if (mode != null) set("PORT_RENDERER", mode);
        if (distribution.intro) set("PORT_SKIP_INTRO", skipIntro() ? "1" : "0");
        for (Spec.Part p : distribution.parts) {
            File folder = Install.folder(activity, spec, distribution, p);
            set("PORT_PART_" + p.id.toUpperCase(Locale.ROOT), folder.getAbsolutePath());
            String mount = Install.mount(activity, distribution, p);
            String id = p.id.toUpperCase(Locale.ROOT);
            set("PORT_MOUNT_" + id, "");
            set("PORT_MOUNT_FD_" + id, "");
            if (!mount.isEmpty()) {
                /* The archive's descriptor, opened here and left open for the process: the game's file
                   layer (native/zipmount.c) reads it in place, whatever provider the archive came from. */
                File index = Install.archiveIndex(activity, distribution, p);
                try (android.os.ParcelFileDescriptor fd = Install.openArchive(activity, mount)) {
                    if (!index.isFile() || !Storage.seekable(fd)) {
                        archiveUnavailable = true;
                        continue;
                    }
                    set("PORT_MOUNT_" + id, index.getAbsolutePath());
                    set("PORT_MOUNT_FD_" + id, Integer.toString(fd.detachFd()));
                } catch (java.io.IOException | RuntimeException e) {
                    archiveUnavailable = true;
                    android.util.Log.w("Launcher", "archive " + mount + ": " + e);
                }
            }
        }
        for (Spec.Option o : spec.options(distribution.id))
            set("PORT_OPTION_" + o.key.toUpperCase(Locale.ROOT), option(o.key));
        if (spec.separateTextureCache) {
            File game = folder(distribution.parts.get(0).id);
            set("PORT_TEXTURE_CACHE_ROOT", Install.textureCacheRoot(activity, spec, distribution, game).getAbsolutePath());
        }
        /* Empty for the port's own Turnip driver: an earlier start's choice must not linger. */
        File turnip = VulkanDriver.TURNIP.chosen(activity);
        set("PORT_TURNIP_DRIVER", turnip != null ? turnip.getAbsolutePath() : "");
        File panvk = VulkanDriver.PANVK.chosen(activity);
        set("PORT_PANVK_DRIVER", panvk != null ? panvk.getAbsolutePath() : "");
        Updates.Info update = Updates.available(activity);
        if (update != null) {
            set("PORT_UPDATE_VERSION", update.versionName);
            set("PORT_UPDATE_PAGE", update.page);
        }
    }

    private static void set(String name, String value) {
        try {
            Os.setenv(name, value != null ? value : "", true);
        } catch (ErrnoException e) {
            android.util.Log.w("Launcher", "setenv " + name + ": " + e);
        }
    }

    private List<Integer> storiesDescriptors;
    private String storiesEpoch;
    private Map<String, String> storiesParts;
    private boolean storiesReleased;
    private java.io.RandomAccessFile storiesOwnerFile;
    private java.nio.channels.FileLock storiesOwnerLock;
    private static volatile Launch storiesLive;

    /** Stories only: called on the request worker, opening each mounted archive exactly once. */
    public static Launch attachStories(Activity activity) {
        Spec spec = Spec.get(activity);
        migrate(activity, PortHooks.of(activity));
        Spec.Distribution d = distributionOf(activity, spec);
        if (!Install.stories(d.id)) throw new IllegalArgumentException("Not a Stories edition");
        Launch launch = new Launch(activity, spec, d);
        monitor(activity.getApplicationContext(), d, launch.renderer());
        launch.storiesDescriptors = new ArrayList<>();
        launch.storiesParts = new java.util.HashMap<>();
        launch.storiesEpoch = State.get(activity, "stories-pending", "epoch", "");
        try { launch.storiesEnvironment(); return launch; }
        catch (RuntimeException | Error error) { launch.releaseStories(); throw error; }
    }

    private int keepStoriesDescriptor(int descriptor) { storiesDescriptors.add(descriptor); return descriptor; }
    public void transferStories(Activity owner) { activity = owner; }
    public static String storiesRequestEpoch(Context context) { return State.get(context, "stories-pending", "epoch", ""); }
    public void bindStoriesRequest(String epoch) { storiesEpoch = epoch; }

    /** The kernel releases this lock on process death; a cached entry process never holds it. */
    public synchronized void claimStoriesOwner() throws java.io.IOException {
        // Use the existing choices lock, matching launcher switch/import invalidation.
        synchronized (State.class) {
            try (java.io.RandomAccessFile choices = new java.io.RandomAccessFile(new File(State.folder(activity), State.CHOICES + ".lock"), "rw");
                 java.nio.channels.FileLock guard = choices.getChannel().lock()) {
                String problem = storiesProblem(State.read(activity, "stories-pending"));
                if (problem != null) throw new java.io.IOException(problem);
                synchronized (Launch.class) {
                    try (java.io.RandomAccessFile probe = new java.io.RandomAccessFile(new File(State.folder(activity), "stories-" + distribution.id + ".probe"), "rw");
                         java.nio.channels.FileLock serial = probe.getChannel().lock()) {
                        storiesOwnerFile = new java.io.RandomAccessFile(new File(State.folder(activity), "stories-" + distribution.id + ".owner"), "rw");
                        for (int attempt = 0; attempt < 20; ++attempt) {
                            try { storiesOwnerLock = storiesOwnerFile.getChannel().tryLock(); }
                            catch (java.nio.channels.OverlappingFileLockException transientProbe) { storiesOwnerLock = null; }
                            if (storiesOwnerLock != null) { storiesLive = this; return; }
                            try { Thread.sleep(10); }
                            catch (InterruptedException stopped) { Thread.currentThread().interrupt(); throw new java.io.IOException("Stories claim cancelled", stopped); }
                        }
                        throw new java.io.IOException("Stories already has a live native owner");
                    }
                }
            } catch (java.io.IOException error) { releaseStories(); throw error; }
        }
    }

    public static boolean storiesOwnerAlive(Context context, String edition) {
        synchronized (Launch.class) {
            Launch local = storiesLive;
            if (local != null && edition.equals(local.distribution.id) && local.storiesOwnerLock != null && local.storiesOwnerLock.isValid()) return true;
            File path = new File(State.folder(context), "stories-" + edition + ".owner");
            if (!path.isFile()) return false;
            // Probes serialize across launcher/process threads and never masquerade as an owner.
            try (java.io.RandomAccessFile probe = new java.io.RandomAccessFile(new File(State.folder(context), "stories-" + edition + ".probe"), "rw");
                 java.nio.channels.FileLock serial = probe.getChannel().lock();
                 java.io.RandomAccessFile file = new java.io.RandomAccessFile(path, "rw")) {
                try (java.nio.channels.FileLock lock = file.getChannel().tryLock()) { return lock == null; }
                catch (java.nio.channels.OverlappingFileLockException liveHere) { return true; }
            } catch (java.io.IOException | RuntimeException unavailable) { return false; }
        }
    }

    /** Refusal/cancel/exit release the mounted ZIP and the live-owner capability exactly once. */
    public synchronized void releaseStories() {
        storiesReleased = true;
        if (storiesLive == this) storiesLive = null;
        if (storiesOwnerLock != null) try { storiesOwnerLock.close(); } catch (java.io.IOException ignored) { }
        storiesOwnerLock = null;
        if (storiesOwnerFile != null) try { storiesOwnerFile.close(); } catch (java.io.IOException ignored) { }
        storiesOwnerFile = null;
        if (storiesDescriptors == null) return;
        for (int descriptor : storiesDescriptors) {
            try { android.os.ParcelFileDescriptor.adoptFd(descriptor).close(); } catch (java.io.IOException ignored) { }
        }
        storiesDescriptors.clear();
    }

    static boolean storiesAvailable(Context context) {
        Spec spec = Spec.get(context);
        return spec.distribution("petstories") != null || spec.distribution("lifestories") != null;
    }

    /** Existing choice-file lock serializes invalidation with the final native claim. */
    static boolean invalidateStoriesPreparations(Context context, String starting, boolean mutating) {
        if (!storiesAvailable(context)) return true;
        synchronized (State.class) {
            try (java.io.RandomAccessFile choices = new java.io.RandomAccessFile(new File(State.folder(context), State.CHOICES + ".lock"), "rw");
                 java.nio.channels.FileLock guard = choices.getChannel().lock()) {
                if ("1".equals(State.get(context, "stories-pending", "workPending", ""))) return false;
                for (String id : new String[]{"petstories", "lifestories"}) if (storiesOwnerAlive(context, id)) return false;
                if (!State.put(context, "stories-pending", "epoch", java.util.UUID.randomUUID().toString())) return false;
                if (mutating && !State.put(context, "stories-pending", "workPending", "1")) return false;
                return starting == null || State.put(context, "stories-pending", "starting", starting + "\t" + System.currentTimeMillis());
            } catch (java.io.IOException error) { return false; }
        }
    }

    static void finishStoriesWork(Context context) {
        if (!storiesAvailable(context) || !"1".equals(State.get(context, "stories-pending", "workPending", ""))) return;
        synchronized (State.class) {
            try (java.io.RandomAccessFile choices = new java.io.RandomAccessFile(new File(State.folder(context), State.CHOICES + ".lock"), "rw");
                 java.nio.channels.FileLock guard = choices.getChannel().lock()) {
                if (Work.busy()) return;
                if (State.put(context, "stories-pending", "epoch", java.util.UUID.randomUUID().toString()))
                    State.put(context, "stories-pending", "workPending", null);
            } catch (java.io.IOException error) { Work.warn("Stories pending work needs retry", error); }
        }
    }

    private String storiesPartIdentity(Spec.Part part) throws java.io.IOException {
        String mount = Install.mount(activity, distribution, part);
        String identity = Install.folder(activity, spec, distribution, part).getCanonicalPath() + "\n" + mount;
        if (mount.isEmpty()) return identity;
        File index = Install.archiveIndex(activity, distribution, part);
        java.nio.file.attribute.BasicFileAttributes info = java.nio.file.Files.readAttributes(index.toPath(),
                java.nio.file.attribute.BasicFileAttributes.class, java.nio.file.LinkOption.NOFOLLOW_LINKS);
        if (!info.isRegularFile()) throw new java.io.IOException("Mounted Stories index is unavailable");
        return identity + "\n" + index.getCanonicalPath() + ":" + info.fileKey() + ":" + info.size() + ":" + info.lastModifiedTime();
    }

    private String storiesProblem(Properties choices) {
        if (storiesReleased || !storiesEpoch.equals(choices.getProperty("epoch", ""))) return "Stories request was invalidated; launch again.";
        if ("1".equals(choices.getProperty("workPending"))) return "Finish the launcher file operation before starting Stories.";
        String[] starting = choices.getProperty("starting", "").split("\t", -1);
        if (starting.length == 2 && !distribution.id.equals(starting[0])) try {
            long age = System.currentTimeMillis() - Long.parseLong(starting[1]);
            if (age >= 0 && age < 5000) return "Another game is starting.";
        } catch (NumberFormatException ignored) { }
        for (Spec.Distribution other : spec.distributions) {
            if (other.id.equals(distribution.id)) continue;
            boolean live = "petstories".equals(other.id) || "lifestories".equals(other.id)
                    ? storiesOwnerAlive(activity, other.id) : processRunning(activity, other);
            if (live) return "Another game is running.";
        }
        for (Spec.Part part : distribution.parts) try {
            if (!storiesPartIdentity(part).equals(storiesParts.get(part.id))) return "Mounted Stories data changed; launch again.";
            if (Install.mount(activity, distribution, part).isEmpty()
                    && !Install.storiesReplacement(Install.folder(activity, spec, distribution, part), distribution.id)) return "Stories game data is incomplete.";
        } catch (java.io.IOException error) { return "Mounted Stories data is unavailable."; }
        return archiveProblem();
    }

    public String storiesHandoffProblem() { return storiesProblem(State.read(activity, "stories-pending")); }

    private void storiesEnvironment() {
        set("S2_QA_NO_BC", qaNoBc(activity) ? "1" : "0");
        set("PORT_CRASH_JOURNAL", crashFile(State.folder(activity), distribution.id).getAbsolutePath());
        /* native/replacements/renderer_failure.h writes the failed renderer's record here (RendererFailure). */
        set("PORT_RENDERER_FAILURE", RendererFailure.file(State.folder(activity), distribution.id).getAbsolutePath());
        set("PORT_NATIVE_LIBRARY_DIR", activity.getApplicationInfo().nativeLibraryDir);
        set("PORT_CACHE_DIR", activity.getCacheDir().getAbsolutePath());
        set("PORT_DISTRIBUTION", distribution.id);
        set("PORT_VERSION_NAME", Updates.installedName(activity));
        set("PORT_VERSION_CODE", Long.toString(Updates.installedCode(activity)));
        set("PORT_LANGUAGE", Texts.language(activity));
        String mode = renderer();
        if (mode != null) set("PORT_RENDERER", mode);
        if (distribution.intro) set("PORT_SKIP_INTRO", skipIntro() ? "1" : "0");
        for (Spec.Part p : distribution.parts) {
            try { storiesParts.put(p.id, storiesPartIdentity(p)); }
            catch (java.io.IOException error) { archiveUnavailable = true; continue; }
            File folder = Install.folder(activity, spec, distribution, p);
            set("PORT_PART_" + p.id.toUpperCase(Locale.ROOT), folder.getAbsolutePath());
            String mount = Install.mount(activity, distribution, p);
            String id = p.id.toUpperCase(Locale.ROOT);
            set("PORT_MOUNT_" + id, "");
            set("PORT_MOUNT_FD_" + id, "");
            if (!mount.isEmpty()) {
                /* The archive's descriptor, opened here and left open for the process: the game's file
                   layer (native/zipmount.c) reads it in place, whatever provider the archive came from. */
                File index = Install.archiveIndex(activity, distribution, p);
                try (android.os.ParcelFileDescriptor fd = Install.openArchive(activity, mount)) {
                    if (!index.isFile() || !Storage.seekable(fd)) {
                        archiveUnavailable = true;
                        continue;
                    }
                    set("PORT_MOUNT_" + id, index.getAbsolutePath());
                    set("PORT_MOUNT_FD_" + id, Integer.toString(keepStoriesDescriptor(fd.detachFd())));
                } catch (java.io.IOException | RuntimeException e) {
                    archiveUnavailable = true;
                    android.util.Log.w("Launcher", "archive " + mount + ": " + e);
                }
            }
        }
        for (Spec.Option o : spec.options(distribution.id))
            set("PORT_OPTION_" + o.key.toUpperCase(Locale.ROOT), option(o.key));
        if (spec.separateTextureCache) {
            File game = folder(distribution.parts.get(0).id);
            set("PORT_TEXTURE_CACHE_ROOT", Install.textureCacheRoot(activity, spec, distribution, game).getAbsolutePath());
        }
        /* Empty for the port's own Turnip driver: an earlier start's choice must not linger. */
        File turnip = VulkanDriver.TURNIP.chosen(activity);
        set("PORT_TURNIP_DRIVER", turnip != null ? turnip.getAbsolutePath() : "");
        File panvk = VulkanDriver.PANVK.chosen(activity);
        set("PORT_PANVK_DRIVER", panvk != null ? panvk.getAbsolutePath() : "");
        Updates.Info update = Updates.available(activity);
        if (update != null) {
            set("PORT_UPDATE_VERSION", update.versionName);
            set("PORT_UPDATE_PAGE", update.page);
        }
    }

    /** The game shows its first picture: this build and renderer start here. Shows the update
     *  notice over the game once per version. */
    public void firstFrame(FrameLayout root) {
        if (reached) return;
        reached = true;
        if (presentedAt == 0) presentedAt = SystemClock.elapsedRealtime();
        String now = Long.toString(System.currentTimeMillis());
        State.update(activity, State.launch(distribution.id), values -> {
            values.setProperty("reached", "1");
            /* When: a GPU device loss within renderers.failureWindowSeconds still counts as the renderer's failure. */
            if (!values.containsKey("reachedTime")) values.setProperty("reachedTime", now);
        });
        Updates.Info update = Updates.available(activity);
        if (update == null || root == null) return;
        String shown = State.get(activity, State.UPDATE, "noticed", "");
        if (shown.equals(Long.toString(update.versionCode))) return;
        State.put(activity, State.UPDATE, "noticed", Long.toString(update.versionCode));
        banner(root, Texts.fmt(activity, Texts.UPDATE_BANNER, update.versionName));
    }

    private void banner(FrameLayout root, String text) {
        float density = activity.getResources().getDisplayMetrics().density;
        TextView view = new TextView(activity);
        view.setText(text);
        view.setTextColor(0xFFFFFFFF);
        view.setTextSize(15);
        int pad = Math.round(12 * density);
        view.setPadding(pad * 2, pad, pad * 2, pad);
        GradientDrawable bg = new GradientDrawable();
        bg.setColor(0xD0141820);
        bg.setCornerRadius(14 * density);
        bg.setStroke(Math.round(density), 0x60FFFFFF);
        view.setBackground(bg);
        FrameLayout.LayoutParams lp = new FrameLayout.LayoutParams(-2, -2, Gravity.TOP | Gravity.CENTER_HORIZONTAL);
        lp.topMargin = Math.round(24 * density);
        root.addView(view, lp);
        view.setOnClickListener(v -> root.removeView(view));
        new Handler(Looper.getMainLooper()).postDelayed(() -> root.removeView(view), 7000);
    }

    /** The game cannot continue (files missing, no access, preparation or data loading failed):
     *  the reason in the player's words, shown on the distribution's card.
     *  The renderer is not blamed for it. */
    public void failed(String reason) { recordFailure(State.folder(activity), distribution.id, reason); }

    public void storageFailed(String reason) { recordFailure(State.folder(activity), distribution.id, reason, true); }

    /** The selected renderer failed (owner's decision of 24 November 2026; RendererFailure): it did not start
     *  (deviceLost false: the driver library is missing or refused, the driver's identity is wrong, creating the
     *  instance, device, surface, swapchain or EGL context failed, a required feature is missing at run time)
     *  or the GPU device was lost (deviceLost true: VK_ERROR_DEVICE_LOST, an EGL context loss, a GL robustness
     *  reset). The game must not switch to another driver or renderer itself. This records the failure for the
     *  current launch (the renderer as started, the reason, the kind, the time since the first presented frame),
     *  opens the launcher, which offers the next available renderer of its list, and ends the game's process;
     *  no crash report is shown for it. Any thread; it does not return. */
    public static void rendererFailed(Activity activity, String reason, boolean deviceLost) {
        Spec spec = Spec.get(activity);
        Spec.Distribution d = distributionOf(activity, spec);
        File dir = State.folder(activity);
        String renderer = State.read(dir, State.launch(d.id)).getProperty("renderer");
        if (renderer == null && activity.getIntent() != null) renderer = activity.getIntent().getStringExtra(EXTRA_RENDERER);
        if (renderer == null) renderer = Os.getenv("PORT_RENDERER");
        long presented = presentedAt;
        long since = presented > 0 ? Math.max(0, SystemClock.elapsedRealtime() - presented) : -1;
        String kind = since >= 0 ? RendererFailure.RUNTIME : deviceLost ? RendererFailure.LOST : RendererFailure.START;
        android.util.Log.e("Launcher", "renderer failure (" + kind + ", " + renderer + ", " + since + " ms after the first frame): " + reason);
        try {
            RendererFailure.write(RendererFailure.file(dir, d.id), android.os.Process.myPid(), kind, renderer,
                System.currentTimeMillis(), since, reason);
        } catch (java.io.IOException e) {
            android.util.Log.w("Launcher", "renderer failure record: " + e);
        }
        openLauncher(activity, d.id);
        activity.finish();
        android.os.Process.killProcess(android.os.Process.myPid());
    }

    /** rendererFailed for this activity. */
    public void rendererFailed(String reason, boolean deviceLost) { rendererFailed(activity, reason, deviceLost); }

    /** The game's native code starts now (after the player fixed what it refused, say): an earlier
     *  refusal of this start no longer applies. */
    public void starting() {
        State.update(activity, State.launch(distribution.id), values -> {
            values.remove("failed");
            values.remove("failedTime");
            values.remove("storageFailure");
        });
    }

    static void recordFailure(File dir, String distribution, String reason) {
        recordFailure(dir, distribution, reason, false);
    }

    private static void recordFailure(File dir, String distribution, String reason, boolean storage) {
        String text = reason == null || reason.trim().isEmpty() ? "?" : reason.trim().replace('\n', ' ');
        State.update(dir, State.launch(distribution), values -> {
            values.setProperty("failed", text);
            values.setProperty("failedTime", Long.toString(System.currentTimeMillis()));
            if (storage) values.setProperty("storageFailure", "1");
            else values.remove("storageFailure");
        });
    }

    /** The game ended: a clean exit opens the launcher in a fresh process state. */
    public void exited(int code) {
        State.put(activity, State.launch(distribution.id), "exit", Integer.toString(code));
        if (code != 0) return;
        openLauncher(activity, distribution.id);
        activity.finish();
        android.os.Process.killProcess(android.os.Process.myPid());
    }

    /** For a game whose native code ends its process itself right after telling Java (a JNI exit
     *  callback, then exit()): the record and, for a clean exit, the launcher, which starts next at
     *  once when it is given and ready (the game's own "switch game"; null: the launcher itself).
     *  The process is not killed here, so Android reports the game's own exit status. Any thread. */
    public void exiting(int code, String next) {
        State.put(activity, State.launch(distribution.id), "exit", Integer.toString(code));
        if (code == 0) openLauncher(activity, next != null ? next : distribution.id, next != null);
    }

    /** The launcher, from the game (a menu item, or after the game ends). */
    public static void openLauncher(Activity activity, String distribution) { openLauncher(activity, distribution, false); }

    /** The launcher, from the game; play: start that distribution at once, as its Play button would
     *  (a game's own "switch game" menu), when it can start, else the launcher shows what it lacks. */
    public static void openLauncher(Activity activity, String distribution, boolean play) {
        Intent launcher = new Intent(activity, LauncherActivity.class)
            .putExtra(LauncherActivity.EXTRA_SHOW, true).putExtra(EXTRA_DISTRIBUTION, distribution)
            .putExtra(EXTRA_PLAY, play).putExtra("qa_no_bc", qaNoBc(activity))
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_CLEAR_TASK);
        forwardQaProfile(activity, launcher);
        activity.startActivity(launcher);
    }

    /** The distributions this build can start now, their files in place, in port.json's order: what a
     *  game's own "switch game" menu offers. */
    public static List<String> ready(Context context) {
        Spec spec = Spec.get(context);
        List<String> ids = new ArrayList<>();
        for (Spec.Distribution d : spec.distributions) if (present(context, d) && Install.ready(context, spec, d)) ids.add(d.id);
        return ids;
    }

    /* ------------------------------------------- an earlier launcher's settings */

    /** For PortHooks.migrate: choices an earlier launcher of the game kept, named as the base names
     *  them: part folders ("part.<distribution>.<part>"), options ("option.<key>"), opening videos
     *  ("intro.<distribution>": "1" skips them), "renderer.<distribution>" and "last" (the selected
     *  distribution). Only what the player has not chosen here yet is taken; returns the keys taken. */
    public static List<String> adopt(Context context, Map<String, String> choices) { return adopt(State.folder(context), choices); }

    static List<String> adopt(File dir, Map<String, String> choices) {
        List<String> taken = new ArrayList<>();
        if (choices == null || choices.isEmpty()) return taken;
        State.update(dir, State.CHOICES, values -> {
            for (Map.Entry<String, String> e : choices.entrySet()) {
                String key = e.getKey(), value = e.getValue();
                if (key == null || value == null || !ADOPTABLE.matcher(key).matches() || values.containsKey(key)) continue;
                values.setProperty(key, value);
                taken.add(key);
            }
        });
        return taken;
    }

    /** The game's PortHooks.migrate, once per process, before the player's choices are read. */
    static synchronized void migrate(Context context, PortHooks hooks) {
        if (migrated) return;
        if (Spec.get(context).allFilesAccess && !Storage.allFiles(context)) return;
        try {
            hooks.migrate(context);
        } catch (RuntimeException e) {
            android.util.Log.w("Launcher", "hooks migrate: " + e, e);
        }
        if (Spec.get(context).sharedEditionSettings && !State.update(context, State.CHOICES,
                values -> EditionChoices.migrate(values, Spec.get(context)))) return;
        if (!LegacyIntro.migrate(context, Spec.get(context))) return;
        migrated = true;
    }

    static boolean migrationPending() { return !migrated; }

    /* ------------------------------------------------------- the launcher */

    /** This build: a launch record of another build (before an update) says nothing about this one. */
    static String build(Context context) {
        try {
            android.content.pm.PackageInfo info = context.getPackageManager().getPackageInfo(context.getPackageName(), 0);
            return (Build.VERSION.SDK_INT >= 28 ? info.getLongVersionCode() : info.versionCode) + ":" + info.lastUpdateTime;
        } catch (android.content.pm.PackageManager.NameNotFoundException e) {
            return "";
        }
    }

    /** Whether this build declares the distribution's activity. Asked of the package manager: loading
     *  the class here would run its static initialiser (the game's native library) in the
     *  launcher's process. */
    static boolean present(Context context, Spec.Distribution d) {
        try {
            context.getPackageManager().getActivityInfo(new ComponentName(context.getPackageName(), d.activity), 0);
            return true;
        } catch (PackageManager.NameNotFoundException e) {
            return false;
        }
    }

    /** Why the game refused the last start of this build, in its own words; null if it did not. */
    static String refusal(Context context, Spec.Distribution d) {
        return refusal(State.read(context, State.launch(d.id)), build(context));
    }

    static String refusal(Properties launch, String build) {
        if (!build.equals(launch.getProperty("build"))) return null;
        if ("1".equals(launch.getProperty("reached")) &&
            State.getLong(launch, "failedTime", 0) < State.getLong(launch, "reachedTime", Long.MAX_VALUE)) return null;
        String reason = launch.getProperty("failed", "");
        return reason.isEmpty() ? null : reason;
    }

    /** The record a start leaves before the game's activity runs (Launch.start). */
    static void recordStart(File dir, String distribution, String build, String renderer) {
        crashFile(dir, distribution).delete();
        RendererFailure.file(dir, distribution).delete();
        State.update(dir, State.launch(distribution), values -> {
            values.clear();
            values.setProperty("build", build);
            values.setProperty("started", "1");
            values.setProperty("time", Long.toString(System.currentTimeMillis()));
            if (renderer != null) values.setProperty("renderer", renderer);
        });
    }

    static File crashFile(File dir, String edition) { return new File(dir, "fatal-" + edition + ".bin"); }

    static int fatalSignal(File dir, String edition, long pid, long started) {
        return crashMarker(dir, edition, pid, started, 0);
    }

    private static int crashMarker(File dir, String edition, long pid, long started, int offset) {
        File marker = crashFile(dir, edition);
        if (pid <= 0 || marker.length() < offset + 5 || marker.lastModified() < started) return 0;
        try (java.io.RandomAccessFile in = new java.io.RandomAccessFile(marker, "r")) {
            in.seek(offset);
            int signal = in.readUnsignedByte();
            return Integer.reverseBytes(in.readInt()) == pid ? signal : 0;
        } catch (java.io.IOException e) { return 0; }
    }

    static boolean reachedFrame(Context context, Spec.Distribution d, Properties launch) {
        return reachedFrame(context, d.id, launch);
    }

    static boolean reachedFrame(Context context, String edition, Properties launch) {
        return "1".equals(launch.getProperty("reached")) ||
            crashMarker(State.folder(context), edition, State.getLong(launch, "pid", 0), State.getLong(launch, "time", 0), 5) == 1;
    }

    /** Records and starts a distribution. */
    static void start(Activity launcher, Spec.Distribution d, String renderer, PortHooks hooks) {
        if (!present(launcher, d)) throw new ActivityNotFoundException(d.activity);
        recordStart(State.folder(launcher), d.id, build(launcher), renderer);
        State.put(launcher, State.CHOICES, "last", d.id);
        Intent intent = new Intent().setClassName(launcher.getPackageName(), d.activity)
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK).putExtra(EXTRA_DISTRIBUTION, d.id);
        if (renderer != null && !renderer.isEmpty()) intent.putExtra(EXTRA_RENDERER, renderer);
        if (d.intro) intent.putExtra(EXTRA_SKIP_INTRO, "1".equals(State.get(launcher, State.CHOICES, EditionChoices.introKey(Spec.get(launcher), d), d.introDefault ? "1" : "0")));
        if (qaNoBc(launcher)) intent.putExtra("qa_no_bc", true);
        String qa = launcher.getIntent().getStringExtra("userdata");
        if (qa != null && qa.matches("userdata-qa-[A-Za-z0-9_-]{1,64}")) intent.putExtra("userdata", qa);
        hooks.prepare(launcher, d.id, intent);
        launcher.startActivity(intent);
    }

    private static FileChannelOwner nativeOwner;

    private static final class FileChannelOwner {
        final java.nio.channels.FileChannel channel;
        final Launch owner;
        FileChannelOwner(Launch owner, java.nio.channels.FileChannel channel) { this.owner = owner; this.channel = channel; }
    }

    /** Claim only at the native-start boundary; merely loading an Activity class is not a game. */
    public void engineStarting() throws java.io.IOException {
      synchronized (Launch.class) {
        if (nativeOwner != null) throw new java.io.IOException("A native engine already owns this process");
        java.nio.channels.FileChannel channel = java.nio.channels.FileChannel.open(
            new File(State.folder(activity), "engine-" + distribution.id + ".owner").toPath(),
            java.nio.file.StandardOpenOption.CREATE, java.nio.file.StandardOpenOption.WRITE);
        try {
            if (channel.tryLock() == null) throw new java.io.IOException("A native engine is already running");
            nativeOwner = new FileChannelOwner(this, channel);
        } catch (java.io.IOException | RuntimeException error) { channel.close(); throw error; }
      }
    }

    public void engineStopped() {
      synchronized (Launch.class) {
        FileChannelOwner owner = nativeOwner;
        if (owner == null || owner.owner != this) return;
        nativeOwner = null;
        try { owner.channel.close(); } catch (java.io.IOException error) { android.util.Log.w("Launcher", "engine owner: " + error); }
      }
    }

    static synchronized boolean engineOwnerAlive(Context context, String edition) {
        File file = new File(State.folder(context), "engine-" + edition + ".owner");
        if (!file.isFile()) return false;
        try (java.io.RandomAccessFile owner = new java.io.RandomAccessFile(file, "r")) {
            try (java.nio.channels.FileLock lock = owner.getChannel().tryLock(0, Long.MAX_VALUE, true)) { return lock == null; }
            catch (java.nio.channels.OverlappingFileLockException liveHere) { return true; }
        } catch (java.io.IOException | RuntimeException unavailable) { return true; } // Fail closed for save operations.
    }

    /** Native ownership keeps orphan engines protected; an active task also covers preparation. */
    static boolean processRunning(Context context, Spec.Distribution d) {
        ActivityManager manager = (ActivityManager) context.getSystemService(Context.ACTIVITY_SERVICE);
        String process = process(context, d);
        if (("petstories".equals(d.id) || "lifestories".equals(d.id)) && !storiesOwnerAlive(context, d.id)) return false;
        if (manager == null || process == null || !alive(manager, process)) return false;
        if ("petstories".equals(d.id) || "lifestories".equals(d.id) || engineOwnerAlive(context, d.id)) return true;
        try {
            for (ActivityManager.AppTask task : manager.getAppTasks())
                if (gameTask(context, task.getTaskInfo(), taskActivity(d))) return true;
        } catch (RuntimeException unavailable) { return true; }
        return false;
    }

    private static boolean gameTask(Context context, ActivityManager.RecentTaskInfo info, String activity) {
        return info.id >= 0 && info.numActivities > 0 && (gameComponent(context, info.baseActivity, activity)
            || gameComponent(context, info.topActivity, activity));
    }

    private static boolean gameComponent(Context context, ComponentName component, String activity) {
        return component != null && context.getPackageName().equals(component.getPackageName())
            && activity.equals(component.getClassName());
    }

    static String taskActivity(Spec.Distribution d) {
        return d.nativeActivity == null || d.nativeActivity.isEmpty() ? d.activity : d.nativeActivity;
    }

    /** Whether a live game still has an activity; an empty recent task must not restart it. */
    static boolean running(Context context, Spec.Distribution d) {
        if (!processRunning(context, d)) return false;
        ActivityManager manager = (ActivityManager) context.getSystemService(Context.ACTIVITY_SERVICE);
        try {
            for (ActivityManager.AppTask task : manager.getAppTasks())
                if (gameTask(context, task.getTaskInfo(), taskActivity(d))) return true;
        } catch (RuntimeException e) {
            android.util.Log.w("Launcher", "tasks: " + e);
        }
        return false;
    }

    /** Move a surviving activity's task, without ever creating an activity or a launch record.
     *  taskId >= 0 restricts this to the native engine owner's task (duplicate onCreate guard). */
    public static boolean moveGameTaskToFront(Activity caller, String activity, int taskId) {
        ActivityManager manager = (ActivityManager) caller.getSystemService(Context.ACTIVITY_SERVICE);
        if (manager == null) return false;
        try {
            for (ActivityManager.AppTask task : manager.getAppTasks()) {
                ActivityManager.RecentTaskInfo info = task.getTaskInfo();
                if ((taskId < 0 || info.persistentId == taskId) && gameTask(caller, info, activity)) {
                    task.moveToFront();
                    return true;
                }
            }
        } catch (RuntimeException e) {
            android.util.Log.w("Launcher", "resume task: " + e);
        }
        return false;
    }

    /** The process the distribution's activity runs in (the manifest's android:process). */
    static String process(Context context, Spec.Distribution d) {
        try {
            return context.getPackageManager().getActivityInfo(new ComponentName(context.getPackageName(), d.activity), 0).processName;
        } catch (PackageManager.NameNotFoundException e) {
            return null;
        }
    }

    static boolean alive(ActivityManager manager, String process) {
        List<ActivityManager.RunningAppProcessInfo> processes = manager.getRunningAppProcesses();
        if (processes != null) for (ActivityManager.RunningAppProcessInfo p : processes) if (p.uid == android.os.Process.myUid() && process.equals(p.processName)) return true;
        return false;
    }

    static boolean resume(Activity launcher, Spec.Distribution d) {
        return processRunning(launcher, d) && moveGameTaskToFront(launcher, taskActivity(d), -1);
    }
}
