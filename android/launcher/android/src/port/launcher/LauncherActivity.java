package port.launcher;

import android.app.Activity;
import android.content.ActivityNotFoundException;
import android.content.Intent;
import android.content.res.AssetManager;
import android.graphics.Typeface;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.ParcelFileDescriptor;
import android.provider.DocumentsContract;
import android.text.InputType;
import android.view.Gravity;
import android.view.MotionEvent;
import android.view.View;
import android.view.ViewGroup;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.ProgressBar;
import android.widget.ScrollView;
import android.widget.TextView;
import java.io.File;
import java.io.IOException;
import java.nio.channels.FileChannel;
import java.nio.file.Files;
import java.nio.file.LinkOption;
import java.nio.file.attribute.BasicFileAttributes;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.HashSet;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.Callable;

/** The game's launcher: its distributions and their files (a folder, a ZIP to unpack or to play
 *  from), the renderer, options, textures, unneeded files, updates and the port's version. Built
 *  from port.json; the game's own code joins through PortHooks and Launch. */
public final class LauncherActivity extends Activity {
    static final String EXTRA_SHOW = "launcher.show";
    static volatile boolean visible;
    private static final int ASK_FOLDER = 1, ASK_ZIP = 2, ASK_TARGET = 3, ASK_PERMISSION = 4, ASK_DRIVER = 5, ASK_GOG = 6, ASK_GOG_TARGET = 7;
    private static final int ASK_PANVK_DRIVER = 8, ASK_SAVE_ZIP = 9;
    /** startTextures: the originals a conversion replaced go (TextureBackend.removeOriginals). */
    private static final int TEX_REMOVE_ORIGINALS = -1;
    /** How often the renderer card looks again while the driver check runs. */
    private static final long PROBE_POLL_MS = 400;

    private interface Done<T> { void accept(T value); }

    private final Handler handler = new Handler(Looper.getMainLooper());
    private Ui ui;
    private Spec spec;
    private PortHooks hooks;
    private Spec.Distribution selected, pendingPlay;
    /** The edition whose folder picker is open, including across permission/rotation returns. */
    private String folderDistribution;
    private boolean folderPermissionPending;
    private String gogSetup, gogDistribution;
    private Gpu gpu;
    private String busy;
    private int busySection = Texts.GAME_FILES;
    private boolean filesExpanded, texturesExpanded;
    private String promptedFiles;
    private boolean checking, touching;
    private int touchSequence;
    private final Set<Integer> refreshPending = new LinkedHashSet<>();
    private static final class FileStatus {
        final java.util.Set<Spec.Distribution> ready = new java.util.HashSet<>();
        final java.util.Map<Spec.Part, List<String>> missing = new java.util.HashMap<>();
        final Set<Spec.Part> unavailableArchives = new java.util.HashSet<>();
        final Map<String, List<File>> downloads = new HashMap<>();
        final Map<String, List<String>> languages = new HashMap<>();
        String conflict;
    }
    private FileStatus installed = new FileStatus();
    private boolean scanningFiles, scanAgain;
    private int pendingPickerRequest;
    private Intent pendingPickerData;

    private boolean initializing = true, autoLaunchPending, playRequestedPending, finishAfterLaunch;
    /** The HyperOS tip (hyperOsTip) is still to be offered by this window. */
    private boolean hyperosPending;
    private boolean failureShowing;
    private TextureBackend textures;
    private TextureBackend.Scan textureScan;
    private boolean textureScanning;
    private Spec.Distribution texturePlay;
    private boolean texturePlayCheckingNote;
    private long textureEpoch;
    private String textureSource;
    private volatile String lastError = "";
    private volatile String lastErrorTime = "";
    private Object backCallback;
    /** A job waiting for the answer to the notification permission, asked just before it starts. */
    private Work.Job pendingJob;
    private org.json.JSONArray turnipReleases;
    private int turnipIndex;
    private String turnipRepo;
    private android.app.AlertDialog turnipDialog;
    /** The one-time start question is already on screen (a second Play must not stack another). */
    private boolean startOfferShowing, switchShowing;
    /** Set while an accepted ETC2 offer is converting; the game starts when that job succeeds. */
    private Spec.Distribution playAfterTextures;
    private Work.Job offerTextureJob;
    /** Survives a rotation while that conversion runs. Cleared when no texture job is left. */
    private static final String OFFER_ETC2_LAUNCH = "offer.etc2.launch";

    /* An archive read and waiting for the player's decision (or a target folder). */
    private Thread archiveReader;
    private ArchiveCheckDialog archiveCheck;
    private Zip pendingZip;
    private Uri pendingUri;
    private File pendingFile;
    private List<Install.ArchivePart> pendingPlan;
    private List<SaveImport.Plan> pendingSaves;
    private static final int SAVE_DIALOG_EXPORT = 1, SAVE_DIALOG_IMPORT = 2, SAVE_DIALOG_CONFIRM = 3,
        SAVE_DIALOG_GAME_IMPORT = 4;
    private int saveDialogStage, restoreSaveStage;
    private final ArrayList<String> saveSelectedIds = new ArrayList<>();
    private ArrayList<String> restoreSaveIds;
    private Uri restoreSaveUri;
    private File restoreSaveFile;
    private android.app.AlertDialog saveTransferDialog;
    private List<SaveChoice> pendingSaveConfirmation;
    private List<SaveExport.Source> saveSources = java.util.Collections.emptyList();
    private boolean saveSourcesKnown, saveScanRunning, saveScanAgain, firstFrameObserved, saveImportAwaitingReady;
    private Thread saveScanThread, misplacedScanThread;
    private boolean misplacedStarted, misplacedShown;
    private android.app.AlertDialog misplacedDialog;
    private List<MisplacedSaves.Finding> misplacedPending;

    private LinearLayout gameActions;

    private LinearLayout modNotice;

    private ModCheck modCheck;

    private ModCheckScreen modScreen;

    private LinearLayout main, side, permissions, distributions, files, renderer, options, texturesBox, space, update, about, work;
    private final Map<Integer, TextView> notes = new HashMap<>();
    private final Map<Integer, LinearLayout> notices = new HashMap<>();
    private TextView workTitle, workText, workStop;
    private ProgressBar workBar;

    @Override protected void onCreate(Bundle state) {
        Failure.installLauncherHandler(this);
        super.onCreate(state);
        spec = Spec.get(this);
        hooks = PortHooks.of(this);
        String last = State.get(this, State.CHOICES, "last", "");
        lastError = State.get(this, State.CHOICES, "lastError", "");
        lastErrorTime = State.get(this, State.CHOICES, "lastErrorTime", "");
        String requested = getIntent().getStringExtra(Launch.EXTRA_DISTRIBUTION);
        selected = spec.distribution(requested != null ? requested : last);
        if (selected == null) selected = spec.distributions.get(0);
        String queuedTexturePlay = null;
        boolean queuedPlayRequest = false;
        autoLaunchPending = state == null && Work.current == null;
        playRequestedPending = state == null && getIntent().getBooleanExtra(Launch.EXTRA_PLAY, false);
        /* From the icon only: the game's own menu (Launch.openLauncher, also with play) shows the launcher. */
        hyperosPending = state != null ? state.getBoolean("hyperosPending")
            : !getIntent().getBooleanExtra(EXTRA_SHOW, false) && !getIntent().getBooleanExtra(Launch.EXTRA_PLAY, false)
                && HyperOs.due(this, spec);
        ui = new Ui(this);
        if (state == null) { filesExpanded = true; promptedFiles = selected.id; }
        if (state != null) {
            pendingPickerRequest = state.getInt("pendingPickerRequest");
            pendingPickerData = state.getParcelable("pendingPickerData");
            filesExpanded = state.getBoolean("filesExpanded");
            promptedFiles = state.getString("promptedFiles");
            texturesExpanded = state.getBoolean("texturesExpanded");
            lastError = state.getString("lastError", lastError);
            lastErrorTime = state.getString("lastErrorTime", lastErrorTime);
            folderDistribution = state.getString("folderDistribution");
            folderPermissionPending = state.getBoolean("folderPermissionPending");
            gogSetup = state.getString("gogSetup");
            gogDistribution = state.getString("gogDistribution");
            restoreSaveStage = state.getInt("saveDialogStage");
            restoreSaveIds = state.getStringArrayList("saveSelectedIds");
            restoreSaveUri = state.getParcelable("saveArchiveUri");
            String savedArchive = state.getString("saveArchiveFile");
            restoreSaveFile = savedArchive == null ? null : new File(savedArchive);
            misplacedShown = state.getBoolean("misplacedShown");
            /* A Play press during the first texture scan waits for the scan (texturePlay, the
               CHECKING note) or for the file scan (playRequestedPending); the system often rotates
               the screen in that window, and a recreation must not silently drop the request. */
            queuedTexturePlay = state.getString("texturePlay");
            String queuedId = state.getString("playDistribution");
            Spec.Distribution requestedPlay = spec.distribution(queuedId != null ? queuedId : queuedTexturePlay);
            if (requestedPlay != null) selected = requestedPlay;
            queuedPlayRequest = state.getBoolean("playRequestedPending") && (queuedId == null || requestedPlay != null);
            playRequestedPending |= queuedPlayRequest;
        }
        build();
        if (queuedTexturePlay != null) {
            Spec.Distribution queued = spec.distribution(queuedTexturePlay);
            if (queued != null && queued == selected) {
                texturePlay = queued;
                texturePlayCheckingNote = true;
                note(Texts.PLAY, Texts.t(this, Texts.CHECKING), false);
            }
        }
        if (Build.VERSION.SDK_INT >= 33) {
            android.window.OnBackInvokedCallback back = this::finish;
            backCallback = back;
            getOnBackInvokedDispatcher().registerOnBackInvokedCallback(android.window.OnBackInvokedDispatcher.PRIORITY_DEFAULT, back);
        }
        Work.WorkService.channel(this);
        initialize(spec.distribution(requested) == null);
        background(() -> Gpu.get(this), found -> {
            gpu = found;
            if (!launchWhenReady()) refresh(Texts.PLAY, Texts.RENDERER, Texts.TEXTURES);
        }, null);
        if (Updates.due(this)) checkUpdates(false);
    }

    /** Explicit edition, ready last edition, first ready edition, then Legacy. */
    private Spec.Distribution initialDistribution(String requested) {
        Spec.Distribution explicit = spec.distribution(requested);
        if (explicit != null) return explicit;
        Spec.Distribution last = spec.distribution(State.get(this, State.CHOICES, "last", ""));
        if (last != null && ready(last)) return last;
        for (Spec.Distribution d : spec.distributions) if (ready(d)) return d;
        Spec.Distribution legacy = spec.distribution("legacy");
        return legacy != null ? legacy : spec.distributions.get(0);
    }

    /** Missing-key adoption only: profiles, saves and installed data stay in place. */
    private void migrateMergeChoices() throws IOException {
        if (!"org.sims2.port".equals(getPackageName()) || !Storage.allFiles(this)
                || "1".equals(State.get(this, State.CHOICES, "migrated.merge", ""))) return;
        Map<String, String> adopt = new HashMap<>();
        for (Spec.Distribution d : spec.distributions) for (Spec.Part p : d.parts) {
            String key = Install.key(d, p);
            if (State.read(this, State.CHOICES).containsKey(key)) continue;
            File root = spec.resolve(this, p.folder);
            if (!Install.present(p, root) || !hooks.missing(this, d.id, p.id, root).isEmpty()) continue;
            hooks.verifyInstallation(this, d.id, p.id, root);
            adopt.put(key, root.getAbsolutePath());
        }
        // The adopted keys and completion stamp share State's locked, atomic write.
        if (!State.update(this, State.CHOICES, values -> {
            for (Map.Entry<String, String> entry : adopt.entrySet())
                if (!values.containsKey(entry.getKey()) && !values.containsKey(entry.getKey() + ".mount"))
                    values.setProperty(entry.getKey(), entry.getValue());
            values.setProperty("migrated.merge", "1");
        })) throw new IOException(Texts.t(this, Texts.E_SAVE_OPTION));
    }

    /** Each Sims 2 profile belongs to its corresponding ready edition. */
    private boolean readyFolder(Spec.Folder folder, FileStatus status) {
        if ("org.sims2.port".equals(getPackageName())) {
            String id = folder.path.startsWith("{storage}/petstories-userdata/") ? "petstories"
                    : folder.path.startsWith("{storage}/lifestories-userdata/") ? "lifestories"
                    : folder.path.startsWith("{storage}/castaway-userdata/") ? "castaway" : "legacy";
            return status.ready.contains(spec.distribution(id));
        }
        return !status.ready.isEmpty();
    }

    private void initialize(boolean useMigratedSelection) {
        initializing = true;
        if (scanningFiles) scanAgain = true;
        note(Texts.GAME_FILES, Texts.t(this, Texts.CHECKING), false);
        refresh(ALL_SECTIONS);
        Spec.Distribution initial = selected;
        FileStatus files = new FileStatus();
        background(() -> {
            Launch.migrate(this, hooks);
            migrateMergeChoices();
            if (!Work.busy()) Launch.finishStoriesWork(this);
            boolean interrupted = !Work.busy() && recover();
            if (!Work.busy()) interrupted |= recoverSaveImports();
            if (!Work.busy()) for (Spec.Distribution d : spec.distributions) {
                if (Launch.running(this, d)) continue;
                for (Spec.Part p : d.parts) interrupted |= new MountTransaction(
                    new File(State.folder(this), "mount-" + d.id + "-" + p.id),
                    Install.archiveIndex(this, d, p)).recover();
            }
            if (!Work.busy()) {
                Install.ensureUserFolders(this, spec);
                hooks.reconcileGameData(this, Install.gameDataRoots(this, spec));
            }
            inspectFiles(files);
            for (Spec.Folder f : spec.folders) {
                if (!readyFolder(f, files)) continue;
                File folder = spec.resolve(this, f.path);
                if (!folder.isDirectory() && !folder.mkdirs()) android.util.Log.i("Launcher", "folder not made yet: " + folder);
            }
            return interrupted;
        }, interrupted -> {
            installed = files;
            initializing = false;
            if (selected == initial && useMigratedSelection && !playRequestedPending && texturePlay == null) {
                selected = initialDistribution(getIntent().getStringExtra(Launch.EXTRA_DISTRIBUTION));
                promptedFiles = selected.id;
            }
            note(Texts.GAME_FILES, interrupted ? Texts.t(this, Texts.INTERRUPTED) : null, false);
            if (hasWindowFocus() && ready(selected)) checkRenderer();
            if (resumePickedFile() || !launchWhenReady()) refresh(ALL_SECTIONS);
            scheduleSaveScan();
            resumeSaveDialog();
            scheduleMisplaced();
        }, failure -> {
            initializing = false;
            installed = new FileStatus();
            autoLaunchPending = playRequestedPending = false;
            note(Texts.GAME_FILES, Texts.failure(this, Failure.of(failure)), true);
            resumePickedFile();
            refresh(ALL_SECTIONS);
        });
    }

    @Override public void onUserInteraction() {
        super.onUserInteraction();
        autoLaunchPending = playRequestedPending = false;
        if (texturePlay != null) clearTexturePlayCheckingNote();
        texturePlay = null;
        if (saveScanAgain) scheduleSaveScan();
    }

    @Override public boolean dispatchTouchEvent(MotionEvent event) {
        int action = event.getActionMasked();
        if (action == MotionEvent.ACTION_DOWN) { touching = true; ++touchSequence; }
        try {
            return super.dispatchTouchEvent(event);
        } finally {
            if (action == MotionEvent.ACTION_UP || action == MotionEvent.ACTION_CANCEL) {
                /* A view posts its click after ACTION_UP, and a view leaving the window cancels that
                   post.  Refreshing here rebuilt the Play button under the finger: the tap and its
                   animation were lost whenever a refresh (the GPU check, a finished task) had waited
                   for the touch.  The touch ends after the click has run; a newer DOWN keeps it. */
                final int sequence = touchSequence;
                handler.post(() -> {
                    if (sequence != touchSequence) return;
                    touching = false;
                    if (rebuildPending && !finishAfterLaunch && !isFinishing() && !isDestroyed()) {
                        rebuildPending = false;
                        refreshPending.clear();
                        build();
                        refresh(ALL_SECTIONS);
                        return;
                    }
                    int[] pending = refreshPending.stream().mapToInt(Integer::intValue).toArray();
                    refreshPending.clear();
                    if (pending.length != 0 && !finishAfterLaunch && !isFinishing() && !isDestroyed()) refresh(pending);
                });
            }
        }
    }

    private boolean launchWhenReady() {
        if (failureOffer()) return false;
        if (initializing || scanningFiles || (gpu == null && needsGpu(selected))) return false;
        if (hyperOsTip()) return false;
        boolean automatic = autoLaunchPending;
        autoLaunchPending = false;
        if (automatic && autoLaunch()) return true;
        if (playRequestedPending) {
            playRequestedPending = false;
            playRequested();
        }
        if (saveScanAgain && !finishAfterLaunch && !isFinishing()) scheduleSaveScan();
        return finishAfterLaunch || isFinishing();
    }

    private boolean idle() { return !finishAfterLaunch && !initializing && busy == null && !Work.busy(); }

    private boolean playReady() { return !finishAfterLaunch && !initializing && !scanningFiles && busy == null && !Work.blocksPlay(); }

    private boolean needsGpu(Spec.Distribution d) {
        return d.renderers.size() > 1 || !spec.textureBackend.isEmpty()
            || (d.renderers.size() == 1 && (spec.mode(d.renderers.get(0)).vulkanKind() || spec.mode(d.renderers.get(0)).gles > 0));
    }

    /** The game asked for this distribution (Launch.openLauncher with play: its own "switch game"
     *  menu): it starts as its Play button would start it, or the launcher shows what it lacks. */
    private void playRequested() {
        if (isFinishing() || isDestroyed() || !playReady()) return;
        if (Launch.running(this, selected)) {
            if (Launch.resume(this, selected)) finish();
            else offerGameSwitch(selected);
        } else if (Launch.present(this, selected) && ready(selected)) {
            play(selected);
        }
    }

    /** Refresh once the driver check reports; rebuilding cards while it runs cancels gestures. */
    private final Runnable probeWatch = new Runnable() {
        @Override public void run() {
            boolean running = Probe.running(LauncherActivity.this);
            if (running) handler.postDelayed(this, PROBE_POLL_MS);
            else {
                refresh(Texts.RENDERER, Texts.TEXTURES, Texts.PLAY);
                /* The renderer failure offer waits for the check: it names the next available renderer. */
                if (!initializing && !finishAfterLaunch) failureOffer();
            }
        }
    };

    /** The icon goes straight into the last game when this build's last start of it reached its
     *  first frame (port.json "autoLaunch"); a start that crashed opens the launcher instead. */
    private boolean autoLaunch() {
        if (!spec.autoLaunch || getIntent().getBooleanExtra(EXTRA_SHOW, false) || Work.blocksPlay()) return false;
        if (installationConflict() != null) return false;
        if (Launch.running(this, selected)) {
            /* The game runs (in a task of its own): back to it, no new start record, which would
               make its earlier first frame look missing. */
            if (Launch.resume(this, selected)) finish();
            else offerGameSwitch(selected);
            return true;
        }
        java.util.Properties launch = State.read(this, State.launch(selected.id));
        if (!Launch.reachedFrame(this, selected, launch) || !Launch.build(this).equals(launch.getProperty("build"))) return false;
        if (!ready(selected) || (needsAllFiles() && !Storage.allFiles(this))) return false;
        if (Failure.game(this, spec, selected) != null) return false;
        if (Probe.running(this) && probeDecides(selected)) { play(selected); return true; }
        if (offerTextures(selected) || offerModTextures(selected)) { refresh(); return true; }
        return startEdition(selected);
    }

    private String effectiveRenderer(Spec.Distribution d) {
        if (d.renderers.isEmpty()) return null;
        if (!needsGpu(d)) return d.renderers.get(0);
        if (gpu == null) return null;
        List<Renderers.Status> statuses = rendererStatuses(d);
        String explicit = Renderers.explicitChoice(this, spec, d, hooks);
        return Renderers.effective(spec.defaultMode, statuses, explicit != null ? explicit : spec.defaultMode, explicit != null);
    }

    /** Files of a part the game also needs now, by its own settings (PortHooks.missing). */
    private List<String> extraMissing(Spec.Distribution d, Spec.Part p) {
        if (!Install.mount(this, d, p).isEmpty()) return new ArrayList<>();
        try {
            List<String> extra = hooks.missing(this, d.id, p.id, Install.folder(this, spec, d, p));
            return extra != null ? extra : new ArrayList<>();
        } catch (RuntimeException e) {
            android.util.Log.w("Launcher", "hooks missing: " + e);
            return new ArrayList<>();
        }
    }

    private boolean ready(Spec.Distribution d) { return installed.ready.contains(d); }

    private List<String> missing(Spec.Distribution d, Spec.Part p) {
        return installed.missing.getOrDefault(p, java.util.Collections.emptyList());
    }

    /** Folder walks, mounted archive indices and game-specific language checks belong on the worker. */
    private void inspectFiles(FileStatus result) {
        for (Spec.Distribution d : spec.distributions) {
            boolean complete = true;
            for (Spec.Part p : d.parts) {
                File folder = Install.folder(this, spec, d, p);
                String archive = Install.mount(this, d, p);
                boolean mounted = !archive.isEmpty();
                if (mounted && !Install.archiveAvailable(this, d, p, archive)) {
                    result.unavailableArchives.add(p);
                    complete = false;
                }
                List<String> absent = mounted ? new ArrayList<>() : new ArrayList<>(Install.missing(p, folder));
                if (Install.ambiguous(this, spec, d, p))
                    absent.add(0, Texts.t(this, Texts.GROUP_PICK) + " " + Install.legacyFolders(this, spec, p));
                boolean directory = folder.isDirectory();
                if (!mounted && absent.isEmpty() && directory) absent.addAll(extraMissing(d, p));
                result.missing.put(p, absent);
                complete &= absent.isEmpty() && (mounted || directory);
                if (result.conflict == null && directory)
                    result.conflict = hooks.installationProblem(this, d.id, p.id, folder);
            }
            if (complete) result.ready.add(d);
            if (!d.languageResource.isEmpty()) result.languages.put(d.id, DbpfLanguages.available(this, spec, d));
        }
        if (result.ready.size() < spec.distributions.size()) {
            Map<String, String> prefixes = new HashMap<>();
            Set<String> ready = new HashSet<>();
            for (Spec.Distribution d : spec.distributions) {
                prefixes.put(d.id, spec.downloadArchivePrefix(d.id));
                if (result.ready.contains(d)) ready.add(d.id);
            }
            result.downloads.putAll(ArchiveDiscovery.find(downloadsFolder(), prefixes, ready));
        }
    }

    private void rescanFiles() {
        if (initializing) return;
        if (scanningFiles) { scanAgain = true; return; }
        scanningFiles = true;
        FileStatus next = new FileStatus();
        background(() -> { inspectFiles(next); return next; }, result -> {
            scanningFiles = false;
            if (initializing) { scanAgain = false; return; }
            if (scanAgain) { scanAgain = false; rescanFiles(); return; }
            boolean unchanged = result.ready.equals(installed.ready) && result.missing.equals(installed.missing)
                && result.languages.equals(installed.languages) && result.unavailableArchives.equals(installed.unavailableArchives) && result.downloads.equals(installed.downloads)
                && java.util.Objects.equals(result.conflict, installed.conflict);
            boolean found = !ready(selected) && result.ready.contains(selected);
            installed = result;
            if (found && hasWindowFocus()) checkRenderer();
            if (!launchWhenReady()) refresh(unchanged ? new int[] {Texts.PLAY, Texts.SPACE} : ALL_SECTIONS);
            resumeSaveDialog();
            scheduleMisplaced();
        }, error -> {
            scanningFiles = false;
            if (initializing) { scanAgain = false; return; }
            if (scanAgain) { scanAgain = false; rescanFiles(); return; }
            installed = new FileStatus();
            autoLaunchPending = playRequestedPending = false;
            note(Texts.GAME_FILES, Texts.failure(this, Failure.of(error)), true);
            if (saveImportAwaitingReady) {
                resetSaveDialog();
                note(Texts.SPACE, Texts.fmt(this, Texts.SAVE_FAILED, Texts.failure(this, Failure.of(error))), true);
            }
            refresh(ALL_SECTIONS);
        });
    }

    @Override protected void onResume() {
        super.onResume();
        Failure.qaLauncherCrash();
        finishAfterLaunch = false;
        if (ui == null) return;
        visible = true;
        if (modCheck != null) modCheck.onShown();   // a shown launcher re-checks the mods folder
        if (layoutWide != ui.wide()) build();
        if (!initializing && Launch.migrationPending() && (!spec.allFilesAccess || Storage.allFiles(this)))
            initialize(true);
        else refresh();
        resumeFolderPicker();
        if (Work.current == null && !State.get(this, State.CHOICES, OFFER_ETC2_LAUNCH, "").isEmpty())
            State.put(this, State.CHOICES, OFFER_ETC2_LAUNCH, null);
        if (Work.current != null) { handler.removeCallbacks(watcher); handler.post(watcher); }
        if (firstFrameObserved) handler.post(this::resumeSaveWork);
        else android.view.Choreographer.getInstance().postFrameCallback(frame ->
            android.view.Choreographer.getInstance().postFrameCallback(next -> {
                if (!isFinishing() && !isDestroyed() && visible) {
                    firstFrameObserved = true;
                    resumeSaveWork();
                }
            }));
    }

    private void resumeSaveWork() {
        scheduleSaveScan();
        resumeSaveDialog();
        scheduleMisplaced();
    }

    @Override public void onConfigurationChanged(android.content.res.Configuration configuration) {
        super.onConfigurationChanged(configuration);
        if (ui != null && layoutWide != ui.wide()) {
            // Replacing the root also removes View's posted click. Let ACTION_UP's click run first.
            if (touching) { rebuildPending = true; return; }
            build();
            refresh();
        }
    }

    @Override public void onWindowFocusChanged(boolean focused) {
        super.onWindowFocusChanged(focused);
        if (focused && ui != null) checkRenderer();
        if (focused && ui != null && !finishAfterLaunch && !failureOffer() && hyperosPending)
            launchWhenReady();
        if (focused && ui != null) { resumeSaveDialog(); scheduleMisplaced(); resumeTexturePlay(); }
    }

    @Override protected void onPause() {
        handler.removeCallbacks(refreshRestoreAvailability);
        handler.removeCallbacks(misplacedWatch);
        touching = false;
        refreshPending.clear();
        visible = false;
        super.onPause();
    }

    // A translucent game still needs this window beneath it until the launcher is actually hidden.
    @Override protected void onStop() {
        super.onStop();
        if (finishAfterLaunch) finish();
    }

    @Override protected void onSaveInstanceState(Bundle state) {
        super.onSaveInstanceState(state);
        state.putInt("pendingPickerRequest", pendingPickerRequest);
        state.putParcelable("pendingPickerData", pendingPickerData);
        state.putBoolean("filesExpanded", filesExpanded);
        state.putString("promptedFiles", promptedFiles);
        state.putBoolean("texturesExpanded", texturesExpanded);
        state.putString("lastError", lastError);
        state.putString("lastErrorTime", lastErrorTime);
        state.putString("folderDistribution", folderDistribution);
        state.putBoolean("folderPermissionPending", folderPermissionPending);
        state.putString("gogSetup", gogSetup);
        state.putString("gogDistribution", gogDistribution);
        state.putBoolean("hyperosPending", hyperosPending);
        int stage = saveDialogStage != 0 ? saveDialogStage : restoreSaveStage;
        if (stage == 0 && pendingZip != null && pendingPlan != null && !pendingPlan.isEmpty())
            stage = SAVE_DIALOG_GAME_IMPORT;
        if (stage != 0) {
            state.putInt("saveDialogStage", stage);
            state.putStringArrayList("saveSelectedIds", new ArrayList<>(saveDialogStage != 0 ? saveSelectedIds
                : restoreSaveIds == null ? java.util.Collections.emptyList() : restoreSaveIds));
            boolean activeArchive = saveDialogStage != 0 || stage == SAVE_DIALOG_GAME_IMPORT && pendingZip != null;
            Uri sourceUri = activeArchive ? pendingUri : restoreSaveUri;
            File sourceFile = activeArchive ? pendingFile : restoreSaveFile;
            state.putParcelable("saveArchiveUri", sourceUri);
            if (sourceFile != null) state.putString("saveArchiveFile", sourceFile.getAbsolutePath());
        }
        state.putBoolean("misplacedShown", misplacedShown && (misplacedDialog == null || !misplacedDialog.isShowing()));
        if (playRequestedPending) {
            state.putBoolean("playRequestedPending", true);
            state.putString("playDistribution", selected.id);
        }
        if (texturePlay != null) state.putString("texturePlay", texturePlay.id);
    }

