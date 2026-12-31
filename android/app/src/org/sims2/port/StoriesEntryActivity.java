package org.sims2.port;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.Intent;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.widget.LinearLayout;
import android.widget.ProgressBar;
import android.widget.TextView;
import org.sims2.port.launcher.Launch;

/** A request owns its worker and archive descriptor until the native owner consumes the handoff. */
public abstract class StoriesEntryActivity extends Activity {
    static final String REQUEST = "stories.request";
    static final class Preparation {
        final String id, edition, requested, renderer, epoch;
        volatile boolean done, cancelled, consumed, handingOff;
        volatile Throwable failure;
        volatile StoriesEngine.Prepared result;
        volatile Launch launch;
        volatile int backupPercent = -1;
        Thread worker;
        Preparation(String id, String edition, String requested, String renderer, String epoch) {
            this.id = id; this.edition = edition; this.requested = requested; this.renderer = renderer; this.epoch = epoch;
        }
        synchronized void cancel() {
            if (consumed || cancelled) return;
            cancelled = true;
            // The archive descriptor is independent of the save guard and can
            // be released immediately, including during an uninterruptible unpack.
            if (launch != null) launch.releaseStories();
            if (!done) {
                if (worker != null) worker.interrupt();
                return; // The preparation worker owns cleanup until it publishes done.
            }
            if (result != null) { result.abandon(); result = null; }
        }
    }
    private static Preparation preparing;
    private final Handler handler = new Handler(Looper.getMainLooper());
    private ProgressBar progress;
    private TextView message;
    private Preparation job;
    private boolean resumed, handedOff, refused;
    abstract String editionId();
    abstract String nativeActivityName();

    static synchronized Preparation take(String id, String edition) {
        Preparation job = preparing;
        // Android may restore a retained singleTask from an older intent before delivering the new one.
        // Only a completed handoff, authorized by a resumed entry, may override that stale ID.
        if (job == null || (!job.id.equals(id) && !job.handingOff) || !job.edition.equals(edition) || !job.done
                || !job.handingOff || job.cancelled || job.consumed || job.failure != null || job.result == null) return null;
        synchronized (job) {
            if (job.cancelled) return null;
            job.consumed = true;
        }
        preparing = null;
        return job;
    }

    static synchronized boolean hasPending(String edition) {
        Preparation job = preparing;
        // Even a cancelled handoff supersedes an old task intent in this process.
        return job != null && edition.equals(job.edition) && !job.consumed;
    }

    static synchronized void rejectPending(String id, String edition) {
        Preparation job = preparing;
        if (job != null && job.edition.equals(edition) && (id == null || job.id.equals(id))) {
            preparing = null; job.cancel();
        }
    }

