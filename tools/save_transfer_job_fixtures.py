"""Host-side Java templates for tests of the actual launcher job bodies."""

IMPORT_JOB = r"""package port.launcher;

import java.io.File;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;

/** Host harness for the actual SaveChoice and SaveJob class bodies from LauncherActivity. */
public class CheckSaveTransferJob {
    private final File filesDir;
    private boolean gameAlive;
    CheckSaveTransferJob(File filesDir) { this.filesDir = filesDir; }
    File getFilesDir() { return filesDir; }
    boolean gameProcessAlive() { return gameAlive; }
    static void closeQuietly(Zip zip) { if (zip != null) zip.closed = true; }

    static final class Zip { boolean closed; }
    static final class Failure extends IOException {
        static final int CHANGED = 13, CANCELLED = 11;
        final int code;
        Failure(int code, String detail) { super(detail); this.code = code; }
    }
    static final class Texts {
        static final int SPACE = 1, JOB_UNPACK = 2, GAME_RUNNING = 3;
        static String t(CheckSaveTransferJob context, int id) { return Integer.toString(id); }
    }
    static final class Work {
        abstract static class Job {
            long total, itemsTotal, done, itemsDone; String file = ""; boolean cancelled;
            Job(int section, String title, File target) { }
            void check() throws Failure { if (cancelled) throw new Failure(Failure.CANCELLED, "cancelled"); }
            abstract void work() throws IOException;
        }
    }
    static final class NeighborhoodBackup {
        static boolean available = true;
        static int released;
        static final class Guard implements AutoCloseable {
            public void close() { released++; }
        }
        static Guard tryLock(File files) { return available ? new Guard() : null; }
    }
    static final class SaveImport {
        static final class Plan {
            final String edition; long bytes = 10; List<String> entries = Arrays.asList("a", "b");
            Plan(String edition) { this.edition = edition; }
        }
        interface Progress { void copied(String path, long bytes) throws IOException; }
        static final List<String> calls = new ArrayList<>();
        static String fail;
        static Runnable after;
        static void apply(Zip zip, Plan plan, File target, File backup, Progress progress) throws IOException {
            calls.add(plan.edition + ":" + target.getName() + ":" + backup.getName());
            progress.copied(plan.edition, 10);
            if (plan.edition.equals(fail)) throw new IOException("fixture failure " + plan.edition);
            if (after != null) after.run();
        }
    }

    /* ACTUAL_CLASSES */

    static SaveChoice choice(Path root, String edition, boolean replacement) {
        File target = root.resolve(edition).toFile();
        File backup = root.resolve(edition + ".before-import-20261219-123456").toFile();
        return new SaveChoice(new SaveImport.Plan(edition), target, backup, replacement);
    }
    public static void main(String[] args) throws Exception {
        Path root = java.nio.file.Paths.get(args[0]); Files.createDirectories(root);
        CheckSaveTransferJob activity = new CheckSaveTransferJob(root.toFile());
        SaveChoice first = choice(root, "legacy", false), skipped = choice(root, "castaway", false), last = choice(root, "petstories", false);
        List<SaveChoice> selected = SaveChoices.selected(Arrays.asList(first, skipped, last), new boolean[] {true, false, true});
        Zip zip = new Zip(); SaveJob job = activity.new SaveJob(zip, selected); job.work();
        assert SaveImport.calls.equals(Arrays.asList("legacy:legacy:legacy.before-import-20261219-123456", "petstories:petstories:petstories.before-import-20261219-123456")) : SaveImport.calls;
        assert job.completed.equals(Arrays.asList("legacy", "petstories")) && job.failedEdition == null && job.done == 20 && job.itemsDone == 4 && zip.closed;
        SaveImport.calls.clear(); SaveImport.fail = "petstories"; zip = new Zip(); job = activity.new SaveJob(zip, selected);
        try { job.work(); throw new AssertionError("missing failure"); } catch (IOException expected) { }
        assert job.completed.equals(Arrays.asList("legacy")) && job.failedEdition.equals("petstories") && zip.closed;
        SaveImport.fail = null; SaveImport.calls.clear();
        Files.createDirectories(last.target.toPath()); Files.write(last.target.toPath().resolve("new-save"), new byte[] {1});
        zip = new Zip(); job = activity.new SaveJob(zip, selected);
        try { job.work(); throw new AssertionError("unconfirmed replacement"); }
        catch (Failure expected) { assert expected.code == Failure.CHANGED; }
        assert job.completed.equals(Arrays.asList("legacy")) && job.failedEdition.equals("petstories") && SaveImport.calls.size() == 1 && zip.closed;
        SaveImport.calls.clear(); NeighborhoodBackup.available = false; zip = new Zip(); job = activity.new SaveJob(zip, selected);
        try { job.work(); throw new AssertionError("guard not held"); } catch (IOException expected) { }
        assert SaveImport.calls.isEmpty() && zip.closed;
        NeighborhoodBackup.available = true; activity.gameAlive = true; zip = new Zip(); job = activity.new SaveJob(zip, selected);
        try { job.work(); throw new AssertionError("game alive"); } catch (IOException expected) { }
        assert SaveImport.calls.isEmpty() && zip.closed && NeighborhoodBackup.released >= 4;
        System.out.println("PASS actual save job selection/order, partial failure, changed target and game guard");
    }
}
"""

