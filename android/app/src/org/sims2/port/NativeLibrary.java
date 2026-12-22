package org.sims2.port;

import android.content.Context;
import android.content.res.AssetManager;
import android.os.Process;

import java.io.File;
import java.io.IOException;

/** The engine, libsims2.so. A full APK carries it as xz in assets/native (tools/build_game_apk.py):
 *  about half the size of the deflated library in lib/, which was most of the APK. It is unpacked
 *  into the app's files once per build by the small libs2xz.so (android/unpack/unpack.c: its chunks
 *  on all cores at once) and loaded from there. A development library pushed into files/
 *  (build_game_apk.py --push-lib) still comes first, and an APK with the library in its lib folder
 *  (the Android 9 test build) loads that one. (The Void port's NativeLibrary, adapted.) */
final class NativeLibrary {
    private static native long nativeUnpack(AssetManager assets, String name, String path, long total, int chunk,
                                            int[] sizes);
    private static native long nativeUnpacked();

    private static volatile boolean unpacker;
    private static final java.util.Map<String,NativeGraph.Prepared> preparedGraphs = new java.util.HashMap<>();
    private static String loadedGeneration;

    private static NativeGraph graph(Context context) throws IOException {
        byte[] manifest;
        try (java.io.InputStream in = context.getAssets().open(assetDirectory() + "graph.properties")) {
            manifest = readAll(in);
        } catch (java.io.FileNotFoundException absent) {
            try (java.io.InputStream required = context.getAssets().open(assetDirectory() + "graph.required")) {
                throw new IOException("Required native graph manifest is missing");
            } catch (java.io.FileNotFoundException legacy) { return null; }
        }
        // Reserving first also covers graph() callers such as logical CS-name resolution.
        holdGraphImages(context);
        NativeGraph selected = new NativeGraph(manifest, Process.is64Bit() ? "arm64-v8a" : "armeabi-v7a");
        try (java.io.InputStream required = context.getAssets().open(assetDirectory() + "graph.required")) {
            String generation = new String(readAll(required), java.nio.charset.StandardCharsets.US_ASCII).trim();
            if (!selected.generation.equals(generation)) throw new IOException("Native graph completion marker mismatch");
        }
        return selected;
    }

    private static String graphRoot(Context context, NativeGraph selected, String library) throws IOException {
        String edition = "simscs".equals(library) || "sims2".equals(library) && "CastawayActivity".equals(context.getClass().getSimpleName()) ? "castaway" : null;
        String root = edition == null ? "lib" + library + ".so" : selected.roots.get(edition);
        if (root == null || !selected.roots.containsValue(root)) throw new IOException("Native graph has no selected edition root");
        return root;
    }

    // The combined build remains available without a graph; edition callers use
    // their logical root name, resolved here to the old monolith when necessary.
    private static String compatibleLibrary(Context context, String library) throws IOException {
        return "simscs".equals(library) && graph(context) == null ? "sims2" : library;
    }

    static boolean graphManaged(Context context) throws IOException { return graph(context) != null; }

    static void checkGraphReceipt(Context context, String edition, String library, String sha256,
                                  long bytes, String generation) throws IOException {
        if (!Process.is64Bit() && !generation.isEmpty()) {
            try { android.system.Os.setenv("PORT_DISTRIBUTION", edition, true); }
            catch (android.system.ErrnoException error) { throw new IOException("Cannot select native graph edition", error); }
            try { holdGuestImages(); }
            catch (LinkageError error) { throw new IOException("Native graph unpacker is unavailable", error); }
        }
        NativeGraph selected = graph(context);
        if (selected == null) {
            if (!generation.isEmpty()) throw new IOException("Stories native graph is missing");
            return;
        }
        NativeGraph.Module module = selected.modules.get(library);
        if (!selected.generation.equals(generation) || !library.equals(selected.roots.get(edition))
                || module == null || module.bytes != bytes || !module.sha256.equals(sha256))
            throw new IOException("Stories engine receipt does not match the native graph");
    }

