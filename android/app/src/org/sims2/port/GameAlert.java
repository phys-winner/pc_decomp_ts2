package org.sims2.port;

import android.app.Activity;
import android.app.AlertDialog;
import java.nio.charset.StandardCharsets;
import java.util.concurrent.atomic.AtomicReference;
import org.sims2.port.launcher.Launch;

/** The native process exits immediately after a fatal error. Keep any unread
 * message on this edition's launcher card even if the UI never runs. */
final class GameAlert {
    private final AtomicReference<String> pending = new AtomicReference<>();

    void receive(Activity activity, Launch launch, String edition, byte[] bytes, boolean fatal) {
        String text = new String(bytes, StandardCharsets.UTF_8);
        String message = edition + "\n" + text;
        if (fatal) {
            String earlier = pending.get();
            pending.set(earlier == null ? message : earlier + "\n" + text);
            onExit(launch);
            return;
        }
        pending.set(message);
        activity.runOnUiThread(() -> {
            if (activity.isFinishing() || activity.isDestroyed()) {
                onExit(launch);
                return;
            }
            try {
                new AlertDialog.Builder(activity).setTitle(edition).setMessage(text)
                        .setPositiveButton(android.R.string.ok, null)
                        .setOnDismissListener(dialog -> pending.compareAndSet(message, null)).show();
            } catch (android.view.WindowManager.BadTokenException gone) {
                onExit(launch);
            }
        });
    }

    void onExit(Launch launch) {
        String message = pending.get();
        if (message != null && launch != null) launch.failed(message);
    }
}
