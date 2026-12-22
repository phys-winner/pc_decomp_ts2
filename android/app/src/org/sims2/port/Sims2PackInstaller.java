package org.sims2.port;

import java.io.ByteArrayInputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.RandomAccessFile;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import java.util.zip.CRC32;
import javax.xml.XMLConstants;
import javax.xml.parsers.DocumentBuilderFactory;
import org.w3c.dom.Document;
import org.w3c.dom.Element;
import org.w3c.dom.NodeList;

/** Installs the payloads of EA Sims2Pack files before the game scans its profile. */
final class Sims2PackInstaller {
    private static final byte[] MAGIC = "Sims2 Packager".getBytes(StandardCharsets.US_ASCII);
    private static final int HEADER_SCAN = 512;
    private static final int MAX_XML = 8 * 1024 * 1024;
    private static final int MAX_FILES = 4096;
    private static final int MAX_DEPTH = 12;
    private static final int BUFFER_SIZE = 64 * 1024;
    private static final class Edition {
        final String prefix,documents,game;
        Edition(String prefix,String documents,String game){this.prefix=prefix;this.documents=documents;this.game=game;}
    }
    private static final Edition[] EDITIONS={
        new Edition("userdata","Documents/EA Games/The Sims 2 Legacy","game"),
        new Edition("castaway-userdata","Documents/Electronic Arts/The Sims Castaway Stories","castaway"),
        new Edition("petstories-userdata","Documents/Electronic Arts/The Sims Pet Stories","petstories"),
        new Edition("lifestories-userdata","Documents/Electronic Arts/The Sims Life Stories","lifestories")
    };
    private static Edition edition(File profile){
        String name=profile.getName();
        for(Edition edition:EDITIONS)if(name.equals(edition.prefix)||name.startsWith(edition.prefix+"-qa-"))return edition;
        return EDITIONS[0]; // Existing explicit custom Legacy profiles keep their original routing.
    }

    private Sims2PackInstaller() {}

    static void installPending(File profile, File sessionLog) {
        installTree(profile, sessionLog);
    }

    static String summary(InputStream stream) throws Exception {
        byte[] head = new byte[HEADER_SCAN];
        int got = 0;
        while (got < head.length) { int n = stream.read(head, got, head.length - got); if (n < 0) break; got += n; }
        int xmlAt = findXml(head, got);
        if (xmlAt < 4) throw new IOException("Invalid Sims2Pack header");
        long xmlEnd = u32(head, xmlAt - 4);
        long length = xmlEnd - xmlAt;
        if (length <= 0 || length > MAX_XML) throw new IOException("Invalid manifest length");
        byte[] xml = new byte[(int) length];
        int already = Math.min(xml.length, got - xmlAt);
        System.arraycopy(head, xmlAt, xml, 0, already);
        got = already;
        while (got < xml.length) { int n = stream.read(xml, got, xml.length - got); if (n < 0) throw new IOException("Truncated manifest"); got += n; }
        List<Entry> entries = parse(xml);
        if (entries.isEmpty() || entries.size() > MAX_FILES) throw new IOException("Invalid entry count");
        StringBuilder result = new StringBuilder();
        for (Entry entry : entries) { if (result.length() > 0) result.append(", "); result.append(entry.type); }
        return entries.size() + " — " + result;
    }

    static List<String> installFile(File pack, File profile, File log) throws Exception {
        List<String> destinations = installPack(pack, profile, log);
        record(log, "[sims2pack] intent installed " + pack.getName() + " -> " + destinations);
        return destinations;
    }

    private static void installTree(File profile, File log) {
        List<File> packs = new ArrayList<>();
        collect(profile, 0, packs);
        for (File pack : packs) {
            try {
                installPack(pack, profile, log);
                File installed = unique(new File(pack.getPath() + ".installed"));
                if (!pack.renameTo(installed)) {
                    record(log, "[sims2pack] installed contents but could not rename source " + pack.getAbsolutePath());
                } else {
                    record(log, "[sims2pack] installed " + pack.getAbsolutePath() + " -> " + installed.getName());
                }
            } catch (Exception failure) {
                record(log, "[sims2pack] skipped " + pack.getAbsolutePath() + ": " + failure.getMessage());
                android.util.Log.w("Sims2", "Sims2Pack skipped: " + pack, failure);
            }
        }
    }

