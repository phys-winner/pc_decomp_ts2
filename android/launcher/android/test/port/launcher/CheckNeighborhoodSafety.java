package port.launcher;

import java.io.*;
import java.nio.file.*;
import java.nio.file.attribute.FileTime;
import java.util.*;

/** Fail at every persistence boundary, with no exception cleanup (simulated process death). */
public final class CheckNeighborhoodSafety {
    static final class Killed extends Error { }
    static class Backup extends NeighborhoodBackup {
        int at, stop = -1; boolean full;
        Backup(Path profile) { super(profile.toFile()); }
        @Override void checkpoint(String phase) throws IOException {
            if (++at == stop) { if (full) throw new IOException("No space left on device"); throw new Killed(); }
        }
    }
    static final class Fixture {
        final Path profile, live, backups;
        final Backup backup;
        Fixture() throws Exception {
            profile = Files.createTempDirectory("backup-safety-");
            live = Files.createDirectories(profile.resolve("Documents/EA Games/The Sims 2 Legacy/Neighborhoods"));
            backups = profile.resolve("Backups"); backup = new Backup(profile);
            write(1); finish(); backup.at = 0;
        }
        void write(int seed) throws Exception {
            byte[] data = new byte[600000]; Arrays.fill(data, (byte)seed);
            Files.write(live.resolve("town.package"), data);
            Files.createDirectories(live.resolve("empty"));
        }
        void finish() throws Exception {
            assert backup.mirror(60000, new NeighborhoodBackup.Progress(), () -> {}) == NeighborhoodBackup.Status.COMPLETE;
        }
        void destroy() throws Exception {
            try (java.util.stream.Stream<Path> paths = Files.walk(profile)) {
                for (Path path : (Iterable<Path>)paths.sorted(Comparator.reverseOrder())::iterator) Files.delete(path);
            }
        }
        void readableOld() throws Exception {
            List<NeighborhoodBackup.Manifest> versions = new NeighborhoodBackup(profile.toFile()).generations();
            assert !versions.isEmpty() : "all good backups shadowed at " + backup.stop;
            for (NeighborhoodBackup.Manifest m : versions) if (m.previous || versions.size() == 1) {
                assert m.files == 1 && m.bytes == 600000;
            }
            // Listing is deliberately metadata-only. Actually restore every advertised generation
            // in an isolated clone so a boundary cannot hide corrupt bytes behind valid counts.
            for (NeighborhoodBackup.Manifest version : versions) {
                Path clone=Files.createTempDirectory("backup-safety-verify-");
                try {
                    try(java.util.stream.Stream<Path> paths=Files.walk(profile)) {
                        for(Path src:(Iterable<Path>)paths::iterator) {
                            Path dst=clone.resolve(profile.relativize(src));
                            if(Files.isDirectory(src))Files.createDirectories(dst);
                            else Files.copy(src,dst,StandardCopyOption.COPY_ATTRIBUTES);
                        }
                    }
                    NeighborhoodBackup check=new NeighborhoodBackup(clone.toFile());
                    NeighborhoodBackup.Manifest chosen=null;
                    for(NeighborhoodBackup.Manifest candidate:check.generations())
                        if(candidate.previous==version.previous && candidate.time==version.time)chosen=candidate;
                    assert chosen!=null;check.restore(chosen);
                    Path restored=clone.resolve("Documents/EA Games/The Sims 2 Legacy/Neighborhoods");
                    byte[] bytes=Files.readAllBytes(restored.resolve("town.package"));
                    assert bytes.length==600000 && (bytes[0]==1 || bytes[0]==2);
                    if(version.previous)assert bytes[0]==1;
                    for(byte value:bytes)assert value==bytes[0];
                    assert Files.isDirectory(restored.resolve("empty"));
                } finally {
                    try(java.util.stream.Stream<Path> paths=Files.walk(clone)) {
                        for(Path path:(Iterable<Path>)paths.sorted(Comparator.reverseOrder())::iterator)Files.delete(path);
                    }
                }
            }
        }
    }
    static void mirrorBoundaries(boolean full) throws Exception {
        Fixture baseline = new Fixture(); baseline.write(2); baseline.finish();
        int count = baseline.backup.at; baseline.destroy();
        for (int stop = 1; stop <= count; ++stop) {
            Fixture f = new Fixture();
            try {
                f.write(2); f.backup.stop=stop; f.backup.full=full;
                try { f.finish(); } catch (Killed | IOException expected) { }
                assert Files.readAllBytes(f.live.resolve("town.package"))[0] == 2;
                f.readableOld();
                f.backup.stop=-1; f.finish();
                assert Arrays.equals(Files.readAllBytes(f.live.resolve("town.package")),
                        Files.readAllBytes(f.backups.resolve("Neighborhoods/town.package")));
            } finally { f.destroy(); }
        }
        System.out.println("PASS " + count + " mirror persistence boundaries, " + (full?"ENOSPC":"process death") + ", retry and byte equality");
    }
    static void restoreBoundaries(boolean full) throws Exception {
        Fixture baseline = new Fixture(); baseline.write(3);
        baseline.backup.restore(baseline.backup.complete()); int count=baseline.backup.at; baseline.destroy();
        for(int stop=1;stop<=count;++stop) {
            Fixture f=new Fixture();
            try {
                Path protectedCopy=Files.createDirectories(f.backups.resolve("Neighborhoods.replaced"));
                Files.write(protectedCopy.resolve("older.package"),new byte[]{7});
                f.write(3); f.backup.stop=stop; f.backup.full=full;
                try {f.backup.restore(f.backup.complete());} catch(Killed | IOException expected) { }
                f.backup.stop=-1; f.backup.recoverRestore();
                byte[] live=Files.readAllBytes(f.live.resolve("town.package"));
                assert live[0]==1 || live[0]==3;
                if(live[0]==1) {
                    boolean retained=false;
                    try(java.util.stream.Stream<Path> paths=Files.walk(f.backups)) {
                        for(Path p:(Iterable<Path>)paths::iterator)
                            if(p.getFileName().toString().equals("town.package") && Files.readAllBytes(p)[0]==3)retained=true;
                    }
                    assert retained : "displaced live save lost";
                }
                assert Files.readAllBytes(protectedCopy.resolve("older.package"))[0]==7;
                assert f.backup.complete()!=null;
            } finally { f.destroy(); }
        }
        System.out.println("PASS " + count + " restore boundaries, " + (full?"ENOSPC":"process death") + ", verified publication and all displaced saves retained");
    }
    static void resumeAndDamage() throws Exception {
        for(int scenario=0;scenario<5;++scenario) {
            Fixture f=new Fixture();
            try {
                f.write(2);
                NeighborhoodBackup.Progress first=new NeighborhoodBackup.Progress();
                try {f.backup.mirror(60000,first,()->{if(first.copied>0)Thread.currentThread().interrupt();});}
                catch(InterruptedIOException expected){Thread.interrupted();}
                Path part=f.backups.resolve("Neighborhoods.copy/town.package.tmp");
                if(scenario==0) Files.write(part,new byte[(int)Files.size(part)]); // same length, corrupt bytes
                if(scenario==1) { // rewritten source, identical timestamp and size
                    FileTime time=Files.getLastModifiedTime(f.live.resolve("town.package"));
                    f.write(4);Files.setLastModifiedTime(f.live.resolve("town.package"),time);
                }
                if(scenario==2) Files.write(part.resolveSibling("town.package.tmp.src"),new byte[]{'x','='});
                if(scenario==3) Files.write(part.resolveSibling("town.package.tmp.src"),new byte[]{'x','=', '\\','u','X'});
                f.backup.recoverRestore();
                NeighborhoodBackup.Progress next=new NeighborhoodBackup.Progress();
                f.backup.mirror(60000,next,()->{});
                assert next.copied==(scenario==4?600000-first.copied:600000);
                assert Arrays.equals(Files.readAllBytes(f.live.resolve("town.package")),Files.readAllBytes(f.backups.resolve("Neighborhoods/town.package")));
                if(scenario==4) {
                    FileTime unchangedTime=Files.getLastModifiedTime(f.backups.resolve("Neighborhoods/town.package"));
                    Files.write(f.backups.resolve("Neighborhoods/town.package"),new byte[600000]);
                    Files.setLastModifiedTime(f.backups.resolve("Neighborhoods/town.package"),unchangedTime);
                    assert f.backup.complete()!=null : "listing should be metadata-only";
                    assert f.backup.generations().size()==2;
                    try{f.backup.restore(f.backup.complete());throw new AssertionError("corrupt backup restored silently");}catch(IOException expected){}
                    NeighborhoodBackup.Manifest older=null;for(NeighborhoodBackup.Manifest item:f.backup.generations())if(item.previous)older=item;
                    assert older!=null;f.backup.restore(older);
                    assert Files.readAllBytes(f.live.resolve("town.package"))[0]==1;
                }
            } finally { f.destroy(); }
        }
        System.out.println("PASS corrupt prefix, same-metadata changed source, truncated/malformed sidecar, valid resume, damaged current and older recovery");
    }
    static void damagedReady() throws Exception {
        Fixture f=new Fixture();
        try {
            f.write(3);
            Backup killed=new Backup(f.profile) {
                @Override void checkpoint(String phase) throws IOException {
                    if(phase.startsWith("move:") && phase.endsWith("Neighborhoods")
                            && !Files.exists(f.live) && Files.exists(f.backups.resolve("Neighborhoods.restore-ready"))) throw new Killed();
                }
            };
            try {killed.restore(killed.complete());throw new AssertionError("did not kill restore");}catch(Killed expected) { }
            Files.write(f.backups.resolve("Neighborhoods.restore-ready/town.package"),new byte[600000]);
            killed.recoverRestore();
            assert Files.readAllBytes(f.live.resolve("town.package"))[0]==3 : "damaged ready shadowed good live save";
            assert killed.complete()!=null;
            try(java.util.stream.Stream<Path> paths=Files.list(f.backups)) {
                assert paths.anyMatch(p->p.getFileName().toString().startsWith("Neighborhoods.restore-damaged-"));
            }
        } finally {f.destroy();}
        System.out.println("PASS damaged ready publication rolls back to the exact displaced live save and retains damaged evidence");
    }
    static void failedVerification() throws Exception {
        for(boolean cancelled:new boolean[]{false,true}) {
            Fixture f=new Fixture();
            try {
                f.write(2);
                NeighborhoodBackup unreadable=new NeighborhoodBackup(f.profile.toFile());
                if(cancelled)Thread.currentThread().interrupt();
                else Files.write(f.backups.resolve("Neighborhoods.manifest"),new byte[]{'x','='});
                try {unreadable.mirror(60000,new NeighborhoodBackup.Progress(),()->{});if(cancelled)throw new AssertionError("cancelled backup ran");}
                catch(IOException expected) {Thread.interrupted();}
                assert Files.exists(f.backups.resolve("Neighborhoods.manifest"));
                assert !Files.exists(f.backups.resolve("Neighborhoods.manifest.tmp"));
                if(cancelled)assert Files.readAllBytes(f.backups.resolve("Neighborhoods/town.package"))[0]==1;
                else {
                    assert Files.readAllBytes(f.backups.resolve("Neighborhoods/town.package"))[0]==2;
                    try(java.util.stream.Stream<Path> roots=Files.list(f.profile)) {
                        Path archive=roots.filter(path->path.getFileName().toString().startsWith("Backups.damaged-")).findFirst().get();
                        assert Files.readAllBytes(archive.resolve("Neighborhoods/town.package"))[0]==1;
                    }
                }
                assert f.backup.complete()!=null;
            } finally {Thread.interrupted();f.destroy();}
        }
        System.out.println("PASS invalid metadata is quarantined intact and rebuilt; cancellation keeps the published backup");
    }
    static void changedRestoreSource() throws Exception {
        Fixture f=new Fixture();
        try {
            f.write(3);
            NeighborhoodBackup changing=new NeighborhoodBackup(f.profile.toFile()) {
                @Override long usableSpace(Path path) {
                    try { // Corruption after admission, before the first copy must never publish.
                        Path archive=f.backups.resolve("Neighborhoods/town.package");
                        FileTime time=Files.getLastModifiedTime(archive);
                        Files.write(archive,new byte[600000]);Files.setLastModifiedTime(archive,time);
                    }catch(IOException error){throw new AssertionError(error);}
                    return Long.MAX_VALUE;
                }
            };
            try {changing.restore(changing.complete());throw new AssertionError("changed archive published");}
            catch(IOException expected) { }
            assert Files.readAllBytes(f.live.resolve("town.package"))[0]==3;
            assert !Files.exists(f.backups.resolve("Neighborhoods.restore-ready"));
        } finally {f.destroy();}
        System.out.println("PASS archive changed after restore admission cannot replace the good live save");
    }
    static void legacyRestore() throws Exception {
        for(boolean displaced:new boolean[]{false,true}) {
            Fixture f=new Fixture();
            try {
                Path ready=f.backups.resolve("Neighborhoods.restore-ready");
                Files.move(f.live,ready);
                if(displaced) {
                    Path old=Files.createDirectories(f.backups.resolve("Neighborhoods.replaced"));
                    Files.write(old.resolve("newer.package"),new byte[]{8});
                }
                f.backup.recoverRestore();
                if(displaced)assert Files.readAllBytes(f.live.resolve("newer.package"))[0]==8;
                else assert Files.readAllBytes(f.live.resolve("town.package"))[0]==1;
                assert f.backup.complete()!=null;
            } finally {f.destroy();}
        }
        System.out.println("PASS receipt-free legacy restore rolls back displaced save or verifies exact bytes against a complete generation");
    }
    public static void main(String[] args) throws Exception {
        if(!CheckNeighborhoodSafety.class.desiredAssertionStatus())throw new IllegalStateException("Use -ea");
        mirrorBoundaries(false);mirrorBoundaries(true);restoreBoundaries(false);restoreBoundaries(true);resumeAndDamage();damagedReady();failedVerification();changedRestoreSource();legacyRestore();
    }
}