    @Override protected void onDestroy() {
        if (archiveCheck != null) archiveCheck.close();
        if (archiveReader != null) archiveReader.interrupt();
        if (saveScanThread != null) saveScanThread.interrupt();
        if (misplacedScanThread != null) misplacedScanThread.interrupt();
        handler.removeCallbacks(watcher);
        handler.removeCallbacks(probeWatch);
        handler.removeCallbacks(misplacedWatch);
        if (turnipDialog != null) turnipDialog.dismiss();
        if (saveTransferDialog != null) saveTransferDialog.dismiss();
        if (misplacedDialog != null) misplacedDialog.dismiss();
        if (pendingJob instanceof SaveJob) closeQuietly(((SaveJob) pendingJob).zip);
        if (Build.VERSION.SDK_INT >= 33 && backCallback != null)
            getOnBackInvokedDispatcher().unregisterOnBackInvokedCallback((android.window.OnBackInvokedCallback) backCallback);
        dropPending();
        super.onDestroy();
    }

    /* ---------------------------------------------------------------- UI */

    private boolean layoutWide, rebuildPending;

    private void build() {
        layoutWide = ui.wide();
        FrameLayout root = new FrameLayout(this);
        root.setBackground(ui.backdrop());
        ScrollView scroll = new ScrollView(this);
        scroll.setFillViewport(true);
        LinearLayout page = new LinearLayout(this) {
            @Override protected void onMeasure(int w, int h) {
                int max = ui.dp(ui.wide() ? 1100 : 640);
                if (MeasureSpec.getSize(w) > max) w = MeasureSpec.makeMeasureSpec(max, MeasureSpec.EXACTLY);
                super.onMeasure(w, h);
            }
        };
        page.setOrientation(LinearLayout.VERTICAL);
        page.setPadding(ui.dp(16), ui.dp(12), ui.dp(16), ui.dp(24));
        page.addView(header());
        LinearLayout columns = new LinearLayout(this);
        columns.setOrientation(layoutWide ? LinearLayout.HORIZONTAL : LinearLayout.VERTICAL);
        main = column();
        side = layoutWide ? column() : main;
        if (layoutWide) {
            LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(0, -2, 1);
            columns.addView(main, lp);
            lp = new LinearLayout.LayoutParams(0, -2, 1);
            lp.leftMargin = ui.dp(16);
            columns.addView(side, lp);
        } else {
            columns.addView(main, new LinearLayout.LayoutParams(-1, -2));
        }
        page.addView(columns);
        update = holder(main);
        permissions = holder(main);
        work = column();
        workTitle = ui.heading("");
        work.addView(workTitle);
        workBar = ui.progress();
        work.addView(workBar, new LinearLayout.LayoutParams(-1, ui.dp(8)));
        workText = ui.label("", 13, ui.text);
        work.addView(workText);
        workStop = ui.button(Texts.t(this, Texts.STOP), Ui.SECONDARY, this::askStop);
        work.addView(ui.buttons(workStop));
        work.setVisibility(View.GONE);
        distributions = holder(main);
        gameActions = holder(main);
        hooks.addLauncherActions(this, gameActions);
        gameActions.setVisibility(View.GONE);

        modNotice = holder(main);

        modNotice.setVisibility(View.GONE);

        renderer = holder(side);
        texturesBox = holder(side);
        options = holder(side);
        space = holder(side);
        files = holder(side);
        about = holder(side);
        scroll.addView(page, new FrameLayout.LayoutParams(-1, -2, Gravity.CENTER_HORIZONTAL));
        root.addView(scroll, new FrameLayout.LayoutParams(-1, -1));
        setContentView(root);
        ui.edgeToEdge(root);
    }

    private LinearLayout column() {
        LinearLayout c = new LinearLayout(this);
        c.setOrientation(LinearLayout.VERTICAL);
        return c;
    }

    private LinearLayout holder(LinearLayout parent) {
        LinearLayout h = column();
        parent.addView(h, new LinearLayout.LayoutParams(-1, -2));
        return h;
    }

    private TextView message(int section) {
        TextView view = notes.get(section);
        if (view == null) {
            view = ui.label("", 14, ui.accent);
            view.setVisibility(View.GONE);
            view.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
            notes.put(section, view);
        }
        return view;
    }

    private static void attach(LinearLayout parent, View view) {
        if (view.getParent() != null) ((ViewGroup) view.getParent()).removeView(view);
        parent.addView(view);
    }

    private LinearLayout notice(int section) {
        LinearLayout box = notices.get(section);
        if (box == null) {
            box = column();
            box.addView(message(section));
            notices.put(section, box);
        }
        return box;
    }

    private String textureState() {
        if (spec.textureBackend.isEmpty()) return "";
        if (textureScan == null || textureScanning || !textureSourceKey().equals(textureSource)) return Texts.t(this, Texts.CHECKING);
        if (textureScan.failure != null) return Texts.t(this, Texts.TEX_CHECK_FAILED);
        return textureScan.converted == 0 ? Texts.t(this, Texts.TEX_ORIGINALS)
            : Texts.fmt(this, Texts.TEX_STATUS, textureScan.converted == TextureBackend.ASTC ? "ASTC" : "ETC2");
    }

    /** Status stays outside the folding body, so progress and results remain visible. */
    private LinearLayout section(LinearLayout parent, int title) {
        LinearLayout card = ui.card(parent);
        boolean expanded = title == Texts.GAME_FILES ? filesExpanded : texturesExpanded;
        boolean folded = title == Texts.GAME_FILES || title == Texts.TEXTURES;
        if (folded) {
            List<String> required = originalFormats();
            Long caps = title == Texts.TEXTURES ? Launch.textureCaps(this, textureMode(), gpu) : null;
            Boolean supported = TextureFormats.supports(caps, required);
            /* Every format the game needs is supported: one short line in green instead of the list. */
            String support = title != Texts.TEXTURES ? null : required.isEmpty() ? Texts.t(this, Texts.TEX_UNKNOWN_SOURCE)
                : Boolean.TRUE.equals(supported) ? Texts.t(this, Texts.TEX_ALL_SUPPORTED)
                : Texts.fmt(this, supported == null ? Texts.TEX_UNCHECKED : Texts.TEX_MISSING,
                    String.join(", ", Boolean.FALSE.equals(supported) ? TextureFormats.missing(caps, required) : required));
            Spec.Mode mode = title == Texts.TEXTURES ? textureMode() : null;
            if (mode != null) support = Texts.t(this, Texts.SELECTED_RENDERER) + ": " + rendererTitle(mode) + "\n" + support;
            card.addView(ui.foldHeading(Texts.t(this, title), support,
                supported == null ? ui.muted : supported ? ui.good : ui.error, expanded, on -> {
                    if (title == Texts.GAME_FILES) filesExpanded = on;
                    else texturesExpanded = on;
                    refresh(title);
                }));
        } else card.addView(ui.heading(Texts.t(this, title)));
        if (title == Texts.TEXTURES && !spec.textureBackend.isEmpty()) card.addView(ui.label(textureState(), 13, ui.muted));
        LinearLayout body = column();
        Work.Job job = Work.current;
        boolean working = job != null && !job.finished && job.section == title;
        body.setVisibility((!folded || expanded) && !working && !(busy != null && busySection == title) ? View.VISIBLE : View.GONE);
        card.addView(body);
        attach(card, notice(title));
        if (working) {
            attach(card, work);
            work.setVisibility(View.VISIBLE);
        }
        return body;
    }

    private Spec.Mode textureMode() {
        return spec.mode(effectiveRenderer(selected));
    }

    private List<String> originalFormats() {
        return textureScan != null && textureScan.formats != null && textureSourceKey().equals(textureSource)
            ? textureScan.formats : spec.formats(selected);
    }

    private View header() {
        LinearLayout head = new LinearLayout(this);
        head.setGravity(Gravity.CENTER_VERTICAL);
        ImageView icon = new ImageView(this);
        icon.setImageDrawable(getApplicationInfo().loadIcon(getPackageManager()));
        head.addView(icon, new LinearLayout.LayoutParams(ui.dp(60), ui.dp(60)));
        LinearLayout names = column();
        names.setPadding(ui.dp(14), 0, 0, 0);
        TextView title = ui.label(Texts.of(this, spec.title), 25, ui.text);
        title.setTypeface(ui.titleFont);
        names.addView(title);
        String subtitle = Texts.of(this, spec.subtitle);
        if (!subtitle.isEmpty()) names.addView(ui.label(subtitle, 14, ui.muted));
        names.addView(ui.label(versionLine(), 12, ui.accent));
        head.addView(names, new LinearLayout.LayoutParams(0, -2, 1));
        return head;
    }

    /** "v0.7.0-touch (10) · build 2d965db7": what the player reports. */
    private String versionLine() {
        StringBuilder line = new StringBuilder(Texts.fmt(this, Texts.VERSION, Updates.installedName(this)))
            .append(" (").append(Updates.installedCode(this)).append(')');
        String commit = spec.buildText("commit");
        if (!commit.isEmpty()) line.append(" · ").append(Texts.fmt(this, Texts.BUILD, commit));
        return line.toString();
    }

    private static final int[] ALL_SECTIONS = {Texts.PERM_FILES, Texts.PLAY, Texts.GAME_FILES, Texts.RENDERER,
        Texts.TEXTURES, Texts.OPTIONS, Texts.SPACE, Texts.UPDATE_AVAILABLE, Texts.ABOUT};
    private boolean gameSettingsVisible;

    private void refresh() {
        rescanFiles();
        refresh(ALL_SECTIONS);
    }

    private LinearLayout group(int section) {
        switch (section) {
        case Texts.PERM_FILES: return permissions;
        case Texts.PLAY: return distributions;
        case Texts.GAME_FILES: return files;
        case Texts.RENDERER: return renderer;
        case Texts.OPTIONS: return options;
        case Texts.TEXTURES: return texturesBox;
        case Texts.SPACE: return space;
        case Texts.UPDATE_AVAILABLE: return update;
        default: return about;
        }
    }

    private void refresh(int... sections) {
        if (ui == null) return;
        if (touching) {
            for (int section : sections) refreshPending.add(section);
            return;
        }
        for (int section : sections) if (section == Texts.GAME_FILES) {
            boolean found = !initializing && ready(selected);
            gameActions.setVisibility(found ? View.VISIBLE : View.GONE);
            if (found != gameSettingsVisible) { gameSettingsVisible = found; sections = ALL_SECTIONS; }
            break;
        }
        boolean idle = idle();
        for (int section : sections) {
            if (!gameSettingsVisible && (section == Texts.RENDERER || section == Texts.TEXTURES
                    || section == Texts.OPTIONS)) {
                group(section).removeAllViews();
                continue;
            }
            View focused = group(section).findFocus();
            Object tag = focused != null ? focused.getTag() : null;
            switch (section) {
            case Texts.PERM_FILES: refreshPermissions(); break;
            case Texts.PLAY: refreshDistributions(idle); break;
            case Texts.GAME_FILES: {

                refreshFiles(idle);

                modCheckLine();

                String conflict = idle ? installationConflict() : null;
                if (conflict != null) note(conflict, true);
                break;
            }
            case Texts.RENDERER: refreshRenderer(); break;
            case Texts.OPTIONS: refreshOptions(); break;
            case Texts.TEXTURES: refreshTextures(idle); break;
            case Texts.SPACE: refreshSpace(idle); break;
            case Texts.UPDATE_AVAILABLE: refreshUpdate(); break;
            case Texts.ABOUT: refreshAbout(); break;
            }
            if (tag != null) {
                View next = group(section).findViewWithTag(tag);
                if (next != null) next.requestFocus();
            }
        }
    }

    /** Check every configured distribution before an automatic start can hide a conflict. */
    private String installationConflict() { return installed.conflict; }

    private void note(String text, boolean error) {
        note(Texts.GAME_FILES, text, error);
    }

    private void note(int section, String text, boolean error) {
        TextView view = message(section);
        boolean unchanged = (text == null ? view.getVisibility() == View.GONE : text.contentEquals(view.getText()))
            && view.getCurrentTextColor() == (error ? ui.error : ui.accent);
        view.setVisibility(text == null ? View.GONE : View.VISIBLE);
        view.setText(text);
        view.setTextColor(error ? ui.error : ui.accent);
        LinearLayout box = notice(section);
        if (unchanged) return;
        while (box.getChildCount() > 1) box.removeViewAt(1);
        if (!error || text == null) return;
        lastError = text;
        lastErrorTime = java.time.Instant.now().toString();
        final String savedError = lastError, savedErrorTime = lastErrorTime;
        background(() -> State.update(this, State.CHOICES, values -> {
            values.setProperty("lastError", savedError);
            values.setProperty("lastErrorTime", savedErrorTime);
        }), saved -> { }, null);
        List<TextView> actions = new ArrayList<>();
        if (section == Texts.GAME_FILES) {
            actions.add(recoveryButton(Texts.FOLDER, () -> pickFolder(selected)));
            actions.add(recoveryButton(Texts.OTHER_ARCHIVE, this::pickArchive));
        } else if (section == Texts.TEXTURES) {
            actions.add(recoveryButton(Texts.RETRY_CHECK, this::rescanTextures));
            if (text.startsWith(Texts.t(this, Texts.ARCHIVE_UNAVAILABLE)))
                actions.add(recoveryButton(Texts.OTHER_ARCHIVE, this::pickArchive));
        } else if (section == Texts.SPACE) {
            actions.add(recoveryButton(Texts.RETRY_CHECK, this::scanCleanup));
        } else if (section == Texts.ABOUT) {
            if (text.equals(Texts.t(this, Texts.E_CLIPBOARD)))
                actions.add(ui.button(Texts.t(this, Texts.COPY_DIAGNOSTICS), Ui.SECONDARY, this::copyDiagnostics));
            else if (spec.updates) actions.add(ui.button(Texts.t(this, Texts.RETRY_CHECK), Ui.SECONDARY, () -> checkUpdates(true)));
        }
        if (!actions.isEmpty()) box.addView(ui.buttons(actions.toArray(new TextView[0])));
    }

    private TextView recoveryButton(int title, Runnable action) {
        return ui.button(Texts.t(this, title), Ui.SECONDARY, () -> { if (idle()) action.run(); });
    }

    private void rescanTextures() {
        if (!idle() || textureScanning) return;
        textureScan = null;
        note(Texts.TEXTURES, null, false);
        refresh(Texts.TEXTURES, Texts.RENDERER);
    }

    private void error(String text) {
        note(text, true);
    }

    private void archiveError(Failure failure) {
        if (!failure.damagedArchive()) { error(Texts.failure(this, failure)); return; }
        LinearLayout body = new LinearLayout(this);
        body.setOrientation(LinearLayout.VERTICAL);
        int padding = ui.dp(24);
        body.setPadding(padding, ui.dp(8), padding, padding);
        body.addView(ui.label(Texts.t(this, Texts.ARCHIVE_DAMAGED), 16, ui.text));
        TextView reason = ui.label(Texts.fmt(this, Texts.ARCHIVE_TECHNICAL, failure.archiveReason(this)), 12, ui.muted);
        reason.setPadding(0, ui.dp(16), 0, 0);
        reason.setTextIsSelectable(true);
        body.addView(reason);
        ScrollView scroll = new ScrollView(this);
        scroll.addView(body);
        ui.show(ui.dialog().setTitle(Texts.t(this, Texts.IMPORT_ARCHIVE)).setView(scroll)
            .setPositiveButton(Texts.t(this, Texts.OK), null));
    }

    private void setBusy(String what) {
        setBusy(what == null ? busySection : Texts.GAME_FILES, what);
    }

    private void setBusy(int section, String what) {
        busySection = section;
        busy = what;
        note(section, what, false);
        if (what == null && section == Texts.GAME_FILES) rescanFiles();
        refresh(Texts.PLAY, Texts.GAME_FILES, Texts.TEXTURES, Texts.SPACE);
        if (section == Texts.RENDERER) refresh(Texts.RENDERER);
        if (section == Texts.ABOUT) refresh(Texts.ABOUT);
    }

    /** Runs work off the UI thread and hands its result (or failure) back to it. */
    private <T> void background(Callable<T> work, Done<T> done, Done<Throwable> failed) {
        background(work, done, failed, null);
    }

    private <T> Thread background(Callable<T> work, Done<T> done, Done<Throwable> failed, Done<T> discard) {
        Thread thread = new Thread(() -> {
            T result = null;
            Throwable error = null;
            try { result = work.call(); } catch (Throwable e) { error = e; }
            final T value = result;
            final Throwable problem = error;
            handler.post(() -> {
                if (isFinishing() || isDestroyed()) {
                    if (problem == null && discard != null) discard.accept(value);
                    return;
                }
                if (problem == null) done.accept(value);
                else if (failed != null) failed.accept(problem);
                else android.util.Log.w("Launcher", "background: " + problem, problem);
            });
        }, "launcher-ui");
        thread.start();
        return thread;
    }

    /* ------------------------------------------------------- permissions */

    private boolean needsAllFiles() { return needsAllFiles(selected); }

    private boolean needsAllFiles(Spec.Distribution distribution) {
        if (!spec.allFilesAccess) return false;
        for (Spec.Part p : distribution.parts) {
            String archive = Install.mount(this, distribution, p);
            if (archive.startsWith("content:")) continue;
            File source = archive.isEmpty() ? Install.folder(this, spec, distribution, p) : new File(archive);
            if (!Storage.own(this, source)) return true;
        }
        return false;
    }

    private void refreshPermissions() {
        permissions.removeAllViews();
        if (needsAllFiles() && !Storage.allFiles(this)) {
            LinearLayout card = ui.card(permissions);
            card.addView(ui.label(Texts.t(this, Texts.PERM_FILES), 15, ui.text));
            card.addView(ui.buttons(ui.button(Texts.t(this, Texts.ALLOW), Ui.SECONDARY, () -> Storage.requestAllFiles(this, ASK_PERMISSION))));
        }
        if (spec.localNetwork && !Storage.granted(this, Storage.LOCAL_NETWORK)) {
            LinearLayout card = ui.card(permissions);
            card.addView(ui.label(Texts.t(this, Texts.PERM_LAN), 15, ui.text));
            card.addView(ui.buttons(ui.button(Texts.t(this, Texts.ALLOW), Ui.SECONDARY,
                () -> requestPermissions(new String[] {Storage.LOCAL_NETWORK}, ASK_PERMISSION))));
        }
    }

    @Override public void onRequestPermissionsResult(int request, String[] names, int[] results) {
        super.onRequestPermissionsResult(request, names, results);
        Spec.Distribution next = pendingPlay;
        Work.Job job = pendingJob;
        pendingPlay = null;
        pendingJob = null;
        /* The start or the work goes on whatever the answer. */
        if (job != null) runJob(job);
        else if (next != null) play(next);
        else { refresh(); resumeFolderPicker(); }
        scheduleSaveScan();
        resumeSaveDialog();
        scheduleMisplaced();
    }

    /** Whether a permission is still to be asked once per install (the system's dialog then follows
     *  the launcher's own explanation): the local network for LAN games, notifications for long work. */
    private boolean unasked(String permission, String key) {
        return Storage.known(this, permission) && !Storage.granted(this, permission)
            && !"1".equals(State.get(this, State.CHOICES, key, "0"));
    }

    private void askOnce(String permission, String key) {
        if (!unasked(permission, key)) return;
        State.put(this, State.CHOICES, key, "1");
        requestPermissions(new String[] {permission}, ASK_PERMISSION);
    }

    /** Notifications are asked right before the first long work, from its confirmation. */
    private boolean notificationsUnasked() {
        return Build.VERSION.SDK_INT >= 33 && unasked(Storage.NOTIFICATIONS, "asked.notifications");
    }

    /** The confirmation's text, with the reason for the notification request that follows it. */
    private String withNotificationNote(String text) {
        return notificationsUnasked() ? text + "\n\n" + Texts.t(this, Texts.PERM_NOTIFY) : text;
    }

    /* ----------------------------------------------------- distributions */

    private void refreshDistributions(boolean idle) {
        distributions.removeAllViews();
        for (Spec.Distribution d : spec.distributions) {
            LinearLayout card = ui.card(distributions);
            boolean chosen = d == selected && spec.distributions.size() > 1;
            TextView title = ui.label(Texts.of(this, d.title) + (d.version.isEmpty() ? "" : "  " + d.version), 18,
                chosen ? ui.accent : ui.text);
            title.setTypeface(ui.bold);
            card.addView(title);
            if (d == selected) attach(card, notice(Texts.PLAY));
            /* By the package manager: loading the game's class here would load its native library. */
            boolean present = Launch.present(this, d);
            boolean access = !needsAllFiles(d) || Storage.allFiles(this);
            boolean ready = !initializing && present && access && ready(d);
            boolean running = Launch.running(this, d);
            boolean chooseFiles = present && !ready(d) && !running && !initializing && !scanningFiles
                && spec.hasDownloadArchivePrefixes();
            String status;
            if (!present) status = Texts.t(this, Texts.NOT_IN_BUILD);
            else if (initializing || scanningFiles || (gpu == null && needsGpu(d))) status = Texts.t(this, Texts.CHECKING);
            else if (ready) status = Texts.t(this, Texts.READY);
            else if (d.parts.stream().anyMatch(installed.unavailableArchives::contains))
                status = Texts.t(this, Texts.ARCHIVE_UNAVAILABLE);
            else if (chooseFiles) status = Texts.t(this, Texts.CHOOSE_GAME_FILES);
            else if (!access) status = Texts.t(this, Texts.NEEDS_FILES_ACCESS);
            else status = Texts.fmt(this, Texts.MISSING, missingSummary(d)) + "\n" + Texts.t(this, Texts.CHOOSE_GAME_FILES);
            card.addView(ui.label(status, 13, ready ? ui.good : ui.muted));
            String languageNotice = ready ? gameLanguageNotice(d) : null;
            if (languageNotice != null) card.addView(ui.label(languageNotice, 13, Ui.WARNING));
            if (chooseFiles) addGameDataActions(card, d);
            Failure.Explanation failure = running ? null : Failure.game(this, spec, d);
            if (failure != null) {
                TextView crashLine = ui.label(Texts.t(this, Texts.LAST_CRASH) + " · " + failure.shortCause, 13, ui.error);
                /* The line is the way back to the report after it was dismissed, and for a game that is
                   not the selected one (a direct am start of the other edition). */
                crashLine.setOnClickListener(v -> openGameFailure(d, failure));
                card.addView(crashLine);
                if (Failure.unseen(this, "game." + d.id, failure))
                    handler.post(() -> { if (visible && !failureShowing) failureOffer(); });
            }
            String refused = failure == null ? null : Launch.refusal(this, d);
            if (refused != null) {
                card.addView(ui.label(refused, 13, ui.error));
                if ("1".equals(State.get(this, State.launch(d.id), "storageFailure", ""))) {
                    card.addView(ui.buttons(recoveryButton(Texts.STORAGE_SETTINGS, () -> {
                        if (Build.VERSION.SDK_INT >= 30) Storage.requestAllFiles(this, ASK_PERMISSION);
                        else Storage.appSettings(this);
                    })));
                }
            }
            if (d == selected) {
                Failure.Explanation launcherFailure = Failure.launcher(this);
                if (Failure.unseen(this, "launcher", launcherFailure)) card.addView(ui.label(Failure.launcherCard(this, launcherFailure), 13, ui.error));
            }
            if (!chooseFiles) {
                TextView play = ui.button(Texts.t(this, running ? Texts.RETURN : Texts.PLAY), Ui.PRIMARY, d.theme,
                    () -> { if (running && !initializing) {
                        if (!Launch.resume(this, d)) offerGameSwitch(d);
                    } else play(d); });
                card.addView(ui.buttons(play));
                Ui.enable(play, ((initializing || scanningFiles) && present && access && busy == null && !Work.blocksPlay()) ||
                    (playReady() && (ready || running) && (running || gpu != null || !needsGpu(d))));
                if (ready || running) ui.attention(play, true);
            }
            if (idle && spec.distributions.size() > 1) card.setOnClickListener(v -> {
                if (selected != d) {
                    note(Texts.PLAY, null, false);
                    textureScan = null;
                    note(Texts.TEXTURES, null, false);
                }
                selected = d;
                if (ready(d)) checkRenderer();
                refresh(Texts.PLAY, Texts.GAME_FILES, Texts.RENDERER, Texts.OPTIONS, Texts.TEXTURES, Texts.SPACE);
            });
        }
    }

    private String missingSummary(Spec.Distribution d) {
        List<String> names = new ArrayList<>();
        for (Spec.Part p : d.parts) {
            if (!Install.mount(this, d, p).isEmpty()) continue;
            List<String> missing = missing(d, p);
            if (missing.isEmpty()) continue;
            String list = missing.size() > 3 ? String.join(", ", missing.subList(0, 3)) + "…" : String.join(", ", missing);
            names.add(d.parts.size() > 1 ? Texts.of(this, p.title) + " (" + list + ")" : list);
        }
        return String.join("; ", names);
    }

    private void play(Spec.Distribution d) {
        if ((initializing || scanningFiles) && busy == null && !Work.blocksPlay()) {
            selected = d;
            autoLaunchPending = false;
            playRequestedPending = true;
            android.util.Log.i("Launcher", "Play queued during file scan: " + d.id);
            note(Texts.PLAY, Texts.t(this, Texts.CHECKING), false);
            return;
        }
        if (!playReady()) return;
        if (gpu == null && needsGpu(d)) {
            note(Texts.PLAY, Texts.t(this, Texts.R_CHECKING), false);
            return;
        }
        if (selected != d) {
            note(Texts.PLAY, null, false);
            selected = d;
            textureScan = null;
            refresh(Texts.PLAY, Texts.GAME_FILES, Texts.RENDERER, Texts.OPTIONS, Texts.TEXTURES, Texts.SPACE);
        }
        if (needsAllFiles() && !Storage.allFiles(this)) { Storage.requestAllFiles(this, ASK_PERMISSION); return; }
        if (!ready(d)) return;
        if (spec.localNetwork && unasked(Storage.LOCAL_NETWORK, "asked.lan")) { explainLan(d); return; }
        Spec.Option offer = offerDue(d);
        if (offer != null) { offerOption(d, offer); return; }
        if (Probe.running(this) && probeDecides(d)) {
            /* A few seconds at most: the driver check decides whether the chosen DXVK mode runs. */
            setBusy(Texts.PLAY, Texts.t(this, Texts.R_CHECKING));
            handler.postDelayed(() -> { if (!isFinishing()) { setBusy(null); play(d); } }, PROBE_POLL_MS);
            return;
        }
        if (offerBeforeStart(d)) return;
        if (!offerTextures(d) && !offerModTextures(d)) startEdition(d);
    }

    /** The game's one-time question, after every other gate and before the texture offer.
     *  True: a dialog is up, or the answer could not be saved. */
    private boolean offerBeforeStart(Spec.Distribution d) {
        String[] text;
        try {
            text = hooks.startOffer(this, d.id);
        } catch (RuntimeException e) {
            android.util.Log.w("Launcher", "start offer: " + e);
            return false;
        }
        if (text == null || text.length != 4) return false;
        if (startOfferShowing) return true;
        String[] extra = null;
        if (etc2OfferAvailable(d)) {
            try {
                extra = hooks.startOfferEtc2(this, d.id);
            } catch (RuntimeException e) {
                android.util.Log.w("Launcher", "start offer: " + e);
            }
        }
        startOfferShowing = true;
        if (extra != null && extra.length == 5) showEtc2Offer(d, extra, text[3]);
        else ui.show(ui.dialog().setTitle(text[0]).setMessage(text[1])
            .setPositiveButton(text[2], (dlg, w) -> answerStartOffer(d, true, false, false))
            .setNegativeButton(text[3], (dlg, w) -> answerStartOffer(d, false, false, false))
            .setOnCancelListener(dlg -> startOfferShowing = false));
        return true;
    }

    /** Both choices default to on. Not now declines both and starts the game. Back asks again. */
    private void showEtc2Offer(Spec.Distribution d, String[] extra, String decline) {
        boolean[] graphics = {true}, textures = {true};
        LinearLayout box = column();
        box.setPadding(ui.dp(20), ui.dp(8), ui.dp(20), ui.dp(8));
        box.addView(ui.toggle(extra[3], null, true, on -> graphics[0] = on));
        box.addView(ui.toggle(extra[4], null, true, on -> textures[0] = on));
        ui.show(ui.dialog().setTitle(extra[0]).setMessage(extra[1]).setView(box)
            .setPositiveButton(extra[2], (dlg, w) -> answerStartOffer(d, graphics[0], textures[0], true))
            .setNegativeButton(decline, (dlg, w) -> answerStartOffer(d, false, false, true))
            .setOnCancelListener(dlg -> startOfferShowing = false));
    }