    private static void collect(File folder, int depth, List<File> out) {
        if (depth > MAX_DEPTH || out.size() >= MAX_FILES) return;
        File[] entries = folder.listFiles();
        if (entries == null) return;
        for (File entry : entries) {
            if (entry.isDirectory()) collect(entry, depth + 1, out);
            else if (entry.isFile() && entry.getName().toLowerCase(Locale.ROOT).endsWith(".sims2pack")) out.add(entry);
            if (out.size() >= MAX_FILES) return;
        }
    }

    private static List<String> installPack(File pack, File profile, File log) throws Exception {
        try (RandomAccessFile input = new RandomAccessFile(pack, "r")) {
            long fileSize = input.length();
            if (fileSize < MAGIC.length + 4) throw new IOException("truncated header");
            byte[] head = new byte[(int)Math.min(fileSize, HEADER_SCAN)]; input.readFully(head);
            int xmlAt = findXml(head, head.length);
            if (xmlAt < 4) throw new IOException("bad Sims2 Packager header");
            long xmlEnd = u32(head, xmlAt - 4);
            long xmlLength = xmlEnd - xmlAt;
            if (xmlLength <= 0 || xmlLength > MAX_XML || xmlEnd > fileSize)
                throw new IOException("invalid manifest end " + xmlEnd);
            byte[] xml = new byte[(int) xmlLength];
            int already = (int)Math.min(xmlLength, head.length - xmlAt);
            System.arraycopy(head, xmlAt, xml, 0, already);
            input.seek(xmlAt + already); input.readFully(xml, already, xml.length - already);
            List<Entry> entries = parse(xml);
            if (entries.isEmpty() || entries.size() > MAX_FILES) throw new IOException("invalid entry count " + entries.size());
            long payloadStart = xmlEnd;
            Entry first = entries.get(0);
            long firstRelative = candidatePosition(payloadStart, first.offset, first.length, fileSize);
            long firstAbsolute = candidatePosition(0, first.offset, first.length, fileSize);
            boolean relativeDbpf = firstRelative >= 0 && startsWithDbpf(input, firstRelative, first.length);
            boolean absoluteDbpf = firstAbsolute >= 0 && startsWithDbpf(input, firstAbsolute, first.length);
            final boolean relative;
            if (relativeDbpf) relative = true; // Relative is preferred if both interpretations are plausible.
            else if (absoluteDbpf) relative = false;
            else throw new IOException("first payload is not DBPF under relative or absolute offset base: " + first.name);
            record(log, "[sims2pack] " + pack.getName() + " offset base=" + (relative ? "relative" : "absolute"));
            for (Entry entry : entries) {
                long position = checkedPosition(relative ? payloadStart : 0, entry.offset, entry.length, fileSize);
                /* Port GameData entries may carry the non-DBPF files of a pack folder (txt, ini, png). */
                if (!gameData(entry) && !startsWithDbpf(input, position, entry.length))
                    throw new IOException("payload is not DBPF or is out of bounds: " + entry.name);
                entry.position = position;
            }
            List<String> destinations = new ArrayList<>();
            for (Entry entry : entries) {
                File destination = outputFile(profile, entry, input);
                if (!destinations.contains(destination.getAbsolutePath())) destinations.add(destination.getAbsolutePath());
                extract(input, profile, entry, log);
            }
            return destinations;
        }
    }

