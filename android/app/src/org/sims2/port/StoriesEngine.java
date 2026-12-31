package org.sims2.port;

import android.content.Context;
import android.os.Environment;
import java.io.File;
import java.io.FileInputStream;
import java.io.IOException;
import java.io.InterruptedIOException;
import java.io.InputStream;
import java.nio.file.Files;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.Properties;
import org.sims2.port.launcher.Launch;
import org.sims2.port.launcher.NeighborhoodBackup;
import org.sims2.port.launcher.SaveImport;

/** APK-bound receipts and worker preparation; graph development roots retain packaged dependencies. */
final class StoriesEngine {
    static final class Receipt {
        final String edition, abi, library, sha256, nativeGraph;
        final long bytes;
        final boolean bootstrap, arm32Ready;
        Receipt(Properties values) throws IOException {
            edition = values.getProperty("edition", ""); abi = values.getProperty("abi", "");
            library = values.getProperty("library", ""); sha256 = values.getProperty("sha256", "");
            nativeGraph = values.getProperty("nativeGraph", "");
            try { bytes = Long.parseLong(values.getProperty("bytes", "0")); }
            catch (NumberFormatException error) { throw new IOException("Invalid packed engine size", error); }
            bootstrap = "1".equals(values.getProperty("bootstrap"));
            arm32Ready = "1".equals(values.getProperty("arm32Ready"));
            if (!"2".equals(values.getProperty("format")) || bytes <= 0 || !sha256.matches("[a-f0-9]{64}"))
                throw new IOException("Invalid packed Stories engine receipt");
        }
    }

    static String abi() { return android.os.Process.is64Bit() ? "arm64" : "arm32"; }
    static Receipt receipt(Context context, GamePreferences.Edition edition) throws IOException {
        Properties values = new Properties();
        try (InputStream input = context.getAssets().open("stories/" + edition.id + "/" + abi() + ".properties")) {
            values.load(input);
        } catch (IOException error) { throw new IOException("This build has no " + abi() + " engine for " + edition.product + ".", error); }
        Receipt receipt = new Receipt(values);
        if (!edition.id.equals(receipt.edition) || !abi().equals(receipt.abi)
                || !("lib" + edition.library + ".so").equals(receipt.library)) throw new IOException("Stories engine identity mismatch");
        String prefix = android.os.Process.is64Bit() ? "native/" : "native/armeabi-v7a/";
        boolean found = false;
        try (java.io.BufferedReader reader = new java.io.BufferedReader(new java.io.InputStreamReader(
                context.getAssets().open(prefix + "index.txt"), java.nio.charset.StandardCharsets.US_ASCII))) {
            String line;
            while ((line = reader.readLine()) != null) {
                String[] row = line.trim().split(" +");
                if (row.length != 5 || !receipt.library.equals(row[0])) continue;
                if (!Long.toString(receipt.bytes).equals(row[1]) || !receipt.sha256.equals(row[2]))
                    throw new IOException("Stories engine index does not match its receipt");
                if (found) throw new IOException("Duplicate Stories engine index row");
                found = true;
            }
        }
        if (!found) throw new IOException("Stories engine is not packed for this ABI");
        NativeLibrary.checkGraphReceipt(context, edition.id, receipt.library, receipt.sha256, receipt.bytes, receipt.nativeGraph);
        if (!receipt.bootstrap) throw new IOException("This development engine needs the Stories launcher bootstrap adapter.");
        if (!android.os.Process.is64Bit() && !receipt.arm32Ready)
            throw new IOException("This edition's ARMv7 engine awaits verified guest image holds.");
        return receipt;
    }

    static File packedFile(Context context, Receipt receipt) throws IOException {
        File graph = NativeLibrary.graphFile(context, receipt.library.substring(3, receipt.library.length() - 3));
        if (graph != null) return graph;
        File directory = new File(context.getFilesDir().getCanonicalFile(), "native");
        File result = new File(directory, receipt.library);
        if (Files.isSymbolicLink(directory.toPath()) || Files.isSymbolicLink(result.toPath())
                || !result.getCanonicalFile().equals(result.getAbsoluteFile())) throw new IOException("Redirected Stories engine cache");
        return result;
    }