    /** Probed formats, ETC2 supported, DXT/BC known missing, converter in the APK, and no cache yet.
     *  A missing scan still offers. No caps report keeps the plain graphics question. */
    private boolean etc2OfferAvailable(Spec.Distribution d) {
        Spec.Mode mode = textureMode();
        if (mode == null || textureBackend() == null) return false;
        Long caps = Launch.textureCaps(this, mode, gpu);
        if (caps == null) return false;
        boolean etc2 = Boolean.TRUE.equals(TextureFormats.supports(caps, spec.etc2Formats));
        boolean nativeBcUnsupported = Boolean.FALSE.equals(TextureFormats.supports(caps, originalFormats()));
        boolean already = textureScan != null && textureScan.converted != 0;
        boolean converter = false;
        try {
            converter = new File(getApplicationInfo().nativeLibraryDir, "libs2texconv.so").isFile();
        } catch (RuntimeException e) {
            android.util.Log.w("Launcher", "etc2 offer: " + e);
        }
        try {
            return hooks.offerEtc2(this, d.id, true, etc2, nativeBcUnsupported, already, converter);
        } catch (RuntimeException e) {
            android.util.Log.w("Launcher", "etc2 offer: " + e);
            return false;
        }
    }

    private void clearOfferTexture() {
        playAfterTextures = null;
        offerTextureJob = null;
        if (!State.get(this, State.CHOICES, OFFER_ETC2_LAUNCH, "").isEmpty())
            State.put(this, State.CHOICES, OFFER_ETC2_LAUNCH, null);
    }

    /** The generic texture question uses this key. Answering the combined dialog writes it, so Play
     *  does not ask about ETC2 a second time. */
    private void rememberTextureOffer() {
        Spec.Mode mode = textureMode();
        Long caps = mode == null ? null : Launch.textureCaps(this, mode, gpu);
        if (mode == null || caps == null) return;
        List<String> formats = originalFormats();
        if (formats.isEmpty()) return;
        List<String> missing = TextureFormats.missing(caps, formats);
        if (missing.isEmpty()) return;
        String key = "textureOffer." + textureSourceKey() + "." + mode.id + "." + String.join(",", missing);
        if (!State.put(this, State.CHOICES, key, "1"))
            android.util.Log.w("Launcher", "etc2 offer: could not remember the texture question");
    }

    private void answerStartOffer(Spec.Distribution d, boolean accept, boolean convertEtc2, boolean rememberTextures) {
        startOfferShowing = false;
        boolean saved;
        try {
            saved = hooks.startOfferAnswer(this, d.id, accept);
        } catch (RuntimeException e) {
            android.util.Log.w("Launcher", "start offer: " + e);
            saved = false;
        }
        if (!saved) {
            note(Texts.PLAY, Texts.t(this, Texts.E_SAVE_OPTION), true);
            return;
        }
        if (rememberTextures) rememberTextureOffer();
        if (convertEtc2 && textureBackend() != null) {
            Work.Job job = textureJob(textures, textureRoot(), null, TextureBackend.ETC2, textureSources());
            playAfterTextures = d;
            offerTextureJob = job;
            if (!State.put(this, State.CHOICES, OFFER_ETC2_LAUNCH, d.id))
                android.util.Log.w("Launcher", "etc2 offer: could not remember the launch");
            confirmJob(job, this::clearOfferTexture);
            return;
        }
        play(d);
    }

    /** Find only another edition's live own-UID process, even without a surviving task. */
    private android.app.ActivityManager.RunningAppProcessInfo otherGameProcess(Spec.Distribution next) {
        android.app.ActivityManager manager = (android.app.ActivityManager) getSystemService(ACTIVITY_SERVICE);
        List<android.app.ActivityManager.RunningAppProcessInfo> processes = manager.getRunningAppProcesses();
        String target = Launch.process(this, next);
        if (processes != null) for (android.app.ActivityManager.RunningAppProcessInfo process : processes) {
            if (process.uid != android.os.Process.myUid() || process.pid == android.os.Process.myPid()
                    || process.processName.equals(target)) continue;
            for (Spec.Distribution d : spec.distributions)
                if (process.processName.equals(Launch.process(this, d))
                        && Launch.processRunning(this, d)) return process;
        }
        return null;
    }

    private boolean offerGameSwitch(Spec.Distribution next) {
        return showGameSwitch(next, false);
    }

    private boolean showGameSwitch(Spec.Distribution next, boolean returnUnavailable) {
        android.app.ActivityManager.RunningAppProcessInfo process = otherGameProcess(next);
        Spec.Distribution previous = null;
        if (process != null) {
            for (Spec.Distribution d : spec.distributions)
                if (process.processName.equals(Launch.process(this, d))) { previous = d; break; }
        } else if (Launch.processRunning(this, next)) previous = next;
        if (previous == null) return false;
        if (switchShowing) return true;
        Spec.Distribution old = previous;
        String a = Texts.of(this, old.title), b = Texts.of(this, next.title);
        boolean canReturn = !returnUnavailable && Launch.running(this, old);
        switchShowing = true;
        android.app.AlertDialog.Builder builder = ui.dialog().setTitle(Texts.fmt(this, Texts.SWITCH_TITLE, a))
            .setMessage((canReturn ? "" : Texts.t(this, Texts.SWITCH_NO_TASK) + "\n\n")
                + Texts.t(this, Texts.SWITCH_WARNING))
            .setNeutralButton(Texts.fmt(this, Texts.SWITCH_START, a, b), (dialog, which) -> {
                switchShowing = false;
                setBusy(Texts.PLAY, Texts.t(this, Texts.SWITCH_WAIT));
                // Recheck identity and UID before killing: the dialog may have been open a long time.
                android.app.ActivityManager manager = (android.app.ActivityManager) getSystemService(ACTIVITY_SERVICE);
                List<android.app.ActivityManager.RunningAppProcessInfo> live = manager.getRunningAppProcesses();
                String name = Launch.process(this, old);
                if (live != null) for (android.app.ActivityManager.RunningAppProcessInfo p : live)
                    if (p.uid == android.os.Process.myUid() && p.pid != android.os.Process.myPid()
                            && p.processName.equals(name)) android.os.Process.killProcess(p.pid);
                long deadline = android.os.SystemClock.elapsedRealtime() + 10000;
                if (old == next) waitForGameExit(next, deadline);
                else waitForOtherGame(next, deadline);
            })
            .setNegativeButton(Texts.t(this, Texts.CANCEL), (dialog, which) -> switchShowing = false)
            .setOnCancelListener(dialog -> switchShowing = false);
        if (canReturn) builder.setPositiveButton(Texts.fmt(this, Texts.SWITCH_RETURN, a), (dialog, which) -> {
            switchShowing = false;
            // A task can disappear while the dialog is open. Never synthesize a replacement.
            if (!Launch.resume(this, old)) showGameSwitch(next, true);
        });
        ui.show(builder);
        return true;
    }

    private void waitForGameExit(Spec.Distribution next, long deadline) {
        if (isFinishing() || isDestroyed()) return;
        if (!Launch.processRunning(this, next)) {
            setBusy(null);
            startEdition(next);
        } else if (android.os.SystemClock.elapsedRealtime() >= deadline) {
            setBusy(null);
            note(Texts.PLAY, Texts.t(this, Texts.SWITCH_TIMEOUT), true);
        } else handler.postDelayed(() -> waitForGameExit(next, deadline), 100);
    }

    private void waitForOtherGame(Spec.Distribution next, long deadline) {
        if (isFinishing() || isDestroyed()) return;
        if (otherGameProcess(next) == null) {
            setBusy(null);
            startEdition(next);
        } else if (android.os.SystemClock.elapsedRealtime() >= deadline) {
            setBusy(null);
            note(Texts.PLAY, Texts.t(this, Texts.SWITCH_TIMEOUT), true);
        } else handler.postDelayed(() -> waitForOtherGame(next, deadline), 100);
    }

    private boolean startEdition(Spec.Distribution d) {

        if (modCheck != null) modCheck.cancel();

        String renderer = effectiveRenderer(d);

        String problem = rendererProblem(d, renderer);
        if (problem != null) {
            note(Texts.PLAY, problem, true);
            return false;
        }
        if (offerGameSwitch(d)) return false;
        if (!Launch.invalidateStoriesPreparations(this, d.id, false)) {
            note(Texts.PLAY, Texts.t(this, Texts.GAME_RUNNING), true); return false;
        }
        try {
            Launch.start(this, d, renderer, hooks);
            finishAfterLaunch = true;
            return true;
        } catch (ActivityNotFoundException e) {
            note(Texts.PLAY, Texts.t(this, Texts.NOT_IN_BUILD), true);
            return false;
        }
    }

    private String rendererProblem(Spec.Distribution d, String id) {
        if (!needsGpu(d) || d.renderers.isEmpty()) return null;
        if (gpu == null) return Texts.t(this, Texts.CHECKING);
        Renderers.Status status = Renderers.status(rendererStatuses(d), id);
        if (status == null) return Texts.t(this, Texts.R_UNFIT);
        return status.available && (status.verified || id.equals(Renderers.explicitChoice(this, spec, d, hooks)))
            ? null : status.reason;
    }

    /** Whether the renderer this start would use waits for the driver check. */
    private boolean probeDecides(Spec.Distribution d) {
        Spec.Mode mode = spec.mode(Renderers.chosen(this, spec, d, hooks));
        return mode != null && mode.vulkanKind() && d.renderers.contains(mode.id);
    }

    /** A bool option of port.json with an "offer" for this distribution that is off, was never set by
     *  the player and was not offered before; null if none. */
    private Spec.Option offerDue(Spec.Distribution d) {
        for (Spec.Option o : spec.options(d.id)) {
            if (o.offer == null || !"bool".equals(o.type) || (o.arm64Only && !android.os.Process.is64Bit())) continue;
            if (State.get(this, State.CHOICES, EditionChoices.optionKey(o), null) != null) continue;
            if ("1".equals(State.get(this, State.CHOICES, "offered." + o.key, ""))) continue;
            if (Renderers.on(Launch.option(this, o))) continue;
            return o;
        }
        return null;
    }

    /** port.json "offer": once, before a start, the option's question ("Turn on" saves it on, "Not now"
     *  keeps it off); either answer goes on to the game, and the player's switch in the options
     *  shows the choice. Back closes the question without a start; Play asks it again. */
    private void offerOption(Spec.Distribution d, Spec.Option o) {
        ui.show(ui.dialog().setTitle(Texts.of(this, o.title)).setMessage(Texts.of(this, o.offer))
            .setPositiveButton(Texts.t(this, Texts.ENABLE), (dlg, w) -> {
                if (!saveChoices(values -> {
                    values.setProperty("offered." + o.key, "1");
                    values.setProperty(EditionChoices.optionKey(o), "1");
                })) return;
                refresh(Texts.OPTIONS, Texts.RENDERER, Texts.TEXTURES, Texts.PLAY);
                play(d);
            })
            .setNegativeButton(Texts.t(this, Texts.NOT_NOW), (dlg, w) -> {
                if (!saveChoice("offered." + o.key, "1")) return;
                play(d);
            }));
    }

    /** Before the system's "Nearby devices" request on Android 17: what the local network is for.
     *  Asked once; "Not now" and the system's answer both go on to the game. */
    private void explainLan(Spec.Distribution d) {
        ui.show(ui.dialog().setTitle(Texts.t(this, Texts.LAN_TITLE)).setMessage(Texts.t(this, Texts.LAN_WHY))
            .setPositiveButton(Texts.t(this, Texts.CONTINUE), (dlg, w) -> {
                State.put(this, State.CHOICES, "asked.lan", "1");
                pendingPlay = d;
                requestPermissions(new String[] {Storage.LOCAL_NETWORK}, ASK_PERMISSION);
            })
            .setNegativeButton(Texts.t(this, Texts.NOT_NOW), (dlg, w) -> {
                State.put(this, State.CHOICES, "asked.lan", "1");
                play(d);
            }));
    }

    /** Holds an automatic start while an unseen failure is waiting for the window or its dialog is open.
     *  A crash of either edition is offered, not only the selected card: a direct start of the other
     *  game used to leave the report on the card with nothing opening it. */
    private boolean failureOffer() {
        if (failureShowing) return true;
        if (finishAfterLaunch || isFinishing() || isDestroyed()) return false;
        Failure.Explanation failure = Failure.launcher(this);
        String slot = "launcher";
        Spec.Distribution owner = selected;
        if (!Failure.unseen(this, slot, failure)) {
            if (initializing) return false;
            failure = null;
            for (Spec.Distribution each : spec.distributions) {
                if (scanningFiles && each == selected) continue;
                if (Launch.running(this, each)) continue;
                Failure.Explanation game = Failure.game(this, spec, each);
                String gameSlot = "game." + each.id;
                if (!Failure.unseen(this, gameSlot, game) || (game.renderer != null && game.renderer.answered)) continue;
                failure = game;
                slot = gameSlot;
                owner = each;
                break;
            }
            if (failure == null) return false;
        }
        if (!visible || !hasWindowFocus()) return true;
        boolean rendererOffer = Failure.rendererOffer(failure);
        if (rendererOffer && (busy != null || Work.busy()
                || (gpu == null && needsGpu(owner)) || Probe.running(this))) return true;

        failureShowing = true;
        autoLaunchPending = playRequestedPending = false;
        if (rendererOffer) {
            showRendererFailure(owner, failure);
        } else {
            android.app.AlertDialog.Builder dialog = Failure.dialog(this, ui, failure, null)
                .setPositiveButton(Texts.t(this, Texts.OK), null)
                .setOnDismissListener(dlg -> {
                    failureShowing = false;
                    handler.post(() -> { if (visible) failureOffer(); });
                });
            showFailureDialog(dialog, failure, slot.startsWith("game."), owner);
        }
        /* The renderer offer counts as seen once answered (RendererFailure.answered): a window recreated while it is
           up offers it again. */
        if (!rendererOffer) Failure.shown(this, slot, failure);
        return true;
    }

    /** The crash line on a distribution card: the same report the automatic offer uses. */
    private void openGameFailure(Spec.Distribution d, Failure.Explanation failure) {
        if (failureShowing || failure == null || ui == null) return;
        failureShowing = true;
        autoLaunchPending = playRequestedPending = false;
        if (Failure.rendererOffer(failure)) {
            showRendererFailure(d, failure);
            return;
        }
        android.app.AlertDialog.Builder dialog = Failure.dialog(this, ui, failure, null)
            .setPositiveButton(Texts.t(this, Texts.OK), null)
            .setOnDismissListener(dlg -> {
                failureShowing = false;
                handler.post(() -> { if (visible) failureOffer(); });
            });
        showFailureDialog(dialog, failure, true, d);
        Failure.shown(this, "game." + d.id, failure);
    }

    private void showRendererFailure(Spec.Distribution d, Failure.Explanation failure) {
        Renderers.Status next = Renderers.next(rendererStatuses(d), failure.renderer.renderer);
        String nextTitle = next == null ? null : rendererTitle(next.mode);
        String offer = next == null ? Texts.t(this, Texts.RF_NONE) : Texts.fmt(this, Texts.RF_OFFER, nextTitle);
        android.app.AlertDialog.Builder dialog = Failure.dialog(this, ui, failure, offer)
            .setOnCancelListener(dlg -> answerRendererFailure(d, null));
        if (next == null) {
            dialog.setPositiveButton(Texts.t(this, Texts.OK), (dlg, w) -> answerRendererFailure(d, null));
        } else {
            String id = next.mode.id;
            dialog.setPositiveButton(Failure.start(this), (dlg, w) -> answerRendererFailure(d, id))
                .setNegativeButton(Texts.t(this, Texts.CANCEL), (dlg, w) -> answerRendererFailure(d, null));
        }
        showFailureDialog(dialog, failure, false, d);
    }

    private void showFailureDialog(android.app.AlertDialog.Builder dialog, Failure.Explanation failure,
                                   boolean gameFailure, Spec.Distribution game) {
        String id = game != null ? game.id : selected.id;
        java.util.function.Consumer<android.app.AlertDialog> actions = gameFailure
                && "68".equals(State.get(this, State.launch(id), "exit", ""))
                ? hooks.failureActions(this, id, dialog) : null;
        android.app.AlertDialog shown = ui.show(dialog);
        if (actions != null) actions.accept(shown);
        else Failure.bindCopy(shown, () -> copyDiagnostics(failure));
    }

    /** next: the renderer the player starts, saved as the distribution's choice exactly as the renderer card
     *  saves it, then the normal Play path (its texture checks and offers for that renderer); null (Cancel, OK,
     *  back): nothing changes. Either way the offer is not repeated for this start. */
    private void answerRendererFailure(Spec.Distribution d, String next) {
        failureShowing = false;
        autoLaunchPending = playRequestedPending = false;
        RendererFailure.answered(this, d);
        if (next == null) {
            refresh(Texts.PLAY);
            return;
        }
        if (!saveRenderer(d, next)) return;
        refresh(Texts.RENDERER, Texts.TEXTURES, Texts.PLAY);
        play(d);
    }

    /** The HyperOS tip (port.json "hyperosNotice", HyperOs): once per launcher process, for a start
     *  from the icon on HyperOS, before the automatic start, so that a player whose game stutters
     *  learns about Game Turbo first. It waits for an idle launcher with file access (an automatic
     *  start needs both as well) and never covers another dialog or a system request: without
     *  this window's focus it waits for the focus (onWindowFocusChanged) and holds the automatic
     *  start back meanwhile. True while it holds the start back. */
    private boolean hyperOsTip() {
        if (!hyperosPending) return false;
        if (!HyperOs.due(this, spec)) {
            hyperosPending = false;
            return false;
        }
        if (busy != null || Work.busy() || (needsAllFiles() && !Storage.allFiles(this))) return false;
        if (!hasWindowFocus()) return true;
        hyperosPending = false;
        HyperOs.shown();
        showHyperOs();
        return true;
    }

    private void showHyperOs() {
        String log = null;
        try {
            log = hooks.logFile(this, selected.id);
        } catch (RuntimeException e) {
            android.util.Log.w("Launcher", "hooks logFile: " + e);
        }
        int vendor = HyperOs.vendor(), column = Texts.column(this);
        String system = HyperOs.system(vendor, Build.MANUFACTURER), tool = HyperOs.tool(vendor, column);
        LinearLayout body = column();
        body.setPadding(ui.dp(24), ui.dp(8), ui.dp(24), ui.dp(8));
        body.addView(ui.label(Texts.fmt(this, Texts.HYPEROS_WHY, system, HyperOs.advice(vendor, column)), 15, ui.text));
        if (log != null && !log.isEmpty()) {
            /* Selectable: the player copies the path into a bug report. */
            TextView path = ui.label(Texts.fmt(this, Texts.HYPEROS_LOG, log), 13, ui.muted);
            path.setTextIsSelectable(true);
            path.setPadding(0, ui.dp(12), 0, ui.dp(2));
            body.addView(path);
        }
        ScrollView scroll = new ScrollView(this);
        scroll.addView(body);
        /* "Don't show again" is a check box under the text, not a third button: three buttons do
           not fit in one row, and on a short landscape screen (2780x1264) the stacked button bar
           had to be scrolled to reach it. The text takes what is left (weight) and scrolls. */
        android.widget.CheckBox never = new android.widget.CheckBox(this);
        never.setText(Texts.t(this, Texts.HYPEROS_NEVER));
        never.setTextColor(ui.text);
        never.setButtonTintList(android.content.res.ColorStateList.valueOf(ui.accent));
        never.setMinHeight(ui.dp(48));
        LinearLayout content = column();
        content.addView(scroll, new LinearLayout.LayoutParams(-1, 0, 1));
        LinearLayout.LayoutParams below = new LinearLayout.LayoutParams(-2, -2);
        below.setMargins(ui.dp(20), ui.dp(4), ui.dp(24), 0);
        content.addView(never, below);
        android.app.AlertDialog.Builder dialog = ui.dialog().setTitle(Texts.fmt(this, Texts.HYPEROS_TITLE, system)).setView(content)
            .setNegativeButton(Texts.t(this, Texts.HYPEROS_CLOSE), (dlg, w) -> hyperOsClosed(never.isChecked()))
            .setOnCancelListener(dlg -> hyperOsClosed(never.isChecked()));
        /* Only a tool with a known way in gets the button (HyperOs.tool). */
        if (tool != null) dialog.setPositiveButton(Texts.fmt(this, Texts.HYPEROS_OPEN, tool), (dlg, w) -> hyperOsOpen(never.isChecked()));
        ui.show(dialog);
    }

    /** "Close" or "back", with "Don't show again" checked or not: the start goes on as it would
     *  have without the tip. */
    private void hyperOsClosed(boolean never) {
        if (never) saveChoice(HyperOs.NEVER, "1");
        if (isFinishing() || isDestroyed()) return;
        if (!launchWhenReady() && never) refresh(Texts.ABOUT);
    }

    /** "Open Game Turbo" (or the device's tool): no automatic start, so that the player comes back
     *  to the launcher, whose About switch then shows a checked "Don't show again". */
    private void hyperOsOpen(boolean never) {
        if (never) saveChoice(HyperOs.NEVER, "1");
        autoLaunchPending = playRequestedPending = false;
        if (!HyperOs.open(this)) hyperOsFailed();
        if (never && !isFinishing() && !isDestroyed()) refresh(Texts.ABOUT);
    }

    private void hyperOsFailed() {
        int vendor = HyperOs.vendor();
        ui.show(ui.dialog().setTitle(Texts.fmt(this, Texts.HYPEROS_TITLE, HyperOs.system(vendor, Build.MANUFACTURER)))
            .setMessage(Texts.fmt(this, Texts.HYPEROS_FAILED, HyperOs.tool(vendor, Texts.column(this))))
            .setPositiveButton(Texts.t(this, Texts.OK), null));
    }

    /* -------------------------------------------------------- game files */

    private boolean allFixed() {
        for (Spec.Part p : selected.parts) if (!p.fixed) return false;
        return true;
    }

    private Object folderTitle(Spec.Distribution distribution) {
        if (distribution.parts.size() == 1 && distribution.parts.get(0).folderTitle != null)
            return distribution.parts.get(0).folderTitle;
        return distribution.title;
    }

    private void refreshFiles(boolean idle) {
        files.removeAllViews();
        boolean needsFiles = !initializing && Launch.present(this, selected) && !ready(selected) && !Launch.running(this, selected);
        if (!initializing) {
            if (needsFiles && !selected.id.equals(promptedFiles)) filesExpanded = true;
            else if (!needsFiles && promptedFiles != null) filesExpanded = false;
            promptedFiles = needsFiles ? selected.id : null;
        }
        LinearLayout card = section(files, Texts.GAME_FILES);
        if (!filesExpanded) return;
        java.util.Set<String> shown = new java.util.HashSet<>();
        if (!initializing) for (Spec.Distribution d : spec.distributions) for (Spec.Part p : d.parts) {
            if (!shown.add(Install.key(d, p))) continue;
            File folder = Install.folder(this, spec, d, p);
            String mount = Install.mount(this, d, p);
            List<String> missing = mount.isEmpty() ? missing(d, p) : new ArrayList<>();
            if (spec.distributions.size() > 1 || d.parts.size() > 1)
                card.addView(ui.label(Texts.of(this, p.folderTitle)
                    + (d.parts.size() > 1 ? " — " + Texts.of(this, p.title) : ""), 15, ui.text));
            /* The folder once; a fixed part says so without repeating it. */
            card.addView(ui.label(mount.isEmpty() ? folder.getPath() : Uri.decode(mount), 12, ui.muted));
            if (installed.unavailableArchives.contains(p))
                card.addView(ui.label(Texts.t(this, Texts.ARCHIVE_UNAVAILABLE), 12, ui.error));
            if (!missing.isEmpty()) {
                String list = missing.size() > 4 ? String.join(", ", missing.subList(0, 4)) + "…" : String.join(", ", missing);
                card.addView(ui.label(folder.isDirectory() ? Texts.fmt(this, Texts.MISSING, list) : Texts.t(this, Texts.NOT_FOUND_YET), 12, ui.error));
            }
            if (p.fixed && mount.isEmpty()) card.addView(ui.label(Texts.t(this, Texts.FIXED_HINT), 12, ui.muted));
            if (mount.isEmpty()) for (Map.Entry<String, Object> entry : p.userFolders.entrySet()) {
                if (entry.getValue() == null) continue;
                File content = Install.child(folder, entry.getKey());
                if (content == null) content = new File(folder, entry.getKey());
                card.addView(ui.label(Texts.of(this, entry.getValue()) + "\n" + content.getPath(), 12, ui.muted));
            }
        }
        String hint = Texts.of(this, selected.gameFilesHint != null ? selected.gameFilesHint : spec.gameFilesHint);
        if (!hint.isEmpty()) card.addView(ui.label(hint, 13, ui.muted));
        boolean fixed = allFixed();
        TextView folder = ui.button(Texts.t(this, fixed ? Texts.IMPORT_FOLDER : Texts.FOLDER), Ui.SECONDARY,
            () -> pickFolder(selected));
        TextView archive = ui.button(Texts.t(this, fixed ? Texts.IMPORT_ARCHIVE : Texts.ARCHIVE), Ui.SECONDARY,
            this::pickArchive);
        card.addView(ui.buttons(folder, archive));
        boolean canPick = busy == null && !Work.busy() && !finishAfterLaunch;
        Ui.enable(folder, canPick);
        Ui.enable(archive, canPick);
        if (needsFiles) {
            ui.attention(folder, false);
            ui.attention(archive, false);
        }
        TextView retry = recoveryButton(Texts.RETRY_CHECK,
            this::refresh);
        card.addView(ui.buttons(retry));
        Ui.enable(retry, idle);
        if (!spec.gogInstaller.isEmpty()) {
            TextView gog = ui.button(Texts.t(this, Texts.GOG_IMPORT), Ui.SECONDARY,
                () -> pick(Pickers.GOG, ASK_GOG, android.os.Environment.getExternalStoragePublicDirectory(android.os.Environment.DIRECTORY_DOWNLOADS)));
            card.addView(ui.buttons(gog));
            card.addView(ui.label(Texts.t(this, Texts.GOG_HINT), 12, ui.muted));
            Ui.enable(gog, canPick);
            if (needsFiles) ui.attention(gog, false);
        }
        int picker = Pickers.state(this);
        if (picker != Pickers.OK) {
            card.addView(ui.label(Texts.t(this, picker == Pickers.DISABLED ? Texts.PICKER_DISABLED_BUILTIN : Texts.PICKER_MISSING_BUILTIN),
                12, ui.muted));
            String name = Pickers.disabledPackage();
            if (picker == Pickers.DISABLED && name != null)
                card.addView(ui.buttons(ui.button(Texts.t(this, Texts.ENABLE), Ui.QUIET, () -> Pickers.openSettings(this, name))));
        }
    }

    private File downloadsFolder() {
        return android.os.Environment.getExternalStoragePublicDirectory(android.os.Environment.DIRECTORY_DOWNLOADS);
    }

    private void pickArchive() {
        pick(Pickers.ZIP, ASK_ZIP, spec.hasDownloadArchivePrefixes() ? downloadsFolder() : null);
    }

    private void addGameDataActions(LinearLayout card, Spec.Distribution d) {
        List<File> archives = ArchiveDiscovery.forEdition(installed.downloads, d.id);
        if (archives.size() == 1)
            card.addView(ui.label(Texts.fmt(this, Texts.FOUND_DOWNLOAD_ARCHIVE, archives.get(0).getName()), 13, ui.text));
        int action = archives.isEmpty() ? Texts.CHOOSE_ZIP : archives.size() == 1 ? Texts.USE_DOWNLOAD_ARCHIVE : Texts.CHOOSE_DOWNLOAD_ARCHIVE;
        TextView archive = ui.button(Texts.t(this, action), Ui.PRIMARY, d.theme, () -> chooseGameArchive(d));
        card.addView(ui.buttons(archive));
        Ui.enable(archive, idle());
        if (!archives.isEmpty()) card.addView(ui.buttons(recoveryButton(Texts.OTHER_ARCHIVE, this::pickArchive)));
    }

    private void chooseGameArchive(Spec.Distribution distribution) {
        if (!idle()) return;
        List<File> archives = ArchiveDiscovery.forEdition(installed.downloads, distribution.id);
        if (archives.isEmpty()) pickArchive();
        else if (archives.size() == 1) readArchive(null, archives.get(0));
        else {
            String[] names = archives.stream().map(File::getName).toArray(String[]::new);
            ui.show(ui.dialog().setTitle(Texts.t(this, Texts.CHOOSE_DOWNLOAD_ARCHIVE))
                .setItems(names, (dlg, which) -> readArchive(null, archives.get(which)))
                .setNeutralButton(Texts.t(this, Texts.OTHER_ARCHIVE), (dlg, which) -> pickArchive())
                .setNegativeButton(Texts.t(this, Texts.CANCEL), null));
        }
    }

    private void pickFolder(Spec.Distribution distribution) {
        folderDistribution = distribution.id;
        selected = distribution;
        textureScan = null;
        refresh(Texts.PLAY, Texts.GAME_FILES, Texts.RENDERER, Texts.OPTIONS, Texts.TEXTURES, Texts.SPACE);
        folderPermissionPending = spec.allFilesAccess && !Storage.allFiles(this);
        if (folderPermissionPending) { Storage.requestAllFiles(this, ASK_PERMISSION); return; }
        File near = distribution.parts.isEmpty() ? spec.storageRoot()
            : Install.folder(this, spec, distribution, distribution.parts.get(0));
        pick(Pickers.FOLDER, ASK_FOLDER, near);
    }

