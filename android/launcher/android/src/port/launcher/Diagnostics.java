package port.launcher;

import android.content.ClipData;
import android.content.ClipboardManager;
import android.content.Context;
import android.content.pm.PackageInfo;
import android.content.pm.PackageManager;
import android.os.Build;

/** A report the player can copy, without device identifiers or a list of personal folders. */
final class Diagnostics {
    static String report(Context context, String edition, String gpu, String renderer, String textures,
                         String earlierError) {
        String version = "?";
        try {
            PackageInfo info = context.getPackageManager().getPackageInfo(context.getPackageName(), 0);
            version = info.versionName + " (" + (Build.VERSION.SDK_INT >= 28 ? info.getLongVersionCode() : info.versionCode) + ")";
        } catch (PackageManager.NameNotFoundException ignored) { }
        return "Package: " + context.getPackageName() + "\nVersion: " + version + "\nGame: " + edition
            + "\nAndroid: " + Build.VERSION.RELEASE + " (API " + Build.VERSION.SDK_INT + ")"
            + "\nABI: " + String.join(", ", Build.SUPPORTED_ABIS) + "\nGPU: " + gpu + "\nRenderer: " + renderer
            + "\nTextures: " + textures + (earlierError.isEmpty() ? "" : "\n" + earlierError);
    }

    /** The stored launcher message is history: it names its date and is left out next to a game
     *  or launcher failure that began after it, so nobody takes it for the cause. */
    static String earlierError(String error, String time, long failureStarted) {
        if (error == null || error.isEmpty()) return "";
        long at = -1;
        try { at = java.time.Instant.parse(time).toEpochMilli(); }
        catch (RuntimeException unknown) { }
        if (failureStarted > 0 && at < failureStarted) return "";
        return "Earlier launcher message, not necessarily related [" + (at < 0 ? "time unknown" : time) + "]: " + error;
    }

    static boolean copy(Context context, String report) {
        try {
            ClipboardManager clipboard = context.getSystemService(ClipboardManager.class);
            if (clipboard == null) return false;
            clipboard.setPrimaryClip(ClipData.newPlainText("Launcher diagnostics", report));
            return true;
        } catch (RuntimeException unavailable) { return false; }
    }
}
