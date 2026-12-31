package port.launcher;
import java.io.*;
import java.nio.file.*;
import java.nio.file.attribute.FileTime;
import java.util.*;

/** Payload-read budget, compatibility and pruning ownership contracts. */
public final class CheckNeighborhoodInventory {
    static class Meter extends NeighborhoodBackup {
        long reads,smallReads;
        Meter(Path p){super(p.toFile());}
        @Override void contentRead(Path path,long bytes){reads+=bytes;if(path.getFileName().toString().equals("small.package"))smallReads+=bytes;}
        void run()throws Exception {reads=smallReads=0;assert mirror(30000,new Progress(),()->{})==Status.COMPLETE;}
    }
    static void put(Path file,int size,int seed)throws Exception {
        byte[] bytes=new byte[size];Arrays.fill(bytes,(byte)seed);Files.createDirectories(file.getParent());Files.write(file,bytes);
    }
    static Properties load(Path file)throws Exception {return NeighborhoodBackup.load(file);}
    static void store(Path file,Properties p)throws Exception{try(OutputStream out=Files.newOutputStream(file)){p.store(out,null);}}
    static void budgets(boolean legacy)throws Exception {
        Path profile=Files.createTempDirectory("inventory-budget-");
        Path live=Files.createDirectories(profile.resolve("Documents/EA Games/The Sims 2 Legacy/Neighborhoods"));
        put(live.resolve("N001/large.package"),5*1024*1024,1);put(live.resolve("N001/small.package"),12345,2);
        Meter b=new Meter(profile);b.run();assert b.reads==5*1024*1024+12345:b.reads;
        Path manifest=profile.resolve("Backups/Neighborhoods.manifest");
        if(legacy) {
            Properties old=load(manifest),p=new Properties();
            for(String key:new String[]{"time","files","bytes"})p.setProperty(key,old.getProperty(key));
            store(manifest,p);
        }
        b.run();assert b.reads==0:"unchanged start read payload "+b.reads;
        b.generations();b.complete();assert b.reads==0:"generation listing hashed payload";
        put(live.resolve("N001/large.package"),5*1024*1024+1,3);
        if(legacy) {
            NeighborhoodBackup.Progress partial=new NeighborhoodBackup.Progress();
            try{b.mirror(30000,partial,()->{if(partial.copied>0)Thread.currentThread().interrupt();});throw new AssertionError("not interrupted");}
            catch(InterruptedIOException interrupted){Thread.interrupted();}
        }
        b.run();
        if(legacy)assert b.smallReads==0:"interrupted legacy upgrade recopied unchanged files "+b.smallReads;
        else assert b.reads==5*1024*1024+1:"changed start read other files "+b.reads;
        Properties inventory=load(manifest);assert inventory.getProperty("hash.N001"+File.separator+"large.package").matches("[0-9a-f]{64}");
        if(legacy)assert inventory.getProperty("hash.N001"+File.separator+"small.package").equals("?");
        b.run();assert b.reads==0;
        NeighborhoodBackup.Manifest older=null;for(NeighborhoodBackup.Manifest item:b.generations())if(item.previous)older=item;
        assert older!=null;b.restore(older);assert Files.readAllBytes(live.resolve("N001/large.package"))[0]==1;
        b.reads=0;Path copy=profile.resolve("Backups/Neighborhoods/N001/large.package");FileTime time=Files.getLastModifiedTime(copy);
        put(copy,5*1024*1024+1,9);Files.setLastModifiedTime(copy,time);
        assert b.complete()!=null && b.reads==0;
        try {b.restore(b.complete());throw new AssertionError("corrupt modern file silently restored");}catch(IOException expected){}
        assert Files.readAllBytes(live.resolve("N001/large.package"))[0]==1;
        b.run();assert b.complete()!=null; // Marked damaged bundle kept aside; a new generation can complete.
        boolean archived=false;for(NeighborhoodBackup.Manifest item:b.generations())if(item.previous)archived=true;
        assert archived:"quarantined older generation not offered";
        System.out.println("PASS "+(legacy?"legacy":"modern")+" metadata-only startup/list, exact one-file read budget, restore validation and quarantine recovery");
    }
    static void pruning()throws Exception {
        Path profile=Files.createTempDirectory("inventory-pruning-");
        Path live=Files.createDirectories(profile.resolve("Documents/EA Games/The Sims 2 Legacy/Neighborhoods"));
        put(live.resolve("town.package"),10000,1);Meter b=new Meter(profile);b.run();
        Path root=profile.resolve("Backups");
        Path unknown=Files.createDirectory(root.resolve("Neighborhoods.replaced-11111111-1111-1111-1111-111111111111"));put(unknown.resolve("user.package"),3,9);
        for(int i=0;i<4;i++){put(live.resolve("town.package"),10000,2+i);b.restore(b.complete());}
        assert Files.readAllBytes(unknown.resolve("user.package"))[0]==9;
        assert Files.readAllBytes(root.resolve("Neighborhoods.replaced/town.package"))[0]==2;
        long count;try(java.util.stream.Stream<Path> paths=Files.list(root)){count=paths.filter(path->path.getFileName().toString().startsWith("Neighborhoods.replaced-")).count();}
        assert count==2:"owned history not bounded: "+count; // One owned newest plus the unowned tree.
        b.reads=0;b.recoverRestore();assert b.reads==0:"successful restore receipt caused a startup rehash";
        System.out.println("PASS fixed/newest owned displaced tree retained; older owned copies pruned only after verified commit; unknown copy untouched");
    }
    public static void main(String[] args)throws Exception {budgets(false);budgets(true);pruning();}
}