    private static boolean matches(NativeGraph.Prepared ready, NativeGraph selected) {
        return ready != null && (ready.generation.equals(selected.generation)
                || ready.generation.startsWith(selected.generation + ":dev:"));
    }

    static synchronized File graphFile(Context context, String library) throws IOException {
        NativeGraph selected = graph(context);
        if (selected == null) return null;
        NativeGraph.Prepared ready = preparedGraphs.get(library);
        if (!matches(ready, selected)) throw new IOException("Native graph was not prepared for this build");
        return ready.engine.getCanonicalFile();
    }

    static synchronized boolean developmentGraph(String library) {
        NativeGraph.Prepared ready = preparedGraphs.get(library);
        return ready != null && ready.development;
    }

    static synchronized void pinPrepared(Context context, String library, File engine) throws IOException {
        NativeGraph selected = graph(context);
        if (selected == null) return;
        NativeGraph.Prepared ready = preparedGraphs.get(library);
        if (!matches(ready, selected) || !ready.engine.getName().equals(graphRoot(context, selected, library))
                || !ready.engine.getCanonicalFile().equals(engine.getCanonicalFile()))
            throw new IOException("Native graph path changed before load");
        if (loadedGeneration != null && !loadedGeneration.equals(ready.generation))
            throw new IOException("Native graph changed; start a fresh game process");
        loadedGeneration = ready.generation;
    }

    private static synchronized File prepareGraph(Context context, String library, NativeGraph selected) throws IOException {
        holdGuestImages();
        String root = graphRoot(context, selected, library);
        File override = developmentLibrary(context, root, "libsimscs.so".equals(selected.roots.get("castaway")));
        java.util.List<NativeGraph.Module> closure = selected.closure(root);
        long total = 0;
        for (NativeGraph.Module module : closure) total = Math.addExact(total, module.bytes);
        final long graphTotal = total;
        NativeGraph.Prepared ready = selected.prepare(context.getFilesDir(), root, override, new NativeGraph.Backend() {
            long completed;
            @Override public void unpack(NativeGraph.Module module, File destination) throws IOException {
                if (!unpacker) { System.loadLibrary("s2xz"); unpacker = true; }
                unpackedBase = completed;
                unpackedFileSize = module.bytes;
                unpacking = graphTotal;
                long written;
                try {
                    written = nativeUnpack(context.getAssets(), assetDirectory() + module.name + ".xz",
                            destination.getAbsolutePath(), module.bytes, module.chunk, module.streams);
                } finally { unpacking = 0; unpackedBase = 0; unpackedFileSize = 0; }
                if (written != module.bytes) throw new IOException("unpacking " + module.name + " failed (" + written + " of " + module.bytes + ")");
            }
            @Override public void ready(NativeGraph.Module module) {
                completed += module.bytes;
            }
            @Override public void syncDirectory(File directory) throws IOException {
                java.io.FileDescriptor fd = null;
                try {
                    fd = android.system.Os.open(directory.getAbsolutePath(), android.system.OsConstants.O_RDONLY, 0);
                    android.system.Os.fsync(fd);
                } catch (android.system.ErrnoException error) { throw new IOException("Cannot sync native generation", error); }
                finally { if (fd != null) try { android.system.Os.close(fd); } catch (android.system.ErrnoException ignored) { } }
            }
        });
        preparedGraphs.put(library, ready);
        return ready.engine;
    }
    /** The size of the library being unpacked now, 0 when none is. */
    private static volatile long unpacking;
    private static volatile long unpackedBase, unpackedFileSize;

    private NativeLibrary() { }

    /** How far the unpacking has come: {done, total} bytes, or null when nothing is unpacked. */
    static long[] progress() {
        long total = unpacking;
        return total > 0 && unpacker ? new long[] {Math.min(total, unpackedBase + Math.min(unpackedFileSize > 0 ? unpackedFileSize : total, nativeUnpacked())), total} : null;
    }

