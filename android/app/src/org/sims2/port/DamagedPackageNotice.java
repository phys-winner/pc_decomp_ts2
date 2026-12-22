package org.sims2.port;

import java.io.File;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.StandardCopyOption;
import java.security.MessageDigest;
import java.util.Arrays;
import java.util.Locale;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/** Report I/O and hashing stay off the UI/render/guest threads. No package is opened. */
final class DamagedPackageNotice {
    private final File profile;
    private final long launchedAt = System.currentTimeMillis();
    private final ExecutorService worker = Executors.newSingleThreadExecutor(r -> {
        Thread t = new Thread(r, "Damaged packages"); t.setDaemon(true); return t;
    });
    private volatile Notice pending;
    private volatile boolean busy;
    private volatile String acknowledged="";
    private final java.util.function.LongSupplier clock;
    private volatile long gameStartedAt=-1, nextPoll;
    private volatile long pollDelay=5000;
    private long reportMtime=-1, reportSize=-1;
    private Notice cached;
    private String previous, shown;

    static final class Notice {
        final String hash, names;
        final int count;
        Notice(String hash, String names, int count) { this.hash=hash; this.names=names; this.count=count; }
        String message(boolean russian, String profileName) {
            String path="Sims2/"+profileName+"/damaged-packages.txt";
            return (russian
                ? "Пропущено повреждённых файлов .package: "+count+". В них нет данных (нет заголовка DBPF) — обычно файл скачался не полностью. Скачайте эти файлы заново. Список: "+path
                : "Skipped "+count+" damaged .package files: they contain no data (no DBPF header), usually because the download did not finish. Download them again. List: "+path)
                +"\n\n"+names;
        }
    }

    DamagedPackageNotice(File profile) { this(profile, () -> System.nanoTime()/1_000_000L); }
    DamagedPackageNotice(File profile, java.util.function.LongSupplier clock) {
        this.profile=profile; this.clock=clock;
    }
    private long pollInterval() {
        return gameStartedAt<0 || clock.getAsLong()-gameStartedAt<180000 ? 5000 : 60000;
    }

    Notice poll() {
        long now=clock.getAsLong();
        if (gameStartedAt<0) gameStartedAt=now;
        if (!busy && now>=nextPoll) {
            busy=true;
            worker.execute(() -> {
                try { refresh(); }
                finally { nextPoll=clock.getAsLong()+pollDelay; busy=false; }
            });
        }
        Notice available=pending;
        return available!=null && !available.hash.equals(acknowledged) ? available : null;
    }

    private void refresh() {
        pollDelay=pollInterval();
        try {
            File report=new File(profile,"damaged-packages.txt");
            // Inspect metadata before reading/hashing; unchanged reports reuse cached text.
            long modified=report.lastModified(), size=report.length();
            if (modified<launchedAt || size==0 || size>1024*1024) {
                pending=null; cached=null; previous=null; reportMtime=-1; reportSize=-1;
                return;
            }
            if (modified!=reportMtime || size!=reportSize) {
                pending=null; previous=null;
                Notice fresh=read(report);
                if (fresh==null || modified!=report.lastModified() || size!=report.length()) return;
                cached=fresh; reportMtime=modified; reportSize=size;
            }
            Notice notice=cached;
            if (notice==null) return;
            if (shown==null) {
                File marker=new File(profile,"damaged-packages.shown");
                shown=marker.isFile() && marker.length()<128
                    ? new String(Files.readAllBytes(marker.toPath()),StandardCharsets.UTF_8).trim() : "";
            }
            // Require two identical observations so startup findings settle before showing.
            if (notice.hash.equals(previous) && !notice.hash.equals(shown)) pending=notice;
            // Confirm a new set promptly, including one first detected after the early window.
            if (!notice.hash.equals(previous) && !notice.hash.equals(shown) && !notice.hash.equals(acknowledged))
                pollDelay=5000;
            previous=notice.hash;
        } catch (IOException | RuntimeException ignored) { /* Retry a transient storage failure. */ }
    }

    static Notice read(File report) throws IOException {
        String[] lines=new String(Files.readAllBytes(report.toPath()),StandardCharsets.UTF_8).split("\n");
        if (lines.length==0 || lines.length>200) return null;
        Arrays.sort(lines);
        StringBuilder names=new StringBuilder();
        for (int i=0;i<lines.length;i++) {
            int tab=lines[i].lastIndexOf('\t');
            if (tab<=0) return null;
            try { if (Long.parseLong(lines[i].substring(tab+1))<0) return null; }
            catch (NumberFormatException invalid) { return null; }
            if (i<5) { if (i>0) names.append('\n'); names.append(lines[i],0,tab); }
        }
        try {
            byte[] digest=MessageDigest.getInstance("SHA-256").digest(String.join("\n",lines).getBytes(StandardCharsets.UTF_8));
            StringBuilder hash=new StringBuilder();
            for(byte b:digest) hash.append(String.format(Locale.ROOT,"%02x",b&255));
            return new Notice(hash.toString(),names.toString(),lines.length);
        } catch (java.security.NoSuchAlgorithmException impossible) { throw new AssertionError(impossible); }
    }

    void markShown(Notice notice) {
        acknowledged=notice.hash;
        pollDelay=pollInterval();
        pending=null;
        worker.execute(() -> {
            shown=notice.hash;
            try {
                File temporary=new File(profile,"damaged-packages.shown.tmp");
                Files.write(temporary.toPath(),notice.hash.getBytes(StandardCharsets.UTF_8));
                Files.move(temporary.toPath(),new File(profile,"damaged-packages.shown").toPath(),
                    StandardCopyOption.REPLACE_EXISTING);
            } catch (IOException | RuntimeException ignored) { /* In-memory acknowledgement still prevents repeats. */ }
        });
    }

    void close() { worker.shutdown(); }
}