EXPORT_JOB = r"""package port.launcher;

import java.io.File;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;
import java.util.TimeZone;

/** Host harness for the actual SaveExportJob class body from LauncherActivity. */
public class CheckSaveExportJob {
    final File filesDir, downloads;
    boolean gameAlive;
    CheckSaveExportJob(File root) { filesDir = root; downloads = new File(root, "Download"); }
    File getFilesDir() { return filesDir; }
    File downloadsFolder() { return downloads; }
    Object getApplicationContext() { return this; }
    boolean gameProcessAlive() { return gameAlive; }
    static final class Failure extends IOException {
        Failure(String message) { super(message); }
    }
    static final class Texts {
        static final int SPACE=1, SAVE_EXPORT=2, GAME_RUNNING=3;
        static String t(CheckSaveExportJob context, int id) { return Integer.toString(id); }
    }
    static final class Work {
        abstract static class Job {
            long done, total; String file=""; boolean cancelled;
            Job(int section, String title, File target) { }
            void check() throws IOException { if (cancelled) throw new Failure("cancelled"); }
            abstract void work() throws IOException;
        }
    }
    static final class NeighborhoodBackup {
        static boolean available=true; static int released;
        static final class Guard implements AutoCloseable { public void close() { released++; } }
        static Guard tryLock(File file) { return available ? new Guard() : null; }
    }
    static final class SaveExport {
        static final class Source { final String edition; Source(String edition) { this.edition=edition; } }
        interface Progress { void update(String path, long written, long total) throws IOException; }
        static List<String> calls = new ArrayList<>(); static long available;
        static File export(List<Source> sources, File downloads, long now, TimeZone zone, long free, Progress progress) throws IOException {
            available=free; calls.clear(); for(Source source:sources) calls.add(source.edition);
            progress.update("userdata/file", 10, 20); progress.update("userdata/file", 20, 20);
            return new File(downloads,"sims2-saves-fixture.zip");
        }
    }
    /* ACTUAL_CLASS */
    public static void main(String[] args) throws Exception {
        Path root=java.nio.file.Paths.get(args[0]); Files.createDirectories(root.resolve("Download"));
        CheckSaveExportJob activity=new CheckSaveExportJob(root.toFile());
        List<SaveExport.Source> all=Arrays.asList(new SaveExport.Source("legacy"),new SaveExport.Source("castaway"),new SaveExport.Source("petstories"));
        List<SaveExport.Source> selected=SaveChoices.selected(all,new boolean[]{true,false,true});
        SaveExportJob job=activity.new SaveExportJob(selected); job.work();
        assert SaveExport.calls.equals(Arrays.asList("legacy","petstories")) && SaveExport.available>0;
        assert job.done==20 && job.total==20 && job.file.equals("userdata/file");
        assert job.exported.getAbsolutePath().endsWith("sims2-saves-fixture.zip") && android.media.MediaScannerConnection.scans==1;
        SaveExport.calls.clear(); NeighborhoodBackup.available=false; job=activity.new SaveExportJob(selected);
        try { job.work(); throw new AssertionError("guard not held"); } catch(IOException expected) { }
        assert SaveExport.calls.isEmpty();
        NeighborhoodBackup.available=true; activity.gameAlive=true; job=activity.new SaveExportJob(selected);
        try { job.work(); throw new AssertionError("game alive"); } catch(IOException expected) { }
        assert SaveExport.calls.isEmpty(); activity.gameAlive=false;
        job=activity.new SaveExportJob(selected); job.cancelled=true;
        try { job.work(); throw new AssertionError("cancel ignored"); } catch(Failure expected) { }
        assert job.exported==null && android.media.MediaScannerConnection.scans==1;
        android.media.MediaScannerConnection.fail=true; job=activity.new SaveExportJob(selected); job.work();
        assert job.exported!=null && NeighborhoodBackup.released>=4;
        System.out.println("PASS actual export job selection, progress, cancellation, media scan and game guard");
    }
}
"""