    /** Whether lib<library>.so must be unpacked before it can load: the first start of a build. */
    static boolean needsUnpack(Context context, String library) {
        try {
            holdGraphImages(context);
            library = compatibleLibrary(context, library);
            NativeGraph selected = graph(context);
            if (selected != null) {
                // Full warm SHA checks also run on the preparation worker, never the UI thread.
                String root = graphRoot(context, selected, library);
                synchronized (NativeLibrary.class) {
                    NativeGraph.Prepared ready = preparedGraphs.get(library);
                    return !matches(ready, selected) || !ready.engine.getName().equals(root);
                }
            }
        } catch (IOException invalid) { return true; }
        String file = "lib" + library + ".so";
        if (developmentLibrary(context, file) != null) return false;
        String[] entry = entry(context.getAssets(), file);
        if (entry == null) return false;
        File dir = new File(context.getFilesDir(), "native");
        return new File(dir, file).length() != Long.parseLong(entry[1])
            || !entry[2].equals(read(new File(dir, file + ".sha256")).trim());
    }

    /** Overrides from before an APK update must never silently replace its packed engine. */
    private static synchronized File developmentLibrary(Context context, String name) {
        return developmentLibrary(context, name, false);
    }

    private static synchronized File developmentLibrary(Context context, String name, boolean requireFresh) {
        File dev = new File(context.getFilesDir(), name);
        if (!dev.isFile()) return null;
        boolean debug = (context.getApplicationInfo().flags & android.content.pm.ApplicationInfo.FLAG_DEBUGGABLE) != 0;
        try {
            long updated = context.getPackageManager().getPackageInfo(context.getPackageName(), 0).lastUpdateTime;
            if (debug && !requireFresh || dev.lastModified() > updated) return dev;
        } catch (android.content.pm.PackageManager.NameNotFoundException e) {
            if (debug && !requireFresh) return dev;
        }
        File stale = new File(dev.getPath() + ".stale");
        boolean renamed = dev.renameTo(stale);
        android.util.Log.i("Sims2", "native: stale development engine " + dev.getName()
            + (renamed ? " renamed to " + stale.getName() : " ignored (rename failed)"));
        return null;
    }

    private static String assetDirectory() {
        return Process.is64Bit() ? "native/" : "native/armeabi-v7a/";
    }

    /** libs2xz.so's constructor holds the PE image VAs. A 32-bit process must do that before
     *  prepare maps the unpacked library and before System.load places libsims2.so. */
    private static void holdGuestImages() {
        if (Process.is64Bit() || unpacker) return;
        System.loadLibrary("s2xz");
        unpacker = true;
    }

    private static void holdGraphImages(Context context) throws IOException {
        if (Process.is64Bit()) return;
        try (java.io.InputStream required = context.getAssets().open(assetDirectory() + "graph.required")) {
            // Read only the selection token before the hold; hashing may map a native crypto provider.
            if ("CastawayActivity".equals(context.getClass().getSimpleName())) {
                try (java.io.InputStream in = context.getAssets().open(assetDirectory() + "graph.properties")) {
                    String selection = "\n" + new String(readAll(in), java.nio.charset.StandardCharsets.US_ASCII);
                    if (selection.contains("\nroot.castaway=libsimscs.so\n")) {
                        try { android.system.Os.setenv("PORT_NATIVE_CASTAWAY_SPLIT", "1", true); }
                        catch (android.system.ErrnoException error) { throw new IOException("Cannot select Castaway image holds", error); }
                    }
                }
            }
            try { holdGuestImages(); }
            catch (LinkageError error) { throw new IOException("Native graph unpacker is unavailable", error); }
        } catch (java.io.FileNotFoundException legacy) { }
    }

    /** Loads lib<library>.so, unpacking it first if this build's copy is not in the files yet. */
    static void load(Context context, String library) throws IOException {
        holdGraphImages(context);
        library = compatibleLibrary(context, library);
        holdGuestImages();
        NativeGraph selected = graph(context);
        File file = null;
        if (selected != null) synchronized (NativeLibrary.class) {
            NativeGraph.Prepared ready = preparedGraphs.get(library);
            if (matches(ready, selected) && ready.engine.getName().equals(graphRoot(context, selected, library))) file = ready.engine;
        }
        if (file == null) file = prepare(context, library);
        if (file == null) {
            System.loadLibrary(library);
            return;
        }
        if (!file.setReadOnly()) throw new IOException("cannot protect " + file);
        pinPrepared(context, library, file);
        System.load(file.getAbsolutePath());
    }