    private static List<Entry> parse(byte[] xml) throws Exception {
        /* Android's DocumentBuilderFactory rejects the Xerces/SAX hardening
         * features with ParserConfigurationException and does not implement
         * setXIncludeAware, so DTDs are refused here and every hardening call
         * is optional (desktop JDKs still apply them). */
        String head = new String(xml, StandardCharsets.ISO_8859_1);
        if (head.toUpperCase(java.util.Locale.ROOT).contains("<!DOCTYPE"))
            throw new IOException("DOCTYPE not allowed in Sims2Pack manifest");
        DocumentBuilderFactory factory = DocumentBuilderFactory.newInstance();
        try { factory.setFeature("http://apache.org/xml/features/disallow-doctype-decl", true); } catch (Exception ignored) {}
        try { factory.setFeature("http://xml.org/sax/features/external-general-entities", false); } catch (Exception ignored) {}
        try { factory.setFeature("http://xml.org/sax/features/external-parameter-entities", false); } catch (Exception ignored) {}
        try { factory.setXIncludeAware(false); } catch (UnsupportedOperationException ignored) {}
        factory.setExpandEntityReferences(false);
        try { factory.setAttribute(XMLConstants.ACCESS_EXTERNAL_DTD, ""); } catch (IllegalArgumentException ignored) {}
        try { factory.setAttribute(XMLConstants.ACCESS_EXTERNAL_SCHEMA, ""); } catch (IllegalArgumentException ignored) {}
        Document document = factory.newDocumentBuilder().parse(new ByteArrayInputStream(xml));
        NodeList nodes = document.getElementsByTagName("PackagedFile");
        List<Entry> result = new ArrayList<>();
        for (int i = 0; i < nodes.getLength() && i < MAX_FILES + 1; i++) {
            Element item = (Element) nodes.item(i);
            result.add(new Entry(child(item, "Name"), number(child(item, "Length")),
                    number(child(item, "Offset")), child(item, "Crc"), child(item, "Type")));
        }
        return result;
    }

    private static String child(Element parent, String name) throws IOException {
        NodeList nodes = parent.getElementsByTagName(name);
        if (nodes.getLength() != 1) throw new IOException("missing/duplicate " + name);
        return nodes.item(0).getTextContent().trim();
    }

    private static long number(String text) throws IOException {
        try {
            long value = Long.parseLong(text);
            if (value < 0) throw new NumberFormatException();
            return value;
        } catch (NumberFormatException bad) { throw new IOException("invalid unsigned integer: " + text); }
    }

    private static void extract(RandomAccessFile input, File profile, Entry entry, File log) throws Exception {
        File requested = outputFile(profile, entry, input);
        File destination = requested.getParentFile();
        if (!destination.isDirectory() && !destination.mkdirs() && !destination.isDirectory())
            throw new IOException("cannot create " + destination);
        record(log, "[sims2pack] Type " + entry.type + " -> " + destination.getName());
        if (requested.isFile() && samePayload(requested, input, entry.position, entry.length)) return;
        File output = unique(requested);
        if (gameData(entry)) {
            /* Replace the game file in place; keep the first original once so the mod can be undone. */
            output = requested;
            File original = new File(requested.getPath() + ".sims2pack-orig");
            if (requested.exists() && !original.exists() && !requested.renameTo(original))
                throw new IOException("cannot keep original " + requested);
            if (requested.exists() && !requested.delete()) throw new IOException("cannot replace " + requested);
        }
        CRC32 crc = new CRC32();
        byte[] buffer = new byte[BUFFER_SIZE];
        long left = entry.length;
        File temporary = new File(output.getPath() + ".sims2pack-tmp");
        try (FileOutputStream stream = new FileOutputStream(temporary)) {
            input.seek(entry.position);
            while (left > 0) {
                int count = input.read(buffer, 0, (int) Math.min(buffer.length, left));
                if (count < 0) throw new IOException("truncated payload " + entry.name);
                stream.write(buffer, 0, count); crc.update(buffer, 0, count); left -= count;
            }
            stream.getFD().sync();
        } catch (Exception failure) { temporary.delete(); throw failure; }
        /* Packager Crc values are commonly 32 hex digits (same as Guid), not CRC-32.
         * Verify only the documented 32-bit decimal/8-hex form; unknown forms are metadata. */
        if (entry.crc.matches("(?i)(?:0x)?[0-9a-f]{8}")) {
            long expected = parseCrc(entry.crc);
            if (crc.getValue() != expected) { temporary.delete(); throw new IOException("CRC mismatch " + entry.name); }
        }
        if (!temporary.renameTo(output)) { temporary.delete(); throw new IOException("cannot publish " + output); }
    }

