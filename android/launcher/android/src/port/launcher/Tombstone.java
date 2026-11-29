package port.launcher;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;

/** The crash report Android keeps for a native crash (ApplicationExitInfo.getTraceInputStream of a
 *  REASON_CRASH_NATIVE end, Android 12+): debuggerd's Tombstone protobuf
 *  (system/core/debuggerd/proto/tombstone.proto). Only what a player's report needs is read: the signal
 *  and fault address, the abort message and causes, and the crashed thread's first frames with their
 *  library offsets, so a copied report names the code that crashed. No protobuf library: the fields are
 *  read by number and unknown ones skipped. */
public final class Tombstone {
    static final int FRAMES = 24;
    private static final int LIMIT = 4 << 20;

    String signal, faultAddress, abortMessage, thread;
    final List<String> causes = new ArrayList<>(), frames = new ArrayList<>();

    private Tombstone() { }

    /** The report's lines, or null when the stream holds no tombstone. */
    public static Tombstone read(InputStream in) throws IOException {
        if (in == null) return null;
        byte[] data = readAll(in);
        if (data.length >= 2 && (data[0] & 0xFF) == 0x1F && (data[1] & 0xFF) == 0x8B)
            data = readAll(new java.util.zip.GZIPInputStream(new java.io.ByteArrayInputStream(data)));
        if (data.length == 0) return null;
        return parse(data);
    }

    /** Appends the report's lines, each after a line break (as Failure.add does), none at the end. */
    public void addTo(StringBuilder details) {
        line(details, "Native signal", signal);
        line(details, "Fault address", faultAddress);
        line(details, "Abort message", abortMessage);
        for (String cause : causes) line(details, "Cause", cause);
        line(details, "Crashed thread", thread);
        if (!frames.isEmpty()) {
            line(details, "Backtrace", "");
            for (String frame : frames) details.append("\n  ").append(frame);
        }
    }

    private static void line(StringBuilder details, String name, String value) {
        if (value == null || (value.isEmpty() && !name.equals("Backtrace"))) return;
        if (details.length() != 0) details.append('\n');
        details.append(name).append(':');
        if (!value.isEmpty()) details.append(' ').append(value);
    }

    static Tombstone parse(byte[] data) {
        Tombstone t = new Tombstone();
        Reader r = new Reader(data, 0, data.length);
        long tid = -1;
        List<byte[]> threads = new ArrayList<>();
        while (r.more()) {
            int key = (int) r.varint(), field = key >>> 3, type = key & 7;
            if (field == 6 && type == 0) tid = r.varint();
            else if (field == 10 && type == 2) t.readSignal(r.bytes());
            else if (field == 14 && type == 2) t.abortMessage = clip(r.string(), 300);
            else if (field == 15 && type == 2) {
                Reader c = new Reader(r.bytes());
                while (c.more()) {
                    int k = (int) c.varint();
                    if (k == (1 << 3 | 2)) t.causes.add(clip(c.string(), 200));
                    else c.skip(k & 7);
                }
            } else if (field == 16 && type == 2) threads.add(r.bytes());
            else r.skip(type);
        }
        /* threads: map<uint32, Thread>, each entry {1: id, 2: Thread}; the crashed thread is tid. */
        for (byte[] entry : threads) {
            Reader e = new Reader(entry);
            long id = -1;
            byte[] value = null;
            while (e.more()) {
                int k = (int) e.varint();
                if (k == (1 << 3)) id = e.varint();
                else if (k == (2 << 3 | 2)) value = e.bytes();
                else e.skip(k & 7);
            }
            if (value != null && (id == tid || threads.size() == 1)) { t.readThread(value, id); break; }
        }
        return t;
    }

    private void readSignal(byte[] bytes) {
        Reader r = new Reader(bytes);
        long number = 0, code = 0, fault = 0;
        String name = null, codeName = null;
        boolean hasFault = false;
        while (r.more()) {
            int key = (int) r.varint(), field = key >>> 3, type = key & 7;
            if (field == 1 && type == 0) number = r.varint();
            else if (field == 2 && type == 2) name = r.string();
            else if (field == 3 && type == 0) code = r.varint();
            else if (field == 4 && type == 2) codeName = r.string();
            else if (field == 8 && type == 0) hasFault = r.varint() != 0;
            else if (field == 9 && type == 0) fault = r.varint();
            else r.skip(type);
        }
        signal = (name != null ? name : "signal") + " " + (int) number
            + (codeName != null ? " (" + codeName + ")" : " code " + (int) code);
        if (hasFault) faultAddress = String.format(Locale.ROOT, "0x%x", fault);
    }

