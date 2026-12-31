package org.sims2.port;

import android.app.NativeActivity;
import android.os.Bundle;
import android.system.Os;
import dalvik.system.PathClassLoader;
import java.io.File;
import org.sims2.port.launcher.Launch;

/** Private, manifest-singleTask native owner. The normal entry performs all expensive preparation. */
public abstract class StoriesActivity extends NativeActivity {
    private ClassLoader engineLoader;
    private Launch launch;
    private boolean created;
    private StoriesControls controls;
    private StoriesEngine.Prepared prepared;
    private boolean nativeSaveSession;
    private boolean inputBridgePendingLogged;
    private android.widget.LinearLayout startupCover;
    private android.widget.PopupWindow startupPopup;
    private boolean pictureReady;
    private static StoriesActivity owner;
    static boolean resumeOwner(android.app.Activity entry, String edition, String activity) {
        StoriesActivity live = owner;
        boolean local = live != null && live.created && !live.isFinishing() && edition.equals(live.editionId());
        if (!local && !Launch.storiesOwnerAlive(entry, edition)) return false;
        StoriesEntryActivity.rejectPending(null, edition);
        if (!Launch.moveGameTaskToFront(entry, activity, local ? live.getTaskId() : -1)) Launch.openLauncher(entry, edition);
        return true; // A live owner consumes re-entry even if moving its task fails. Never prepare over it.
    }
    abstract String editionId();

    @Override public ClassLoader getClassLoader() {
        return engineLoader == null ? super.getClassLoader() : engineLoader;
    }

