package port.launcher;

import java.io.*;
import java.nio.file.*;
import java.nio.file.attribute.FileTime;
import java.security.MessageDigest;
import java.util.*;

public class CheckSaveExport {
    static final String[] IDS = {"legacy", "castaway", "petstories", "lifestories"};
    static final String[] DOCS = {"Documents/EA Games/The Sims 2 Legacy/", "Documents/Electronic Arts/The Sims Castaway Stories/", "Documents/Electronic Arts/The Sims Pet Stories/", "Documents/Electronic Arts/The Sims Life Stories/"};
    static final long NOW = 1700000000000L;
    static void write(Path path, byte[] data, long time) throws IOException {
        Files.createDirectories(path.getParent()); Files.write(path, data); Files.setLastModifiedTime(path, FileTime.fromMillis(time));
    }
    static byte[] data(int n) { byte[] b = new byte[n]; new Random(42).nextBytes(b); return b; }
    static Path profile(Path root, String id, String qa) { return SaveImport.profile(root.toFile(), id, qa).toPath(); }
    static List<SaveExport.Source> scan(Path root, String qa) throws Exception {
        return SaveExport.scan(root.toFile(), id -> profile(root, id, qa).toFile(), null);
    }
    static File export(List<SaveExport.Source> s, Path dir, long now, SaveExport.Progress p) throws Exception {
        return SaveExport.export(s, dir.toFile(), now, TimeZone.getTimeZone("UTC"), Long.MAX_VALUE, p);
    }
    static Map<String, Path> files(Path root) throws Exception {
        Map<String, Path> result = new TreeMap<>();
        if (!Files.exists(root)) return result;
        try (java.util.stream.Stream<Path> stream = Files.walk(root)) {
            stream.filter(Files::isRegularFile).forEach(p -> {
                String rel = root.relativize(p).toString().replace(File.separatorChar, '/');
                if (!SaveImport.excluded(rel) && !SaveImport.suppressed(rel)) result.put(rel, p);
            });
        }
        return result;
    }
    static byte[] hash(Path p) throws Exception {
        MessageDigest md = MessageDigest.getInstance("SHA-256");
        try (InputStream in = Files.newInputStream(p)) { byte[] buf = new byte[65536]; for (int n; (n = in.read(buf)) != -1;) md.update(buf, 0, n); }
        return md.digest();
    }
    static void equal(Path from, Path to) throws Exception {
        Map<String, Path> a = files(from), b = files(to);
        assert a.keySet().equals(b.keySet()) : a.keySet() + " != " + b.keySet();
        for (String name : a.keySet()) {
            assert Arrays.equals(hash(a.get(name)), hash(b.get(name))) : name;
            assert Math.abs(Files.getLastModifiedTime(a.get(name)).toMillis() - Files.getLastModifiedTime(b.get(name)).toMillis()) <= 2000 : name;
        }
    }
    static void apply(File archive, Path root, boolean old) throws Exception {
        Files.createDirectories(root);
        try (Zip zip = new Zip(new FileInputStream(archive).getChannel())) {
            List<SaveImport.Plan> plans = SaveImport.find(zip); assert plans.size() == 4 : plans.size();
            for (SaveImport.Plan plan : plans) {
                Path target = profile(root, plan.edition, null);
                if (old) write(target.resolve("old-save.txt"), new byte[] {9}, NOW);
                Path backup = root.resolve(target.getFileName()+".before-import-20231114-221320");
                SaveImport.apply(zip, plan, target.toFile(), backup.toFile(), Long.MAX_VALUE, null);
                assert old == Files.exists(backup.resolve("old-save.txt"));
            }
        }
    }
    static void roundtrip(Path work, String exportZone, String importZone) throws Exception {
        Path original = work.resolve("original"), download = work.resolve("downloads"); Files.createDirectories(original); Files.createDirectories(download);
        String qa = "userdata-qa-fixture";
        for (int i=0;i<4;i++) {
            Path p=profile(original,IDS[i],qa);
            write(p.resolve(DOCS[i]+"Neighborhoods/N001/семья-家族.package"),data(1000+i),NOW+1234+i*1000);
            write(p.resolve(DOCS[i]+"Downloads/"+String.join("", Collections.nCopies(160,"x"))+".package"),data(97+i),NOW+3456+i*1000);
            write(p.resolve("registry.txt"),data(31+i),NOW+5789+i*1000);
            write(p.resolve("empty-epoch.dat"),new byte[0],0);
            write(p.resolve("old-1960.dat"),data(1),-315619200000L);
            write(p.resolve("future-2108.dat"),data(1),4354819200000L);
            write(p.resolve("Backups/old.package"),data(11),NOW);
            write(p.resolve("cache/bad.package"),data(11),NOW);
            write(p.resolve("x.log"),data(11),NOW);
            write(p.resolve("ignored-qa-bad/file"),data(11),NOW);
        }
        TimeZone.setDefault(TimeZone.getTimeZone(exportZone));
        List<SaveExport.Source> sources = scan(original,qa); assert sources.size()==4;
        for (SaveExport.Source s:sources) assert s.files==6 && s.bytes>1000;
        final long[] last={0}, max={-1};
        File archive=export(sources,download,NOW,(path,done,total)->{assert done>=last[0] && done<=total;last[0]=done;max[0]=total;});
        assert last[0]==max[0] && max[0]>0;
        try (Zip zip=new Zip(new FileInputStream(archive).getChannel())) {
            assert zip.entries.size()==24;
            for (Zip.Entry e:zip.entries) assert !e.name.contains("-qa-") && !e.name.contains("Backups/") && !e.name.endsWith(".log");
            for (String id:IDS) assert zip.entries.stream().anyMatch(e->e.name.startsWith(SaveImport.profile(original.toFile(),id,null).getName()+"/"));
        }
        TimeZone.setDefault(TimeZone.getTimeZone(importZone));
        Path restored=work.resolve("restored"); apply(archive,restored,true);
        for(int i=0;i<4;i++) equal(profile(original,IDS[i],qa),profile(restored,IDS[i],null));
        File second=export(scan(restored,null),download,NOW,null);
        assert second.getName().endsWith("-2.zip") && !archive.equals(second);
        Path again=work.resolve("again"); apply(second,again,false);
        for(int i=0;i<4;i++) equal(profile(original,IDS[i],qa),profile(again,IDS[i],null));
        // Damaged exports must not publish or replace the old target.
        for(boolean truncate:new boolean[]{false,true}) {
            Path bad=work.resolve(truncate?"truncated.zip":"broken.zip"); Files.copy(archive.toPath(),bad);
            if(truncate) try(RandomAccessFile f=new RandomAccessFile(bad.toFile(),"rw")){ f.setLength(f.length()/2); }
            else {
                long offset; try(Zip z=new Zip(new FileInputStream(bad.toFile()).getChannel())) { offset=z.dataOffset(z.entries.get(0)); }
                try(RandomAccessFile f=new RandomAccessFile(bad.toFile(),"rw")){ f.seek(offset); int v=f.read();f.seek(offset);f.write(v^0xff); }
            }
            Path parent=work.resolve(truncate?"broken-truncate":"broken-crc"); Files.createDirectories(parent);
            File target=parent.resolve("userdata").toFile(), backup=parent.resolve("userdata.before-import-20231114-221320").toFile();
            write(target.toPath().resolve("old"),new byte[]{7},NOW);
            boolean failed=false;
            try(Zip z=new Zip(new FileInputStream(bad.toFile()).getChannel())) {
                SaveImport.Plan first=SaveImport.find(z).get(0);
                SaveImport.apply(z,first,target,backup,Long.MAX_VALUE,null);
            } catch(IOException expected) { failed=true; }
            assert failed && Files.readAllBytes(target.toPath().resolve("old"))[0]==7 && !backup.exists();
        }
        System.out.println("PASS 4 editions, QA, exclusions, timestamps "+exportZone+" -> "+importZone+", import/backup, second roundtrip and damaged ZIPs");
    }
    interface Action { void run() throws Exception; }
    static IOException error(Action action) throws Exception { try { action.run(); throw new AssertionError("expected failure"); } catch(IOException expected) { return expected; } }
    static void fails(Action action) throws Exception { error(action); }
    static void partsEmpty(Path downloads) throws Exception {
        try(java.util.stream.Stream<Path> s=Files.list(downloads)) { assert s.noneMatch(p->p.getFileName().toString().matches("\\.sims2-saves-.*\\.zip\\.part")); }
    }
    static void failureCases(Path base) throws Exception {
        Path root=base.resolve("root"), downloads=base.resolve("downloads");Files.createDirectories(root);Files.createDirectories(downloads);
        Path file=profile(root,"legacy",null).resolve(DOCS[0]+"Neighborhoods/N001/a.package");write(file,data(800000),NOW);
        Path outside=base.resolve("outside"); write(outside.resolve("other.package"),data(10),NOW);
        boolean links=false;
        try { Files.createSymbolicLink(file.getParent().resolve("linked-dir"),outside.toAbsolutePath()); links=true; }
        catch (IOException | UnsupportedOperationException | SecurityException unavailable) { System.out.println("SKIP export symlink fixture: links unavailable"); }
        Path emptyProfile=profile(root,"castaway",null); write(emptyProfile.resolve("registry.txt"),data(3),NOW);
        List<SaveExport.Source> sources=scan(root,null); assert sources.size()==1 && sources.get(0).files==1;
        if (links) assert Files.isSymbolicLink(file.getParent().resolve("linked-dir"));
        byte[] originalHash=hash(file);
        try { export(Collections.emptyList(),downloads,NOW,null);throw new AssertionError(); } catch(IllegalArgumentException expected) { }
        try { export(Arrays.asList(sources.get(0),sources.get(0)),downloads,NOW,null);throw new AssertionError(); } catch(IllegalArgumentException expected) { }
        try { SaveExport.export(sources,downloads.toFile(),NOW,TimeZone.getTimeZone("UTC"),0,null); throw new AssertionError(); }
        catch(Failure f) { assert f.code==Failure.FULL; } partsEmpty(downloads);
        long raw=sources.get(0).bytes;
        fails(()->export(sources,downloads,NOW,(p,d,t)->{if(d>0 && d<raw) throw new IOException("cancel-write");}));partsEmpty(downloads);
        fails(()->export(sources,downloads,NOW,(p,d,t)->{if(d>raw) throw new IOException("cancel-verify");}));partsEmpty(downloads);
        fails(()->export(sources,downloads,NOW,(p,d,t)->{if(d>0) throw new IOException("write-failure");}));partsEmpty(downloads);
        for(int code:new int[]{Failure.CANCELLED,Failure.FULL}) {
            try { export(sources,downloads,NOW,(p,d,t)->{if(d>0) throw new Failure(code,null);}); throw new AssertionError(); }
            catch(Failure expected) { assert expected.code==code; }
            partsEmpty(downloads);
        }
        assert Arrays.equals(originalHash,hash(file));
        final boolean[] changed={false};
        IOException mutation = error(()->export(sources,downloads,NOW,(p,d,t)->{if(d>0&&!changed[0]) {changed[0]=true; Files.setLastModifiedTime(file,FileTime.fromMillis(NOW+10000));}}));partsEmpty(downloads);
        assert changed[0] && Files.getLastModifiedTime(file).toMillis()==NOW+10000 && mutation.getMessage().contains(file.toString());
        write(file,data(800000),NOW); changed[0]=false;
        IOException vanished = error(()->export(sources,downloads,NOW,(p,d,t)->{if(d>0&&!changed[0]) {changed[0]=true;Files.delete(file);}}));partsEmpty(downloads);
        assert changed[0] && !Files.exists(file) && vanished.getMessage().contains(file.toString());
        write(file,data(800000),NOW);changed[0]=false;
        fails(()->export(sources,downloads,NOW,(p,d,t)->{if(d>raw&&!changed[0]) {changed[0]=true;write(file.getParent().resolve("new.package"),data(5),NOW);}}));partsEmpty(downloads);
        assert changed[0] && Files.exists(file.getParent().resolve("new.package"));
        Path stale=downloads.resolve(".sims2-saves-20231114-221320.zip.part"); Files.write(stale,new byte[]{1});
        Path unrelated=downloads.resolve(".sims2-saves-nope.zip.part"); Files.write(unrelated,new byte[]{2});
        File a=export(scan(root,null),downloads,NOW,null); assert !Files.exists(stale) && Files.exists(unrelated);
        byte[] firstHash=hash(a.toPath());
        File b=export(scan(root,null),downloads,NOW,null); assert b.getName().endsWith("-2.zip") && a.length()>0;
        File c=export(scan(root,null),downloads,NOW,null); assert c.getName().endsWith("-3.zip");
        assert Arrays.equals(firstHash,hash(a.toPath()));
        assert Files.readAllBytes(unrelated)[0]==2;
        final boolean[] cancelled={false};
        fails(()->SaveExport.scan(root.toFile(),id->profile(root,id,null).toFile(),()->{cancelled[0]=true;throw new IOException("cancel");})); assert cancelled[0];
        System.out.println("PASS cancellation, no-space, mutation, disappearance, recheck, stale parts and collisions");
    }
    static void large(Path base) throws Exception {
        Path root=base.resolve("root"), downloads=base.resolve("downloads");Files.createDirectories(root);Files.createDirectories(downloads);
        Path neighborhood=profile(root,"legacy",null).resolve(DOCS[0]+"Neighborhoods/N001");Files.createDirectories(neighborhood);
        for(int i=0;i<5001;i++) Files.write(neighborhood.resolve(String.format(Locale.ROOT,"file%05d",i)),new byte[]{(byte)i});
        Path huge=neighborhood.resolve("large.package");
        try(RandomAccessFile f=new RandomAccessFile(huge.toFile(),"rw")) { f.setLength((1L<<32)+17); }
        List<SaveExport.Source> sources=scan(root,null); assert sources.size()==1 && sources.get(0).files==5002 && sources.get(0).bytes>(1L<<32);
        File archive=export(sources,downloads,NOW,null);
        try(Zip zip=new Zip(new FileInputStream(archive).getChannel())) {
            assert zip.entries.size()==5002;
            Zip.Entry big=null; for(Zip.Entry e:zip.entries) if(e.name.endsWith("large.package")) big=e;
            assert big!=null && big.size==(1L<<32)+17;
            assert SaveImport.find(zip).get(0).entries.size()==5002;
        }
        System.out.println("PASS 5002 entries and ZIP64 > 4 GiB data descriptor, readback CRC verified");
    }
    public static void main(String[] args) throws Exception {
        Path base=Paths.get(args[0]); Files.createDirectories(base); TimeZone old=TimeZone.getDefault();
        try { roundtrip(base.resolve("tz1"),"America/Los_Angeles","Asia/Tokyo"); roundtrip(base.resolve("tz2"),"Asia/Tokyo","America/Los_Angeles"); failureCases(base.resolve("failures")); large(base.resolve("large")); }
        finally { TimeZone.setDefault(old); }
    }
}