    private void readThread(byte[] bytes, long id) {
        Reader r = new Reader(bytes);
        String name = null;
        while (r.more()) {
            int key = (int) r.varint(), field = key >>> 3, type = key & 7;
            if (field == 2 && type == 2) name = r.string();
            else if (field == 4 && type == 2 && frames.size() < FRAMES) frames.add(frame(r.bytes(), frames.size()));
            else r.skip(type);
        }
        thread = (name != null ? name : "?") + " (tid " + id + ")";
    }

    /** "#00 pc 00000000012ab3c4  libsims2.so (function+0x10) BuildId: ..." as debuggerd prints it, with the
     *  library's file name only (the app's own path names the player's profile). */
    private static String frame(byte[] bytes, int index) {
        Reader r = new Reader(bytes);
        long relPc = 0, offset = 0;
        String function = null, file = null, buildId = null;
        while (r.more()) {
            int key = (int) r.varint(), field = key >>> 3, type = key & 7;
            if (field == 1 && type == 0) relPc = r.varint();
            else if (field == 4 && type == 2) function = r.string();
            else if (field == 5 && type == 0) offset = r.varint();
            else if (field == 6 && type == 2) file = r.string();
            else if (field == 8 && type == 2) buildId = r.string();
            else r.skip(type);
        }
        StringBuilder s = new StringBuilder(String.format(Locale.ROOT, "#%02d pc %016x  ", index, relPc));
        s.append(file == null || file.isEmpty() ? "<unknown>" : file.substring(file.lastIndexOf('/') + 1));
        if (function != null && !function.isEmpty())
            s.append(" (").append(clip(function, 120)).append(offset != 0 ? "+" + offset : "").append(')');
        if (buildId != null && !buildId.isEmpty()) s.append(" BuildId: ").append(buildId);
        return s.toString();
    }

    private static String clip(String text, int max) {
        return text.length() <= max ? text : text.substring(0, max) + "…";
    }

    private static byte[] readAll(InputStream in) throws IOException {
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        byte[] buffer = new byte[16384];
        for (int n; (n = in.read(buffer)) > 0; ) {
            out.write(buffer, 0, n);
            if (out.size() > LIMIT) break;
        }
        return out.toByteArray();
    }

    /** Protobuf wire format: varints, 64/32-bit fixed and length-delimited fields. A truncated or foreign
     *  stream ends the read where it breaks (more() turns false). */
    private static final class Reader {
        private final byte[] data;
        private int pos;
        private final int end;

        Reader(byte[] data) { this(data, 0, data.length); }
        Reader(byte[] data, int pos, int end) { this.data = data; this.pos = pos; this.end = end; }

        boolean more() { return pos < end; }

        long varint() {
            long value = 0;
            for (int shift = 0; shift < 64 && pos < end; shift += 7) {
                int b = data[pos++] & 0xFF;
                value |= (long) (b & 0x7F) << shift;
                if (b < 0x80) return value;
            }
            pos = end;
            return value;
        }

        byte[] bytes() {
            long length = varint();
            if (length < 0 || length > end - pos) { pos = end; return new byte[0]; }
            byte[] out = java.util.Arrays.copyOfRange(data, pos, pos + (int) length);
            pos += (int) length;
            return out;
        }

        String string() { return new String(bytes(), StandardCharsets.UTF_8); }

        void skip(int type) {
            switch (type) {
            case 0: varint(); break;
            case 1: pos = Math.min(end, pos + 8); break;
            case 2: { long length = varint(); pos = length < 0 || length > end - pos ? end : pos + (int) length; break; }
            case 5: pos = Math.min(end, pos + 4); break;
            default: pos = end;   /* groups (3/4) are not used by tombstone.proto */
            }
        }
    }
}