    @Override protected void onCreate(Bundle state) {
        GamePreferences.Edition edition = GamePreferences.edition(editionId());
        getIntent().putExtra(Launch.EXTRA_DISTRIBUTION, edition.id);
        StoriesEntryActivity.Preparation request = StoriesEntryActivity.take(getIntent().getStringExtra(StoriesEntryActivity.REQUEST), edition.id);
        if (request == null) { restoreThroughEntry(); return; }
        getIntent().putExtra(StoriesEntryActivity.REQUEST, request.id);
        String renderer = request.launch.renderer();
        if (renderer == null || renderer.isEmpty()) renderer = "gles";
        getIntent().putExtra(Launch.EXTRA_RENDERER, renderer);
        if (request.requested == null) getIntent().removeExtra("userdata"); else getIntent().putExtra("userdata", request.requested);
        launch = request.launch;
        launch.transferStories(this);
        try {
            StoriesEngine.Prepared ready = request.result;
            prepared=ready;
            if (launch.archiveProblem() != null) throw new java.io.IOException(launch.archiveProblem());
            launch.claimStoriesOwner();
            SessionLog.begin(this, ready.profile);
            GamePreferences.initControls(this);
            if(request.requested==null){
                File once=GamePreferences.launcherFlag(this,GamePreferences.MINIMAL_GRAPHICS_ONCE);
                File backup=new File(ready.profile,"Documents/Electronic Arts/"+edition.product+"/Config/port-graphics-before-minimal.txt");
                if(GamePreferences.armMinimalGraphics(once,backup)){
                    Os.setenv("PORT_OPTION_MINIMAL_GRAPHICS","1",true);
                    Os.setenv("PORT_MINIMAL_GRAPHICS_ONCE",once.getAbsolutePath(),true);
                }
            }
            int requestedUiScale = GamePreferences.uiScaleChoice();
            if (requestedUiScale > 0) Os.setenv("PORT_CONTROL_UI_SCALE", Integer.toString(requestedUiScale), true);
            /* QA runs choose the interface mode without touching the player's launcher choice. */
            String qaAdaptive = request.requested == null ? null : getIntent().getStringExtra("qa_adaptive_ui");
            if ("0".equals(qaAdaptive) || "1".equals(qaAdaptive)) Os.setenv("PORT_OPTION_ADAPTIVE_UI", qaAdaptive, true);
            Os.setenv("PORT_STORIES_BOOTSTRAP", "1", true);
            Os.setenv("PORT_STORIES_DATA", ready.game.getAbsolutePath(), true);
            Os.setenv("PORT_STORIES_PROFILE", ready.profile.getAbsolutePath(), true);
            Os.setenv("PORT_STORIES_IMAGES", new File(ready.runtime, edition.runtimePrefix + "/TSBin").getAbsolutePath(), true);
            Os.setenv("PORT_STORIES_LOG", new File(ready.profile, "sims2.log").getAbsolutePath(), true);
            Os.setenv("PORT_STORIES_RUNTIME", ready.runtime.getAbsolutePath(), true);
            Os.setenv("PORT_OPTION_GAME_LANGUAGE", ready.language, true);
            Os.setenv("S2_SYSTEM_LANGUAGE", GamePreferences.systemLanguage(java.util.Locale.getDefault()), true);
            Os.setenv("PORT_RENDERER", renderer, true);
            // Essential for a restored ARMv7 owner too: selected exact holds precede engine mapping.
            if (!android.os.Process.is64Bit()) System.loadLibrary("s2xz");
            engineLoader = new PathClassLoader("", ready.engine.getParent() + File.pathSeparator
                    + getApplicationInfo().nativeLibraryDir, super.getClassLoader());
            NativeLibrary.pinPrepared(this, edition.library, ready.engine);
            launch.starting();
            setTheme(R.style.PortGame); // as in GameActivity
            super.onCreate(null);
            created = true;
            getWindow().addFlags(android.view.WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
            owner = this;
            // As in GameActivity: from targetSdk 36 the system no longer calls onBackPressed by itself.
            if (android.os.Build.VERSION.SDK_INT >= 33)
                getOnBackInvokedDispatcher().registerOnBackInvokedCallback(0, this::onBackPressed);
            attachControls();
            if (android.os.Build.VERSION.SDK_INT >= 28) {
                android.view.WindowManager.LayoutParams attributes = getWindow().getAttributes();
                attributes.layoutInDisplayCutoutMode = android.view.WindowManager.LayoutParams.LAYOUT_IN_DISPLAY_CUTOUT_MODE_SHORT_EDGES;
                getWindow().setAttributes(attributes);
            }

            // GameActivity's loadingView: shown until the first frame, never over the game's own loading screens.
            startupCover = new android.widget.LinearLayout(this);
            startupCover.setOrientation(android.widget.LinearLayout.VERTICAL);
            startupCover.setGravity(android.view.Gravity.CENTER);
            startupCover.setBackgroundColor(0xFF000000);
            startupCover.addView(new android.widget.ProgressBar(this));
            android.widget.TextView loadingText = new android.widget.TextView(this);
            loadingText.setText(GamePreferences.loadingText(getString(R.string.loading), edition.id));
            loadingText.setTextColor(0xFFFFFFFF);loadingText.setTextSize(18);loadingText.setGravity(android.view.Gravity.CENTER);
            startupCover.addView(loadingText);
            // NativeActivity owns the window surface. A separate application
            // panel stays above EGL without taking focus away from the guest.
            startupPopup = new android.widget.PopupWindow(startupCover, -1, -1, false);
            startupPopup.setBackgroundDrawable(new android.graphics.drawable.ColorDrawable(0xFF000000));
            startupPopup.setClippingEnabled(false);
            getWindow().getDecorView().post(this::updateStartupCover);
            hideSystemUi();
            getWindow().getDecorView().setOnSystemUiVisibilityChangeListener(visibility -> {
                if (hasWindowFocus()) hideSystemUi();
            });
            getWindow().getDecorView().setOnApplyWindowInsetsListener((view, insets) -> {
                // IME dismissal and dialog teardown can restore navigation independently of focus.
                if (hasWindowFocus()) view.post(this::hideSystemUi);
                return insets;
            });
        } catch (java.io.IOException | android.system.ErrnoException | LinkageError error) {
            if(!created&&prepared!=null)prepared.abandon(); // The engine never started: undo the session marker.
            launch.failed(error.getMessage());
            launch.releaseStories();
            restoreThroughEntry(error.toString());
        }
    }

    /** NativeActivity must call its own super.onCreate even on a cold framework restore.
     *  A tiny no-game NativeActivity entry satisfies that contract, then preparation starts afresh. */
    private void restoreThroughEntry() { restoreThroughEntry(null); }
    private void restoreThroughEntry(String refusal) {
        final String library = new File(getApplicationInfo().nativeLibraryDir, "libstoriesrestore.so").getAbsolutePath();
        engineLoader = new PathClassLoader("", getApplicationInfo().nativeLibraryDir, super.getClassLoader()) {
            @Override public String findLibrary(String name) { return library; }
        };
        super.onCreate(null);
        if (StoriesEntryActivity.hasPending(editionId())) { finish(); return; }
        android.content.Intent intent = new android.content.Intent(getIntent()).setClassName(getPackageName(),
                getPackageName() + ("petstories".equals(editionId()) ? ".PetStoriesActivity" : ".LifeStoriesActivity"));
        intent.removeExtra(StoriesEntryActivity.REQUEST);
        if (refusal != null) intent.putExtra("stories.refusal", refusal);
        intent.addFlags(android.content.Intent.FLAG_ACTIVITY_NEW_TASK);
        startActivity(intent);
        finish();
    }

    private void hideSystemUi() {
        android.view.View decor = getWindow().getDecorView();
        decor.setSystemUiVisibility(android.view.View.SYSTEM_UI_FLAG_HIDE_NAVIGATION
                | android.view.View.SYSTEM_UI_FLAG_FULLSCREEN | android.view.View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY
                | android.view.View.SYSTEM_UI_FLAG_LAYOUT_STABLE | android.view.View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION
                | android.view.View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN);
        if (android.os.Build.VERSION.SDK_INT >= 30) {
            android.view.WindowInsetsController controller = getWindow().getInsetsController();
            if (controller != null) {
                controller.setSystemBarsBehavior(android.view.WindowInsetsController.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE);
                controller.hide(android.view.WindowInsets.Type.systemBars());
            }
        }
    }

    @Override public void onWindowFocusChanged(boolean focused) {
        super.onWindowFocusChanged(focused);
        if (focused && created) hideSystemUi();
        if (controls != null) controls.focus(focused);
    }

    private void attachControls() {
        if(controls!=null||!created||launch==null||isFinishing())return;
        try {
            String capabilities=StoriesInput.nativeCapabilities();
            nativeSaveSession=capabilities!=null&&capabilities.contains("save-session-v1");
            controls=new StoriesControls(this,launch);
        }catch(LinkageError unavailable){
            // android_app_create may return before android_main registers JNI.
            // Resume and first native frame retry; old engines keep raw input.
            if(!inputBridgePendingLogged){
                inputBridgePendingLogged=true;
                android.util.Log.w("Sims2","Stories input bridge pending; retrying on native frame",unavailable);
            }
        }
    }
    @Override protected void onResume() {
        attachControls();
        if(created&&nativeSaveSession&&!StoriesInput.nativeNeighborhoodActive(false))throw new IllegalStateException("Cannot rearm Stories neighborhood session");
        super.onResume();
        if (created) {
            if (pictureReady && controls != null) controls.show();
            hideSystemUi();
            getWindow().getDecorView().post(this::updateStartupCover);
        }
    }

    @Override protected void onPause() {
        if (controls != null) controls.pause();
        if (startupPopup != null) startupPopup.dismiss();
        super.onPause();
    }

    @Override public void onUserInteraction() {
        if(created&&nativeSaveSession&&!StoriesInput.nativeNeighborhoodActive(true))throw new IllegalStateException("Cannot rearm Stories neighborhood input");
        super.onUserInteraction();
    }
    @Override protected void onStop() {
        super.onStop();
        if(created&&nativeSaveSession)StoriesInput.nativeNeighborhoodBackground();
    }

    @Override protected void onDestroy() {
        boolean hadNativeOwner=created;
        created=false;
        if (controls != null) controls.close();
        if (startupPopup != null) startupPopup.dismiss();
        try { super.onDestroy(); }
        finally {
            // NativeActivity's app thread can stop before its detached guest
            // thread. Retain the process guard until storiesExited/_exit.
            if(!hadNativeOwner&&prepared!=null)prepared.abandon(); // created==false: the engine never ran.
            if (owner == this) owner = null;
            if (launch != null) launch.releaseStories();
        }
    }

    @Override protected void onNewIntent(android.content.Intent intent) {
        super.onNewIntent(intent); // A live owner never consumes another preparation or changes its environment.
        StoriesEntryActivity.rejectPending(intent.getStringExtra(StoriesEntryActivity.REQUEST), editionId());
    }

    private void updateStartupCover() {
        if (startupPopup == null || !created || isFinishing()) return;
        if (pictureReady) startupPopup.dismiss();
        else if (!startupPopup.isShowing() && getWindow().getDecorView().getWindowToken() != null)
            startupPopup.showAtLocation(getWindow().getDecorView(), android.view.Gravity.FILL, 0, 0);
    }

    public final void storiesPictureReady(int ready) {
        runOnUiThread(() -> {
            pictureReady |= ready != 0;
            updateStartupCover();
        });
    }

    public final void storiesFirstFrame() {
        runOnUiThread(() -> {
            if (launch != null && created && !isFinishing()) {
                attachControls();
                if (controls != null) controls.show();
                android.view.View content = findViewById(android.R.id.content);
                launch.firstFrame(content instanceof android.widget.FrameLayout ? (android.widget.FrameLayout) content : null);
            }
        });
    }

    /** Same native record and failure offer as the shared B/CS renderer path. */
    public final void storiesRendererFailed(String reason, boolean deviceLost, boolean recorded) {
        if (launch == null) return;
        if (!recorded) launch.rendererFailed(reason, deviceLost);
        Launch.openLauncher(this, launch.distribution());
        finish();
        android.os.Process.killProcess(android.os.Process.myPid());
    }

    private final GameAlert gameAlert = new GameAlert();
    public final void nativeGameAlert(String edition, byte[] text, boolean fatal) {
        gameAlert.receive(this, launch, edition, text, fatal);
    }

    /** Runs on the engine thread, and the process ends as soon as it returns. Closing the controls touches views,
     *  so that part goes to the UI thread: a view exception here would lose the exit record and the way back to the launcher. */
    public final void storiesExited(int code) {
        if(prepared!=null)prepared.close(code==0); // The engine ran: a crash must keep the session guard.
        if (launch != null) {
            runOnUiThread(() -> { if (controls != null) controls.close(); });
            if (code != 0) launch.failed(getString(R.string.stories_engine_exit_code, code));
            launch.releaseStories();
            if (owner == this) owner = null;
            gameAlert.onExit(launch);
            launch.exiting(code, null);
        }
    }

    @Override public void onLowMemory() {
        if(controls!=null)controls.lowMemory();super.onLowMemory();
    }
    @Override public void onTrimMemory(int level) {
        if(level>=android.content.ComponentCallbacks2.TRIM_MEMORY_RUNNING_LOW&&controls!=null)controls.lowMemory();
        super.onTrimMemory(level);
    }

    @Override public boolean dispatchKeyEvent(android.view.KeyEvent event) {
        return controls != null && controls.key(event) || super.dispatchKeyEvent(event);
    }
    @Override public boolean dispatchGenericMotionEvent(android.view.MotionEvent event) {
        return controls != null && controls.motion(event) || super.dispatchGenericMotionEvent(event);
    }
    @Override public void onBackPressed() {
        if (controls != null) controls.back(); else super.onBackPressed();
    }
}