    private void resumeFolderPicker() {
        if (!folderPermissionPending || !Storage.allFiles(this)) return;
        Spec.Distribution distribution = spec.distribution(folderDistribution);
        folderPermissionPending = false;
        if (distribution != null) pickFolder(distribution);
    }

    private void pick(int kind, int request, File near) {
        if (spec.allFilesAccess && !Storage.allFiles(this) && (kind == Pickers.FOLDER || kind == Pickers.GOG || Pickers.preferBuiltIn(this))) {
            Storage.requestAllFiles(this, ASK_PERMISSION);
            return;
        }
        if (!Pickers.pick(this, kind, request, near, kind == Pickers.GOG))
            note(kind == Pickers.DRIVER ? Texts.RENDERER : Texts.GAME_FILES, Texts.fmt(this, Texts.E_PICKER, "—"), true);
    }

    @Override protected void onActivityResult(int request, int result, Intent data) {
        super.onActivityResult(request, result, data);
        if (hooks.optionResult(this, request, result, data)) return;
        if (initializing && result == RESULT_OK && data != null && (request == ASK_FOLDER || request == ASK_ZIP || request == ASK_SAVE_ZIP || request == ASK_GOG)) {
            pendingPickerRequest = request;
            pendingPickerData = data;
            autoLaunchPending = playRequestedPending = false;
            return;
        }
        handlePickedFile(request, result, data);
    }

    private boolean resumePickedFile() {
        if (pendingPickerData == null) return false;
        Intent data = pendingPickerData;
        pendingPickerData = null;
        handlePickedFile(pendingPickerRequest, RESULT_OK, data);
        return true;
    }

    private void handlePickedFile(int request, int result, Intent data) {
        boolean driver = request == ASK_DRIVER || request == ASK_PANVK_DRIVER;
        Uri uri = result == RESULT_OK && data != null ? data.getData() : null;
        String path = result == RESULT_OK && data != null ? data.getStringExtra(FileBrowserActivity.RESULT) : null;
        if (uri == null && path == null) {
            /* A picker that closed by itself: offer the built-in browser at once. */
            if (Pickers.instantCancel() && (request == ASK_FOLDER || request == ASK_ZIP || request == ASK_SAVE_ZIP || driver))
                Pickers.pick(this, driver ? Pickers.DRIVER : request == ASK_FOLDER ? Pickers.FOLDER : Pickers.ZIP, request, null, true);
            if (request == ASK_TARGET) dropPending();
            return;
        }
        Pickers.resetInstantCancels();
        if (request == ASK_FOLDER) chooseFolder(path != null ? new File(path) : Storage.treePath(uri));
        else if (request == ASK_ZIP || request == ASK_SAVE_ZIP)
            readArchive(uri, path != null ? new File(path) : null, request == ASK_SAVE_ZIP);
        else if (request == ASK_TARGET) unpackInto(path != null ? new File(path) : Storage.treePath(uri));
        else if (driver) importDriver(request == ASK_PANVK_DRIVER ? VulkanDriver.PANVK : VulkanDriver.TURNIP,
            uri, path != null ? new File(path) : null);
        else if (request == ASK_GOG) {
            if (path == null) error(Texts.t(this, Texts.GOG_HINT));
            else readGog(new File(path));
        }
        else if (request == ASK_GOG_TARGET) {
            File directory = path != null ? new File(path) : Storage.treePath(uri);
            Spec.Distribution distribution = spec.distribution(gogDistribution);
            if (directory == null || !directory.isDirectory() || distribution == null || gogSetup == null) {
                error(Texts.t(this, Texts.E_NO_PATH)); return;
            }
            File target = Install.target(directory, new File(distribution.parts.get(0).folder).getName());
            setBusy(Texts.t(this, Texts.GOG_READING));
            background(() -> Gog.inspect(this, new File(gogSetup)), info -> {
                setBusy(null); confirmGog(info, distribution, target);
            }, failure -> { setBusy(null); error(Texts.failure(this, Failure.of(failure))); });
        }
    }

    private void chooseFolder(File dir) {
        if (dir == null || !dir.isDirectory()) { error(Texts.t(this, Texts.E_NO_PATH)); return; }
        Spec.Distribution distribution = spec.distribution(folderDistribution);
        if (distribution == null) distribution = selected;
        final Spec.Distribution choosing = distribution;
        folderDistribution = null;
        setBusy(Texts.t(this, Texts.SEARCHING));
        background(() -> {
            for (Spec.Distribution d : spec.distributions)
                if (Launch.running(this, d)) throw new IOException(Texts.t(this, Texts.GAME_RUNNING));
            List<Install.Found> found = Install.discover(spec.distributions, choosing, dir);
            for (Install.Found f : found) {
                hooks.verifyInstallation(this, f.distribution.id, f.part.id, f.folder);
                if ("game".equals(f.part.id)) Install.markInstalledGameData(this, f.folder);
            }
            hooks.reconcileGameData(this, found.stream().filter(f -> "game".equals(f.part.id))
                    .map(f -> f.folder).collect(java.util.stream.Collectors.toList()));
            List<List<Install.Found>> result = new ArrayList<>();
            result.add(found);
            result.add(alsoFound(choosing, dir, found));
            return result;
        }, result -> {
            setBusy(null);
            List<Install.Found> found = result.get(0), others = result.get(1);
            selected = choosing;
            if (found.isEmpty() && others.isEmpty()) {
                StringBuilder problem = new StringBuilder(Texts.fmt(this, Texts.NO_EDITION, Texts.of(this, choosing.title), dir.getPath()));
                for (Spec.Part part : choosing.parts) {
                    String conflict = hooks.installationProblem(this, choosing.id, part.id, dir);
                    if (conflict != null) { problem.append('\n').append(conflict); continue; }
                    List<String> missing = Install.missing(part, dir);
                    for (String extra : hooks.missing(this, choosing.id, part.id, dir)) if (!missing.contains(extra)) missing.add(extra);
                    if (!missing.isEmpty()) problem.append('\n').append(Texts.fmt(this, Texts.MISSING, String.join(", ", missing)));
                }
                error(problem.toString());
                return;
            }
            for (Install.Found f : found) {
                String problem = hooks.installationProblem(this, f.distribution.id, f.part.id, f.folder);
                if (problem != null) { error(problem); return; }
            }
            List<File> sources = new ArrayList<>(), targets = new ArrayList<>();
            List<List<Glob>> needed = new ArrayList<>();
            StringBuilder body = new StringBuilder();
            for (Install.Found f : found) {
                String problem = hooks.installationProblem(this, f.distribution.id, f.part.id, f.folder);
                if (problem != null) { refresh(); error(problem); return; }
                if (!f.part.fixed) { Install.choose(this, f.distribution, f.part, f.folder); continue; }
                File target = Install.folder(this, spec, f.distribution, f.part);
                if (sameFile(f.folder, target)) continue;
                sources.add(f.folder);
                targets.add(target);
                needed.add(f.part.needed);
                body.append(Texts.of(this, f.part.title)).append(": ").append(f.folder.getPath()).append(" → ").append(target.getPath()).append('\n');
            }
            /* After the chosen edition's folder is saved, so the conflict check sees it. */
            for (Install.Found f : others) {
                if (hooks.installationProblem(this, f.distribution.id, f.part.id, f.folder) != null) continue;
                Install.choose(this, f.distribution, f.part, f.folder);
                if (found.isEmpty() && selected == choosing) selected = f.distribution;
            }
            refresh();
            if (sources.isEmpty()) { note(Texts.t(this, Texts.READY), false); return; }
            for (File t : targets) if (t.exists()) { body.append('\n').append(Texts.t(this, Texts.REPLACE)); break; }
            ui.show(ui.dialog().setTitle(Texts.t(this, Texts.IMPORT_TITLE)).setMessage(withNotificationNote(body.toString().trim()))
                .setPositiveButton(Texts.t(this, Texts.COPY), (dlg, w) -> startJob(new Install.CopyJob(this, sources, targets, needed)))
                .setNeutralButton(Texts.t(this, Texts.MOVE), (dlg, w) -> startJob(new Install.MoveJob(this, sources, targets)))
                .setNegativeButton(Texts.t(this, Texts.CANCEL), null));
        }, e -> { setBusy(null); error(Texts.failure(this, Failure.of(e))); });
    }

    /** Off the UI thread: the other distributions' installations in a folder picked for one (one
     *  pick of the folder that holds them all, as the games' own launchers took it), only for those
     *  without a ready folder: a working choice is never replaced. Each gets the checks of a pick
     *  of its own; one that fails them is left out, and the chosen distribution's pick goes on. */
    private List<Install.Found> alsoFound(Spec.Distribution choosing, File dir, List<Install.Found> found) {
        List<Install.Found> result = new ArrayList<>();
        for (Install.Found f : Install.others(spec.distributions, choosing, dir, found)) {
            boolean installed = Install.ready(this, spec, f.distribution)
                && f.distribution.parts.stream().allMatch(p -> extraMissing(f.distribution, p).isEmpty());
            if (installed || hooks.installationProblem(this, f.distribution.id, f.part.id, f.folder) != null) continue;
            try {
                hooks.verifyInstallation(this, f.distribution.id, f.part.id, f.folder);
                if ("game".equals(f.part.id)) {
                    Install.markInstalledGameData(this, f.folder);
                    hooks.reconcileGameData(this, java.util.Collections.singletonList(f.folder));
                }
                result.add(f);
            } catch (IOException | RuntimeException e) {
                Work.warn("folder for " + f.distribution.id + " left out: " + f.folder + ": " + e, e);
            }
        }
        return result;
    }

    private static boolean sameFile(File a, File b) {
        try { return a.getCanonicalPath().equals(b.getCanonicalPath()); } catch (IOException e) { return a.equals(b); }
    }

    private void readGog(File setup) {
        setBusy(Texts.t(this, Texts.GOG_READING));
        background(() -> Gog.inspect(this, setup), info -> {
            setBusy(null);
            List<Spec.Distribution> choices = Gog.distributions(info, spec);
            if (choices.isEmpty()) { error(Texts.t(this, Texts.GOG_NOT_FOUND)); return; }
            if (choices.size() == 1) { confirmGog(info, choices.get(0)); return; }
            String[] titles = new String[choices.size()];
            for (int i = 0; i < titles.length; ++i) titles[i] = Texts.of(this, choices.get(i).title) + " " + choices.get(i).version;
            ui.show(ui.dialog().setTitle(Texts.t(this, Texts.GOG_EDITION))
                .setItems(titles, (dlg, which) -> confirmGog(info, choices.get(which)))
                .setNegativeButton(Texts.t(this, Texts.CANCEL), null));
        }, failure -> { setBusy(null); error(Texts.failure(this, Failure.of(failure))); });
    }

    private void confirmGog(Gog.Info info, Spec.Distribution distribution) {
        Spec.Part part = distribution.parts.get(0);
        confirmGog(info, distribution, Install.folder(this, spec, distribution, part));
    }

    private void confirmGog(Gog.Info info, Spec.Distribution distribution, File target) {
        Spec.Part part = distribution.parts.get(0);
        gogSetup = info.setup.getAbsolutePath(); gogDistribution = distribution.id;
        String problem = hooks.installationProblem(this, distribution.id, part.id, target);
        String body = Texts.of(this, folderTitle(distribution)) + "\n" + info.setup.getPath()
            + "\n→ " + target.getPath() + "\n" + Texts.size(this, info.bytes) + "\n\n" + Texts.t(this, Texts.GOG_DESTINATION);
        if (problem != null) body += "\n\n" + problem;
        String[] existing = target.list();
        if (existing != null && existing.length > 0) body += "\n\n" + Texts.t(this, Texts.REPLACE);
        ui.show(ui.dialog().setTitle(Texts.t(this, Texts.GOG_IMPORT)).setMessage(withNotificationNote(body))
            .setPositiveButton(Texts.t(this, Texts.UNPACK), (dlg, which) -> {
                if (problem != null) { error(problem); return; }
                selected = distribution;
                startJob(new Gog.Job(this, info, distribution, target));
            }).setNeutralButton(Texts.t(this, Texts.CHOOSE_PART), (dlg, which) -> pick(Pickers.FOLDER, ASK_GOG_TARGET, target.getParentFile()))
            .setNegativeButton(Texts.t(this, Texts.CANCEL), null));
    }

    private void readArchive(Uri uri, File file) { readArchive(uri, file, false); }

    private void readArchive(Uri uri, File file, boolean savesOnly) {
        if (archiveReader != null) return;
        dropPending();
        setBusy(Texts.t(this, Texts.READING));
        ArchiveCheckDialog check = new ArchiveCheckDialog(this, ui,
            () -> { if (archiveReader != null) archiveReader.interrupt(); });
        archiveCheck = check;
        archiveReader = background(() -> {
            ParcelFileDescriptor fd = file != null ? ParcelFileDescriptor.open(file, ParcelFileDescriptor.MODE_READ_ONLY)
                : getContentResolver().openFileDescriptor(uri, "r");
            if (fd == null) throw new IOException(String.valueOf(uri));
            FileChannel channel = new ParcelFileDescriptor.AutoCloseInputStream(fd).getChannel();
            try {
                if (!Storage.seekable(fd)) throw new Failure(Failure.REMOTE, null);
                File path = file != null ? file : Storage.fileOf(uri, fd);
                String name = file != null ? file.getName() : Storage.displayName(this, uri, path);
                String expected = ArchiveMd5.expected(name);
                if (expected != null) {
                    check.start(name);
                    long size = channel.size(), modified = path != null ? path.lastModified() : 0;
                    try {
                        ArchiveMd5.matches(channel, expected, check);
                    } finally {
                        // A download can change even when hashing fails or its size stays the same.
                        if (!Thread.currentThread().isInterrupted() && (channel.size() != size
                                || (path != null && path.lastModified() != modified)))
                            throw new Failure(Failure.CHANGED, null);
                    }
                }
                Zip zip = new Zip(channel);
                List<Install.ArchivePart> plan = savesOnly ? new ArrayList<>() : Install.plan(zip, spec);
                List<SaveImport.Plan> saves;
                Failure savesFailure = null;
                try { saves = SaveImport.find(zip); }
                catch (IOException e) {
                    // Unusable saves must not stop the import of the game files beside them.
                    if (plan.isEmpty()) throw e;
                    saves = new ArrayList<>();
                    savesFailure = Failure.of(e);
                }
                if (plan.isEmpty() && saves.isEmpty()) throw new Failure(Failure.NOT_FOUND, null);
                return new Object[] {zip, plan, path, saves, savesFailure};
            } catch (IOException | RuntimeException | Error e) {
                try { channel.close(); } catch (IOException close) { e.addSuppressed(close); }
                throw e;
            }
        }, read -> {
            check.close();
            archiveCheck = null;
            archiveReader = null;
            setBusy(null);
            if (check.cancelled()) {
                closeQuietly((Zip) read[0]);
                restoreSaveStage = 0; restoreSaveIds = null; restoreSaveUri = null; restoreSaveFile = null;
                return;
            }
            pendingZip = (Zip) read[0];
            @SuppressWarnings("unchecked") List<Install.ArchivePart> plan = (List<Install.ArchivePart>) read[1];
            pendingPlan = plan;
            pendingUri = uri;
            pendingFile = (File) read[2];
            @SuppressWarnings("unchecked") List<SaveImport.Plan> saves = (List<SaveImport.Plan>) read[3];
            pendingSaves = saves;
            if (read[4] != null) note(Texts.SPACE, Texts.fmt(this, Texts.SAVE_FAILED, Texts.failure(this, (Failure) read[4])), true);
            if (!plan.isEmpty() && restoreSaveStage == SAVE_DIALOG_GAME_IMPORT) {
                restoreSaveStage = 0; restoreSaveIds = null; restoreSaveUri = null; restoreSaveFile = null;
            }
            if (plan.isEmpty()) askSaveImports(); else askImport();
        }, e -> {
            check.close();
            archiveCheck = null;
            archiveReader = null;
            setBusy(null);
            restoreSaveStage = 0; restoreSaveIds = null; restoreSaveUri = null; restoreSaveFile = null;
            if (!check.cancelled() && savesOnly && e instanceof Failure && ((Failure)e).code == Failure.NOT_FOUND)
                note(Texts.SPACE, Texts.t(this, Texts.SAVE_NOT_FOUND), true);
            else if (!check.cancelled() && savesOnly)
                note(Texts.SPACE, Texts.fmt(this, Texts.SAVE_FAILED, Texts.failure(this, Failure.of(e))), true);
            else if (!check.cancelled()) archiveError(Failure.of(e));
        }, read -> closeQuietly((Zip) read[0]));
    }

    private static final class SaveChoice {
        final SaveImport.Plan plan;
        final File target, backup;
        final boolean replacement;
        SaveChoice(SaveImport.Plan plan, File target, File backup, boolean replacement) {
            this.plan = plan; this.target = target; this.backup = backup; this.replacement = replacement;
        }
    }

    private String saveEditionTitle(String id) {
        Spec.Distribution distribution = spec.distribution(id);
        if (distribution != null) return Texts.of(this, distribution.title);
        for (SaveImport.Edition edition : SaveImport.EDITIONS) if (edition.id.equals(id)) return edition.leaf;
        return id;
    }

    private String saveDate(long time) {
        return time <= 0 ? "—" : android.text.format.DateFormat.getDateFormat(this).format(new java.util.Date(time))
            + " " + android.text.format.DateFormat.getTimeFormat(this).format(new java.util.Date(time));
    }

    private String saveRow(String edition, long files, long bytes, long newest) {
        return Texts.fmt(this, Texts.SAVE_EDITION_ROW, saveEditionTitle(edition), files, Texts.size(this, bytes), saveDate(newest));
    }

    private void resetSaveDialog() {
        saveDialogStage = 0;
        restoreSaveStage = 0; restoreSaveIds = null; restoreSaveUri = null; restoreSaveFile = null;
        saveImportAwaitingReady = false;
        saveSelectedIds.clear();
        pendingSaveConfirmation = null;
        dropPending();
        if (visible && !isFinishing() && !isDestroyed()) refresh(Texts.SPACE);
        scheduleMisplaced();
    }

    private void askSaveImports() {
        if (pendingZip == null || pendingSaves == null || pendingSaves.isEmpty()) { resetSaveDialog(); return; }
        if (initializing || scanningFiles || !firstFrameObserved || !visible || !hasWindowFocus() || ui.dialogShowing()) {
            if (saveDialogStage == 0 && restoreSaveStage == 0) {
                saveDialogStage = SAVE_DIALOG_IMPORT;
                saveSelectedIds.clear();
                for (SaveImport.Plan plan : pendingSaves) saveSelectedIds.add(plan.edition);
            }
            saveImportAwaitingReady = true;
            return;
        }
        saveImportAwaitingReady = false;
        final List<SaveImport.Plan> plans = new ArrayList<>(pendingSaves);
        boolean restoring = restoreSaveStage == SAVE_DIALOG_IMPORT || restoreSaveStage == SAVE_DIALOG_CONFIRM;
        int restoredStage = restoreSaveStage;
        Set<String> restored = new HashSet<>(restoreSaveIds == null ? java.util.Collections.emptyList() : restoreSaveIds);
        restoreSaveStage = 0; restoreSaveIds = null; restoreSaveUri = null; restoreSaveFile = null;
        boolean[] checked = new boolean[plans.size()];
        String[] rows = new String[plans.size()];
        saveSelectedIds.clear();
        for (int i = 0; i < plans.size(); ++i) {
            SaveImport.Plan plan = plans.get(i);
            checked[i] = !restoring || restored.contains(plan.edition);
            if (checked[i]) saveSelectedIds.add(plan.edition);
            Spec.Distribution distribution = spec.distribution(plan.edition);
            rows[i] = saveRow(plan.edition, plan.entries.size(), plan.bytes, plan.newest)
                + (distribution == null || !Launch.present(this, distribution) || !ready(distribution)
                    ? "\n" + Texts.t(this, Texts.SAVE_NOT_INSTALLED) : "");
        }
        saveDialogStage = SAVE_DIALOG_IMPORT;
        if (restoredStage == SAVE_DIALOG_CONFIRM && SaveChoices.any(checked)) {
            prepareSaveChoices(SaveChoices.selected(plans, checked));
            return;
        }
        final boolean[] advancing = {false};
        android.app.AlertDialog[] shown = {null};
        shown[0] = ui.show(ui.dialog().setTitle(Texts.t(this, Texts.SAVE_IMPORT))
            .setMultiChoiceItems(rows, checked, (dialog, which, selected) -> {
                checked[which] = selected;
                saveSelectedIds.clear();
                for (int i = 0; i < checked.length; ++i) if (checked[i]) saveSelectedIds.add(plans.get(i).edition);
                ((android.app.AlertDialog)dialog).getButton(android.app.AlertDialog.BUTTON_POSITIVE).setEnabled(SaveChoices.any(checked));
            })
            .setPositiveButton(Texts.t(this, Texts.CONTINUE), (dialog, which) -> {
                advancing[0] = true;
                prepareSaveChoices(SaveChoices.selected(plans, checked));
            })
            .setNegativeButton(Texts.t(this, Texts.CANCEL), (dialog, which) -> { })
            .setOnDismissListener(dialog -> {
                if (saveTransferDialog == shown[0]) saveTransferDialog = null;
                if (!advancing[0]) resetSaveDialog();
            }));
        saveTransferDialog = shown[0];
        shown[0].getButton(android.app.AlertDialog.BUTTON_POSITIVE).setEnabled(SaveChoices.any(checked));
    }

    /** Collect replacement and backup names off the UI thread. */
    private void prepareSaveChoices(List<SaveImport.Plan> plans) {
        if (pendingZip == null || plans.isEmpty()) { resetSaveDialog(); return; }
        saveDialogStage = SAVE_DIALOG_CONFIRM;
        Zip zip = pendingZip;
        setBusy(Texts.SPACE, Texts.t(this, Texts.CHECKING));
        background(() -> {
            List<SaveChoice> choices = new ArrayList<>();
            for (SaveImport.Plan plan : plans) {
                File target = saveProfile(plan.edition);
                String name = SaveImport.backupName(target, System.currentTimeMillis());
                File backup = new File(target.getParentFile(), name);
                for (int n = 2; Files.exists(backup.toPath(), java.nio.file.LinkOption.NOFOLLOW_LINKS); ++n)
                    backup = new File(target.getParentFile(), name + "-" + n);
                boolean exists = Files.exists(target.toPath(), java.nio.file.LinkOption.NOFOLLOW_LINKS);
                String[] existing = exists && !Files.isSymbolicLink(target.toPath()) ? target.list() : null;
                choices.add(new SaveChoice(plan, target, backup, exists && (existing == null || existing.length > 0)));
            }
            return choices;
        }, choices -> {
            setBusy(Texts.SPACE, null);
            if (pendingZip != zip || saveDialogStage != SAVE_DIALOG_CONFIRM) return;
            pendingSaveConfirmation = choices;
            resumeSaveDialog();
        }, failure -> {
            setBusy(Texts.SPACE, null);
            resetSaveDialog();
            note(Texts.SPACE, Texts.fmt(this, Texts.SAVE_FAILED, Texts.failure(this, Failure.of(failure))), true);
        });
    }

    private void showSaveConfirmation(List<SaveChoice> choices) {
        StringBuilder replacements = new StringBuilder();
        for (SaveChoice choice : choices) if (choice.replacement) {
            if (replacements.length() != 0) replacements.append('\n');
            replacements.append(choice.target.getAbsolutePath()).append(" → ").append(choice.backup.getName());
        }
        if (replacements.length() == 0) { startSaveJob(choices); return; }
        final boolean[] advancing = {false};
        android.app.AlertDialog[] shown = {null};
        shown[0] = ui.show(ui.dialog().setTitle(Texts.t(this, Texts.SAVE_IMPORT))
            .setMessage(withNotificationNote(Texts.fmt(this, Texts.SAVE_REPLACE, replacements.toString())))
            .setPositiveButton(Texts.t(this, Texts.UNPACK), (dialog, which) -> { advancing[0] = true; startSaveJob(choices); })
            .setNegativeButton(Texts.t(this, Texts.CANCEL), (dialog, which) -> { })
            .setOnDismissListener(dialog -> {
                if (saveTransferDialog == shown[0]) saveTransferDialog = null;
                if (!advancing[0]) resetSaveDialog();
            }));
        saveTransferDialog = shown[0];
    }

    private void startSaveJob(List<SaveChoice> choices) {
        if (pendingZip == null || choices.isEmpty()) { resetSaveDialog(); return; }
        Zip zip = pendingZip;
        pendingZip = null; pendingPlan = null; pendingSaves = null; pendingSaveConfirmation = null;
        startJob(new SaveJob(zip, choices));
    }

    /** Holds the same process guard as neighborhood restore throughout extraction and swap. */
    private final class SaveJob extends Work.Job {
        final Zip zip;
        final List<SaveChoice> choices;
        final List<String> completed = new ArrayList<>();
        String failedEdition;
        SaveJob(Zip zip, List<SaveChoice> choices) {
            super(Texts.SPACE, Texts.t(LauncherActivity.this, Texts.JOB_UNPACK), choices.get(0).target);
            this.zip = zip; this.choices = choices;
            for (SaveChoice choice : choices) { total += choice.plan.bytes; itemsTotal += choice.plan.entries.size(); }
        }
        @Override void work() throws IOException {
            try (NeighborhoodBackup.Guard guard = NeighborhoodBackup.tryLock(getFilesDir())) {
                if (guard == null || gameProcessAlive()) throw new IOException(Texts.t(LauncherActivity.this, Texts.GAME_RUNNING));
                File root = choices.get(0).target.getParentFile();
                if (Files.isSymbolicLink(root.toPath())) throw new IOException("Linked profile root");
                if (!root.isDirectory() && !root.mkdirs() && !root.isDirectory()) throw new IOException("Cannot create profile root: " + root);
                for (SaveChoice choice : choices) {
                    failedEdition = choice.plan.edition;
                    check();
                    if (!choice.replacement && Files.exists(choice.target.toPath(), java.nio.file.LinkOption.NOFOLLOW_LINKS)) {
                        String[] existing = !Files.isSymbolicLink(choice.target.toPath()) ? choice.target.list() : null;
                        if (existing == null || existing.length > 0) throw new Failure(Failure.CHANGED, choice.target.getAbsolutePath());
                    }
                    SaveImport.apply(zip, choice.plan, choice.target, choice.backup, (path, bytes) -> {
                        check(); file = path; done += bytes;
                    });
                    completed.add(choice.plan.edition);
                    failedEdition = null;
                    itemsDone += choice.plan.entries.size();
                }
            } finally { closeQuietly(zip); }
        }
    }

    /** What an archive's part is called in the import dialog: the part, or with several
     *  distributions the distributions it is unpacked for. */
    private String importTitle(Install.ArchivePart plan) {
        List<String> names = new ArrayList<>();
        for (Install.ArchivePart p : plan.served()) {
            String name = Texts.of(this, p.part.title);
            if (spec.distributions.size() > 1) {
                String title = Texts.of(this, p.distribution.title);
                name = p.distribution.parts.size() > 1 ? title + " — " + name : title;
            }
            if (!names.contains(name)) names.add(name);
        }
        return String.join(" / ", names);
    }

    private void askImport() {
        StringBuilder body = new StringBuilder();
        long size = 0;
        boolean replace = false;
        boolean mountable = pendingPlan.size() == 1 && pendingPlan.get(0).part.mount && pendingPlan.get(0).also.isEmpty();
        List<File> targets = defaultTargets();
        for (int i = 0; i < pendingPlan.size(); ++i) {
            Install.ArchivePart part = pendingPlan.get(i);
            File target = targets.get(i);
            size += part.size;
            replace |= target.exists() && target.list() != null && target.list().length > 0;
            body.append(importTitle(part)).append(": ").append(Texts.size(this, part.size))
                .append(" → ").append(target.getPath()).append('\n');
            if (part.compressed > (Math.max(1, spec.json.optJSONObject("app").optLong("mountSidecarLimitMB", 256)) << 20)) mountable = false;
        }
        File first = targets.get(0);
        body.append(Texts.fmt(this, Texts.FREE, Texts.size(this, Storage.free(first))));
        if (replace) body.append("\n\n").append(Texts.t(this, Texts.REPLACE));
        if (mountable) body.append("\n\n").append(Texts.fmt(this, Texts.ARCHIVE_STORED, Texts.size(this, pendingPlan.get(0).compressed)));
        android.app.AlertDialog.Builder b = ui.dialog().setTitle(Texts.t(this, Texts.IMPORT_TITLE)).setMessage(withNotificationNote(body.toString()))
            .setNegativeButton(Texts.t(this, Texts.CANCEL), (dlg, w) -> dropPending())
            .setOnCancelListener(dlg -> dropPending());
        b.setPositiveButton(Texts.t(this, Texts.UNPACK), (dlg, w) -> unpackDefault());
        if (mountable) b.setNeutralButton(Texts.t(this, Texts.PLAY_FROM_ARCHIVE), (dlg, w) -> mount());
        else if (!allFixed()) b.setNeutralButton(Texts.t(this, Texts.CHOOSE_PART), (dlg, w) -> pick(Pickers.FOLDER, ASK_TARGET, spec.storageRoot()));
        ui.show(b);
    }