    private static long parseCrc(String value) throws IOException {
        try { return Long.parseLong(value); }
        catch (NumberFormatException decimal) {
            try { return Long.parseUnsignedLong(value.startsWith("0x") ? value.substring(2) : value, 16); }
            catch (NumberFormatException hex) { throw new IOException("invalid CRC " + value); }
        }
    }

    private static String safeBasename(String name) throws IOException {
        if (name.indexOf('\0') >= 0) throw new IOException("NUL in filename");
        String normalized = name.replace('\\', '/');
        for (String component : normalized.split("/")) if (component.equals("..")) throw new IOException("path traversal name");
        String base = normalized.substring(normalized.lastIndexOf('/') + 1).trim();
        if (base.isEmpty() || base.equals(".") || base.equals("..")) throw new IOException("empty/unsafe filename");
        return base;
    }

    private static File outputFile(File profile, Entry entry, RandomAccessFile input) throws IOException {
        String key = entry.type.trim().toLowerCase(Locale.ROOT);
        if (gameData(entry)) return gameDataFile(profile, entry.name);
        String directory, name = safeBasename(entry.name);
        if (key.equals("collection")) {
            directory = "Collections"; name = replaceExtension(name, ".package");
        } else if (key.contains("lot")) {
            directory = "LotCatalog";
            CRC32 id = new CRC32(); byte[] b = new byte[BUFFER_SIZE]; long left = entry.length;
            input.seek(entry.position);
            while (left > 0) { int n = input.read(b, 0, (int)Math.min(b.length, left)); if (n < 0) throw new IOException("truncated payload"); id.update(b, 0, n); left -= n; }
            name = String.format(Locale.ROOT, "cx_%08x.package", id.getValue());
        } else if (key.contains("family") || key.contains("household")) {
            directory = "Teleport"; name = replaceExtension(name, ".Sims2Tmp");
        } else if (key.equals("sim") || key.equals("character") || key.equals("pet") || key.equals("person")) {
            directory = "SavedSims"; name = replaceExtension(name, ".package");
        } else {
            directory = key.contains("neighbor") ? "Neighborhoods" : "Downloads";
            name = replaceExtension(name, ".package");
        }
        return new File(new File(profile, edition(profile).documents + "/" + directory), name);
    }

    /* Port extension: Type GameData, Name = path below the game root, e.g.
     * EP1/TSData/Res/Sound/CollegeRock.package or SP8/TSData/Res/Catalog/... .
     * The game root is <Sims2>/game next to the profile; a real file there
     * overrides the same path in an imported game ZIP (files.c). */
    private static boolean gameData(Entry entry) {
        return entry.type.trim().equalsIgnoreCase("GameData");
    }

    private static File gameDataFile(File profile, String name) throws IOException {
        if (name.indexOf('\0') >= 0 || name.indexOf(':') >= 0) throw new IOException("unsafe game path " + name);
        String normalized = name.replace('\\', '/');
        if (normalized.startsWith("/")) throw new IOException("absolute game path " + name);
        Edition edition=edition(profile);
        if(edition!=EDITIONS[0]&&normalized.startsWith(edition.game+"/"))normalized=normalized.substring(edition.game.length()+1);
        String[] parts = normalized.split("/");
        boolean inside=edition==EDITIONS[0]
                ?parts.length>=3&&parts[0].matches("(?i)Base|EP[1-9]|SP[1-9]")&&parts[1].equalsIgnoreCase("TSData")
                :parts.length>=2&&parts[0].equalsIgnoreCase("TSData");
        if(!inside)throw new IOException("game path outside this edition's TSData folder: " + name);
        for (String part : parts)
            if (part.isEmpty() || part.equals(".") || part.equals("..") || !part.trim().equals(part))
                throw new IOException("unsafe game path " + name);
        File parent = profile.getAbsoluteFile().getParentFile();
        if (parent == null) throw new IOException("no game root for " + profile);
        return new File(new File(parent, edition.game), normalized);
    }

