package port.launcher;

import android.content.Context;
import java.io.*;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.util.*;

/** Reads the installed original Options.package, including a stored ZIP member. No game classes,
 *  overlays or native libraries are loaded. The launcher calls this on its file-inspection worker. */
final class DbpfLanguages {
    private static final int LIMIT = 16 << 20;
    private static final String[] CODES = {"english","french","german","italian","spanish","swedish",
        "finnish","dutch","danish","brazilian","czech","japanese","koreana","russian","schinese",
        "tchinese","polish","thai","norwegian","portuguese","hungarian"};
    private static final int[] STR_IDS = {1,3,4,5,6,9,11,7,8,14,26,15,20,13,17,18,16,19,10,35,28};
    private static final String[] TAGS = {"en","fr","de","it","es","sv","fi","nl","da","pt-BR",
        "cs","ja","ko","ru","zh-Hans","zh-Hant","pl","th","nb","pt-PT","hu"};

    private DbpfLanguages() { }

    static String resolveSystem(String value) {
        if (!"system".equals(value)) return value == null ? "english" : value;
        Locale locale = Locale.getDefault();
        String language = locale.getLanguage();
        if ("pt".equals(language)) return "BR".equals(locale.getCountry()) ? "brazilian" : "portuguese";
        if ("zh".equals(language)) return "Hant".equals(locale.getScript()) || Arrays.asList("TW","HK","MO").contains(locale.getCountry()) ? "tchinese" : "schinese";
        if ("no".equals(language) || "nb".equals(language) || "nn".equals(language)) return "norwegian";
        for (int i = 0; i < TAGS.length; i++) if (language.equals(TAGS[i])) return CODES[i];
        return "english";
    }

    static List<String> available(Context context, Spec spec, Spec.Distribution d) {
        if (d.languageResource.isEmpty() || d.parts.isEmpty()) return Collections.emptyList();
        try {
            Spec.Part part = d.parts.get(0);
            File source = Install.child(Install.folder(context, spec, d, part), d.languageResource);
            if (source != null && source.isFile()) try (InputStream in = new FileInputStream(source)) {
                return parse(read(in, source.length()));
            }
            String mount = Install.mount(context, d, part);
            if (mount.isEmpty()) return Collections.emptyList();
            try (DataInputStream index = new DataInputStream(new BufferedInputStream(new FileInputStream(Install.archiveIndex(context, d, part))))) {
                if (index.readInt() != 0x5A4D4931) throw new IOException("Invalid archive index");
                long count = Integer.toUnsignedLong(Integer.reverseBytes(index.readInt()));
                if (count > (Install.archiveIndex(context, d, part).length() - 48) / 34) throw new IOException("Invalid archive count");
                index.readFully(new byte[40]);
                for (long i = 0; i < count; i++) {
                    long offset = Long.reverseBytes(index.readLong()), size = Long.reverseBytes(index.readLong());
                    index.readInt(); int flags = Integer.reverseBytes(index.readInt()); index.readLong();
                    int n = index.readUnsignedByte() | (index.readUnsignedByte() << 8);
                    byte[] name = new byte[n]; index.readFully(name);
                    if (!d.languageResource.equalsIgnoreCase(new String(name, "UTF-8"))) continue;
                    if (flags != 0) throw new IOException("Missing language sidecar");
                    try (android.os.ParcelFileDescriptor.AutoCloseInputStream in =
                            new android.os.ParcelFileDescriptor.AutoCloseInputStream(Install.openArchive(context, mount))) {
                        if (offset < 0 || size < 0 || offset > in.getChannel().size() - size) throw new IOException("Invalid language member");
                        in.getChannel().position(offset);
                        return parse(read(in, size));
                    }
                }
            }
        } catch (IOException | RuntimeException error) {
            android.util.Log.w("Launcher", "Language data " + d.id + ": " + error);
        }
        return Collections.emptyList();
    }

    private static byte[] read(InputStream in, long size) throws IOException {
        if (size < 0 || size > LIMIT) throw new IOException("Language package exceeds limit");
        byte[] bytes = new byte[(int)size]; new DataInputStream(in).readFully(bytes); return bytes;
    }