    private File defaultTarget(Install.ArchivePart part) {
        File folder = spec.resolve(this, part.part.folder);
        if (part.part.fixed) return folder;
        return Install.present(part.part, folder) || !folder.exists() ? folder : Install.target(folder.getParentFile(), folder.getName());
    }

    /** Each part's default folder, no two parts of the import in the same one. */
    private List<File> defaultTargets() {
        List<File> targets = new ArrayList<>();
        for (Install.ArchivePart part : pendingPlan) targets.add(defaultTarget(part));
        return Install.distinct(pendingPlan, targets);
    }

    private void unpackDefault() {
        unpack(defaultTargets());
    }

    /** The player picked where non-fixed parts go. */
    private void unpackInto(File chosen) {
        if (pendingPlan == null) return;
        if (chosen == null || !chosen.isDirectory()) { error(Texts.t(this, Texts.E_NO_PATH)); dropPending(); return; }
        List<File> targets = new ArrayList<>();
        for (Install.ArchivePart part : pendingPlan)
            targets.add(part.part.fixed ? defaultTarget(part) : Install.target(chosen, spec.storage.isEmpty() ? part.part.id : spec.storage));
        unpack(Install.distinct(pendingPlan, targets));
    }

    private void unpack(List<File> targets) {
        for (int i = 0; pendingPlan != null && i < pendingPlan.size(); ++i) {
            Install.ArchivePart part = pendingPlan.get(i);
            String problem = hooks.installationProblem(this, part.distribution.id, part.part.id, targets.get(i));
            if (problem != null) { error(problem); dropPending(); return; }
        }
        Zip zip = pendingZip;
        List<Install.ArchivePart> plan = pendingPlan;
        pendingZip = null;   /* the job owns the archive now */
        pendingPlan = null;
        Install.UnpackJob job = new Install.UnpackJob(this, zip, plan, targets);
        State.update(this, State.CHOICES, values -> {
            List<String> ordinary = new ArrayList<>(), stories = new ArrayList<>();
            for (int i = 0; i < targets.size(); ++i) {
                String edition = plan.get(i).distribution.id;
                if (Install.stories(edition)) stories.add(edition + "\t" + targets.get(i).getAbsolutePath());
                else ordinary.add(targets.get(i).getAbsolutePath());
            }
            values.setProperty("importing", String.join("\n", ordinary));
            if (!stories.isEmpty()) values.setProperty("stories.importing", String.join("\n", stories));
            if (pendingUri != null) values.setProperty("importingFrom", pendingUri.toString());
            else values.remove("importingFrom");
            if (pendingFile != null) values.setProperty("importingFile", pendingFile.getAbsolutePath());
            else values.remove("importingFile");
            if (pendingSaves != null && !pendingSaves.isEmpty()) values.setProperty("importingSaves", "1");
            else values.remove("importingSaves");
        });
        startJob(job);
    }

    private static List<String> paths(List<File> files) {
        List<String> result = new ArrayList<>();
        for (File f : files) result.add(f.getAbsolutePath());
        return result;
    }

    /** Plays the single part straight from its stored archive. */
    private void mount() {
        Install.ArchivePart part = pendingPlan.get(0);
        Zip zip = pendingZip;
        Uri uri = pendingUri;
        File file = pendingFile;
        pendingZip = null;
        pendingPlan = null;
        String source;
        if (uri != null) {
            try {
                getContentResolver().takePersistableUriPermission(uri, Intent.FLAG_GRANT_READ_URI_PERMISSION);
                source = uri.toString();
            } catch (SecurityException e) {
                if (file == null || !file.canRead()) {
                    closeQuietly(zip);
                    error(Texts.t(this, Texts.E_REMOTE));
                    return;
                }
                source = file.getAbsolutePath();
            }
        } else source = file.getAbsolutePath();
        String mountedSource = source;
        State.update(this, State.CHOICES, values -> {
            if (pendingSaves != null && !pendingSaves.isEmpty()) {
                values.setProperty("importingSaves", "1");
                if (uri != null) values.setProperty("importingFrom", uri.toString()); else values.remove("importingFrom");
                if (file != null) values.setProperty("importingFile", file.getAbsolutePath()); else values.remove("importingFile");
            } else {
                values.remove("importingSaves"); values.remove("importingFrom"); values.remove("importingFile");
            }
        });
        File index = Install.archiveIndex(this, part.distribution, part.part);
        File sidecar = new File(State.folder(this), "mount-" + part.distribution.id + "-" + part.part.id);
        startJob(new MountJob(zip, part, index, sidecar, () -> State.update(this, State.CHOICES, values -> {
            values.setProperty(Install.key(part.distribution, part.part), sidecar.getAbsolutePath());
            values.setProperty(Install.key(part.distribution, part.part) + ".mount", mountedSource);
        })));
    }

    /** Unpacks a stored archive's few compressed files beside it and writes the game's index. */
    private final class MountJob extends Work.Job {
        final Zip zip;
        final Install.ArchivePart part;
        final File index, sidecar;
        final Runnable record;

        MountJob(Zip zip, Install.ArchivePart part, File index, File sidecar, Runnable record) {
            super(Texts.t(LauncherActivity.this, Texts.JOB_INDEX), sidecar);
            this.zip = zip;
            this.part = part;
            this.index = index;
            this.sidecar = sidecar;
            this.record = record;
            total = part.compressed;
        }

        @Override void work() throws IOException {
            try {
                new MountTransaction(sidecar, index).run((stagedSidecar, stagedIndex) -> {
                    StoredArchive.Plan plan = StoredArchive.plan(zip, part.root, part.part.needed);
                    java.util.Map<String,Long> sizes = new java.util.HashMap<>();
                    for (StoredArchive.Item item : plan.items) {
                        sizes.put(StoredArchive.key(item.path), item.entry.size);
                        if (item.stored()) continue;
                        file = item.path;
                        try (java.io.InputStream in = zip.open(item.entry)) {
                            MountTransaction.copyChecked(in, new File(stagedSidecar, item.path),
                                item.entry.size, item.entry.crc, n -> { check(); done += n; });
                        } catch (MountTransaction.Corrupt corrupt) {
                            throw new Failure(corrupt.crcMismatch ? Failure.CRC_MISMATCH : Failure.SIZE_MISMATCH, item.path);
                        }
                    }
                    for (Install.ArchivePart served : part.served()) {
                        File identity = new File(getCacheDir(), "verify-" + served.distribution.id);
                        try {
                            if (!identity.isDirectory() && !identity.mkdirs()) throw new IOException("Cannot create " + identity);
                            List<String> identityPaths = new ArrayList<>(served.part.required);
                            if (!identityPaths.contains(served.part.marker)) identityPaths.add(served.part.marker);
                            for (String required : identityPaths) {
                                File out = new File(identity, required);
                                if (required.endsWith("/")) { out.mkdirs(); continue; }
                                Zip.Entry found = null;
                                for (int i = 0; i < served.paths.size(); ++i)
                                    if (required.equalsIgnoreCase(served.paths.get(i))) { found = served.entries.get(i); break; }
                                if (found == null) throw new IOException(required);
                                try (java.io.InputStream in = zip.open(found)) {
                                    MountTransaction.copyChecked(in, out, found.size, found.crc, n -> check());
                                } catch (MountTransaction.Corrupt corrupt) {
                                    throw new Failure(corrupt.crcMismatch ? Failure.CRC_MISMATCH : Failure.SIZE_MISMATCH, required);
                                }
                            }
                            hooks.verifyMount(LauncherActivity.this, served.distribution.id, served.part.id, identity, sizes);
                        } finally { Install.delete(identity); }
                    }
                    check();
                    StoredArchive.writeIndex(plan, zip.length(), StoredArchive.fingerprint(zip), stagedIndex);
                    check();
                });
                record.run();
            } finally {
                closeQuietly(zip);
            }
        }
    }

    private static void closeQuietly(Zip zip) {
        if (zip == null) return;
        try { zip.close(); } catch (IOException ignored) { /* only read */ }
    }

    private void dropPending() {
        closeQuietly(pendingZip);
        pendingZip = null;
        pendingPlan = null;
        pendingSaves = null;
        pendingUri = null;
        pendingFile = null;
    }

    /** Recover recorded imports only; each receipt must prove ownership of its scratch paths. */
    private boolean recover() {
        String importing = State.get(this, State.CHOICES, "importing", "");
        boolean found = false;
        List<String> retry = new ArrayList<>();
        for (String path : importing.split("\n")) if (!path.isEmpty()) found |= Install.recover(new File(path));
        if (Storage.allFiles(this)) for (Spec.Distribution d : spec.distributions)
            for (Spec.Part p : d.parts) if (Install.mount(this, d, p).isEmpty()) {
                found |= Install.stories(d.id) ? Install.recover(Install.folder(this, spec, d, p), d.id)
                    : Install.recover(Install.folder(this, spec, d, p));
                if (Install.stories(d.id) && Install.storiesRecoveryPending(Install.folder(this, spec, d, p), d.id))
                    retry.add(d.id + "\t" + Install.folder(this, spec, d, p).getAbsolutePath());
            }
        if (!importing.isEmpty()) State.put(this, State.CHOICES, "importing", null);
        String storiesImport = State.get(this, State.CHOICES, "stories.importing", "");
        for (String line : storiesImport.split("\n")) {
            int split = line.indexOf('\t');
            if (split > 0 && Install.stories(line.substring(0, split))) {
                found |= Install.recover(new File(line.substring(split + 1)), line.substring(0, split));
                if (Install.storiesRecoveryPending(new File(line.substring(split + 1)), line.substring(0, split)) && !retry.contains(line)) retry.add(line);
            }
        }
        if (!storiesImport.isEmpty() || !retry.isEmpty()) State.put(this, State.CHOICES, "stories.importing", retry.isEmpty() ? null : String.join("\n", retry));
        return found;
    }

    /* ------------------------------------------------------------ work */

    /** Starts long work. The notification permission is asked first, once, from the confirmation
     *  that explained it: the system's dialog then neither covers the progress nor outlives a short
     *  job. The work starts after the answer, whatever it is. */
    private void startJob(Work.Job job) {
        if (notificationsUnasked()) {
            State.put(this, State.CHOICES, "asked.notifications", "1");
            pendingJob = job;
            requestPermissions(new String[] {Storage.NOTIFICATIONS}, ASK_PERMISSION);
            return;
        }
        runJob(job);
    }

    /** Work without a confirmation of its own explains the notification request first. */
    private void confirmJob(Work.Job job) { confirmJob(job, null); }

    /** abandoned runs when the notification explanation is dismissed and the job does not start. */
    private void confirmJob(Work.Job job, Runnable abandoned) {
        if (!notificationsUnasked()) { startJob(job); return; }
        ui.show(ui.dialog().setTitle(Texts.t(this, Texts.NOTIFY_TITLE)).setMessage(Texts.t(this, Texts.PERM_NOTIFY))
            .setPositiveButton(Texts.t(this, Texts.CONTINUE), (dlg, w) -> startJob(job))
            .setNegativeButton(Texts.t(this, Texts.CANCEL), (dlg, w) -> { if (abandoned != null) abandoned.run(); })
            .setOnCancelListener(dlg -> { if (abandoned != null) abandoned.run(); }));
    }

    private void runJob(Work.Job job) {
        if (job instanceof SaveJob || job instanceof SaveExportJob) {
            saveDialogStage = 0; saveSelectedIds.clear(); pendingUri = null; pendingFile = null;
            refresh(Texts.SPACE);
        }
        boolean importing = job instanceof Install.UnpackJob || job instanceof Install.CopyJob
            || job instanceof Install.MoveJob || job instanceof Gog.Job;
        boolean touchesGame = importing || job instanceof MountJob || job instanceof Cleanup.Job
            || job.section == Texts.TEXTURES || job.section == Texts.SPACE;
        if (touchesGame && !Launch.invalidateStoriesPreparations(this, null, true)) {
            if (job instanceof SaveJob) closeQuietly(((SaveJob) job).zip);
            note(job.section, Texts.t(this, Texts.GAME_RUNNING), true); return;
        }
        if (importing) {
            String pending = State.get(this, State.CHOICES, "importing", "");
            String storiesPending = State.get(this, State.CHOICES, "stories.importing", "");
            recover();
            if (!pending.isEmpty()) State.put(this, State.CHOICES, "importing", pending);
            if (!storiesPending.isEmpty()) State.put(this, State.CHOICES, "stories.importing", storiesPending);
        }
        if (touchesGame) for (Spec.Distribution distribution : spec.distributions) {
            if (Launch.running(this, distribution)) {
                Launch.finishStoriesWork(this);
                if (job instanceof SaveJob) closeQuietly(((SaveJob) job).zip);
                note(job.section, Texts.t(this, Texts.GAME_RUNNING), true);
                return;
            }
        }
        if (!Work.start(this, job)) {
            if (job instanceof SaveJob) closeQuietly(((SaveJob) job).zip);
            if (touchesGame) Launch.finishStoriesWork(this);
            if (job == offerTextureJob) clearOfferTexture();
            return;
        }
        ++textureEpoch;
        textureScanning = false;
        textureScan = null;
        note(job.section, null, false);
        handler.removeCallbacks(watcher);
        handler.post(watcher);
        refresh(Texts.PLAY, Texts.GAME_FILES, Texts.TEXTURES, Texts.SPACE);
        if (job instanceof TurnipDownload) refresh(Texts.RENDERER, Texts.ABOUT);
    }

    private final Runnable watcher = new Runnable() {
        @Override public void run() {
            Work.Job job = Work.current;
            if (job == null) { work.setVisibility(View.GONE); return; }
            work.setVisibility(job.finished ? View.GONE : View.VISIBLE);
            if (!job.finished) {
                workTitle.setText(job.title.toUpperCase(java.util.Locale.getDefault()));
                workBar.setIndeterminate(job.total <= 0);
                workBar.setProgress(job.permille());
                String line = job.progressText(LauncherActivity.this);
                workText.setText(job.file.isEmpty() ? line : line + " · " + job.file);
                Ui.enable(workStop, !job.cancelled);
                handler.postDelayed(this, 250);
            } else if (visible) {
                finished(job);
            }
        }
    };

    private void finished(Work.Job job) {
        Work.current = null;
        Launch.finishStoriesWork(this);
        Spec.Distribution launch = takeTextureLaunch(job);
        String from = State.get(this, State.CHOICES, "importingFrom", ""), fromFile = State.get(this, State.CHOICES, "importingFile", "");
        boolean importedWithSaves = "1".equals(State.get(this, State.CHOICES, "importingSaves", ""));
        State.update(this, State.CHOICES, values -> {
            values.remove("importing");
            String pending = values.getProperty("stories.importing", "");
            List<String> retry = new ArrayList<>();
            for (String line : pending.split("\n")) {
                int split = line.indexOf('\t');
                if (split > 0 && Install.stories(line.substring(0, split))
                        && Install.storiesRecoveryPending(new File(line.substring(split + 1)), line.substring(0, split))) retry.add(line);
            }
            if (retry.isEmpty()) values.remove("stories.importing"); else values.setProperty("stories.importing", String.join("\n", retry));
            values.remove("importingFrom");
            values.remove("importingFile");
            values.remove("importingSaves");
        });
        if (job.failure != null) {
            if ((job instanceof Install.UnpackJob || job instanceof MountJob) && job.failure.damagedArchive())
                archiveError(job.failure);
            String problem = Texts.failure(this, job.failure);
            boolean partial = false;
            if (job instanceof SaveJob) {
                SaveJob saves = (SaveJob) job;
                if (!saves.completed.isEmpty()) {
                    List<String> completed = new ArrayList<>();
                    for (String edition : saves.completed) completed.add(saveEditionTitle(edition));
                    problem = Texts.fmt(this, Texts.SAVE_PARTIAL, String.join(", ", completed),
                        saves.failedEdition == null ? "—" : saveEditionTitle(saves.failedEdition), problem);
                    partial = true;
                } else if (job.failure.code != Failure.CANCELLED) problem = Texts.fmt(this, Texts.SAVE_FAILED, problem);
            }
            note(job.section, job.failure.code == Failure.CANCELLED && !partial ? Texts.t(this, Texts.E_CANCELLED)
                : problem, job.failure.code != Failure.CANCELLED);
        } else {
            if (job instanceof Install.UnpackJob) {
                Install.UnpackJob unpack = (Install.UnpackJob) job;
                for (int i = 0; i < unpack.plans.size(); ++i)
                    for (Install.ArchivePart served : unpack.plans.get(i).served())
                        if (!served.part.fixed) Install.choose(this, served.distribution, served.part, unpack.targets.get(i));
                note(job.section, Texts.t(this, Texts.DONE), false);
                if (importedWithSaves && (!from.isEmpty() || !fromFile.isEmpty()))
                    readArchive(from.isEmpty() ? null : Uri.parse(from), from.isEmpty() ? new File(fromFile) : null, true);
                else askDeleteArchive(unpack.targets.get(0), from, fromFile);
            } else if (job instanceof MountJob && importedWithSaves && (!from.isEmpty() || !fromFile.isEmpty())) {
                note(job.section, Texts.t(this, Texts.DONE), false);
                readArchive(from.isEmpty() ? null : Uri.parse(from), from.isEmpty() ? new File(fromFile) : null, true);
            } else if (job instanceof SaveJob) {
                note(job.section, Texts.t(this, Texts.SAVE_DONE), false);
            } else if (job instanceof SaveExportJob) {
                note(job.section, Texts.fmt(this, Texts.SAVE_EXPORTED, ((SaveExportJob) job).exported.getAbsolutePath()), false);
            } else if (job instanceof Cleanup.Job) {
                note(job.section, Texts.fmt(this, Texts.CLEAN_DONE, Texts.size(this, job.done)), false);
            } else if (job instanceof TurnipDownload) {
                note(job.section, Texts.fmt(this, Texts.TURNIP_DRIVER, ((TurnipDownload) job).installedTitle), false);
                checkRenderer();
            } else {
                note(job.section, Texts.t(this, Texts.DONE), false);
            }
        }
        textureScan = null;
        if (job.failure == null && (job instanceof Install.UnpackJob || job instanceof Install.CopyJob
                || job instanceof Install.MoveJob || job instanceof Gog.Job)) background(() -> {
            hooks.reconcileGameData(this, Install.gameDataRoots(this, spec));
            return true;
        }, ignored -> { }, failure -> Work.warn("game-data gallery reconciliation", failure));
        if (job.section == Texts.GAME_FILES || job instanceof Cleanup.Job) rescanFiles();
        scheduleSaveScan();
        refresh(Texts.PERM_FILES, Texts.PLAY, Texts.GAME_FILES, Texts.RENDERER, Texts.TEXTURES, Texts.SPACE);
        scheduleMisplaced();
        if (job instanceof Install.UnpackJob && job.failure == null) refresh(Texts.OPTIONS);
        if (job instanceof TurnipDownload) refresh(Texts.ABOUT);
        if (launch != null) play(launch);
    }

    /** The distribution to start after this texture job, or null. A failed or cancelled job stays put. */
    private Spec.Distribution takeTextureLaunch(Work.Job job) {
        String pending = State.get(this, State.CHOICES, OFFER_ETC2_LAUNCH, "");
        boolean ours = job == offerTextureJob || (job.section == Texts.TEXTURES && offerTextureJob == null && !pending.isEmpty());
        if (!ours) return null;
        Spec.Distribution remembered = playAfterTextures;
        playAfterTextures = null;
        offerTextureJob = null;
        if (!pending.isEmpty()) State.put(this, State.CHOICES, OFFER_ETC2_LAUNCH, null);
        if (job.failure != null) return null;
        if (remembered != null) return remembered;
        return pending.isEmpty() ? null : spec.distribution(pending);
    }

    private void askStop() {
        Work.Job job = Work.current;
        if (job == null || job.finished) return;
        ui.show(ui.dialog().setMessage(Texts.t(this, Texts.STOP_ASK))
            .setPositiveButton(Texts.t(this, Texts.STOP), (d, w) -> {
                job.cancel();
            })
            .setNegativeButton(Texts.t(this, Texts.CONTINUE), null));
    }

    private void askDeleteArchive(File target, String uri, String file) {
        if (uri.isEmpty() && file.isEmpty()) return;
        for (Spec.Distribution distribution : spec.distributions) for (Spec.Part part : distribution.parts) {
            String mounted = State.get(this, State.CHOICES, Install.key(distribution, part) + ".mount", "");
            if ((!uri.isEmpty() && uri.equals(mounted)) || (!file.isEmpty() && file.equals(mounted))) return;
        }
        String name = !file.isEmpty() ? new File(file).getName() : Uri.decode(Uri.parse(uri).getLastPathSegment());
        long size = !file.isEmpty() ? new File(file).length() : -1;
        ui.show(ui.dialog().setMessage(Texts.fmt(this, Texts.DELETE_ARCHIVE, target.getPath(), name, size >= 0 ? Texts.size(this, size) : "?"))
            .setPositiveButton(Texts.t(this, Texts.DELETE), (d, w) -> {
                boolean deleted = false;
                if (!uri.isEmpty()) {
                    try { deleted = DocumentsContract.deleteDocument(getContentResolver(), Uri.parse(uri)); }
                    catch (Exception e) { android.util.Log.i("Launcher", "archive document: " + e); }
                }
                if (!deleted && !file.isEmpty()) new File(file).delete();
            })
            .setNegativeButton(Texts.t(this, Texts.KEEP), null));
    }

    /* --------------------------------------------------------- renderer */

    private boolean convertedTextures() {
        return textureScan != null && textureScan.converted != 0 && textureSourceKey().equals(textureSource);
    }

    private List<Renderers.Status> rendererStatuses(Spec.Distribution d) {
        boolean converted = selected == d && convertedTextures();
        return Renderers.evaluate(this, spec, d, gpu, converted, converted && textureScan.originalsRemoved);
    }

    private void refreshRenderer() {
        renderer.removeAllViews();
        if (gpu == null) {
            if (selected.renderers.isEmpty()) return;
            LinearLayout pending = section(renderer, Texts.RENDERER);
            for (Spec.Mode mode : Renderers.rows(spec, selected)) {
                if (mode != null) pending.addView(ui.choice(RendererInfo.title(mode.kind, mode.title,
                    Texts.t(this, Texts.VK_SYSTEM), 0, 0, null), Texts.t(this, Texts.R_CHECKING), false, false, null));
            }
            return;
        }
        Spec.Mode turnip = Probe.turnipMode(spec);
        boolean drivers = turnip != null && selected.renderers.contains(turnip.id) && Build.VERSION.SDK_INT >= turnip.minSdk && gpu.qualcomm();
        Spec.Mode panvk = Probe.panvkMode(spec);
        boolean panvkDrivers = panvk != null && selected.renderers.contains(panvk.id) && Build.VERSION.SDK_INT >= panvk.minSdk
            && Probe.mali(this, Probe.report(this));
        if (selected.renderers.isEmpty()) return;
        LinearLayout card = section(renderer, Texts.RENDERER);
        List<Renderers.Status> statuses = rendererStatuses(selected);
        String explicit = Renderers.explicitChoice(this, spec, selected, hooks);
        java.util.Map<String, String> probe = Probe.report(this);
        /* A saved choice that can no longer run here is switched to a working renderer, once, with a toast
           (Renderers.replacement; only on a final verdict of the driver check). */
        if (explicit != null && !spec.sharedEditionSettings) {
            Renderers.Status switched = Renderers.replacement(statuses, explicit, spec.defaultMode,
                !Probe.running(this) && (!Probe.needed(spec) || probe != null));
            if (switched != null) {
                Renderers.Status lost = Renderers.status(statuses, explicit);
                if (!saveRenderer(selected, switched.mode.id)) return;
                android.widget.Toast.makeText(this, Texts.fmt(this, Texts.R_SWITCHED, rendererTitle(lost.mode, probe),
                    lost.reason, rendererTitle(switched.mode, probe)), android.widget.Toast.LENGTH_LONG).show();
                explicit = switched.mode.id;
            }
        }
        String chosen = explicit != null ? explicit : spec.defaultMode;
        for (Renderers.Status s : statuses) {
            CharSequence hint = s.reason;
            if (s.available) {
                java.util.List<String> originals = originalFormats(), formats = new java.util.ArrayList<>(originals);
                if (!spec.textureBackend.isEmpty() && selected.readsCache(s.mode)) {
                    for (String format : spec.etc2Formats) if (!formats.contains(format)) formats.add(format);
                    for (String format : spec.astcFormats) if (!formats.contains(format)) formats.add(format);
                }
                Long caps = s.mode.vulkanKind() ? TextureFormats.vulkan(probe, s.mode.driverKey()) : gpu.formats;
                android.text.SpannableStringBuilder text = new android.text.SpannableStringBuilder();
                if (s.reason != null && !s.reason.isEmpty()) text.append(s.reason).append('\n');
                int from = text.length();
                text.append(RendererInfo.textures(this, caps, formats, originals));
                /* All of the game's formats: that line in the base's green. */
                if (RendererInfo.allSupported(caps, originals))
                    text.setSpan(new android.text.style.ForegroundColorSpan(ui.good), from, text.length(), 0);
                String key = s.mode.driverKey();
                String name = s.mode.vulkanKind() && probe != null ? probe.getOrDefault(key + ".device", "") : gpu.renderer;
                String driver = s.mode.vulkanKind() && probe != null ? probe.getOrDefault(key + ".driver", "") : gpu.glesDriver;
                String warning = hooks.rendererWarning(this, s.mode.id, name, driver);
                if (warning != null) text.append('\n').append(warning);
                hint = text;
            }
            card.addView(ui.choice(rendererTitle(s.mode, probe), hint, s.mode.id.equals(chosen), s.available, !s.available ? null : () -> {
                if (!saveRenderer(selected, s.mode.id)) return;
                refresh(Texts.RENDERER, Texts.TEXTURES, Texts.PLAY);
            }));
        }
        String effective = Renderers.effective(spec.defaultMode, statuses, chosen, explicit != null);
        Renderers.Status current = Renderers.status(statuses, chosen);
        Spec.Mode used = spec.mode(effective), fallback = spec.mode(spec.defaultMode);
        if (!effective.equals(chosen) && current != null) {
            card.addView(ui.label(Texts.fmt(this, Texts.N_FALLBACK, current.mode.title, current.reason, used != null ? used.title : effective), 13, ui.error));
        } else if (current != null && !current.verified && fallback != null && !fallback.id.equals(chosen)) {
            card.addView(ui.label(Texts.fmt(this, Texts.N_UNCHECKED, current.mode.title, fallback.title), 13, ui.error));
        }
        if (drivers) {
            driverControls(card, VulkanDriver.TURNIP, ASK_DRIVER);
            TextView download = ui.button(Texts.t(this, Texts.TURNIP_DOWNLOAD), Ui.SECONDARY, this::chooseTurnipRepo);
            Ui.enable(download, idle());
            card.addView(ui.buttons(download));
        }
        if (panvkDrivers) driverControls(card, VulkanDriver.PANVK, ASK_PANVK_DRIVER);
        for (Spec.Option option : spec.options(selected.id)) {
            if (!option.rendererSetting || (option.arm64Only && !android.os.Process.is64Bit())) continue;
            View control = ui.toggle(Texts.of(this, option.title), Texts.of(this, option.hint),
                Renderers.on(Launch.option(this, option)), on -> selectOption(option, on ? "1" : "0"));
            Ui.enable(control, idle());
            card.addView(control);
        }
        if (!gpu.renderer.isEmpty()) card.addView(ui.label(gpu.renderer, 12, ui.muted));
    }

    private boolean saveRenderer(Spec.Distribution d, String id) {
        if (Renderers.choose(this, d, hooks, id)) return true;
        note(Texts.RENDERER, Texts.t(this, Texts.E_SAVE_OPTION), true);
        return false;
    }

    private String rendererTitle(Spec.Mode mode) {
        return rendererTitle(mode, Probe.report(this));
    }

    private String rendererTitle(Spec.Mode mode, java.util.Map<String, String> probe) {
        return RendererInfo.title(mode.kind, mode.title, Texts.t(this, Texts.VK_SYSTEM),
            gpu == null ? 0 : gpu.gles, gpu == null ? 0 : gpu.vulkan, probe);
    }