    /** The file System.load will open, or null when the library is in the APK's lib folder. */
    static File prepare(Context context, String library) throws IOException {
        holdGraphImages(context);
        library = compatibleLibrary(context, library);
        NativeGraph selected = graph(context);
        if (selected != null) return prepareGraph(context, library, selected);
        // LS NativeActivity bypasses load(): reserve exact selected image VAs even on warm loads.
        if ("simsls".equals(library)) holdGuestImages();
        String file = "lib" + library + ".so";
        File dev = developmentLibrary(context, file);
        if (dev != null) return dev;
        String[] entry = entry(context.getAssets(), file);
        if (entry == null) return null;
        long size = Long.parseLong(entry[1]);
        File dir = new File(context.getFilesDir(), "native");
        File target = new File(dir, file), stamp = new File(dir, file + ".sha256");
        /* The stamp is written after the library is whole: it names the build's library. */
        if (target.length() != size || !entry[2].equals(read(stamp).trim())) {
            if (!dir.isDirectory() && !dir.mkdirs()) throw new IOException("cannot make " + dir);
            if (stamp.exists() && !stamp.delete()) throw new IOException("cannot remove " + stamp);
            File part = new File(dir, file + ".part");
            if (part.exists() && !part.delete()) throw new IOException("cannot remove " + part);
            if (!unpacker) {
                System.loadLibrary("s2xz");
                unpacker = true;
            }
            String[] packed = entry[4].split(",");
            int[] sizes = new int[packed.length];
            for (int i = 0; i < sizes.length; ++i) sizes[i] = Integer.parseInt(packed[i]);
            long started = android.os.SystemClock.elapsedRealtime(), written;
            unpacking = size;
            try {
                written = nativeUnpack(context.getAssets(), assetDirectory() + file + ".xz", part.getAbsolutePath(), size,
                    Integer.parseInt(entry[3]), sizes);
            } finally {
                unpacking = 0;
            }
            if (written != size) {
                part.delete();
                throw new IOException("unpacking " + file + " failed (" + written + " of " + size + ")");
            }
            /* A read-only copy from an earlier build: setReadOnly keeps it from being written, not removed. */
            if (target.exists() && !target.delete() || !part.renameTo(target))
                throw new IOException("cannot replace " + target);
            try (java.io.FileOutputStream out = new java.io.FileOutputStream(stamp)) {
                out.write((entry[2] + "\n").getBytes(java.nio.charset.StandardCharsets.US_ASCII));
                out.getFD().sync();
            }
            android.util.Log.i("Sims2", "native: " + file + " unpacked (" + size + " bytes) in "
                + (android.os.SystemClock.elapsedRealtime() - started) + " ms");
        }
        return target;
    }

    /** The library's line of assets/native/index.txt: {name, size, sha256, chunk, packed sizes}, or null. */
    private static String[] entry(AssetManager assets, String file) {
        try (java.io.InputStream in = assets.open(assetDirectory() + "index.txt")) {
            String text = new String(readAll(in), java.nio.charset.StandardCharsets.US_ASCII);
            for (String line : text.split("\n")) {
                String[] fields = line.trim().split(" ");
                if (fields.length == 5 && fields[0].equals(file)) return fields;
            }
        } catch (IOException e) {
            /* No index: the library is in the APK's lib folder. */
        }
        return null;
    }

    private static String read(File file) {
        try (java.io.InputStream in = new java.io.FileInputStream(file)) {
            return new String(readAll(in), java.nio.charset.StandardCharsets.US_ASCII);
        } catch (IOException e) {
            return "";
        }
    }

    private static byte[] readAll(java.io.InputStream in) throws IOException {
        java.io.ByteArrayOutputStream out = new java.io.ByteArrayOutputStream();
        byte[] buffer = new byte[4096];
        for (int n; (n = in.read(buffer)) > 0; ) out.write(buffer, 0, n);
        return out.toByteArray();
    }
}