    private static long u32(ByteBuffer b, int at) { return Integer.toUnsignedLong(b.getInt(at)); }

    /** STR# language IDs differ from registry IDs. Skip the port's synthetic 0xFF00 table. */
    static List<String> parse(byte[] data) throws IOException {
        try {
            ByteBuffer b = ByteBuffer.wrap(data).order(ByteOrder.LITTLE_ENDIAN);
            if (data.length < 96 || b.getInt(0) != 0x46504244 || b.getInt(4) != 1 || b.getInt(32) != 7)
                throw new IOException("Unsupported language package");
            long count = u32(b, 36), offset = u32(b, 40), size = u32(b, 44);
            if (count == 0) return Collections.emptyList();
            long stride = size / count;
            if (size % count != 0 || (stride != 20 && stride != 24) || offset > data.length - size)
                throw new IOException("Invalid language index");
            Set<Integer> found = new HashSet<>();
            for (int i = 0; i < count; i++) {
                int at = (int)(offset + i * stride);
                if (b.getInt(at) != 0x53545223 || b.getInt(at + 8) == 0xFF00) continue;
                long start = u32(b, at + (int)stride - 8), length = u32(b, at + (int)stride - 4);
                if (length > LIMIT || start > data.length - length) throw new IOException("Invalid string resource");
                byte[] raw = Arrays.copyOfRange(data, (int)start, (int)(start + length));
                if (raw.length >= 9 && raw[4] == 0x10 && (raw[5] & 255) == 0xfb) raw = unpack(raw);
                if (raw.length < 68 || (raw[64] & 255) != 0xfd || (raw[65] & 255) != 0xff) continue;
                int rows = (raw[66] & 255) | ((raw[67] & 255) << 8), pos = 68;
                for (int row = 0; row < rows; row++) {
                    int id = raw[pos++] & 255;
                    boolean nonempty = raw[pos] != 0;
                    for (int field = 0; field < 2; field++) while (raw[pos++] != 0) { }
                    if (nonempty) found.add(id);
                }
            }
            List<String> result = new ArrayList<>();
            for (int i = 0; i < CODES.length; i++) if (found.contains(STR_IDS[i]) || (i == 0 && found.contains(2))) result.add(CODES[i]);
            return result;
        } catch (IndexOutOfBoundsException error) { throw new IOException("Truncated language package", error); }
    }

    /** Bounded QFS/RefPack decoder for compressed STR# resources, matching tools/dbpf.py. */
    static byte[] unpack(byte[] data) throws IOException {
        try {
            int size = ((data[6] & 255) << 16) | ((data[7] & 255) << 8) | (data[8] & 255);
            if (size > LIMIT) throw new IOException("Language resource exceeds limit");
            byte[] out = new byte[size]; int i = 9, pos = 0;
            while (i < data.length) {
                int c = data[i++] & 255, plain, count = 0, back = 0;
                if (c < 0x80) { plain = c & 3; count = ((c & 0x1c) >> 2) + 3; back = ((c & 0x60) << 3) + (data[i++] & 255) + 1; }
                else if (c < 0xc0) { int a = data[i++] & 255; plain = a >> 6; count = (c & 63) + 4; back = ((a & 63) << 8) + (data[i++] & 255) + 1; }
                else if (c < 0xe0) { int a = data[i++] & 255, b = data[i++] & 255; plain = c & 3; count = ((c & 12) << 6) + (data[i++] & 255) + 5; back = ((c & 16) << 12) + (a << 8) + b + 1; }
                else plain = c < 0xfc ? ((c & 31) << 2) + 4 : c & 3;
                if (plain > data.length - i || plain + count > out.length - pos || (count > 0 && (back <= 0 || back > pos + plain)))
                    throw new IOException("Invalid QFS command");
                System.arraycopy(data, i, out, pos, plain); i += plain; pos += plain;
                for (int n = 0; n < count; n++) { out[pos] = out[pos - back]; pos++; }
                if (c >= 0xfc) { if (pos != size) throw new IOException("Invalid QFS size"); return out; }
            }
            throw new IOException("Incomplete QFS stream");
        } catch (IndexOutOfBoundsException error) { throw new IOException("Truncated QFS resource", error); }
    }
}