    private static String replaceExtension(String name, String extension) {
        int dot = name.lastIndexOf('.'); return (dot > 0 ? name.substring(0, dot) : name) + extension;
    }

    private static int findXml(byte[] bytes, int length) throws IOException {
        for (int i = MAGIC.length; i + 4 <= length; i++) {
            boolean match = true;
            for (int j = 0; j < 5; j++) if (bytes[i + j] != new byte[]{'<','?','x','m','l'}[j]) { match = false; break; }
            if (!match || i < 4 || !java.util.Arrays.equals(java.util.Arrays.copyOf(bytes, MAGIC.length), MAGIC)) continue;
            long xmlEnd = u32(bytes, i - 4);
            if (xmlEnd > i && xmlEnd - i <= MAX_XML) return i;
        }
        return -1;
    }

    private static long u32(byte[] b, int p) {
        return (long)(b[p] & 255) | (long)(b[p+1] & 255) << 8 | (long)(b[p+2] & 255) << 16 | (long)(b[p+3] & 255) << 24;
    }

    private static long candidatePosition(long base, long offset, long length, long fileSize) {
        if (offset < 0 || length < 0 || base < 0 || offset > Long.MAX_VALUE - base) return -1;
        long position = base + offset;
        return position <= fileSize && length <= fileSize - position ? position : -1;
    }

    private static long checkedPosition(long base, long offset, long length, long fileSize) throws IOException {
        if (offset < 0 || length < 0 || base < 0 || offset > Long.MAX_VALUE - base)
            throw new IOException("payload offset overflow");
        long position = base + offset;
        if (position > fileSize || length > fileSize - position)
            throw new IOException("payload bounds invalid at " + position + " length " + length);
        return position;
    }

    private static boolean startsWithDbpf(RandomAccessFile input, long position, long length) throws IOException {
        if (position < 0 || length < 4 || position > input.length() || length > input.length() - position) return false;
        long saved = input.getFilePointer();
        byte[] signature = new byte[4];
        try {
            input.seek(position);
            input.readFully(signature);
            return signature[0] == 'D' && signature[1] == 'B' && signature[2] == 'P' && signature[3] == 'F';
        } finally { input.seek(saved); }
    }

    private static File unique(File requested) {
        if (!requested.exists()) return requested;
        String name = requested.getName();
        int dot = name.lastIndexOf('.');
        String stem = dot > 0 ? name.substring(0, dot) : name;
        String ext = dot > 0 ? name.substring(dot) : "";
        for (int i = 1; ; i++) {
            File candidate = new File(requested.getParentFile(), stem + " (" + i + ")" + ext);
            if (!candidate.exists()) return candidate;
        }
    }

    private static boolean samePayload(File existing, RandomAccessFile input, long offset, long length) throws IOException {
        if (existing.length() != length) return false;
        byte[] expected = new byte[BUFFER_SIZE], actual = new byte[BUFFER_SIZE];
        input.seek(offset);
        try (InputStream stream = new FileInputStream(existing)) {
            long left = length;
            while (left > 0) {
                int count = (int) Math.min(expected.length, left);
                input.readFully(expected, 0, count);
                int got = 0;
                while (got < count) {
                    int n = stream.read(actual, got, count - got);
                    if (n < 0) return false;
                    got += n;
                }
                for (int i = 0; i < count; i++) if (expected[i] != actual[i]) return false;
                left -= count;
            }
            return stream.read() < 0;
        }
    }

    private static long readU32LE(RandomAccessFile input) throws IOException {
        return (long) input.readUnsignedByte() | (long) input.readUnsignedByte() << 8
            | (long) input.readUnsignedByte() << 16 | (long) input.readUnsignedByte() << 24;
    }

    private static void record(File log, String message) {
        SessionLog.append(log, message);
        android.util.Log.i("Sims2", message);
    }

    private static final class Entry {
        final String name, crc, type;
        final long length, offset;
        long position;
        Entry(String name, long length, long offset, String crc, String type) {
            this.name = name; this.length = length; this.offset = offset; this.crc = crc; this.type = type;
        }
    }
}