    private void driverControls(LinearLayout card, VulkanDriver driver, int request) {
        boolean panvk = driver == VulkanDriver.PANVK;
        String title = driver.title(this);
        card.addView(ui.label(Texts.fmt(this, panvk ? Texts.PANVK_DRIVER : Texts.TURNIP_DRIVER,
            title.isEmpty() ? Texts.t(this, Texts.TURNIP_BUILTIN) : title), 14, ui.text));
        card.addView(ui.label(Texts.t(this, panvk ? Texts.PANVK_HINT : Texts.TURNIP_HINT), 12, ui.muted));
        TextView choose = ui.button(Texts.t(this, Texts.TURNIP_CHOOSE), Ui.SECONDARY, () -> pick(Pickers.DRIVER, request, null));
        Ui.enable(choose, idle());
        if (title.isEmpty()) card.addView(ui.buttons(choose));
        else {
            TextView reset = ui.button(Texts.t(this, Texts.TURNIP_RESET), Ui.QUIET, () -> resetDriver(driver));
            Ui.enable(reset, idle());
            card.addView(ui.buttons(choose, reset));
        }
    }

    private void importDriver(VulkanDriver driver, Uri uri, File file) {
        if (!idle()) return;
        boolean panvk = driver == VulkanDriver.PANVK;
        setBusy(Texts.RENDERER, Texts.t(this, Texts.TURNIP_COPYING));
        background(() -> driver.install(this, uri, file), title -> {
            setBusy(null);
            note(Texts.RENDERER, Texts.fmt(this, panvk ? Texts.PANVK_DRIVER : Texts.TURNIP_DRIVER, title), false);
            checkRenderer();
            refresh(Texts.ABOUT);
        }, problem -> {
            setBusy(null);
            note(Texts.RENDERER, Texts.fmt(this, panvk ? Texts.E_PANVK : Texts.E_TURNIP, String.valueOf(problem.getMessage())), true);
        });
    }

    private void resetDriver(VulkanDriver driver) {
        if (!idle()) return;
        setBusy(Texts.RENDERER, Texts.t(this, Texts.R_CHECKING));
        background(() -> { driver.reset(this); return true; }, done -> {
            setBusy(null); checkRenderer(); refresh(Texts.ABOUT);
        }, failure -> {
            setBusy(null); note(Texts.RENDERER, Texts.failure(this, Failure.of(failure)), true);
        });
    }

    private void chooseTurnipRepo() {
        if (!idle()) return;
        ui.show(ui.dialog().setTitle(Texts.t(this, Texts.TURNIP_REPOS))
            .setItems(TurnipReleases.REPOSITORIES, (dialog, which) -> openTurnipRepo(TurnipReleases.REPOSITORIES[which]))
            .setNegativeButton(Texts.t(this, Texts.CANCEL), null));
    }

    private void openTurnipRepo(String repo) {
        if (!idle()) return;
        setBusy(Texts.RENDERER, Texts.t(this, Texts.TURNIP_LOADING));
        background(() -> TurnipReleases.releases(this, repo), releases -> {
            setBusy(null);
            turnipRepo = repo;
            turnipReleases = releases;
            turnipIndex = turnipStep(-1, 1);
            showTurnipRelease();
        }, failure -> {
            setBusy(null);
            note(Texts.RENDERER, Texts.failure(this, Failure.of(failure)), true);
        });
    }

    private int turnipStep(int from, int direction) {
        if (turnipReleases != null) for (int i = from + direction; i >= 0 && i < turnipReleases.length(); i += direction) {
            org.json.JSONObject release = turnipReleases.optJSONObject(i);
            if (release != null && !release.optBoolean("draft")) return i;
        }
        return from;
    }

    private void showTurnipRelease() {
        if (turnipDialog != null) turnipDialog.dismiss();
        if (turnipIndex < 0) {
            note(Texts.RENDERER, Texts.t(this, Texts.TURNIP_NO_RELEASES), true);
            return;
        }
        org.json.JSONObject release = turnipReleases.optJSONObject(turnipIndex);
        ScrollView scroll = new ScrollView(this);
        LinearLayout layout = new LinearLayout(this);
        layout.setOrientation(LinearLayout.VERTICAL);
        layout.setPadding(ui.dp(20), ui.dp(8), ui.dp(20), ui.dp(8));
        layout.addView(ui.label(turnipRepo + "  " + release.optString("tag_name"), 16, ui.text));
        int newer = turnipStep(turnipIndex, -1), older = turnipStep(turnipIndex, 1);
        List<TextView> moves = new ArrayList<>();
        if (newer != turnipIndex) moves.add(ui.button(Texts.t(this, Texts.TURNIP_NEWER), Ui.QUIET, () -> {
            turnipIndex = newer; showTurnipRelease();
        }));
        if (older != turnipIndex) moves.add(ui.button(Texts.t(this, Texts.TURNIP_OLDER), Ui.QUIET, () -> {
            turnipIndex = older; showTurnipRelease();
        }));
        if (!moves.isEmpty()) layout.addView(ui.buttons(moves.toArray(new TextView[0])));
        String body = release.optString("body");
        if (body.length() > 100000) body = body.substring(0, 100000);
        TextView notes = ui.label(body.isEmpty() ? Texts.t(this, Texts.TURNIP_NO_NOTES) : body, 13, ui.text);
        notes.setTextIsSelectable(true);
        layout.addView(notes);
        org.json.JSONArray assets = release.optJSONArray("assets");
        int files = 0;
        if (assets != null) for (int i = 0; i < assets.length(); ++i) {
            org.json.JSONObject asset = assets.optJSONObject(i);
            if (asset == null) continue;
            String name = asset.optString("name"), url = asset.optString("browser_download_url");
            String lower = name.toLowerCase(java.util.Locale.ROOT);
            if (!lower.endsWith(".zip") && !lower.endsWith(".so")) continue;
            long size = asset.optLong("size");
            TextView download = ui.button(name + (size > 0 ? " (" + Texts.size(this, size) + ")" : ""), Ui.SECONDARY, () -> {
                if (!idle()) return;
                turnipDialog.dismiss();
                confirmJob(new TurnipDownload(this, name, url));
            });
            Ui.enable(download, !url.isEmpty() && size <= TurnipReleases.MAX_BYTES);
            layout.addView(download);
            ++files;
        }
        if (files == 0) layout.addView(ui.label(Texts.t(this, Texts.TURNIP_NO_FILES), 13, ui.muted));
        scroll.addView(layout);
        turnipDialog = ui.show(ui.dialog().setTitle(Texts.t(this, Texts.TURNIP_RELEASE))
            .setView(scroll).setNegativeButton(Texts.t(this, Texts.CANCEL), null));
    }

    private void checkRenderer() {
        if (!ready(selected)) return;
        if (hasWindowFocus()) Probe.start(this, spec);
        if (Probe.running(this)) {
            handler.removeCallbacks(probeWatch);
            handler.postDelayed(probeWatch, PROBE_POLL_MS);
        }
        refresh(Texts.RENDERER, Texts.TEXTURES, Texts.PLAY);
    }

    /* ---------------------------------------------------------- options */

    private void refreshOptions() {
        options.removeAllViews();
        List<Spec.Option> list = new ArrayList<>(spec.options(selected.id));
        list.removeIf(o -> o.rendererSetting);
        if (!selected.intro && list.isEmpty() && spec.folders.isEmpty()) return;
        LinearLayout card = section(options, Texts.OPTIONS);
        String capabilitySummary=PortHooks.of(this).settingsSummary(this,selected.id);
        if(capabilitySummary!=null)card.addView(ui.label(capabilitySummary,12,ui.muted));
        if (selected.intro) {
            String key = EditionChoices.introKey(spec, selected);
            card.addView(ui.toggle(Texts.t(this, Texts.SKIP_INTRO), null,
                "1".equals(State.get(this, State.CHOICES, key, selected.introDefault ? "1" : "0")),
                on -> {
                    if (!State.put(this, State.CHOICES, key, on ? "1" : "0")) {
                        note(Texts.OPTIONS, Texts.t(this, Texts.E_SAVE_OPTION), true);
                        refresh(Texts.OPTIONS);
                    }
                }));
        }
        java.util.Set<String> installedFolders = new java.util.HashSet<>();
        if (list.stream().anyMatch(o -> !o.presentFolder.isEmpty())) {
            for (Spec.Part p : selected.parts) {
                File root = Install.folder(this, spec, selected, p);
                File[] children = root.listFiles();
                if (children != null) for (File child : children) if (child.isDirectory())
                    installedFolders.add(child.getName().toLowerCase(java.util.Locale.ROOT));
                if (!Install.mount(this, selected, p).isEmpty()) try {
                    installedFolders.addAll(StoredArchive.folders(Install.archiveIndex(this, selected, p)));
                } catch (IOException e) { Work.warn("cannot read pack folders", e); }
            }
        }
        list.removeIf(o -> o.arm64Only && !android.os.Process.is64Bit());
        list.removeIf(o -> !o.presentFolder.isEmpty() && !installedFolders.contains(o.presentFolder.toLowerCase(java.util.Locale.ROOT)));
        List<Spec.Option> packs = new ArrayList<>(), effects = new ArrayList<>();
        for (Spec.Option o : list) {
            if (o.key.startsWith("pack_")) packs.add(o);
            else if (o.key.equals("ui_fsr") || o.key.equals("render_aa") || o.key.equals("render_msaa") || o.key.equals("render_upscaler")) effects.add(o);
        }
        addOptionGroup(card, optionText("launcher_graphics_effects"), effects);
        addOptionGroup(card, optionText("launcher_packs"), packs);
        String previousGroup = "";
        for (Spec.Option o : list) {
            if (packs.contains(o) || effects.contains(o)) continue;
            if (!o.presentFolder.isEmpty() && !installedFolders.contains(o.presentFolder.toLowerCase(java.util.Locale.ROOT))) continue;
            String group = Texts.of(this, o.groupTitle);
            if (!group.isEmpty() && !group.equals(previousGroup)) {
                card.addView(ui.heading(group));
                String groupHint = Texts.of(this, o.groupHint);
                if (!groupHint.isEmpty()) card.addView(ui.label(groupHint, 13, ui.muted));
            }
            previousGroup = group;
            if (o.arm64Only && !android.os.Process.is64Bit()) continue;
            String key = EditionChoices.optionKey(o), value = Launch.option(this, o);
            if (EditionChoices.LANGUAGE.equals(key)) {
                String languageNotice = gameLanguageNotice(selected);
                if (languageNotice != null) card.addView(ui.label(languageNotice, 13, Ui.WARNING));
            }
            if (spec.performanceHud && "fps_counter".equals(o.key)) {
                card.addView(ui.toggle(Texts.of(this, o.title), null, !"0".equals(value), on ->
                    saveChoices(prefs -> {
                        prefs.setProperty(HudField.KEY, Integer.toString(HudField.mask(prefs, value)));
                        prefs.setProperty(key, on ? "1" : "0");
                    })));
                card.addView(ui.buttons(ui.button(Texts.t(this, Texts.HUD_SETTINGS), Ui.SECONDARY,
                    () -> hudSettings(Launch.option(this, o)))));
            } else if ("bool".equals(o.type)) {
                card.addView(ui.toggle(Texts.of(this, o.title), Texts.of(this, o.hint), "1".equals(value) || "true".equals(value),
                    on -> {
                        saveChoice(key, on ? "1" : "0");
                        /* A renderer mode behind this switch ("option") comes or goes with it. */
                        if (spec.modesNeed(o.key)) refresh(Texts.RENDERER, Texts.TEXTURES, Texts.PLAY);
                    }));
                android.view.View editor = hooks.optionEditor(this, o.key);
                if (editor != null) card.addView(editor);
            } else if ("choice".equals(o.type)) {
                if (o.choices.size() == 2 && o.choices.contains("0") && o.choices.contains("1")) {
                    card.addView(ui.toggle(Texts.of(this, o.title), Texts.of(this, o.hint), "1".equals(value),
                        on -> selectOption(o, on ? "1" : "0")));
                    continue;
                }
                if (o.choices.size() > 4 || o.key.endsWith("language")) {
                    String[] titles = new String[o.choices.size()];
                    int checked = -1;
                    for (int i = 0; i < titles.length; ++i) {
                        titles[i] = Texts.of(this, o.choiceTitles.get(i));
                        String problem = hooks.optionProblem(this, o.key, o.choices.get(i));
                        if (problem != null) titles[i] += " — " + problem;
                        if (o.choices.get(i).equals(value)) checked = i;
                    }
                    final int selectedChoice = checked;
                    card.addView(ui.choice(Texts.of(this, o.title), checked < 0 ? value : titles[checked], false, true,
                        () -> ui.show(ui.dialog().setTitle(Texts.of(this, o.title))
                            .setSingleChoiceItems(titles, selectedChoice, (dialog, which) -> {
                                String problem = hooks.optionProblem(this, o.key, o.choices.get(which));
                                if (problem != null) {
                                    if (selectedChoice >= 0) ((android.app.AlertDialog)dialog).getListView().setItemChecked(selectedChoice, true);
                                    ui.show(ui.dialog().setMessage(problem).setPositiveButton(Texts.t(this, Texts.OK), null));
                                    return;
                                }
                                dialog.dismiss();
                                selectOption(o, o.choices.get(which));
                            }).setNegativeButton(Texts.t(this, Texts.CANCEL), null))));
                    continue;
                }
                card.addView(ui.label(Texts.of(this, o.title), 15, ui.text));
                for (int i = 0; i < o.choices.size(); ++i) {
                    String choice = o.choices.get(i);
                    card.addView(ui.choice(Texts.of(this, o.choiceTitles.get(i)), null, choice.equals(value), true, () -> {
                        selectOption(o, choice);
                    }));
                }
            } else {
                card.addView(ui.choice(Texts.of(this, o.title), value.isEmpty() ? Texts.of(this, o.hint) : value, false, true,
                    () -> editText(o, key, value)));
            }
        }
        String hint = Texts.of(this, spec.optionsHint);
        if (!hint.isEmpty()) card.addView(ui.label(hint, 13, ui.muted));
        for (Spec.Folder f : spec.folders) {
            File folder = spec.resolve(this, f.path);
            LinearLayout content = ui.card(options);
            content.addView(ui.heading(Texts.of(this, f.title)));
            TextView path = ui.label(folder.getPath(), 13, ui.text);
            path.setTextIsSelectable(true);
            content.addView(path);
            String description = Texts.of(this, f.hint);
            if (!description.isEmpty()) content.addView(ui.label(description, 13, ui.muted));
            content.addView(ui.buttons(ui.button(Texts.t(this, Texts.COPY), Ui.SECONDARY,
                () -> Diagnostics.copy(this, folder.getPath()))));
        }
    }

    private String optionText(String name, Object... args) {
        android.content.res.Configuration config = new android.content.res.Configuration(getResources().getConfiguration());
        config.setLocale(java.util.Locale.forLanguageTag(Texts.language(this)));
        android.content.Context localized = createConfigurationContext(config);
        int id = getResources().getIdentifier(name, "string", getPackageName());
        return localized.getString(id, args);
    }

    /** The value "on" means: the default when that is on already, else the first one after "off". */
    static String onValue(Spec.Option option) {
        if (option.choices.isEmpty()) return "1";
        return option.choices.indexOf(option.value) > 0 ? option.value : option.choices.get(1);
    }

    private boolean optionEnabled(Spec.Option option) {
        String value = Launch.option(this, option);
        return !"0".equals(value) && !"false".equals(value);
    }

    private void addOptionGroup(LinearLayout card, String title, List<Spec.Option> group) {
        if (group.isEmpty()) return;
        long enabled = group.stream().filter(this::optionEnabled).count();
        card.addView(ui.choice(title, optionText("launcher_enabled_count", enabled, group.size()),
            false, true, () -> optionGroupDialog(title, group)));
    }

    /** Frostpunk pattern: one scroll container, inline controls, fixed dialog actions. */
    private void optionGroupDialog(String title, List<Spec.Option> group) {
        ScrollView scroll = new ScrollView(this);
        LinearLayout values = new LinearLayout(this);
        values.setOrientation(LinearLayout.VERTICAL);
        values.setPadding(ui.dp(20), ui.dp(8), ui.dp(20), ui.dp(8));
        scroll.addView(values);
        Runnable[] populate = {null};
        populate[0] = () -> {
            int position = scroll.getScrollY();
            values.removeAllViews();
            String previous = "";
            for (Spec.Option option : group) {
                String heading = Texts.of(this, option.groupTitle);
                if (!heading.isEmpty() && !heading.equals(previous)) {
                    values.addView(ui.heading(heading));
                    String hint = Texts.of(this, option.groupHint);
                    if (!hint.isEmpty()) values.addView(ui.label(hint, 13, ui.muted));
                }
                previous = heading;
                values.addView(ui.toggle(Texts.of(this, option.title), Texts.of(this, option.hint), optionEnabled(option), on -> {
                    String current = Launch.option(this, option);
                    String value = on ? (optionEnabled(option) ? current : onValue(option)) : "0";
                    if (!State.put(this, State.CHOICES, EditionChoices.optionKey(option), value))
                        android.widget.Toast.makeText(this, Texts.t(this, Texts.E_SAVE_OPTION), android.widget.Toast.LENGTH_LONG).show();
                    populate[0].run();
                }));
                // Preserve both MSAA quality levels without opening a nested dialog.
                if (option.choices.size() > 2) {
                    android.widget.RadioGroup quality = new android.widget.RadioGroup(this);
                    quality.setOrientation(LinearLayout.HORIZONTAL);
                    for (int i = 1; i < option.choices.size(); ++i) {
                        final String value = option.choices.get(i);
                        android.widget.RadioButton button = new android.widget.RadioButton(this);
                        button.setId(View.generateViewId());
                        button.setText(Texts.of(this, option.choiceTitles.get(i)));
                        button.setTextColor(ui.text);
                        button.setButtonTintList(android.content.res.ColorStateList.valueOf(ui.accent));
                        quality.addView(button);
                        button.setChecked(value.equals(Launch.option(this, option)));
                        button.setOnClickListener(v -> {
                            if (!State.put(this, State.CHOICES, EditionChoices.optionKey(option), value))
                                android.widget.Toast.makeText(this, Texts.t(this, Texts.E_SAVE_OPTION), android.widget.Toast.LENGTH_LONG).show();
                            populate[0].run();
                        });
                    }
                    values.addView(quality);
                }
            }
            scroll.post(() -> scroll.scrollTo(0, position));
        };
        populate[0].run();
        android.app.AlertDialog dialog = ui.show(ui.dialog().setTitle(title).setView(scroll)
            .setPositiveButton(Texts.t(this, Texts.OK), null)
            .setNeutralButton(optionText("launcher_toggle_all"), null));
        dialog.getButton(android.app.AlertDialog.BUTTON_NEUTRAL).setOnClickListener(v -> {
            boolean on = !group.stream().allMatch(this::optionEnabled);
            if (!State.update(this, State.CHOICES, prefs -> {
                for (Spec.Option option : group) {
                    String existing = prefs.getProperty(EditionChoices.optionKey(option), option.value);
                    String value = on ? (!"0".equals(existing) && !"false".equals(existing) ? existing
                        : onValue(option)) : "0";
                    prefs.setProperty(EditionChoices.optionKey(option), value);
                }
            })) android.widget.Toast.makeText(this, Texts.t(this, Texts.E_SAVE_OPTION), android.widget.Toast.LENGTH_LONG).show();
            populate[0].run();
        });
        dialog.setOnDismissListener(d -> { rescanFiles(); refresh(Texts.OPTIONS); });
    }

    android.app.AlertDialog hudSettings(String mode) {
        HudField[] fields = HudField.values();
        String[] names = new String[fields.length];
        boolean[] checked = new boolean[fields.length];
        int[] mask = {HudField.read(this, mode)};
        for (HudField field : fields) {
            names[field.ordinal()] = field.title[Texts.column(this)];
            checked[field.ordinal()] = field.in(mask[0]);
        }
        return ui.show(ui.dialog().setTitle(Texts.t(this, Texts.HUD_SETTINGS))
            .setMultiChoiceItems(names, checked, (dlg, i, on) -> {
                if (on) mask[0] |= fields[i].bit; else mask[0] &= ~fields[i].bit;
            })
            .setPositiveButton(Texts.t(this, Texts.OK), (dlg, w) ->
                saveChoice(HudField.KEY, Integer.toString(mask[0])))
            .setNegativeButton(Texts.t(this, Texts.CANCEL), null));
    }

    /** Cached file inspection serves both the edition card and its settings, including other editions. */
    private String gameLanguageNotice(Spec.Distribution d) {
        List<String> available = installed.languages.get(d.id);
        if (available == null) return null;
        for (Spec.Option option : spec.options(d.id)) if (EditionChoices.LANGUAGE.equals(EditionChoices.optionKey(option))) {
            String requested = DbpfLanguages.resolveSystem(Launch.option(this, option));
            String used = EditionChoices.language(requested, available);
            if (available.isEmpty()) return Texts.t(this, Texts.GAME_LANGUAGE_UNCHECKED);
            if (!requested.equals(used)) return Texts.fmt(this, Texts.GAME_LANGUAGE_FALLBACK,
                Texts.of(this, d.title), languageTitle(option, requested), languageTitle(option, used));
        }
        return null;
    }

    private String languageTitle(Spec.Option option, String value) {
        int index = option.choices.indexOf(value);
        return index < 0 ? value : Texts.of(this, option.choiceTitles.get(index));
    }

    /** A failed write must never leave a preference looking selected. */
    private boolean saveChoices(State.Change change) {
        if (State.update(this, State.CHOICES, change)) return true;
        android.widget.Toast.makeText(this, Texts.t(this, Texts.E_SAVE_OPTION), android.widget.Toast.LENGTH_LONG).show();
        refresh(Texts.OPTIONS, Texts.ABOUT);
        return false;
    }

    private boolean saveChoice(String key, String value) {
        return saveChoices(values -> {
            if (value == null) values.remove(key); else values.setProperty(key, value);
        });
    }

    private void selectOption(Spec.Option option, String value) {
        String problem = hooks.optionProblem(this, option.key, value);
        if (problem != null) {
            if (option.rendererSetting) refresh(Texts.RENDERER);
            ui.show(ui.dialog().setMessage(problem).setPositiveButton(Texts.t(this, Texts.OK), null));
            return;
        }
        Runnable save = () -> {
            if (!saveChoice(EditionChoices.optionKey(option), value))
                note(option.rendererSetting ? Texts.RENDERER : Texts.OPTIONS, Texts.t(this, Texts.E_SAVE_OPTION), true);
            rescanFiles();
            refresh(option.rendererSetting ? Texts.RENDERER : Texts.OPTIONS, Texts.PLAY);
        };
        CharSequence warning = hooks.optionWarning(this, option.key, value);
        if (warning == null) save.run();
        else ui.show(ui.dialog().setTitle(Texts.of(this, option.title)).setMessage(warning)
            .setPositiveButton(Texts.t(this, Texts.CONTINUE), (d, w) -> save.run())
            .setNegativeButton(Texts.t(this, Texts.CANCEL), null));
    }