    @Override protected void onCreate(Bundle state) {
        super.onCreate(state);
        if (android.os.Build.VERSION.SDK_INT >= 33)
            getOnBackInvokedDispatcher().registerOnBackInvokedCallback(0, this::onBackPressed);
        if (StoriesActivity.resumeOwner(this, editionId(), nativeActivityName())) { finish(); return; }
        getIntent().putExtra(Launch.EXTRA_DISTRIBUTION, editionId());
        LinearLayout root = new LinearLayout(this); root.setOrientation(LinearLayout.VERTICAL);
        int pad = Math.round(24 * getResources().getDisplayMetrics().density); root.setPadding(pad, pad, pad, pad);
        message = new TextView(this); message.setText(GamePreferences.loadingText(getString(R.string.loading), editionId())); root.addView(message);
        progress = new ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal);
        progress.setIndeterminate(true); progress.setMax(1000); root.addView(progress); setContentView(root);
        String refusal = getIntent().getStringExtra("stories.refusal");
        if (refusal != null) {
            getIntent().removeExtra("stories.refusal");
            job = new Preparation(java.util.UUID.randomUUID().toString(), editionId(), null, null, Launch.storiesRequestEpoch(this));
            job.failure = new java.io.IOException(refusal); job.done = true;
            return;
        }
        synchronized (StoriesEntryActivity.class) {
            String saved = state == null ? null : state.getString(REQUEST);
            if (saved != null && preparing != null && saved.equals(preparing.id) && editionId().equals(preparing.edition)
                    && !preparing.cancelled && !preparing.consumed) job = preparing;
            else {
                if (preparing != null) preparing.cancel();
                job = new Preparation(java.util.UUID.randomUUID().toString(), editionId(), getIntent().getStringExtra("userdata"),
                        getIntent().getStringExtra(Launch.EXTRA_RENDERER), Launch.storiesRequestEpoch(this));
                preparing = job;
                final Preparation request = job;
                StoriesEngine.Prepared.IO.execute(() -> {
                    synchronized (request) { request.worker = Thread.currentThread(); }
                        try {
                            if (request.cancelled) return;
                            String rendererProblem = request.renderer == null ? null
                                    : Launch.rendererProblem(getApplicationContext(), request.edition, request.renderer);
                            if (rendererProblem != null) throw new java.io.IOException(rendererProblem);
                            if (!request.epoch.equals(Launch.storiesRequestEpoch(getApplicationContext())))
                                throw new java.io.IOException("Stories request was invalidated; launch again.");
                            request.launch = Launch.attachStories(StoriesEntryActivity.this);
                            request.launch.bindStoriesRequest(request.epoch);
                            if (request.launch.archiveProblem() != null) throw new java.io.IOException(request.launch.archiveProblem());
                            if (request.cancelled) return;
                            request.result = StoriesEngine.prepare(getApplicationContext(), request.launch,
                                    GamePreferences.edition(request.edition), request.requested,
                                    percent -> request.backupPercent = percent);
                        } catch (Exception | LinkageError error) { request.failure = error; }
                        finally {
                            boolean discard;
                            StoriesEngine.Prepared abandoned;
                            synchronized (request) {
                                request.worker = null;
                                discard = request.cancelled || request.failure != null;
                                abandoned = discard ? request.result : null;
                                if (discard) request.result = null;
                                request.done = true;
                            }
                            if (discard) {
                                Thread.interrupted(); // Do not interrupt the marker rollback.
                                if (abandoned != null) abandoned.abandonOnWorker();
                                if (request.launch != null) request.launch.releaseStories();
                            }
                        }
                });
            }
        }
    }

    @Override protected void onResume() { super.onResume(); resumed = true; handler.post(poll); }
    @Override protected void onPause() { resumed = false; handler.removeCallbacks(poll); super.onPause(); }
    @Override protected void onSaveInstanceState(Bundle state) {
        if (job != null) state.putString(REQUEST, job.id);
        super.onSaveInstanceState(state);
    }
    @Override protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        if (StoriesActivity.resumeOwner(this, editionId(), nativeActivityName())) { finish(); return; }
        // A new launch is a new request. Only saved-state recreation may reattach to a worker.
        if (job != null) job.cancel();
        setIntent(intent);
        recreate();
    }
    @Override public void onBackPressed() { if (job != null) job.cancel(); finish(); }

    private final Runnable poll = new Runnable() {
        @Override public void run() {
            if (!resumed || isFinishing() || isDestroyed() || handedOff || refused || job == null || job.cancelled) return;
            if (job.done) {
                if (job.failure == null && job.launch != null) {
                    String problem = job.launch.storiesHandoffProblem();
                    if (problem != null) job.failure = new java.io.IOException(problem);
                }
                if (job.failure != null) {
                    refused = true;
                    String reason = job.failure.getMessage() == null ? job.failure.toString() : job.failure.getMessage();
                    Launch failed = job.launch;
                    if (failed != null) StoriesEngine.Prepared.IO.execute(() -> failed.failed(reason));
                    job.cancel();
                    new AlertDialog.Builder(StoriesEntryActivity.this).setTitle(R.string.engine_start_failed).setMessage(reason)
                            .setPositiveButton(android.R.string.ok, (dialog, which) -> openLauncher())
                            .setOnCancelListener(dialog -> openLauncher()).show();
                } else {
                    handedOff = true;
                    job.handingOff = true;
                    Intent intent = new Intent().setClassName(getPackageName(), nativeActivityName())
                            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_SINGLE_TOP)
                            .putExtra(Launch.EXTRA_DISTRIBUTION, editionId()).putExtra(REQUEST, job.id);
                    if (job.requested != null) intent.putExtra("userdata", job.requested);
                    String qaAdaptive = job.requested == null ? null : getIntent().getStringExtra("qa_adaptive_ui");
                    if (qaAdaptive != null) intent.putExtra("qa_adaptive_ui", qaAdaptive);
                    intent.putExtra(Launch.EXTRA_RENDERER, job.launch.renderer());
                    try { startActivity(intent); finish(); }
                    catch (RuntimeException failure) { handedOff = false; job.cancel(); openLauncher(); }
                }
                return;
            }
            long[] bytes = NativeLibrary.progress();
            progress.setIndeterminate(bytes == null);
            if (bytes != null) { message.setText(R.string.unpacking_engine); progress.setProgress((int)(bytes[0] * 1000 / Math.max(1, bytes[1]))); }
            else if (job.backupPercent >= 0) {
                progress.setIndeterminate(false); progress.setProgress(job.backupPercent * 10);
                message.setText(getString(R.string.neighborhood_backup_progress, job.backupPercent));
            }
            // The backup step reported its end (percent back to -1) or has not started: show the
            // ordinary loading text again instead of a stale "Backing up 100%" (SUM4-4-F6).
            else message.setText(GamePreferences.loadingText(getString(R.string.loading), editionId()));
            handler.postDelayed(this, 100);
        }
    };

    private void openLauncher() { if (job != null) job.cancel(); Launch.openLauncher(this, editionId()); finish(); }
    @Override protected void onDestroy() {
        handler.removeCallbacks(poll);
        if (!isChangingConfigurations() && !handedOff && job != null) job.cancel();
        super.onDestroy();
    }
}
