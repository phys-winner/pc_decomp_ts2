package port.launcher;

import android.content.Context;
import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.IOException;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.util.Properties;
import java.util.zip.ZipEntry;
import java.util.zip.ZipFile;

/** Preserve the old effective Extender intro choice when no shared/edition choice was stored. */
final class LegacyIntro {
    private static final int MAX_BYTES = 65536;
    private LegacyIntro() { }

    static boolean migrate(Context context, Spec spec) {
        if (!spec.sharedEditionSettings || spec.option("ts2_extender") == null) return true;
        Properties previous = State.read(context, State.CHOICES);
        if (previous.containsKey(EditionChoices.INTRO) || !enabled(previous)) return true;
        File profile = spec.resolve(context, "{storage}/userdata");
        File ini = new File(profile, "TS2Extender.ini");
        if (!ini.isFile()) return true;
        try (InputStream input = new FileInputStream(ini)) {
            String text = read(input);
            if (editorReceipt(text).equals(previous.getProperty("mod.ts2extender.editor"))) return true;
            String selected = booleanChoice(text, "General", "SkipIntro", null);
            if (selected == null) return true;
            return State.update(context, State.CHOICES, values -> {
                if (!values.containsKey(EditionChoices.INTRO) && enabled(values))
                    values.setProperty(EditionChoices.INTRO, selected);
            });
        } catch (IOException e) {
            Work.warn("legacy intro: " + e, e);
            return false; // Retry after access/IO is repaired; never commit a guessed choice.
        }
    }

    private static boolean enabled(Properties values) {
        String value = values.getProperty("option.ts2_extender", "0");
        return "1".equals(value) || "true".equals(value);
    }

    /** Avoid reimporting unchanged template fields after an explicit editor save. */
    static String editorReceipt(String text) {
        java.util.zip.CRC32 crc = new java.util.zip.CRC32();
        crc.update(text.getBytes(StandardCharsets.UTF_8));
        return text.length() + "-" + crc.getValue();
    }

    static String contents(File profile) throws IOException {
        File ini = new File(profile, "TS2Extender.ini");
        if (ini.exists()) {
            try (InputStream input = new FileInputStream(ini)) { return read(input); }
        }
        File archive = new File(profile, "TS2Extender.zip");
        if (archive.exists()) try (ZipFile zip = new ZipFile(archive)) {
            ZipEntry entry = zip.getEntry("TSBin/TS2Extender.ini");
            if (entry == null) entry = zip.getEntry("TSBin\\TS2Extender.ini"); // Official ZIP mixes separators.
            if (entry == null || entry.isDirectory()) throw new IOException("Extender ZIP has no INI");
            try (InputStream input = zip.getInputStream(entry)) { return read(input); }
        }
        return null;
    }

    private static String read(InputStream input) throws IOException {
        ByteArrayOutputStream bytes = new ByteArrayOutputStream();
        byte[] buffer = new byte[4096];
        for (int n; (n = input.read(buffer)) != -1;) {
            if (bytes.size() + n > MAX_BYTES) throw new IOException("Extender INI too large");
            bytes.write(buffer, 0, n);
        }
        return new String(bytes.toByteArray(), StandardCharsets.UTF_8);
    }

    static String choice(String text) {
        return booleanChoice(text,"General","SkipIntro","1");
    }
    static String booleanChoice(String text,String wantedSection,String wantedKey,String fallback) {
        String section = "", selected = fallback;
        boolean first = true;
        for (String source : text.split("\\n", -1)) {
            String line = first && source.startsWith("\uFEFF") ? source.substring(1) : source;
            first = false;
            if (source.getBytes(StandardCharsets.UTF_8).length >= 1023) continue; // Native fgets(1024) skips it.
            int semi = line.indexOf(';'), hash = line.indexOf('#');
            int comment = semi < 0 ? hash : hash < 0 ? semi : Math.min(semi, hash);
            if (comment >= 0) line = line.substring(0, comment);
            line = line.trim();
            if (line.startsWith("["))
                section = line.endsWith("]") ? line.substring(1, line.length() - 1).trim() : "";
            else if (wantedSection.equalsIgnoreCase(section)) {
                int equals = line.indexOf('=');
                if (equals < 0 || !wantedKey.equalsIgnoreCase(line.substring(0, equals).trim())) continue;
                String value = line.substring(equals + 1).trim();
                if ("1".equals(value) || "true".equalsIgnoreCase(value)) selected = "1";
                else if ("0".equals(value) || "false".equalsIgnoreCase(value)) selected = "0";
            }
        }
        return selected;
    }
}