    private void editText(Spec.Option o, String key, String value) {
        EditText field = new EditText(this);
        field.setText(value);
        field.setSingleLine(false);
        field.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_FLAG_MULTI_LINE | InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS);
        ui.show(ui.dialog().setTitle(Texts.of(this, o.title)).setMessage(Texts.of(this, o.hint)).setView(field)
            .setPositiveButton(Texts.t(this, Texts.OK), (d, w) -> {
                saveChoice(key, field.getText().toString().trim());
                refresh(Texts.OPTIONS);
            })
            .setNegativeButton(Texts.t(this, Texts.CANCEL), null));
    }

    /* --------------------------------------------------------- textures */

    private TextureBackend textureBackend() {
        if (textures == null && !spec.textureBackend.isEmpty()) {
            try {
                textures = (TextureBackend) Class.forName(spec.textureBackend).getDeclaredConstructor().newInstance();
            } catch (ReflectiveOperationException | ClassCastException | LinkageError e) {
                android.util.Log.w("Launcher", "textures: " + e);
            }
        }
        return textures;
    }

    private List<TextureBackend.Mod> pendingModTextures() {
        Spec.Mode mode = textureMode();
        Long caps = Launch.textureCaps(this, mode, gpu);
        if (mode == null || !selected.readsCache(mode) || !Boolean.FALSE.equals(TextureFormats.supports(caps, originalFormats()))
                || !Boolean.TRUE.equals(TextureFormats.supports(caps, spec.etc2Formats)) || textureBackend() == null)
            return java.util.Collections.emptyList();
        return textures.pendingMods(this, selected.id, textureRoot());
    }

    private String modArchives(List<TextureBackend.Mod> mods) {
        long bytes = 0;
        for (TextureBackend.Mod mod : mods) bytes += mod.bytes;
        return Texts.fmt(this, Texts.MOD_ARCHIVES, mods.size(), Texts.size(this, bytes));
    }

    private boolean offerTextures(Spec.Distribution d) {
        Spec.Mode mode = textureMode();
        if (!idle() || mode == null || !d.readsCache(mode) || textureBackend() == null) return false;
        Long caps = Launch.textureCaps(this, mode, gpu);
        if (caps == null) return false;
        if (textureScan == null || !textureSourceKey().equals(textureSource)) {
            if (!ready(d)) return false;
            texturePlay = d;
            android.util.Log.i("Launcher", "Play queued during texture scan: " + d.id + " epoch=" + textureEpoch);
            texturePlayCheckingNote = true;
            note(Texts.PLAY, Texts.t(this, Texts.CHECKING), false);
            refresh(Texts.TEXTURES);
            return true;
        }
        List<String> formats = originalFormats();
        if (textureScan.failure != null || textureScan.textures == 0 || formats.isEmpty()) return false;
        /* What this renderer lacks and an existing cache does not cover yet (a cache of a backend that converts
           everything covers all): after a renderer change a selective cache is extended, never redone. */
        int existing = textureScan.converted;
        boolean selective = textures.selective();
        List<String> convert = TextureFormats.uncovered(TextureFormats.missing(caps, formats), existing, selective ? cacheCovers() : null);
        if (convert.isEmpty()) return false;
        boolean etc2 = (existing == 0 || existing == TextureBackend.ETC2) && Boolean.TRUE.equals(TextureFormats.supports(caps, spec.etc2Formats));
        boolean astc = (existing == 0 || existing == TextureBackend.ASTC) && Boolean.TRUE.equals(TextureFormats.supports(caps, spec.astcFormats))
            && textures.canEncode(TextureBackend.ASTC);
        /* port.json textures.conversionRequired: no start without the conversion (owner, 24 November 2026). */
        boolean required = spec.conversionRequired;
        if (!etc2 && !astc) {
            if (!required) return false;
            ui.show(ui.dialog().setTitle(Texts.t(this, Texts.TEXTURES))
                .setMessage(Texts.fmt(this, Texts.TEX_UNREADABLE, rendererTitle(mode), String.join(", ", convert)))
                .setPositiveButton(Texts.t(this, Texts.OK), null));
            return true;
        }
        String key = "textureOffer." + textureSourceKey() + "." + mode.id + "." + String.join(",", convert);
        if (!required && "1".equals(State.get(this, State.CHOICES, key, ""))) return false;
        List<String> sources = selective ? convert : null;
        String which = selective ? Texts.fmt(this, Texts.TEX_CONVERT_ONLY, String.join(", ", convert))
            : Texts.fmt(this, Texts.TEX_CONVERT_ALL, String.join(", ", formats));
        String message = Texts.fmt(this, Texts.TEX_OFFER, rendererTitle(mode), String.join(", ", convert)) + "\n\n" + which;
        android.app.AlertDialog.Builder dialog = ui.dialog().setTitle(Texts.t(this, Texts.TEXTURES));
        if (required) {
            /* Cancel and back leave the player in the launcher: nothing is saved, the next Play asks again. */
            dialog.setMessage(message + "\n\n" + Texts.fmt(this, Texts.TEX_REQUIRED, rendererTitle(mode)))
                .setNegativeButton(Texts.t(this, Texts.CANCEL), null);
        } else {
            dialog.setMessage(message)
                .setNegativeButton(Texts.t(this, Texts.NOT_NOW), (dlg, w) -> {
                    State.put(this, State.CHOICES, key, "1");
                    if (!offerModTextures(d)) startEdition(d);
                });
        }
        if (etc2) dialog.setPositiveButton("ETC2", (dlg, w) -> startTextures(TextureBackend.ETC2, sources));
        if (astc) dialog.setNeutralButton("ASTC", (dlg, w) -> startTextures(TextureBackend.ASTC, sources));
        ui.show(dialog);
        return true;
    }

    /** The source formats the existing conversion covers: the backend's own word (Scan.convertedFormats), else
     *  the launcher's record of the conversions it ran (TextureFormats.covered), else all of them (null): a
     *  conversion of a backend that re-encodes everything, or one from before this record. Empty: no cache. */
    private List<String> cacheCovers() {
        if (textureScan == null || textureScan.converted == 0) return new ArrayList<>();
        if (textureScan.convertedFormats != null) return textureScan.convertedFormats;
        String record = State.get(this, State.CHOICES, coverKey(), "");
        return record.isEmpty() ? null : TextureFormats.covers(record);
    }

    private String coverKey() { return "textureCovers." + textureSourceKey(); }

    /** What a conversion converts now: for a selective backend, the source formats the selected renderer lacks
     *  and the cache does not cover; null: all of them (a backend that converts everything, nothing missing, or
     *  formats not known yet). */
    private List<String> textureSources() {
        if (textureBackend() == null || !textures.selective()) return null;
        Spec.Mode mode = textureMode();
        Long caps = mode == null ? null : Launch.textureCaps(this, mode, gpu);
        List<String> formats = originalFormats();
        if (caps == null || formats.isEmpty()) return null;
        List<String> convert = TextureFormats.uncovered(TextureFormats.missing(caps, formats),
            textureScan == null ? 0 : textureScan.converted, cacheCovers());
        return convert.isEmpty() ? null : convert;
    }

    private boolean offerModTextures(Spec.Distribution d) {
        if (!idle()) return false;
        List<TextureBackend.Mod> mods = new ArrayList<>(pendingModTextures());
        mods.removeIf(mod -> mod.offered);
        if (mods.isEmpty()) return false;
        modDialog(mods, d);
        return true;
    }

    private void modDialog(List<TextureBackend.Mod> mods, Spec.Distribution play) {
        StringBuilder details = new StringBuilder(modArchives(mods));
        for (TextureBackend.Mod mod : mods) details.append('\n').append(mod.archive.getName());
        details.append("\n\n").append(Texts.t(this, Texts.MOD_WHY));
        TextureBackend backend = textures;
        ui.show(ui.dialog().setTitle(Texts.t(this, Texts.MOD_TEXTURES)).setMessage(details)
            .setPositiveButton(Texts.t(this, play == null ? Texts.MOD_CONVERT : Texts.MOD_CONVERT_PLAY), (dlg, w) -> {
                backend.markMods(this, mods, false);
                Work.Job job = textureJob(backend, textureRoot(), mods, TextureBackend.ETC2);
                if (play == null) startJob(job);
                else {
                    startEdition(play);
                    runJob(job);
                }
            })
            .setNegativeButton(Texts.t(this, Texts.NOT_NOW), (dlg, w) -> {
                backend.markMods(this, mods, false);
                if (play != null) startEdition(play);
            })
            .setNeutralButton(Texts.t(this, Texts.MOD_IGNORE), (dlg, w) -> {
                backend.markMods(this, mods, true);
                if (play != null) startEdition(play);
                else refresh(Texts.TEXTURES);
            }));
    }

    private String textureError(String detail, boolean unreadableArchive) {
        return unreadableArchive ? Texts.t(this, Texts.TEX_ARCHIVE_HELP) + "\n" + detail : detail;
    }

    private File textureRoot() {
        Spec.Part first = selected.parts.get(0);
        return Install.folder(this, spec, selected, first);
    }

    private String textureSourceKey() {
        return selected.id + "\n" + textureRoot().getAbsolutePath() + "\n"
            + Install.mount(this, selected, selected.parts.get(0));
    }

    private void clearTexturePlayCheckingNote() {
        if (!texturePlayCheckingNote) return;
        texturePlayCheckingNote = false;
        if (Texts.t(this, Texts.CHECKING).contentEquals(message(Texts.PLAY).getText()))
            note(Texts.PLAY, null, false);
    }

    private void resumeTexturePlay() {
        Spec.Distribution requested = texturePlay;
        if (requested == null || requested != selected || textureScanning || textureScan == null
                || !textureSource.equals(textureSourceKey()) || !hasWindowFocus() || isFinishing() || isDestroyed()) return;
        texturePlay = null;
        android.util.Log.i("Launcher", "Queued Play resumed after texture scan: " + requested.id + " epoch=" + textureEpoch);
        clearTexturePlayCheckingNote();
        play(requested);
    }

    private void textureScanFinished(String source, long epoch, TextureBackend.Scan scan) {
        if (epoch != textureEpoch) return;
        textureScanning = false;
        if (source.equals(textureSource)) textureScan = scan;
        refresh(Texts.TEXTURES, Texts.RENDERER);
        if (texturePlay != null && texturePlay != selected) {
            texturePlay = null;
            clearTexturePlayCheckingNote();
        }
        if (texturePlay != null && source.equals(textureSourceKey())) resumeTexturePlay();
    }

    private interface TextureOperation<T> { T run(File index, int archiveFd); }

    private <T> T withTextureArchive(Spec.Distribution distribution, TextureOperation<T> operation) throws IOException {
        Spec.Part part = distribution.parts.get(0);
        String mount = Install.mount(this, distribution, part);
        if (mount.isEmpty()) return operation.run(null, -1);
        File index = Install.archiveIndex(this, distribution, part);
        ParcelFileDescriptor descriptor;
        try {
            descriptor = Install.openArchive(this, mount);
        } catch (IOException | SecurityException failure) {
            throw new IOException(Texts.t(this, Texts.ARCHIVE_UNAVAILABLE), failure);
        }
        try (ParcelFileDescriptor fd = descriptor) {
            return operation.run(index, fd.getFd());
        }
    }

    private void refreshTextures(boolean idle) {
        texturesBox.removeAllViews();
        if (!spec.textureSection || gpu == null) return;
        LinearLayout card = section(texturesBox, Texts.TEXTURES);
        Spec.Mode mode = textureMode();
        String hint = Texts.of(this, spec.textureHint);
        card.addView(ui.label(hint.isEmpty() ? Texts.t(this, Texts.TEX_COMPARE) : hint, 13, ui.muted));
        if (mode != null && !selected.readsCache(mode)) card.addView(ui.label(Texts.t(this, Texts.TEX_MODE_ORIGINAL), 13, ui.muted));
        if (initializing) return;
        if (!ready(selected)) return;
        if (textureBackend() == null) return;
        List<TextureBackend.Mod> mods = idle ? pendingModTextures() : java.util.Collections.emptyList();
        if (!mods.isEmpty()) {
            LinearLayout owner = (LinearLayout) card.getParent();
            int position = owner.indexOfChild(card);
            owner.addView(ui.label(modArchives(mods), 13, ui.accent), position);
            owner.addView(ui.button(Texts.t(this, Texts.MOD_CONVERT), Ui.SECONDARY, () -> {
                if (idle()) modDialog(mods, null);
            }), position + 1);
        }
        String source = textureSourceKey();
        if (!source.equals(textureSource)) {
            textureSource = source;
            textureScan = null;
            note(Texts.TEXTURES, null, false);
        }
        if (textureScan == null) {
            if (!textureScanning && idle) {
                File root = textureRoot();
                Spec.Distribution distribution = selected;
                long epoch = textureEpoch;
                textureScanning = true;
                TextureBackend backend = textures;
                background(() -> {
                    // QA-only timing control for reproducing Play/rotation races on a warm cache.
                    String qa = getIntent().getStringExtra("userdata");
                    int delay = getIntent().getIntExtra("qa_texture_scan_delay_ms", 0);
                    if (qa != null && qa.matches("userdata-qa-g178-[A-Za-z0-9_-]{1,59}") && delay > 0) {
                        android.util.Log.i("Launcher", "QA texture scan window: " + distribution.id + " epoch=" + epoch);
                        Thread.sleep(Math.min(delay, 10000));
                    }
                    File cache = Install.textureCacheRoot(this, spec, distribution, root);
                    return withTextureArchive(distribution, (index, fd) -> backend.scan(root, cache, index, fd));
                }, scan -> textureScanFinished(source, epoch, scan), failure -> {
                    TextureBackend.Scan scan = new TextureBackend.Scan();
                    scan.failure = failure.getMessage() != null ? failure.getMessage() : failure.toString();
                    textureScanFinished(source, epoch, scan);
                });
            }
            return;
        }
        TextureBackend.Scan s = textureScan;
        boolean converted = s.converted != 0;
        if (s.failure != null) { note(Texts.TEXTURES, textureError(s.failure, s.unreadableArchive), true); return; }
        if (converted) {
            card.addView(ui.label(Texts.fmt(this, Texts.TEX_DONE, s.converted == TextureBackend.ASTC ? "ASTC" : "ETC2",
                Texts.size(this, s.convertedBytes)), 14, ui.text));
            List<String> covers = textures.selective() ? cacheCovers() : null;
            if (covers != null && !covers.isEmpty())
                card.addView(ui.label(Texts.fmt(this, Texts.TEX_COVERS, String.join(", ", covers)), 13, ui.muted));
            if (s.originalsRemoved) card.addView(ui.label(Texts.t(this, Texts.TEX_GONE), 13, ui.muted));
            List<TextView> buttons = new ArrayList<>();
            /* A selective cache and a renderer that lacks formats it does not cover: convert those as well. */
            List<String> more = mode != null && selected.readsCache(mode) && !s.originalsRemoved ? textureSources() : null;
            Long target = mode == null ? null : Launch.textureCaps(this, mode, gpu);
            boolean readable = Boolean.TRUE.equals(TextureFormats.supports(target,
                s.converted == TextureBackend.ASTC ? spec.astcFormats : spec.etc2Formats));
            if (more != null && readable) {
                int format = s.converted;
                card.addView(ui.label(Texts.fmt(this, Texts.TEX_CONVERT_ONLY, String.join(", ", more)), 13, ui.muted));
                buttons.add(ui.button(Texts.fmt(this, Texts.TEX_CONVERT, format == TextureBackend.ASTC ? "ASTC" : "ETC2"), Ui.SECONDARY,
                    () -> startTextures(format, more)));
            }
            if (s.removable > 0) buttons.add(ui.button(Texts.fmt(this, Texts.TEX_REMOVE, Texts.size(this, s.removable)), Ui.SECONDARY,
                () -> ui.show(ui.dialog().setTitle(Texts.t(this, Texts.TEXTURES))
                    .setMessage(Texts.fmt(this, Texts.TEX_REMOVE_ASK, Texts.size(this, s.removable)))
                    .setPositiveButton(Texts.t(this, Texts.DELETE), (d, w) -> startTextures(TEX_REMOVE_ORIGINALS))
                    .setNegativeButton(Texts.t(this, Texts.CANCEL), null))));
            if (!s.originalsRemoved) buttons.add(ui.button(Texts.t(this, Texts.TEX_UNDO), Ui.SECONDARY, () -> startTextures(0)));
            for (TextView b : buttons) Ui.enable(b, idle);
            if (!buttons.isEmpty()) card.addView(ui.buttons(buttons.toArray(new TextView[0])));
            return;
        }
        if (mode == null || !selected.readsCache(mode)) return;
        if (s.textures == 0) { card.addView(ui.label(Texts.t(this, Texts.TEX_NOTHING), 13, ui.muted)); return; }
        if (Boolean.FALSE.equals(TextureFormats.supports(Launch.textureCaps(this, mode, gpu), originalFormats())))
            card.addView(ui.label(Texts.t(this, Texts.TEX_WHY), 13, ui.muted));
        card.addView(ui.label(s.sampled ? Texts.t(this, Texts.TEX_SAMPLE)
            : Texts.fmt(this, s.estimated ? Texts.TEX_ESTIMATE : Texts.TEX_FOUND, s.textures, Texts.size(this, s.bytes)), 14, ui.text));
        List<TextView> buttons = new ArrayList<>();
        Long caps = Launch.textureCaps(this, mode, gpu);
        if (caps == null) return;
        /* Which textures a conversion touches: a selective backend only those of the formats the renderer lacks
           (nothing to do when it lacks none), any other backend all of them. */
        List<String> sources = textureSources(), known = originalFormats();
        if (textures.selective() && !known.isEmpty()) {
            if (sources == null) { card.addView(ui.label(Texts.t(this, Texts.TEX_NOTHING), 13, ui.muted)); return; }
            card.addView(ui.label(Texts.fmt(this, Texts.TEX_CONVERT_ONLY, String.join(", ", sources)), 13, ui.muted));
        } else if (!known.isEmpty()) {
            card.addView(ui.label(Texts.fmt(this, Texts.TEX_CONVERT_ALL, String.join(", ", known)), 13, ui.muted));
        }
        if (Boolean.TRUE.equals(TextureFormats.supports(caps, spec.astcFormats)) && textures.canEncode(TextureBackend.ASTC))
            buttons.add(ui.button(Texts.fmt(this, Texts.TEX_CONVERT, "ASTC"), Ui.SECONDARY, () -> startTextures(TextureBackend.ASTC, sources)));
        if (Boolean.TRUE.equals(TextureFormats.supports(caps, spec.etc2Formats)))
            buttons.add(ui.button(Texts.fmt(this, Texts.TEX_CONVERT, "ETC2"), Ui.SECONDARY, () -> startTextures(TextureBackend.ETC2, sources)));
        if (buttons.isEmpty()) { card.addView(ui.label(Texts.t(this, Texts.TEX_NO_TARGET), 13, ui.muted)); return; }
        for (TextView b : buttons) Ui.enable(b, idle);
        card.addView(ui.buttons(buttons.toArray(new TextView[0])));
    }

    /** format 0 removes the conversion, TEX_REMOVE_ORIGINALS the originals it replaced. */
    private void startTextures(int format) { startTextures(format, null); }

    /** sources: the source formats to convert (a selective backend); null: all of them. */
    private void startTextures(int format, List<String> sources) {
        File root = textureRoot();
        confirmJob(textureJob(textures, root, null, format, sources));
    }

    private Work.Job textureJob(TextureBackend backend, File root, List<TextureBackend.Mod> mods, int format) {
        return textureJob(backend, root, mods, format, null);
    }

    private Work.Job textureJob(TextureBackend backend, File root, List<TextureBackend.Mod> mods, int format, List<String> sources) {
        Spec.Distribution distribution = selected;
        File cache = Install.textureCacheRoot(this, spec, distribution, root);
        /* What the cache covers after this job (TextureFormats.covered): the next renderer change re-offers only
           the formats it lacks and the cache does not cover. */
        String coverKey = coverKey();
        List<String> before = cacheCovers();
        boolean selective = backend.selective();
        return new Work.Job(Texts.TEXTURES, Texts.t(this, mods == null ? Texts.JOB_TEXTURES : Texts.MOD_TEXTURES), format > 0 ? cache : root) {
            @Override boolean permitsPlay() { return mods != null; }
            @Override void cancel() { super.cancel(); backend.cancel(); }
            @Override void work() throws Exception {
                if (mods == null && (format == TextureBackend.ASTC || format == TextureBackend.ETC2)) {
                    if (!cache.equals(root) && !cache.isDirectory() && !cache.mkdirs() && !cache.isDirectory())
                        throw new IOException("Cannot create texture cache folder: " + cache);
                }
                Thread poll = new Thread(() -> {
                    while (!finished) {
                        long[] p = backend.progress();
                        if (p != null && p.length >= 4) { done = p[2]; total = p[3]; itemsDone = p[0]; itemsTotal = p[1]; }
                        if (mods != null) file = backend.currentMod();
                        try { Thread.sleep(250); } catch (InterruptedException e) { return; }
                    }
                }, "texture-progress");
                poll.start();
                int result;
                try {
                    check();
                    if (mods != null) {
                        android.os.Process.setThreadPriority(android.os.Process.THREAD_PRIORITY_BACKGROUND);
                        result = backend.convertMods(LauncherActivity.this, mods);
                    } else {
                        List<String> only = selective ? sources : null;
                        result = format == 0 ? backend.undo(root, cache) : format == TEX_REMOVE_ORIGINALS ? backend.removeOriginals(root)
                        : withTextureArchive(distribution, (index, fd) -> backend.convert(root, cache, format,
                            Runtime.getRuntime().availableProcessors(), index, fd, only));
                    }
                } finally {
                    poll.interrupt();
                }
                check();
                if (result != 0) throw new Failure(Failure.IO, textureError(backend.message(), backend.unreadableArchive()));
                if (mods == null && format == 0) State.put(LauncherActivity.this, State.CHOICES, coverKey, null);
                else if (mods == null && (format == TextureBackend.ETC2 || format == TextureBackend.ASTC))
                    State.put(LauncherActivity.this, State.CHOICES, coverKey, TextureFormats.covered(before, sources, selective));
            }
        };
    }

    /* ------------------------------------------------------------ space */

    private final Runnable refreshRestoreAvailability = () -> {
        if (visible && !isFinishing()) refresh(Texts.SPACE);
    };

    private void refreshSpace(boolean idle) {
        handler.removeCallbacks(refreshRestoreAvailability);
        space.removeAllViews();
        if (initializing) return;
        boolean any = false;
        for (Spec.Category c : spec.categories) any |= c.part.isEmpty() || selected.part(c.part) != null;
        boolean cleanup = any && ready(selected);
        /* Deleting the player's profile does not depend on cleanup categories or installed game files. */
        boolean userData = "legacy".equals(selected.id);
        boolean saveImport = "legacy".equals(selected.id) || "castaway".equals(selected.id)
            || "petstories".equals(selected.id) || "lifestories".equals(selected.id);
        boolean restoreNeighborhoods = saveImport;
        if (!cleanup && !restoreNeighborhoods && !saveImport) return;
        LinearLayout card = section(space, Texts.SPACE);
        if (saveImport && spec.allFilesAccess && !Storage.allFiles(this)) {
            card.addView(ui.label(Texts.t(this, Texts.PERM_FILES), 13, ui.muted));
            TextView allow = ui.button(Texts.t(this, Texts.ALLOW), Ui.SECONDARY, () -> Storage.requestAllFiles(this, ASK_PERMISSION));
            Ui.enable(allow, idle);
            card.addView(ui.buttons(allow));
        }
        TextView clean = cleanup ? ui.button(Texts.t(this, Texts.CLEAN), Ui.SECONDARY, this::scanCleanup) : null;
        TextView deleteUserData = userData
            ? ui.button(Texts.t(this, Texts.DELETE_USER_DATA), Ui.SECONDARY, this::askDeleteUserData) : null;
        if (clean != null) {
            card.addView(ui.buttons(clean));
            Ui.enable(clean, idle);
        }
        TextView importSaves = saveImport ? ui.button(Texts.t(this, Texts.SAVE_IMPORT), Ui.SECONDARY, () -> {
            if (spec.allFilesAccess && !Storage.allFiles(this)) { Storage.requestAllFiles(this, ASK_PERMISSION); return; }
            pick(Pickers.ZIP, ASK_SAVE_ZIP, spec.hasDownloadArchivePrefixes() ? downloadsFolder() : null);
        }) : null;
        boolean transferIdle = idle && !scanningFiles && pendingZip == null && archiveReader == null && pendingJob == null
            && saveDialogStage == 0 && restoreSaveStage == 0 && !saveImportAwaitingReady;
        if (importSaves != null) Ui.enable(importSaves, transferIdle);
        TextView exportSaves = saveImport ? ui.button(Texts.t(this, Texts.SAVE_EXPORT), Ui.SECONDARY, () -> {
            if (spec.allFilesAccess && !Storage.allFiles(this)) { Storage.requestAllFiles(this, ASK_PERMISSION); return; }
            showSaveExport(null);
        }) : null;
        if (exportSaves != null) Ui.enable(exportSaves, transferIdle && saveSourcesKnown && !saveSources.isEmpty());
        if (deleteUserData != null) { Ui.enable(deleteUserData, idle); card.addView(ui.buttons(deleteUserData)); }
        if (restoreNeighborhoods) {
            TextView restore = ui.button(Texts.t(this, Texts.RESTORE_NEIGHBORHOODS), Ui.SECONDARY,
                this::askRestoreNeighborhoods);
            boolean playing = idle && gameProcessAlive();
            Ui.enable(restore, idle && !playing);
            if (playing && visible) handler.postDelayed(refreshRestoreAvailability, 1000);
            card.addView(ui.buttons(restore));
            String outcome = lastBackupNote();
            if (outcome != null) card.addView(ui.label(outcome, 13, Ui.WARNING));
        }
        if (importSaves != null && exportSaves != null) card.addView(ui.buttons(importSaves, exportSaves));

        else if (importSaves != null) card.addView(ui.buttons(importSaves));

        addModCheck(card, idle);

    }


    /** Profile walks run only on a worker, after the first launcher frame. */
    private void scheduleSaveScan() {
        if (!firstFrameObserved || !visible || initializing || isFinishing() || isDestroyed()) return;
        if (playRequestedPending || finishAfterLaunch || pendingPlay != null || Work.busy() || saveScanRunning) {
            saveScanAgain = true; return;
        }
        if (spec.allFilesAccess && !Storage.allFiles(this)) {
            saveSources = java.util.Collections.emptyList(); saveSourcesKnown = false;
            refresh(Texts.SPACE); return;
        }
        saveScanAgain = false; saveScanRunning = true; saveSourcesKnown = false;
        refresh(Texts.SPACE);
        File root = new File(android.os.Environment.getExternalStorageDirectory(), "Sims2");
        String requested = getIntent().getStringExtra("userdata");
        final String qa = requested != null && requested.matches("userdata-qa-[A-Za-z0-9_-]{1,64}") ? requested : null;
        saveScanThread = background(() -> SaveExport.scan(root, id -> SaveImport.profile(root, id, qa), null), sources -> {
            saveScanThread = null; saveScanRunning = false;
            if (saveScanAgain) { saveScanAgain = false; scheduleSaveScan(); return; }
            saveSources = sources; saveSourcesKnown = true;
            refresh(Texts.SPACE);
            resumeSaveDialog();
        }, failure -> {
            saveScanThread = null; saveScanRunning = false; saveSourcesKnown = false;
            saveSources = java.util.Collections.emptyList();
            android.util.Log.w("Sims2", "Save scan", failure);
            if (restoreSaveStage == SAVE_DIALOG_EXPORT) {
                restoreSaveStage = 0; restoreSaveIds = null;
                note(Texts.SPACE, Texts.failure(this, Failure.of(failure)), true);
            }
            refresh(Texts.SPACE);
        }, null);
    }

    private void showSaveExport(List<String> restored) {
        if (!saveSourcesKnown || saveSources.isEmpty()) return;
        final List<SaveExport.Source> sources = new ArrayList<>(saveSources);
        final Set<String> wanted = restored == null ? null : new HashSet<>(restored);
        final boolean[] checked = new boolean[sources.size()];
        String[] rows = new String[sources.size()];
        saveSelectedIds.clear();
        for (int i = 0; i < sources.size(); ++i) {
            SaveExport.Source source = sources.get(i);
            checked[i] = wanted == null || wanted.contains(source.edition);
            if (checked[i]) saveSelectedIds.add(source.edition);
            rows[i] = saveRow(source.edition, source.files, source.bytes, source.newest);
        }
        saveDialogStage = SAVE_DIALOG_EXPORT;
        final boolean[] advancing = {false};
        android.app.AlertDialog[] shown = {null};
        shown[0] = ui.show(ui.dialog().setTitle(Texts.t(this, Texts.SAVE_EXPORT))
            .setMultiChoiceItems(rows, checked, (dialog, which, selected) -> {
                checked[which] = selected; saveSelectedIds.clear();
                for (int i = 0; i < checked.length; ++i) if (checked[i]) saveSelectedIds.add(sources.get(i).edition);
                ((android.app.AlertDialog)dialog).getButton(android.app.AlertDialog.BUTTON_POSITIVE).setEnabled(SaveChoices.any(checked));
            })
            .setPositiveButton(Texts.t(this, Texts.SAVE_EXPORT), (dialog, which) -> {
                advancing[0] = true;
                startJob(new SaveExportJob(SaveChoices.selected(sources, checked)));
            })
            .setNegativeButton(Texts.t(this, Texts.CANCEL), (dialog, which) -> { })
            .setOnDismissListener(dialog -> {
                if (saveTransferDialog == shown[0]) saveTransferDialog = null;
                if (!advancing[0]) resetSaveDialog();
            }));
        saveTransferDialog = shown[0];
        shown[0].getButton(android.app.AlertDialog.BUTTON_POSITIVE).setEnabled(SaveChoices.any(checked));
    }

    /** The job holds the same guard as backup/import while it reads and publishes. */
    private final class SaveExportJob extends Work.Job {
        final List<SaveExport.Source> sources;
        File exported;
        SaveExportJob(List<SaveExport.Source> sources) {
            super(Texts.SPACE, Texts.t(LauncherActivity.this, Texts.SAVE_EXPORT), downloadsFolder());
            this.sources = sources;
        }
        @Override void work() throws IOException {
            try (NeighborhoodBackup.Guard guard = NeighborhoodBackup.tryLock(getFilesDir())) {
                if (guard == null || gameProcessAlive()) throw new IOException(Texts.t(LauncherActivity.this, Texts.GAME_RUNNING));
                File downloads = downloadsFolder();
                File space = downloads.isDirectory() ? downloads : downloads.getParentFile();
                long available = space == null ? 0 : space.getUsableSpace();
                exported = SaveExport.export(sources, downloads, System.currentTimeMillis(), java.util.TimeZone.getDefault(), available,
                    (path, written, overall) -> { check(); file = path; done = written; total = overall; });
                try {
                    android.media.MediaScannerConnection.scanFile(getApplicationContext(), new String[] {exported.getAbsolutePath()},
                        new String[] {"application/zip"}, null);
                } catch (RuntimeException error) { android.util.Log.w("Sims2", "Export media scan", error); }
            }
        }
    }

    /** Rebuild a transfer dialog after activity recreation without retaining a window or descriptor. */
    private void resumeSaveDialog() {
        if (!firstFrameObserved || !visible || initializing || scanningFiles || finishAfterLaunch || isFinishing() || isDestroyed()
                || !hasWindowFocus() || Work.busy() || busy != null || saveTransferDialog != null || ui.dialogShowing()) return;
        if (saveImportAwaitingReady && pendingZip != null) { askSaveImports(); return; }
        if (pendingSaveConfirmation != null && saveDialogStage == SAVE_DIALOG_CONFIRM) {
            List<SaveChoice> choices = pendingSaveConfirmation; pendingSaveConfirmation = null;
            showSaveConfirmation(choices); return;
        }
        if (restoreSaveStage == SAVE_DIALOG_EXPORT) {
            if (!saveSourcesKnown) return;
            List<String> ids = restoreSaveIds == null ? java.util.Collections.emptyList() : restoreSaveIds;
            restoreSaveStage = 0; restoreSaveIds = null;
            showSaveExport(ids); return;
        }
        if ((restoreSaveStage == SAVE_DIALOG_IMPORT || restoreSaveStage == SAVE_DIALOG_CONFIRM
                || restoreSaveStage == SAVE_DIALOG_GAME_IMPORT) && archiveReader == null && pendingZip == null) {
            if (restoreSaveUri == null && restoreSaveFile == null) { restoreSaveStage = 0; return; }
            readArchive(restoreSaveUri, restoreSaveUri != null ? null : restoreSaveFile,
                restoreSaveStage != SAVE_DIALOG_GAME_IMPORT);
        }
    }

    private static String misplacedKey(MisplacedSaves.Finding finding) {
        return "misplaced.seen." + finding.found.getAbsolutePath();
    }

    private void scheduleMisplaced() {
        if (!firstFrameObserved || !visible || misplacedShown || isFinishing() || isDestroyed()) return;
        handler.removeCallbacks(misplacedWatch);
        handler.postDelayed(misplacedWatch, 250);
    }

    private final Runnable misplacedWatch = new Runnable() {
        @Override public void run() {
            if (!visible || !firstFrameObserved || misplacedShown || isFinishing() || isDestroyed()) return;
            if (initializing || scanningFiles || autoLaunchPending || playRequestedPending || pendingPlay != null
                    || finishAfterLaunch || busy != null || Work.busy() || pendingJob != null || archiveReader != null
                    || pendingZip != null || saveTransferDialog != null || ui.dialogShowing() || !hasWindowFocus()) {
                handler.postDelayed(this, 500); return;
            }
            if (spec.allFilesAccess && !Storage.allFiles(LauncherActivity.this)) return;
            if (misplacedPending != null) {
                if (!misplacedPending.isEmpty()) showMisplaced(misplacedPending);
                misplacedPending = null; return;
            }
            if (misplacedStarted) return;
            misplacedStarted = true;
            File root = new File(android.os.Environment.getExternalStorageDirectory(), "Sims2");
            misplacedScanThread = background(() -> {
                java.util.Properties state = State.read(LauncherActivity.this, State.CHOICES);
                List<MisplacedSaves.Finding> result = new ArrayList<>();
                if ("1".equals(state.getProperty("misplaced.never", ""))) return result;
                List<MisplacedSaves.Finding> found = new ArrayList<>(MisplacedSaves.scan(root));
                found.sort(java.util.Comparator.comparing(f -> f.found.getAbsolutePath()));
                for (MisplacedSaves.Finding finding : found) {
                    if (Long.toString(finding.modified).equals(state.getProperty(misplacedKey(finding), ""))) continue;
                    result.add(finding);
                    if (result.size() == 5) break;
                }
                return result;
            }, result -> { misplacedScanThread = null; misplacedPending = result; scheduleMisplaced(); },
                ignored -> { misplacedScanThread = null; }, null);
        }
    };

    private void rememberMisplaced(List<MisplacedSaves.Finding> findings, boolean never) {
        // This is a player choice: commit before dismissal can be followed by process death.
        saveChoices(values -> {
            if (never) values.setProperty("misplaced.never", "1");
            for (MisplacedSaves.Finding finding : findings)
                values.setProperty(misplacedKey(finding), Long.toString(finding.modified));
        });
    }

    private void showMisplaced(List<MisplacedSaves.Finding> findings) {
        misplacedShown = true;
        StringBuilder message = new StringBuilder();
        boolean importOnly = false;
        for (MisplacedSaves.Finding finding : findings) {
            importOnly |= finding.importOnly;
            if (message.length() > 0) message.append("\n\n");
            message.append(finding.found.getAbsolutePath()).append("\n→ ").append(finding.destination.getAbsolutePath());
            if (finding.destinationHasSaves) message.append("\n").append(Texts.t(this, Texts.MISPLACED_USING));
        }
        message.append("\n\n").append(Texts.t(this, importOnly ? Texts.MISPLACED_ZIP_ADVICE : Texts.MISPLACED_ADVICE));
        misplacedDialog = ui.show(ui.dialog().setTitle(Texts.t(this, Texts.MISPLACED_TITLE)).setMessage(message.toString())
            .setPositiveButton(Texts.t(this, Texts.OK), (dialog, which) -> rememberMisplaced(findings, false))
            .setNegativeButton(Texts.t(this, Texts.MISPLACED_NEVER), (dialog, which) -> rememberMisplaced(findings, true))
            .setOnCancelListener(dialog -> rememberMisplaced(findings, false))
            .setOnDismissListener(dialog -> misplacedDialog = null));
    }

    /* --------------------------------------------------------- mod check */



    /** One instance per edition; switching editions cancels the previous check quietly. */

    private ModCheck modCheck() {

        if (modCheck == null || !modCheck.edition().equals(selected.id)) {

            if (modCheck != null) modCheck.cancel();

            modCheck = new ModCheck(this, selected.id, qaProfile(),

                () -> handler.post(this::modCheckChanged));

        }

        return modCheck;

    }



    private String qaProfile() {

        String requested = getIntent().getStringExtra("userdata");

        return requested != null && requested.matches("userdata-qa-[A-Za-z0-9_-]{1,64}") ? requested : null;

    }



    private void modCheckChanged() {

        modCheckLine();

        if (!isFinishing() && !isDestroyed()) refresh(Texts.SPACE);

    }



    /** The one quiet line on the main screen, only when there are new problems; nothing otherwise. */

    private void modCheckLine() {

        if (modNotice == null || isFinishing() || isDestroyed()) return;

        ModCheck check = modCheck();

        if (visible && !finishAfterLaunch) check.startAutomatic();

        int problems = check.problemCount();

        modNotice.removeAllViews();

        if (problems <= 0) { modNotice.setVisibility(View.GONE); return; }

        TextView line = ui.label(ModCheckTexts.plural(this, ModCheckTexts.MAIN, problems), 13, Ui.WARNING);

        line.setContentDescription(ModCheckTexts.plural(this, ModCheckTexts.MAIN, problems) + ". "

            + ModCheckTexts.t(this, ModCheckTexts.TITLE));

        line.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);

        line.setFocusable(true);

        line.setOnClickListener(v -> openModCheck(false));

        modNotice.addView(line);

        modNotice.setVisibility(View.VISIBLE);

    }



    private void addModCheck(LinearLayout card, boolean idle) {

        if (!ModCheck.supported(selected.id)) return;

        ModCheck check = modCheck();

        TextView button = ui.button(ModCheckTexts.t(this, ModCheckTexts.CHECK), Ui.SECONDARY, () -> openModCheck(true));

        Ui.enable(button, (idle && !scanningFiles) || check.running());

        card.addView(ui.buttons(button));

        String line = check.statusLine(this);

        if (!line.isEmpty()) card.addView(ui.label(line, 12, ui.muted));

    }



    private void openModCheck(boolean scan) {

        if (modScreen != null && modScreen.showing()) return;

        modScreen = new ModCheckScreen(this, ui, modCheck());

        modScreen.show();

        if (scan) modCheck().startScan();

    }



    private File saveProfile(String edition) {
        String requested = getIntent().getStringExtra("userdata");
        if (requested != null && !requested.matches("userdata-qa-[A-Za-z0-9_-]{1,64}")) requested = null;
        File root = new File(android.os.Environment.getExternalStorageDirectory(), "Sims2");
        return SaveImport.profile(root, edition, requested);
    }

    /** Recover only while no engine owns the same process guard. */
    private boolean recoverSaveImports() throws IOException {
        if (!Storage.allFiles(this) || gameProcessAlive()) return false;
        try (NeighborhoodBackup.Guard guard = NeighborhoodBackup.tryLock(getFilesDir())) {
            if (guard == null || gameProcessAlive()) return false;
            boolean recovered = false;
            File root = new File(android.os.Environment.getExternalStorageDirectory(), "Sims2");
            for (String edition : new String[] {"legacy", "castaway", "petstories", "lifestories"}) {
                File ordinary = SaveImport.profile(root, edition, null), requested = saveProfile(edition);
                for (File profile : requested.equals(ordinary) ? new File[] {ordinary} : new File[] {ordinary, requested}) {
                    try { recovered |= SaveImport.recover(profile); SaveImport.sweep(profile); }
                    catch (IOException e) {
                        // The game start repeats the recovery and reports it for this profile.
                        android.util.Log.w("Sims2", "Save import recovery " + profile, e);
                    }
                }
            }
            return recovered;
        }
    }

    /** Every edition restores its own profile's generations (SUM4-4-F3), including a QA profile's. */
    private NeighborhoodBackup neighborhoodBackup() {
        String requested = getIntent().getStringExtra("userdata");
        if (requested != null && !requested.matches("userdata-qa-[A-Za-z0-9_-]{1,64}")) requested = null;
        File root = new File(android.os.Environment.getExternalStorageDirectory(), "Sims2");
        return new NeighborhoodBackup(SaveImport.profile(root, selected.id, requested), selected.id);
    }

    /** What the last neighborhood backup attempt of this profile left behind (SUM4-4-F4): a
     *  partial, skipped or failed attempt is not silent any more. Null: nothing to report. */
    private String lastBackupNote() {
        try {
            java.util.Properties outcome = neighborhoodBackup().lastOutcome();
            String status = outcome.getProperty("status", "");
            if (status.equals("complete") || status.equals("no-source") || status.isEmpty()) return null;
            if (status.equals("partial")) return Texts.t(this, Texts.BACKUP_PARTIAL);
            if (status.equals("held")) return Texts.t(this, Texts.BACKUP_HELD);
            if (status.equals("low-space")) return Texts.t(this, Texts.BACKUP_LOW_SPACE);
            if (status.equals("failed")) {
                String detail = outcome.getProperty("detail", "");
                return Texts.fmt(this, Texts.BACKUP_FAILED, Texts.t(this, Texts.BACKUP_FAILED_REASON));
            }
            return null;
        } catch (RuntimeException e) {
            return null;
        }
    }

    private boolean gameProcessAlive() {
        android.app.ActivityManager manager = (android.app.ActivityManager) getSystemService(ACTIVITY_SERVICE);
        for (Spec.Distribution distribution : spec.distributions) {
            String process = Launch.process(this, distribution);
            if (process != null && Launch.processRunning(this, distribution)) return true;
        }
        return false;
    }

    private void askRestoreNeighborhoods() {
        if (!idle()) return;
        if (gameProcessAlive()) {
            note(Texts.SPACE, Texts.t(this, Texts.GAME_RUNNING), true);
            return;
        }
        NeighborhoodBackup backup = neighborhoodBackup();
        setBusy(Texts.SPACE, Texts.t(this, Texts.CHECKING));
        background(() -> {
            try (NeighborhoodBackup.Guard guard = NeighborhoodBackup.tryLock(getFilesDir())) {
                if (guard == null || gameProcessAlive()) throw new IOException(Texts.t(this, Texts.GAME_RUNNING));
                backup.recoverRestore();
                return backup.generations();
            }
        }, generations -> {
            setBusy(Texts.SPACE, null);
            showNeighborhoodGenerations(backup, generations);
        }, failure -> {
            setBusy(Texts.SPACE, null);
            android.util.Log.w("Launcher", "Neighborhood backup inspection", failure);
            note(Texts.SPACE, Texts.t(this, Texts.RESTORE_NEIGHBORHOODS_FAILED), true);
        });
    }

    private void showNeighborhoodGenerations(NeighborhoodBackup backup, java.util.List<NeighborhoodBackup.Manifest> generations) {
        if (generations.isEmpty()) {
            note(Texts.SPACE, Texts.t(this, Texts.SAVE_NO_BACKUP), false);
            return;
        }
        // Localized dates and sizes identify both generations without new language strings.
        String[] labels = new String[generations.size()];
        for (int i = 0; i < labels.length; ++i) {
            NeighborhoodBackup.Manifest item = generations.get(i);
            java.util.Date date = new java.util.Date(item.time);
            labels[i] = (i + 1) + ". " + android.text.format.DateFormat.getDateFormat(this).format(date) + " "
                + android.text.format.DateFormat.getTimeFormat(this).format(date) + " ("
                + android.text.format.Formatter.formatFileSize(this, item.bytes) + ")";
        }
        ui.show(ui.dialog().setTitle(Texts.t(this, Texts.RESTORE_NEIGHBORHOODS))
            .setItems(labels, (dialog, which) -> confirmRestoreNeighborhoods(backup, generations.get(which)))
            .setNegativeButton(Texts.t(this, Texts.CANCEL), null));
    }

    private void confirmRestoreNeighborhoods(NeighborhoodBackup backup, NeighborhoodBackup.Manifest manifest) {
        java.util.Date date = new java.util.Date(manifest.time);
        String time = android.text.format.DateFormat.getDateFormat(this).format(date) + " "
            + android.text.format.DateFormat.getTimeFormat(this).format(date);
        String size = android.text.format.Formatter.formatFileSize(this, manifest.bytes);
        ui.show(ui.dialog().setTitle(Texts.t(this, Texts.RESTORE_NEIGHBORHOODS))
            .setMessage(Texts.fmt(this, Texts.RESTORE_NEIGHBORHOODS_WARNING, time, size))
            .setPositiveButton(Texts.t(this, Texts.RESTORE_NEIGHBORHOODS), (dialog, which) -> {
                if (!idle()) return;
                setBusy(Texts.SPACE, Texts.t(this, Texts.RESTORING_NEIGHBORHOODS));
                background(() -> {
                    try (NeighborhoodBackup.Guard lock = NeighborhoodBackup.tryLock(getFilesDir())) {
                        if (lock == null || gameProcessAlive()) return false;
                        NeighborhoodBackup.Progress progress=new NeighborhoodBackup.Progress();
                        int[] last={-1};
                        backup.restore(manifest,progress,()->{
                            int percent=progress.planned==0?0:(int)Math.min(100,100.0*progress.copied/progress.planned);
                            if(percent==last[0])return;last[0]=percent;
                            handler.post(()->note(Texts.SPACE,Texts.t(this,Texts.RESTORING_NEIGHBORHOODS)+" "+percent+"%",false));
                        });
                    }
                    return true;
                }, done -> {
                    setBusy(Texts.SPACE, null);
                    note(Texts.SPACE, Texts.t(this, done ? Texts.NEIGHBORHOODS_RESTORED : Texts.GAME_RUNNING), !done);
                }, failure -> {
                    setBusy(Texts.SPACE, null);
                    android.util.Log.w("Launcher", "Neighborhood restore", failure);
                    note(Texts.SPACE, Texts.t(this, Texts.RESTORE_NEIGHBORHOODS_FAILED), true);
                });
            })
            .setNegativeButton(Texts.t(this, Texts.CANCEL), null));
    }

    private void askDeleteUserData() {
        if (!idle()) return;
        File data = new File(android.os.Environment.getExternalStorageDirectory(), "Sims2/userdata");
        ui.show(ui.dialog().setTitle(Texts.t(this, Texts.DELETE_USER_DATA_TITLE))
            .setMessage(Texts.fmt(this, Texts.DELETE_USER_DATA_WARNING, data.getAbsolutePath()))
            .setPositiveButton(Texts.t(this, Texts.DELETE), (dialog, which) -> deleteUserData(data))
            .setNegativeButton(Texts.t(this, Texts.CANCEL), null));
    }

    private void deleteUserData(File data) {
        if (!idle()) return;
        background(() -> {
            for (Spec.Distribution distribution : spec.distributions)
                if (Launch.running(this, distribution)) throw new IOException(Texts.t(this, Texts.GAME_RUNNING));
            File root = new File(android.os.Environment.getExternalStorageDirectory(), "Sims2");
            String rootPath = root.getCanonicalPath();
            String path = data.getCanonicalPath();
            if (!data.getAbsoluteFile().toPath().normalize().startsWith(root.getAbsoluteFile().toPath().normalize())
                    || !path.startsWith(rootPath + File.separator) || path.equals(rootPath)
                    || path.equals(new File(root, "game").getCanonicalPath()))
                throw new IOException("Refusing unsafe user-data path: " + data);
            if (!Files.isDirectory(data.toPath(), LinkOption.NOFOLLOW_LINKS))
                throw new IOException("Not a directory: " + data);
            return deleteUserDataTree(data);
        }, count -> note(Texts.SPACE, Texts.fmt(this, Texts.USER_DATA_DELETED, count), false),
        failure -> note(Texts.SPACE, Texts.fmt(this, Texts.USER_DATA_DELETE_FAILED,
            failure.getMessage() == null ? failure.toString() : failure.getMessage()), true));
    }

    private int deleteUserDataTree(File file) throws IOException {
        BasicFileAttributes attributes = Files.readAttributes(file.toPath(), BasicFileAttributes.class, LinkOption.NOFOLLOW_LINKS);
        int count = 0;
        if (attributes.isDirectory() && !attributes.isSymbolicLink()) {
            File[] children = file.listFiles();
            if (children == null) throw new IOException("Cannot list " + file);
            for (File child : children) count += deleteUserDataTree(child);
        } else if (!attributes.isDirectory()) count = 1;
        if (!Files.deleteIfExists(file.toPath())) throw new IOException("Cannot remove " + file);
        return count;
    }

    private void scanCleanup() {
        setBusy(Texts.SPACE, Texts.t(this, Texts.CLEAN_SCAN));
        background(() -> {
            List<Cleanup.Plan> plans = new ArrayList<>();
            for (Spec.Part p : selected.parts) {
                if (!Install.mount(this, selected, p).isEmpty()) continue;
                List<Spec.Category> categories = new ArrayList<>();
                for (Spec.Category c : spec.categories) if (c.part.isEmpty() || c.part.equals(p.id)) categories.add(c);
                if (!categories.isEmpty()) plans.add(Cleanup.scan(Install.folder(this, spec, selected, p), categories));
            }
            return plans;
        }, plans -> {
            setBusy(null);
            List<Cleanup.Entry> all = new ArrayList<>();
            long bytes = 0;
            for (Cleanup.Plan plan : plans) { all.addAll(plan.files); bytes += plan.bytes; }
            if (all.isEmpty()) { note(Texts.SPACE, Texts.t(this, Texts.CLEAN_NONE), false); return; }
            StringBuilder list = new StringBuilder(withNotificationNote(Texts.fmt(this, Texts.CLEAN_ASK, all.size(), Texts.size(this, bytes)))).append('\n');
            for (Spec.Category c : spec.categories) {
                long size = 0;
                int count = 0;
                for (Cleanup.Plan plan : plans)
                    for (Cleanup.Entry e : plan.files) {
                        String path = e.file.getAbsolutePath().substring(plan.root.getAbsolutePath().length() + 1);
                        for (Glob g : c.globs) if (g.matches(path)) { size += e.size; ++count; break; }
                    }
                if (count > 0) list.append("\n• ").append(Texts.of(this, c.title)).append(" — ").append(count).append(", ").append(Texts.size(this, size));
            }
            for (Cleanup.Plan plan : plans)
                for (Cleanup.Entry e : plan.files)
                    list.append("\n").append(e.file.getAbsolutePath().substring(plan.root.getAbsolutePath().length() + 1));
            ScrollView scroll = new ScrollView(this);
            TextView contents = ui.label(list.toString(), 13, ui.text);
            contents.setPadding(ui.dp(20), ui.dp(8), ui.dp(20), ui.dp(8));
            scroll.addView(contents);
            ui.show(ui.dialog().setTitle(Texts.t(this, Texts.CLEAN)).setView(scroll)
                .setPositiveButton(Texts.t(this, Texts.DELETE), (d, w) -> deletePlans(plans))
                .setNegativeButton(Texts.t(this, Texts.CANCEL), null));
        }, e -> { setBusy(null); note(Texts.SPACE, Texts.failure(this, Failure.of(e)), true); });
    }

    private void deletePlans(List<Cleanup.Plan> plans) {
        List<Cleanup.Entry> all = new ArrayList<>();
        for (Cleanup.Plan plan : plans) all.addAll(plan.files);
        if (plans.size() == 1) { startJob(new Cleanup.Job(this, plans.get(0))); return; }
        startJob(new Work.Job(Texts.SPACE, Texts.t(this, Texts.JOB_CLEAN), plans.get(0).root) {
            @Override void work() throws Exception {
                for (Cleanup.Plan plan : plans) { total += plan.bytes; itemsTotal += plan.files.size(); }
                for (Cleanup.Plan plan : plans) {
                    check();
                    Cleanup.Job one = new Cleanup.Job(LauncherActivity.this, plan);
                    one.work();
                    done += one.done;
                    itemsDone += one.itemsDone;
                }
            }
        });
    }

    /* ---------------------------------------------------------- updates */

    private void checkUpdates(boolean manual) {
        if (checking || !spec.updates) return;
        checking = true;
        note(Texts.ABOUT, null, false);
        refresh(Texts.ABOUT);
        background(() -> Updates.check(this), info -> {
            checking = false;
            if (manual) note(Texts.ABOUT, Updates.available(this) == null ? Texts.t(this, Texts.UP_TO_DATE) : null, false);
            refresh(Texts.ABOUT, Texts.UPDATE_AVAILABLE);
        }, e -> {
            checking = false;
            if (manual) note(Texts.ABOUT, Texts.fmt(this, Texts.UPDATE_FAILED, e.getMessage()), true);
            refresh(Texts.ABOUT, Texts.UPDATE_AVAILABLE);
        });
    }

    private void refreshUpdate() {
        update.removeAllViews();
        Updates.Info info = spec.updates ? Updates.available(this) : null;
        if (info == null) return;
        LinearLayout card = ui.card(update);
        attach(card, notice(Texts.UPDATE_AVAILABLE));
        card.addView(ui.label(Texts.fmt(this, Texts.UPDATE_AVAILABLE, info.versionName, Updates.installedName(this)), 16, ui.accent));
        if (!Updates.sameSigner(this, info)) card.addView(ui.label(Texts.t(this, Texts.UPDATE_SIGNER), 13, ui.error));
        List<TextView> buttons = new ArrayList<>();
        if (!info.apkUrl.isEmpty()) buttons.add(ui.button(Texts.t(this, Texts.DOWNLOAD) + (info.size > 0 ? " · " + Texts.size(this, info.size) : ""),
            Ui.SECONDARY, () -> open(info.apkUrl, Texts.UPDATE_AVAILABLE)));
        if (!info.notes.isEmpty()) buttons.add(ui.button(Texts.t(this, Texts.WHATS_NEW), Ui.SECONDARY, () -> showNotes(info)));
        buttons.add(ui.button(Texts.t(this, Texts.SKIP_VERSION), Ui.QUIET, () -> { Updates.skip(this, info.versionCode); refresh(Texts.ABOUT, Texts.UPDATE_AVAILABLE); }));
        card.addView(ui.buttons(buttons.toArray(new TextView[0])));
    }

    private void showNotes(Updates.Info info) {
        ScrollView scroll = new ScrollView(this);
        TextView text = ui.label(info.notes.replace("**", "").replace("## ", ""), 14, ui.text);
        text.setPadding(ui.dp(20), ui.dp(8), ui.dp(20), ui.dp(8));
        text.setTextIsSelectable(true);
        scroll.addView(text);
        android.app.AlertDialog.Builder b = ui.dialog().setTitle(info.versionName).setView(scroll).setPositiveButton(Texts.t(this, Texts.OK), null);
        if (!info.page.isEmpty()) b.setNeutralButton(Texts.t(this, Texts.RELEASES), (d, w) -> open(info.page, Texts.UPDATE_AVAILABLE));
        ui.show(b);
    }

    private void open(String url) {
        open(url, Texts.ABOUT);
    }

    private void open(String url, int section) {
        try {
            startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse(url)).addCategory(Intent.CATEGORY_BROWSABLE));
        } catch (ActivityNotFoundException e) {
            note(section, url, true);
        }
    }

    /* ------------------------------------------------------------ about */

    private void refreshAbout() {
        about.removeAllViews();
        LinearLayout card = section(about, Texts.ABOUT);
        TextView version = ui.label(versionLine(), 14, ui.text);
        version.setTextIsSelectable(true);
        card.addView(version);
        List<TextView> buttons = new ArrayList<>();
        if (!spec.github.isEmpty()) {
            TextView link = ui.label("github.com/" + spec.github, 14, ui.accent);
            link.setOnClickListener(v -> open(spec.githubUrl("")));
            card.addView(link);
            buttons.add(ui.button(Texts.t(this, Texts.GITHUB), Ui.SECONDARY, () -> open(spec.githubUrl(""))));
        }
        buttons.add(ui.button("Telegram", Ui.SECONDARY, () -> open("https://t.me/phys_winner_ports")));
        card.addView(ui.buttons(buttons.toArray(new TextView[0])));
        if (spec.updates) {
            TextView check = ui.button(Texts.t(this, checking ? Texts.CHECKING : Texts.CHECK_UPDATES), Ui.SECONDARY, () -> checkUpdates(true));
            Ui.enable(check, !checking);
            card.addView(ui.buttons(check));
            card.addView(ui.toggle(Texts.t(this, Texts.UPDATE_AUTO), null, Updates.automatic(this),
                on -> saveChoice("updates.auto", on ? "1" : "0")));
        }
        card.addView(ui.toggle(Texts.t(this, Texts.ALWAYS_BUILTIN), null, "1".equals(State.get(this, State.CHOICES, "builtInBrowser", "0")),
            on -> saveChoice("builtInBrowser", on ? "1" : "0")));
        if (spec.hyperosNotice && HyperOs.vendor() != HyperOs.NONE)
            card.addView(ui.toggle(Texts.t(this, Texts.HYPEROS_SETTING), null, !HyperOs.never(this), on -> saveChoice(HyperOs.NEVER, on ? null : "1")));
        if (spec.languages.size() > 1) {
            String current = State.get(this, State.CHOICES, "language", "");
            TextView language = ui.button(Texts.t(this, Texts.LANGUAGE) + ": " + (current.isEmpty() ? Texts.t(this, Texts.SYSTEM_LANGUAGE)
                : Texts.languageName(current)), Ui.QUIET, this::chooseLanguage);
            card.addView(ui.buttons(language));
        }
        List<Spec.License> licenses = licenses();
        if (!licenses.isEmpty()) card.addView(ui.buttons(ui.button(Texts.t(this, Texts.LICENSES), Ui.QUIET, () -> showLicenses(licenses))));
        card.addView(ui.buttons(ui.button(Texts.t(this, Texts.COPY_DIAGNOSTICS), Ui.SECONDARY, this::copyDiagnostics)));
        if (!VulkanDriver.TURNIP.unused(this).isEmpty() || !VulkanDriver.PANVK.unused(this).isEmpty()) {
            TextView clear = ui.button(Texts.t(this, Texts.TURNIP_CLEAN), Ui.SECONDARY, () -> {
                if (!idle()) return;
                setBusy(Texts.ABOUT, Texts.t(this, Texts.JOB_CLEAN));
                background(() -> {
                    for (VulkanDriver driver : VulkanDriver.values()) driver.removeUnused(this);
                    return true;
                }, done -> {
                    setBusy(null); refresh(Texts.ABOUT);
                }, failure -> {
                    setBusy(null); note(Texts.ABOUT, Texts.failure(this, Failure.of(failure)), true);
                });
            });
            Ui.enable(clear, idle());
            card.addView(ui.buttons(clear));
        }
    }

    private void copyDiagnostics() { copyDiagnostics(null); }

    private void copyDiagnostics(Failure.Explanation failure) {
        String gpuText = gpu == null ? "not checked" : gpu.renderer + " (" + gpu.vendor + ") · GLES "
            + Renderers.glVersion(gpu.gles) + " · Vulkan " + Gpu.version(gpu.vulkan);
        String mode = effectiveRenderer(selected);
        Long caps = Launch.textureCaps(this, spec.mode(mode), gpu);
        String formats = String.join(", ", originalFormats());
        Failure.Explanation game = failure != null || Launch.running(this, selected) ? null : Failure.game(this, spec, selected);
        Failure.Explanation launcher = failure != null ? null : Failure.launcher(this);
        long failed = failure == null && game == null && launcher == null ? 0
            : Math.max(1, State.getLong(State.read(this, State.launch(selected.id)), "time", 1));
        String report = Diagnostics.report(this, Texts.of(this, selected.title), gpuText,
            mode == null ? "not checked" : mode, textureState() + " " + formats + " · missing: "
                + (caps == null ? "unknown" : TextureFormats.missing(caps, originalFormats())),
            Diagnostics.earlierError(lastError, lastErrorTime, failed));
        if (failure != null) {
            Failure.copied(this, Diagnostics.copy(this, report + "\n\n" + failure.report(this)));
        } else {
            if (game != null) report += "\n\n" + game.report(this);
            if (launcher != null) report += "\n\n" + launcher.report(this);
            boolean copied = Diagnostics.copy(this, report);
            note(Texts.ABOUT, Texts.t(this, copied ? Texts.DIAGNOSTICS_COPIED : Texts.E_CLIPBOARD), !copied);
        }
    }

    private void chooseLanguage() {
        List<String> codes = new ArrayList<>();
        List<String> names = new ArrayList<>();
        codes.add("");
        names.add(Texts.t(this, Texts.SYSTEM_LANGUAGE));
        for (String code : spec.languages) {
            if (Texts.index(code) == 0 && !"en".equals(code)) continue;
            codes.add(code);
            names.add(Texts.languageName(code));
        }
        String current = State.get(this, State.CHOICES, "language", "");
        ui.show(ui.dialog().setTitle(Texts.t(this, Texts.LANGUAGE)).setSingleChoiceItems(names.toArray(new String[0]), codes.indexOf(current), (d, which) -> {
            d.dismiss();
            if (!saveChoice("language", codes.get(which))) return;
            Texts.reset();
            recreate();
        }));
    }

    /** License texts the APK carries: port.json "licenses" (asset files with their titles, and
     *  folders ending in "/" whose files are named after themselves), and assets/licenses. */
    private List<Spec.License> licenses() {
        List<Spec.License> found = new ArrayList<>();
        AssetManager assets = getAssets();
        List<Spec.License> entries = new ArrayList<>(spec.licenses);
        boolean folder = false;
        for (Spec.License e : entries) folder |= e.path.equals("licenses/");
        if (!folder) entries.add(new Spec.License("licenses/", null));
        for (Spec.License entry : entries) {
            try {
                if (entry.path.endsWith("/")) {
                    String dir = entry.path.substring(0, entry.path.length() - 1);
                    String[] names = assets.list(dir);
                    if (names != null) for (String name : names) found.add(new Spec.License(dir + "/" + name, null));
                } else {
                    assets.open(entry.path).close();
                    found.add(entry);
                }
            } catch (IOException e) {
                /* not in this APK */
            }
        }
        return found;
    }

    /** A license's name for the player: its title, else its file name without the extension. */
    private String licenseTitle(Spec.License license) {
        String title = Texts.of(this, license.title);
        if (!title.isEmpty()) return title;
        String name = license.path.substring(license.path.lastIndexOf('/') + 1);
        int dot = name.lastIndexOf('.');
        return dot > 0 ? name.substring(0, dot) : name;
    }

    private void showLicenses(List<Spec.License> licenses) {
        String[] titles = new String[licenses.size()];
        for (int i = 0; i < titles.length; ++i) titles[i] = licenseTitle(licenses.get(i));
        ui.show(ui.dialog().setTitle(Texts.t(this, Texts.LICENSES)).setItems(titles, (d, which) -> {
            String text;
            try { text = Spec.asset(this, licenses.get(which).path); } catch (IOException e) { text = e.getMessage(); }
            ScrollView scroll = new ScrollView(this);
            TextView view = ui.label(text, 12, ui.text);
            view.setTypeface(Typeface.MONOSPACE);
            view.setPadding(ui.dp(16), ui.dp(8), ui.dp(16), ui.dp(8));
            view.setTextIsSelectable(true);
            scroll.addView(view);
            ui.show(ui.dialog().setTitle(titles[which]).setView(scroll).setPositiveButton(Texts.t(this, Texts.OK), null));
        }));
    }
}