    static String sha256(File file) throws IOException {
        try {
            MessageDigest digest = MessageDigest.getInstance("SHA-256");
            try (InputStream input = new FileInputStream(file)) {
                byte[] buffer = new byte[1 << 20]; int count;
                while ((count = input.read(buffer)) != -1) digest.update(buffer, 0, count);
            }
            StringBuilder result = new StringBuilder();
            for (byte value : digest.digest()) result.append(String.format(java.util.Locale.ROOT, "%02x", value & 255));
            return result.toString();
        } catch (NoSuchAlgorithmException error) { throw new AssertionError(error); }
    }

    static final class Prepared {
        final GamePreferences.Edition edition;
        final Receipt receipt;
        final File engine, game, profile, runtime;
        final String language;
        final NeighborhoodBackup backup;
        private NeighborhoodBackup.Guard guard;
        /** The session marker's state before this preparation's beginSession: what abandon restores. */
        private final String sessionPrevious;
        Prepared(GamePreferences.Edition edition, Receipt receipt, File engine, File game, File profile, File runtime, String language,
                NeighborhoodBackup backup,NeighborhoodBackup.Guard guard,String sessionPrevious) {
            this.edition = edition; this.receipt = receipt; this.engine = engine; this.game = game;
            this.profile = profile; this.runtime = runtime; this.language = language;
            this.backup=backup;this.guard=guard;this.sessionPrevious=sessionPrevious;
        }
        static final java.util.concurrent.ExecutorService IO = java.util.concurrent.Executors.newSingleThreadExecutor(job -> {
            Thread thread = new Thread(job,"stories-prepare-io");
            thread.setDaemon(true);
            return thread;
        });
        private synchronized NeighborhoodBackup.Guard detach() {
            NeighborhoodBackup.Guard lease=guard;
            guard=null;
            return lease;
        }
        void close(boolean clean) {
            NeighborhoodBackup.Guard guard=detach();
            if(guard==null)return;
            try { if(clean)backup.finishSession(); }
            catch(IOException | RuntimeException error){android.util.Log.w("Sims2","Cannot mark Stories session clean",error);}
            finally {
                try { guard.close(); }catch(IOException error){android.util.Log.w("Sims2","Stories neighborhood lock",error);}
            }
        }
        /** The engine never took over this session (an early Back, a failed handoff): put the
         *  session marker back exactly as the last real session left it, so the cancel does not
         *  cost the next start its backup and a genuinely unclean session stays guarded (F5). */
        void abandon() {
            NeighborhoodBackup.Guard lease=detach();
            if(lease!=null)IO.execute(()->restore(lease));
        }
        void abandonOnWorker() {
            NeighborhoodBackup.Guard lease=detach();
            if(lease!=null)restore(lease);
        }
        private void restore(NeighborhoodBackup.Guard lease) {
            try { backup.abandonSession(sessionPrevious); }
            catch(IOException | RuntimeException error){android.util.Log.w("Sims2","Cannot restore Stories session marker",error);}
            finally {
                try { lease.close(); }catch(IOException error){android.util.Log.w("Sims2","Stories neighborhood lock",error);}
            }
        }
    }

