package port.launcher;

import java.io.*;
import java.nio.file.*;
import java.nio.file.attribute.FileTime;
import java.util.*;

/** A bad live index must never rotate a restorable generation out of retention. */
public final class CheckNeighborhoodDamage {
    static final class Killed extends Error { }
    static class Backup extends NeighborhoodBackup {
        long reads; int killAt; String stop; boolean full;
        final List<String> phases = new ArrayList<>();
        Backup(Path profile, String edition) { super(profile.toFile(), edition); }
        @Override void contentRead(Path path, long count) { reads += count; }
        @Override void checkpoint(String phase) throws IOException {
            phases.add(phase);
            if (phase.equals(stop) || phases.size()==killAt) {
                stop = null;
                if (full) throw new IOException("No space left on device");
                throw new Killed();
            }
        }
        Status run() throws Exception { reads = 0; return mirror(30000, new Progress(), () -> {}); }
    }
    static int tick;
    static void put(Path file, byte[] bytes) throws Exception {
        Files.createDirectories(file.getParent()); Files.write(file, bytes);
        Files.setLastModifiedTime(file, FileTime.fromMillis(1000000L + 2000L * ++tick));
    }
    static void u32(byte[] bytes, int at, long value) {
        for (int i=0; i<4; i++) bytes[at+i] = (byte)(value >>> (8*i));
    }
    static byte[] good(int seed) {
        byte[] bytes = new byte[4096]; Arrays.fill(bytes, (byte)seed);
        Arrays.fill(bytes, 0, 96, (byte)0);
        bytes[0]='D'; bytes[1]='B'; bytes[2]='P'; bytes[3]='F';
        u32(bytes, 4, 1); u32(bytes, 32, 7); u32(bytes, 36, 1);
        u32(bytes, 40, 96); u32(bytes, 44, 20); u32(bytes, 60, 1);
        return bytes;
    }
    static byte[] bad(int kind) {
        byte[] bytes = good(9);
        if (kind==0) return Arrays.copyOf(bytes, 80);
        if (kind==1) bytes[0]='X';
        if (kind==2) u32(bytes, 40, bytes.length);
        if (kind==3) { u32(bytes, 40, 0xfffffff0L); u32(bytes, 44, 0x40); }
        if (kind==4) u32(bytes, 44, 0xffffffffL);
        if (kind==5) u32(bytes, 40, 4);
        return bytes;
    }
    static final class Fixture implements AutoCloseable {
        final Path profile, live, file, hold, copy;
        final Backup backup;
        final String edition;
        Fixture(String edition) throws Exception {
            this.edition = edition; profile = Files.createTempDirectory("damage-");
            String docs = edition.equals("legacy") ? "EA Games/The Sims 2 Legacy"
                : "Electronic Arts/The Sims " + (edition.equals("castaway") ? "Castaway" : edition.equals("petstories") ? "Pet" : "Life") + " Stories";
            live = Files.createDirectories(profile.resolve("Documents/" + docs + "/Neighborhoods"));
            file = live.resolve("N001/N001_Neighborhood.package");
            hold = profile.resolve("Backups/Neighborhoods.damage-hold");
            copy = profile.resolve("Backups/Neighborhoods/N001/N001_Neighborhood.package");
            backup = fresh(); put(file, good(1)); assert backup.run()==NeighborhoodBackup.Status.COMPLETE;
            put(file, good(2)); assert backup.run()==NeighborhoodBackup.Status.COMPLETE;
            assert backup.reads==4096+96 : backup.reads;
            assert backup.generations().size()==2;
            assert backup.run()==NeighborhoodBackup.Status.COMPLETE && backup.reads==0;
            backup.phases.clear();
        }
        Backup fresh() { return new Backup(profile, edition); }
        void intact() throws Exception {
            assert Arrays.equals(Files.readAllBytes(copy), good(2));
            Backup b=fresh(); assert b.generations().size()==2;
            assert b.reads==0 : "listing read save content";
        }
        void starts() throws Exception {
            for (int i=0; i<5; i++) {
                Backup b=fresh();
                assert b.holdReason(false)!=null;
                assert b.lastOutcome().getProperty("status").equals("held");
                b.beginSession(); put(live.resolve("N001/other.package"), new byte[]{(byte)i}); b.finishSession();
                assert b.run()==NeighborhoodBackup.Status.HELD && b.reads==0;
                intact();
            }
        }
        void restore() throws Exception {
            Backup b=fresh(); b.restore(b.complete());
            assert !Files.exists(hold);
            assert Arrays.equals(Files.readAllBytes(file), good(2));
            assert Files.exists(profile.resolve("Backups/Neighborhoods.replaced/N001/N001_Neighborhood.package"));
            b.finishSession(); assert b.holdReason(false)==null;
            assert b.run()==NeighborhoodBackup.Status.COMPLETE && b.reads==0;
        }
        public void close() throws Exception {
            try (java.util.stream.Stream<Path> paths=Files.walk(profile)) {
                for (Path path:(Iterable<Path>)paths.sorted(Comparator.reverseOrder())::iterator) Files.delete(path);
            }
        }
    }
    static void damage() throws Exception {
        for (String edition:new String[]{"legacy","castaway","petstories","lifestories"}) for (int kind=0; kind<6; kind++) {
            try (Fixture f=new Fixture(edition)) {
                put(f.file,bad(kind)); assert f.backup.run()==NeighborhoodBackup.Status.HELD;
                assert f.backup.reads==(kind==0?96:192) : f.backup.reads;
                Properties state=NeighborhoodBackup.load(f.hold);
                assert state.getProperty("path").endsWith("N001_Neighborhood.package");
                f.intact(); f.starts(); f.restore();
            }
        }
        System.out.println("PASS six structural failures, four editions, five clean later starts, zero-read hold/list, verified restore and zero-read resumed start");
    }
    static void exclusions() throws Exception {
        try (Fixture f=new Fixture("legacy")) {
            Files.delete(f.file); assert f.backup.run()==NeighborhoodBackup.Status.COMPLETE;
            for (int i=0;i<3;i++) {
                put(f.live.resolve("other.package"),new byte[]{(byte)i});
                assert f.backup.run()==NeighborhoodBackup.Status.COMPLETE;
            }
            assert !Files.exists(f.hold) && f.backup.holdReason(false)==null;
            put(f.file,bad(0)); assert f.backup.run()==NeighborhoodBackup.Status.COMPLETE; // new, no valid predecessor
            put(f.file,bad(1)); assert f.backup.run()==NeighborhoodBackup.Status.COMPLETE; // old also invalid
            put(f.file,good(2)); assert f.backup.run()==NeighborhoodBackup.Status.COMPLETE; // repair
            put(f.file,bad(0)); assert f.backup.run()==NeighborhoodBackup.Status.HELD;
            Files.delete(f.file); f.starts(); // deleting after damage must not erase the pinned good generation
        }
        System.out.println("PASS normal deletion, new/previously invalid packages, repair, and sticky hold after later deletion");
    }
    static void verificationAndLegacy() throws Exception {
        try (Fixture f=new Fixture("legacy")) {
            // Pre-inventory manifests must still protect the structurally valid current copy.
            Path file=f.profile.resolve("Backups/Neighborhoods.manifest");
            Properties modern=NeighborhoodBackup.load(file), legacy=new Properties();
            for(String key:new String[]{"time","files","bytes"}) legacy.setProperty(key,modern.getProperty(key));
            try(OutputStream out=Files.newOutputStream(file)) { legacy.store(out,null); }
            assert f.backup.run()==NeighborhoodBackup.Status.COMPLETE && f.backup.reads==0;
            put(f.file,bad(0)); assert f.backup.run()==NeighborhoodBackup.Status.HELD;
            f.restore();
        }
        try (Fixture f=new Fixture("legacy")) {
            put(f.file,bad(0)); assert f.backup.run()==NeighborhoodBackup.Status.HELD;
            FileTime time=Files.getLastModifiedTime(f.copy);
            put(f.copy,bad(1)); Files.setLastModifiedTime(f.copy,time);
            try { f.backup.restore(f.backup.complete()); throw new AssertionError("corrupt backup restored"); }
            catch(IOException expected) { }
            assert Files.exists(f.hold) && Files.size(f.file)==80;
            assert f.fresh().run()==NeighborhoodBackup.Status.HELD;
            NeighborhoodBackup.Manifest older=null;
            for(NeighborhoodBackup.Manifest item:f.backup.generations()) if(item.previous) older=item;
            assert older!=null; f.backup.restore(older);
            assert !Files.exists(f.hold) && Arrays.equals(Files.readAllBytes(f.file),good(1));
        }
        System.out.println("PASS legacy manifest protection, failed restore retains hold/live, verified older generation can clear hold");
    }
    static void boundaries(boolean full) throws Exception {
        List<String> detection, restore;
        try (Fixture f=new Fixture("legacy")) {
            put(f.file,bad(0)); assert f.backup.run()==NeighborhoodBackup.Status.HELD;
            detection=new ArrayList<>(f.backup.phases);
            detection.removeIf(phase -> !phase.contains("damage-hold"));
            f.backup.phases.clear(); f.backup.restore(f.backup.complete());
            restore=new ArrayList<>(f.backup.phases);
        }
        assert detection.size()==4;
        for (String phase:detection) try (Fixture f=new Fixture("legacy")) {
            put(f.file,bad(0)); f.backup.stop=phase; f.backup.full=full;
            try { f.backup.run(); throw new AssertionError("boundary not reached: "+phase); }
            catch (Killed | IOException expected) { }
            f.intact(); Backup retry=f.fresh(); assert retry.run()==NeighborhoodBackup.Status.HELD;
            assert retry.lastOutcome().getProperty("status").equals("held");
            f.starts(); f.restore();
        }
        // All restore boundaries, including both new hold-clearing checkpoints.
        for (String phase:new LinkedHashSet<>(restore)) try (Fixture f=new Fixture("legacy")) {
            put(f.file,bad(0)); assert f.backup.run()==NeighborhoodBackup.Status.HELD;
            f.backup.stop=phase; f.backup.full=full;
            try { f.backup.restore(f.backup.complete()); throw new AssertionError("boundary not reached: "+phase); }
            catch (Killed | IOException expected) { }
            Backup retry=f.fresh(); retry.recoverRestore(); f.intact();
            if (Files.exists(f.hold)) {
                assert retry.holdReason(false)!=null;
                assert retry.run()==NeighborhoodBackup.Status.HELD;
                retry.restore(retry.complete());
            }
            assert !Files.exists(f.hold) && Arrays.equals(Files.readAllBytes(f.file),good(2));
        }
        System.out.println("PASS " + detection.size() + " damage-record and " + new LinkedHashSet<>(restore).size()
            + " restore boundaries: " + (full?"ENOSPC":"power loss") + ", retained good generations, retry and verified hold clearing");
    }
    static void resumed() throws Exception {
        for (String edition:new String[]{"legacy","castaway","petstories","lifestories"}) try(Fixture f=new Fixture(edition)) {
            put(f.live.resolve("other.package"),new byte[600000]);
            NeighborhoodBackup.Progress p=new NeighborhoodBackup.Progress();
            try {
                f.backup.mirror(30000,p,()->{if(p.copied>0)Thread.currentThread().interrupt();});
                throw new AssertionError("mirror did not stop");
            } catch(InterruptedIOException expected){Thread.interrupted();}
            assert f.fresh().complete()==null;
            damagedRetry(f);
        }
        // Old retry has already copied a structurally bad index. Check both
        // sides of manifest publication, even though no index metadata changes.
        for(boolean published:new boolean[]{false,true})try(Fixture f=new Fixture("legacy")){
            FileTime time=Files.getLastModifiedTime(f.copy);
            for(Path path:new Path[]{f.file,f.copy}){put(path,bad(1));Files.setLastModifiedTime(path,time);}
            Path root=f.profile.resolve("Backups");
            if(!published)Files.move(root.resolve("Neighborhoods.manifest"),root.resolve("Neighborhoods.manifest.tmp"));
            put(f.live.resolve("other.package"),new byte[]{7});
            assert f.fresh().run()==NeighborhoodBackup.Status.HELD;
            f.fresh().restore(archived(f));
            assert Arrays.equals(Files.readAllBytes(f.file),good(1));
            assert f.fresh().run()==NeighborhoodBackup.Status.COMPLETE:"repaired live held again";
            assert Arrays.equals(Files.readAllBytes(f.copy),good(1));
        }
        int count=0;
        for(int i=0;i<=count;i++)try(Fixture f=new Fixture("legacy")) {
            put(f.file,good(3)); // Interrupt before or after moving the old index into the reverse delta.
            f.backup.killAt=i;
            try { f.backup.run(); assert i==0; count=f.backup.phases.size(); }
            catch(Killed expected) { damagedRetry(f); }
        }
        System.out.println("PASS interrupted clean-session damage in four editions and "+count+" mirror kill points");
    }
    static void damagedRetry(Fixture f)throws Exception {
        Backup b=f.fresh();b.beginSession();put(f.file,bad(0));b.finishSession();
        assert f.fresh().run()==NeighborhoodBackup.Status.HELD && Files.exists(f.hold):"resumed damaged mirror";
        put(f.live.resolve("other.package"),new byte[5]);
        assert f.fresh().run()==NeighborhoodBackup.Status.HELD;
        List<NeighborhoodBackup.Manifest> versions=f.fresh().generations();assert !versions.isEmpty();
        for(NeighborhoodBackup.Manifest m:versions){
            f.fresh().restore(m);byte[] bytes=Files.readAllBytes(f.file);
            assert Arrays.equals(bytes,good(1))||Arrays.equals(bytes,good(2))||Arrays.equals(bytes,good(3));
        }
    }
    static Path quarantine(Fixture f)throws Exception {
        Files.write(f.profile.resolve("Backups/Neighborhoods.manifest"),new byte[]{0});
        put(f.file,good(3));assert f.fresh().run()==NeighborhoodBackup.Status.COMPLETE;
        try(DirectoryStream<Path> dirs=Files.newDirectoryStream(f.profile,"Backups.damaged-*")){
            return dirs.iterator().next();
        }
    }
    static NeighborhoodBackup.Manifest archived(Fixture f) {
        return f.fresh().generations().stream().filter(m->m.previous).findFirst().get();
    }
    static void archives()throws Exception {
        for(String edition:new String[]{"legacy","castaway","petstories","lifestories"})try(Fixture f=new Fixture(edition)){
            Path q=quarantine(f);
            Files.createDirectory(q.resolve("Neighborhoods.replaced"));
            Files.createDirectory(q.resolve("Neighborhoods.restore-owned.tmp"));
            try {f.fresh().restore(archived(f));}catch(IOException blocked){}
            f.fresh().recoverRestore();
            assert Files.exists(f.file)&&Arrays.equals(Files.readAllBytes(f.file),good(1)):"archive stranded live";
            assert Files.isDirectory(f.profile.resolve("Backups/Neighborhoods.replaced"));
        }
        int count=0;
        for(int i=0;i<=count;i++)try(Fixture f=new Fixture("legacy")){
            Path q=quarantine(f),root=f.profile.resolve("Backups");
            Files.createDirectory(root.resolve("Neighborhoods.replaced"));
            Backup b=f.fresh();b.killAt=i;
            try {b.restore(archived(f));assert i==0;count=b.phases.size();}
            catch(Killed expected){}
            f.fresh().recoverRestore();f.fresh().recoverRestore();
            byte[] bytes=Files.readAllBytes(f.file);
            assert Arrays.equals(bytes,good(1))||Arrays.equals(bytes,good(3));
            assert !Files.exists(q.resolve("Neighborhoods.restore-ready"));
            if(Arrays.equals(bytes,good(1)))try(DirectoryStream<Path> dirs=Files.newDirectoryStream(root,"Neighborhoods.replaced-*")){
                assert Arrays.equals(Files.readAllBytes(dirs.iterator().next().resolve(f.live.relativize(f.file))),good(3));
            }
        }
        try(Fixture f=new Fixture("legacy")){
            quarantine(f);
            Files.move(f.live,f.profile.resolve("pre-existing"));
            Backup b=f.fresh();b.stop="before-move:"+f.profile.getFileSystem().getPath("Backups","Neighborhoods.restoring");
            try {b.restore(archived(f));throw new AssertionError();}catch(Killed expected){}
            f.fresh().recoverRestore();
            assert Arrays.equals(Files.readAllBytes(f.file),good(1));
        }
        for(int damage=0;damage<3;damage++)try(Fixture f=new Fixture("legacy")){
            Path q=quarantine(f),root=f.profile.resolve("Backups");
            Files.createDirectory(root.resolve("Neighborhoods.replaced"));
            Backup b=f.fresh();b.stop="move:"+f.profile.relativize(f.live);
            try {b.restore(archived(f));throw new AssertionError();}catch(Killed expected){}
            // Old releases kept all three paths inside the quarantine. Leave the ledger unwritable.
            Path receipt=root.resolve("Neighborhoods.restore-manifest");
            String old=NeighborhoodBackup.load(receipt).getProperty("displaced");
            for(String name:new String[]{old,"Neighborhoods.restore-manifest","Neighborhoods.restore-ready"})
                Files.move(root.resolve(name),q.resolve(name));
            Files.createDirectory(q.resolve("Neighborhoods.restore-owned.tmp"));
            if(damage==2)Files.move(q.resolve("Neighborhoods.restore-ready"),q.resolve("unavailable"));
            if(damage==1)put(q.resolve("Neighborhoods.restore-ready").resolve(f.live.relativize(f.file)),bad(0));
            f.fresh().recoverRestore();f.fresh().recoverRestore();
            assert Arrays.equals(Files.readAllBytes(f.file),good(damage!=0?3:1));
        }
        System.out.println("PASS archive ledger failure, old transactions, corrupt ready rollback, "+count+" restore kill points");
    }
    public static void main(String[] args) throws Exception {
        if(args.length!=0){if(args[0].equals("resume"))resumed();else archives();return;}
        damage(); exclusions(); verificationAndLegacy(); boundaries(false); boundaries(true); }
}