    /** Called only by the entry worker, before a NativeActivity exists. */
    static Prepared prepare(Context context, Launch launch, GamePreferences.Edition edition, String requested,
            java.util.function.IntConsumer backupPercent) throws Exception {
        GamePreferences.verifyStartup(context, launch);
        GamePreferences.prepareControls(context);
        Receipt receipt = receipt(context, edition);
        File base = new File(Environment.getExternalStorageDirectory(), "Sims2");
        File profile = edition.profile(base, requested);
        if (Files.isSymbolicLink(profile.toPath()) || !base.getCanonicalFile().equals(profile.getCanonicalFile().getParentFile()))
            throw new IOException("Redirected Stories profile");
        File game = launch.folder("game");
        if (game == null) throw new IOException("Game data is unavailable.");
        if (launch.archiveProblem() != null) throw new IOException(launch.archiveProblem());
        // Selection is established before libs2xz's ARMv7 constructor runs, including warm loads.
        android.system.Os.setenv("PORT_DISTRIBUTION", edition.id, true);
        if (!android.os.Process.is64Bit()) System.loadLibrary("s2xz");
        File engine = NativeLibrary.prepare(context, edition.library);
        File expected = packedFile(context, receipt);
        if (engine == null || !expected.equals(engine.getCanonicalFile()))
            throw new IOException("Stories requires its packed engine; development overrides are not used.");
        engine = expected;
        if (!NativeLibrary.developmentGraph(edition.library) && (engine.length() != receipt.bytes || !receipt.sha256.equals(sha256(engine))))
            throw new IOException("Stories engine does not match the packed SHA-256.");
        if (!engine.setReadOnly()) throw new IOException("Cannot protect Stories engine.");
        File runtime = GameAssets.prepare(context.getAssets(), context.getFilesDir());
        File image = new File(runtime, edition.runtimePrefix + "/TSBin/" + edition.executable);
        if (!image.isFile() || image.length() == 0) throw new IOException("Missing Stories runtime image.");
        NeighborhoodBackup.Guard guard = NeighborhoodBackup.tryLock(context.getFilesDir());
        boolean transferred=false;
        try {
            if (guard == null) throw new IOException("Neighborhood operation in progress");
            SaveImport.recover(profile);
            if (!profile.isDirectory() && !profile.mkdirs()) throw new IOException("Cannot create Stories profile.");
            NeighborhoodBackup backup=new NeighborhoodBackup(profile,edition.id);
            backup.recoverRestore();
            if(GamePreferences.backUpNeighborhoods(launch.option(GamePreferences.NEIGHBORHOOD_BACKUPS))){
                String held=backup.holdReason(backup.hasLoadFailure(context.getFilesDir()));
                if(held==null){
                    try {
                        NeighborhoodBackup.Progress progress=new NeighborhoodBackup.Progress();
                        NeighborhoodBackup.Status status=backup.mirror(30_000,progress,()->backupPercent.accept(
                                progress.planned==0?100:(int)(100.0*progress.copied/progress.planned)));
                        SessionLog.append(new File(profile,SessionLog.LOG),"Neighborhood backup "+status+": "+progress.copied+" bytes");
                    }catch(InterruptedIOException partial){
                        SessionLog.append(new File(profile,SessionLog.LOG),"Neighborhood backup partial: resumes next start");
                    }catch(IOException | SecurityException error){
                        SessionLog.append(new File(profile,SessionLog.LOG),"Neighborhood backup skipped: "+error);
                    }finally {
                        // The progress overlay must not say "Backing up 100%" through the pack
                        // install and the rest of the wait: the backup step is over (F6).
                        backupPercent.accept(-1);
                    }
                }else SessionLog.append(new File(profile,SessionLog.LOG),"Neighborhood backup held: "+held);
                Launch.backupNotice(context, backup);
            }
            Sims2PackInstaller.installPending(profile,new File(profile,SessionLog.LOG));
            if(Thread.currentThread().isInterrupted())throw new java.io.InterruptedIOException("Stories preparation cancelled");
            String language = launch.option(edition.languageOption);
            String sessionPrevious = backup.beginSession();
            Prepared prepared = new Prepared(edition, receipt, engine, game, profile, runtime, language == null ? "system" : language,backup,guard,sessionPrevious);
            transferred=true;
            return prepared;
        }finally {
            if(!transferred&&guard!=null)guard.close();
        }
    }

}
