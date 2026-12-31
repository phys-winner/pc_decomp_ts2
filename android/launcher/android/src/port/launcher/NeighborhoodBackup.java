package port.launcher;

import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InterruptedIOException;
import java.nio.channels.FileChannel;
import java.nio.file.FileVisitResult;
import java.nio.file.Files;
import java.nio.file.LinkOption;
import java.nio.file.Path;
import java.nio.file.SimpleFileVisitor;
import java.nio.file.StandardCopyOption;
import java.nio.file.StandardOpenOption;
import java.nio.file.attribute.BasicFileAttributes;
import java.util.ArrayList;
import java.util.Collections;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.Properties;
import java.util.concurrent.TimeUnit;

/** Filesystem operations shared by the Legacy game and its launcher. */
public class NeighborhoodBackup {
    public enum Status { COMPLETE, NO_SOURCE, LOW_SPACE, HELD }

    public static final class Manifest {
        public final long time, files, bytes;
        public final boolean previous;
        private final String hash;
        private Properties inventory;
        private Path ownerRoot;

        private Manifest(long time, long files, long bytes, boolean previous, String hash) {
            this.hash = hash;
            this.previous = previous;
            this.time = time;
            this.files = files;
            this.bytes = bytes;
        }

        private boolean matches(Manifest other) {
            return other != null && previous == other.previous && time == other.time && files == other.files && bytes == other.bytes && java.util.Objects.equals(hash, other.hash) && java.util.Objects.equals(ownerRoot, other.ownerRoot)
                && java.util.Objects.equals(inventory==null?null:inventory.getProperty("inventory-sha256"),other.inventory==null?null:other.inventory.getProperty("inventory-sha256"));
        }
    }

    public static final class Progress {
        public long copied;
        public long planned;
    }

    private static final long NO_DEADLINE = Long.MAX_VALUE;
    private static final int BUFFER_SIZE = 256 * 1024;
    private static Guard held;
    private final Path profile, live, backups, mirror, manifest, pending, part, replaced, staging, ready;
    private final Path previous, rotating;
    private Properties activeDelta;
    private Properties outcomeInMemory;
    private Properties workInventory;
    private final Map<Path, String> copiedHashes = new LinkedHashMap<>();
    private Progress verificationProgress;
    private Runnable verificationUpdate;

    /** Binary inventories keep hashes as bytes and metadata as longs on the read-only fast path.
     *  Legacy Properties views are materialized only for rotation, mutation or restore. */
    private static final class BinaryInventory extends Properties {
        private static final class Item {
            final boolean directory; final long size,mtime; final byte[] hash;
            Item(boolean directory,long size,long mtime,byte[] hash){this.directory=directory;this.size=size;this.mtime=mtime;this.hash=hash;}
        }
        final Map<String,Item> items=new java.util.HashMap<>();
        @Override public String getProperty(String key) {
            String value=super.getProperty(key);if(value!=null)return value;
            int dot=key.indexOf('.');if(dot<0)return null;
            Item item=items.get(key.substring(dot+1));if(item==null)return null;
            if(key.startsWith("entry."))return item.directory?"D":Long.toString(item.size);
            if(key.startsWith("mtime."))return item.directory?null:Long.toString(item.mtime);
            if(key.startsWith("hash."))return item.directory?null:item.hash==null?"?":hex(item.hash);
            return null;
        }
        @Override public java.util.Set<String> stringPropertyNames() {
            java.util.Set<String> names=new java.util.HashSet<>(super.stringPropertyNames());
            for(Map.Entry<String,Item> entry:items.entrySet()) {
                names.add("entry."+entry.getKey());
                if(!entry.getValue().directory){names.add("mtime."+entry.getKey());names.add("hash."+entry.getKey());}
            }
            return names;
        }
    }

    public NeighborhoodBackup(File profile) {
        this(profile, false);
    }

    public NeighborhoodBackup(File profile, boolean castaway) {
        this.profile = profile.toPath();
        live = this.profile.resolve(castaway
                ? "Documents/Electronic Arts/The Sims Castaway Stories/Neighborhoods"
                : "Documents/EA Games/The Sims 2 Legacy/Neighborhoods");
        backups = this.profile.resolve("Backups");
        mirror = backups.resolve("Neighborhoods");
        previous = backups.resolve("Neighborhoods.previous");
        rotating = backups.resolve("Neighborhoods.rotating");
        manifest = backups.resolve("Neighborhoods.manifest");
        pending = backups.resolve("Neighborhoods.manifest.tmp");
        part = backups.resolve("Neighborhoods.copy");
        replaced = backups.resolve("Neighborhoods.replaced");
        staging = backups.resolve("Neighborhoods.restoring");
        ready = backups.resolve("Neighborhoods.restore-ready");
    }

    public NeighborhoodBackup(File profile, String edition) {
        this.profile = profile.toPath();
        String documents;
        switch (edition) {
            case "legacy": documents = "Documents/EA Games/The Sims 2 Legacy"; break;
            case "castaway": documents = "Documents/Electronic Arts/The Sims Castaway Stories"; break;
            case "petstories": documents = "Documents/Electronic Arts/The Sims Pet Stories"; break;
            case "lifestories": documents = "Documents/Electronic Arts/The Sims Life Stories"; break;
            default: throw new IllegalArgumentException("Unknown backup edition");
        }
        live = this.profile.resolve(documents + "/Neighborhoods");
        backups = this.profile.resolve("Backups");
        mirror = backups.resolve("Neighborhoods");
        previous = backups.resolve("Neighborhoods.previous");
        rotating = backups.resolve("Neighborhoods.rotating");
        manifest = backups.resolve("Neighborhoods.manifest");
        pending = backups.resolve("Neighborhoods.manifest.tmp");
        part = backups.resolve("Neighborhoods.copy");
        replaced = backups.resolve("Neighborhoods.replaced");
        staging = backups.resolve("Neighborhoods.restoring");
        ready = backups.resolve("Neighborhoods.restore-ready");
    }

    private NeighborhoodBackup(Path profile, Path live, Path backups) {
        this.profile=profile; this.live=live; this.backups=backups;
        mirror=backups.resolve("Neighborhoods"); previous=backups.resolve("Neighborhoods.previous");
        rotating=backups.resolve("Neighborhoods.rotating"); manifest=backups.resolve("Neighborhoods.manifest");
        pending=backups.resolve("Neighborhoods.manifest.tmp"); part=backups.resolve("Neighborhoods.copy");
        replaced=backups.resolve("Neighborhoods.replaced"); staging=backups.resolve("Neighborhoods.restoring");
        ready=backups.resolve("Neighborhoods.restore-ready");
    }

    public static final class Guard implements AutoCloseable {
        private final FileChannel channel;

        private Guard(FileChannel channel) {
            this.channel = channel;
        }

        @Override public void close() throws IOException {
            synchronized (NeighborhoodBackup.class) {
                if (held != this) return;
                try { channel.close(); }
                finally { held = null; }
            }
        }
    }

    /** The game retains this lock for the native engine's lifetime. Process exit releases it. */
    public static synchronized Guard tryLock(File filesDir) throws IOException {
        if (held != null) return null;
        FileChannel channel = FileChannel.open(new File(filesDir, "neighborhoods.lock").toPath(),
                StandardOpenOption.CREATE, StandardOpenOption.WRITE);
        try {
            if (channel.tryLock() != null) return held = new Guard(channel);
        } catch (IOException | RuntimeException failure) {
            channel.close();
            throw failure;
        }
        channel.close();
        return null;
    }

    public Manifest complete() {
        return complete(false);
    }

    /** Complete generations in restore order. The generation identity travels with its manifest. */
    public java.util.List<Manifest> generations() {
        ArrayList<Manifest> result = new ArrayList<>();
        Manifest current = complete(false), older = complete(true);
        if (current != null) result.add(current);
        if (older != null) result.add(older);
        if (backups.equals(profile.resolve("Backups"))) try (java.nio.file.DirectoryStream<Path> dirs = Files.newDirectoryStream(profile, "Backups.damaged-*")) {
            for (Path dir : dirs) if (ownedQuarantine(dir)) {
                NeighborhoodBackup archived = new NeighborhoodBackup(profile, live, dir);
                Manifest a=archived.complete(false), b=archived.complete(true);
                if(a!=null)result.add(a); if(b!=null)result.add(b);
            }
        } catch (IOException ignored) { /* Ordinary generations remain available. */ }
        result.sort((a, b) -> Long.compare(b.time, a.time));
        return Collections.unmodifiableList(result);
    }

    private Manifest complete(boolean older) { return readManifest(older, null); }

    private Manifest readManifest(boolean older, Map<Path, BasicFileAttributes> current) {
        Path tree = older ? previous.resolve("Neighborhoods") : mirror;
        Path file = older ? previous.resolve("manifest") : manifest;
        try {
            checkDirectories(tree);
            if (!isDirectory(tree) || (!older && exists(pending))
                    || !Files.isRegularFile(file, LinkOption.NOFOLLOW_LINKS) || Files.size(file)>32*1024*1024) return null;
            Properties data=load(file);
            long time=Long.parseLong(data.getProperty("time")), files=Long.parseLong(data.getProperty("files")), bytes=Long.parseLong(data.getProperty("bytes"));
            if(time<=0 || files<0 || bytes<0)return null;
            Manifest result=new Manifest(time,files,bytes,older,data.getProperty("sha256"));
            result.ownerRoot=backups;
            if("2".equals(data.getProperty("format"))||"3".equals(data.getProperty("format"))) {
                if("2".equals(data.getProperty("format"))&&!inventoryHash(data).equals(data.getProperty("inventory-sha256")))return null;
                result.inventory=data;
            }
            if(!older) verifyMetadata(result,current==null?scan(mirror,NO_DEADLINE):current);
            else verifySourceMetadata(result,restoreSources(true));
            return result;
        }catch(IOException|IllegalArgumentException failure){return null;}
    }

    static Properties load(Path path) throws IOException {
        Properties data=new Properties();
        try(java.io.BufferedInputStream in=new java.io.BufferedInputStream(new FileInputStream(path.toFile()))) {
            in.mark(4);byte[] magic=new byte[4];int n=in.read(magic);in.reset();
            if(n!=4 || magic[0]!='N'||magic[1]!='B'||magic[2]!='I'||magic[3]!='3'){data.load(in);return data;}
            // Hash metadata in blocks, not one JNI digest update for every boolean/long field.
            java.io.ByteArrayOutputStream encoded=new java.io.ByteArrayOutputStream();byte[] buffer=new byte[32768];int read;
            while((read=in.read(buffer))!=-1){if(encoded.size()+read>32*1024*1024)throw new IOException("Inventory too large");encoded.write(buffer,0,read);}
            byte[] bytes=encoded.toByteArray();if(bytes.length<36)throw new IOException("Truncated inventory");
            java.security.MessageDigest hash=sha256();hash.update(bytes,0,bytes.length-32);
            byte[] expected=hash.digest(),stored=java.util.Arrays.copyOfRange(bytes,bytes.length-32,bytes.length);
            if(!java.util.Arrays.equals(expected,stored))throw new IOException("Inventory checksum differs");
            java.io.DataInputStream wire=new java.io.DataInputStream(new java.io.ByteArrayInputStream(bytes,0,bytes.length-32));
            wire.readInt();BinaryInventory binary=new BinaryInventory();data=binary;data.setProperty("format","3");
            data.setProperty("time",Long.toString(wire.readLong()));data.setProperty("files",Long.toString(wire.readLong()));data.setProperty("bytes",Long.toString(wire.readLong()));
            String tree=wire.readUTF();if(!tree.isEmpty())data.setProperty("sha256",tree);
            int count=wire.readInt();if(count<0 || count>500000)throw new IOException("Invalid inventory length");
            for(int i=0;i<count;i++) {
                String name=wire.readUTF();boolean directory=wire.readBoolean();
                if(binary.items.containsKey(name))throw new IOException("Duplicate inventory path");
                long size=directory?0:wire.readLong(),mtime=0;byte[] contentHash=null;
                if(!directory) {
                    mtime=wire.readLong();if(wire.readBoolean()){contentHash=new byte[32];wire.readFully(contentHash);}
                }
                binary.items.put(name,new BinaryInventory.Item(directory,size,mtime,contentHash));
            }
            if(wire.read()!=-1)throw new IOException("Trailing inventory data");
            data.setProperty("inventory-sha256",hex(expected));
        }
        return data;
    }

    private void storeInventory(Path path,Properties data)throws IOException {
        requireOutput(path);checkpoint("before-store:"+profile.relativize(path));
        try(FileOutputStream file=new FileOutputStream(path.toFile())) {
            java.security.MessageDigest hash=sha256();
            java.io.DataOutputStream wire=new java.io.DataOutputStream(new java.io.BufferedOutputStream(new java.security.DigestOutputStream(file,hash)));
            wire.writeInt(0x4e424933);wire.writeLong(Long.parseLong(data.getProperty("time")));wire.writeLong(Long.parseLong(data.getProperty("files")));wire.writeLong(Long.parseLong(data.getProperty("bytes")));
            wire.writeUTF(data.getProperty("sha256",""));java.util.List<Path> paths=inventoryPaths(data);wire.writeInt(paths.size());
            for(Path item:paths) {
                String name=item.toString();boolean dir="D".equals(data.getProperty("entry."+item));wire.writeUTF(name);wire.writeBoolean(dir);
                if(!dir) {
                    wire.writeLong(Long.parseLong(data.getProperty("entry."+item)));wire.writeLong(Long.parseLong(data.getProperty("mtime."+item)));
                    String value=data.getProperty("hash."+item,"?");wire.writeBoolean(!value.equals("?"));
                    if(!value.equals("?"))for(int i=0;i<64;i+=2)wire.writeByte(Integer.parseInt(value.substring(i,i+2),16));
                }
            }
            wire.flush();wire.write(hash.digest());wire.flush();file.getFD().sync();
        }
        checkpoint("store:"+profile.relativize(path));
    }

    /** Scratch receipts are not publications: a torn/missing one causes re-copy, never trust.
     *  Data and the final inventory are still fsynced before generation publication. */
    private void storeScratch(Path path,Properties data)throws IOException {
        requireOutput(path);checkpoint("before-store:"+profile.relativize(path));
        try(FileOutputStream out=new FileOutputStream(path.toFile())){data.store(out,null);}
        checkpoint("store:"+profile.relativize(path));
    }

    private void verifyMetadata(Manifest expected,Map<Path,BasicFileAttributes> entries)throws IOException {
        long files=0,bytes=0;
        if(expected.inventory!=null && inventoryCount(expected.inventory)!=entries.size())throw new IOException("Backup inventory differs");
        for(Map.Entry<Path,BasicFileAttributes> item:entries.entrySet()) {
            Path path=item.getKey();BasicFileAttributes attr=item.getValue();
            if(!attr.isDirectory()){if(!attr.isRegularFile())throw new IOException("Invalid backup file: "+path);files++;bytes+=attr.size();}
            if(expected.inventory!=null && !inventoryMatches(expected.inventory,path,attr))throw new IOException("Backup metadata differs: "+path);
        }
        if(files!=expected.files || bytes!=expected.bytes)throw new IOException("Backup counts differ");
    }

    private void verifySourceMetadata(Manifest expected,Map<Path,Path> entries)throws IOException {
        long files=0,bytes=0;
        if(expected.inventory!=null && inventoryCount(expected.inventory)!=entries.size())throw new IOException("Backup inventory differs");
        for(Map.Entry<Path,Path> item:entries.entrySet()) {
            Path file=item.getValue();
            if(file!=null) {
                BasicFileAttributes attr=Files.readAttributes(file,BasicFileAttributes.class,LinkOption.NOFOLLOW_LINKS);
                requireRegular(file,attr);files++;bytes+=attr.size();
                if(expected.inventory!=null && !inventoryMatches(expected.inventory,item.getKey(),attr))throw new IOException("Backup metadata differs");
            } else if(expected.inventory!=null && !"D".equals(expected.inventory.getProperty("entry."+item.getKey())))throw new IOException("Backup directory differs");
        }
        if(files!=expected.files || bytes!=expected.bytes)throw new IOException("Backup counts differ");
    }

    private static boolean inventoryMatches(Properties data,Path path,BasicFileAttributes attr) {
        if(data instanceof BinaryInventory) {
            BinaryInventory.Item item=((BinaryInventory)data).items.get(path.toString());
            return item!=null && item.directory==attr.isDirectory() && (item.directory || (attr.isRegularFile()&&attr.size()==item.size&&attr.lastModifiedTime().toMillis()==item.mtime));
        }
        if(attr.isDirectory())return "D".equals(data.getProperty("entry."+path));
        return attr.isRegularFile() && Long.toString(attr.size()).equals(data.getProperty("entry."+path))
            && Long.toString(attr.lastModifiedTime().toMillis()).equals(data.getProperty("mtime."+path));
    }

    private static int inventoryCount(Properties data){if(data instanceof BinaryInventory)return ((BinaryInventory)data).items.size();int count=0;for(Object key:data.keySet())if(key.toString().startsWith("entry."))count++;return count;}

    private java.util.List<Path> inventoryPaths(Properties data)throws IOException {
        ArrayList<Path> paths=new ArrayList<>();
        for(String key:data.stringPropertyNames())if(key.startsWith("entry."))paths.add(deltaPath(key.substring(6)));
        paths.sort(java.util.Comparator.comparing(path->path.toString().replace('\\','/')));
        return paths;
    }

    private String inventoryHash(Properties data)throws IOException {
        java.security.MessageDigest hash=sha256();
        for(Path path:inventoryPaths(data)) {
            String size=data.getProperty("entry."+path);
            if(!"D".equals(size)) {
                if(Long.parseLong(size)<0 || Long.parseLong(data.getProperty("mtime."+path))<0)throw new IOException("Invalid inventory metadata");
                String digest=data.getProperty("hash."+path,"?");
                if(!digest.equals("?")&&!digest.matches("[0-9a-f]{64}"))throw new IOException("Invalid inventory hash");
            }
            String row=path.toString().replace('\\','/')+"\0"+size+"\0"+data.getProperty("mtime."+path,"")+"\0"+data.getProperty("hash."+path,"?")+"\n";
            hash.update(row.getBytes(java.nio.charset.StandardCharsets.UTF_8));
        }
        return hex(hash.digest());
    }

    private String contentTreeHash(Properties data)throws IOException {
        java.security.MessageDigest hash=sha256();
        for(Path path:inventoryPaths(data)) {
            String digest="D".equals(data.getProperty("entry."+path))?"D":data.getProperty("hash."+path);
            if(digest==null || digest.equals("?"))return null;
            hash.update((path.toString().replace('\\','/')+"\0"+digest+"\n").getBytes(java.nio.charset.StandardCharsets.UTF_8));
        }
        return hex(hash.digest());
    }

    private Properties inventory(Map<Path,BasicFileAttributes> entries,Manifest old) {
        Properties data=new Properties();data.setProperty("format","2");
        for(Map.Entry<Path,BasicFileAttributes> item:entries.entrySet()) {
            Path path=item.getKey();BasicFileAttributes attr=item.getValue();
            data.setProperty("entry."+path,attr.isDirectory()?"D":Long.toString(attr.size()));
            if(!attr.isDirectory()) {
                data.setProperty("mtime."+path,Long.toString(attr.lastModifiedTime().toMillis()));
                String hash=copiedHashes.get(path);
                if(hash==null && old!=null && old.inventory!=null && inventoryMatches(old.inventory,path,attr))hash=old.inventory.getProperty("hash."+path);
                data.setProperty("hash."+path,hash==null?"?":hash);
            }
        }
        return data;
    }

    private boolean ownedQuarantine(Path path) {
        try {return isDirectory(path) && path.getFileName().toString().matches("Backups[.]damaged-[0-9a-f-]{36}")
            && path.getFileName().toString().equals(load(path.resolve("port-backup-quarantine")).getProperty("name"));}
        catch(IOException|IllegalArgumentException invalid){return false;}
    }

    private void quarantine()throws IOException {
        Path target=profile.resolve("Backups.damaged-"+java.util.UUID.randomUUID());
        Properties owner=new Properties();owner.setProperty("name",target.getFileName().toString());
        store(backups.resolve("port-backup-quarantine"),owner);
        move(backups,target); // The reverse delta and all its shared files move together.
    }

    /** Session state: <profile>/Backups/Neighborhoods.session.properties; running or clean. */
    private Path sessionMarker() {
        return backups.resolve("Neighborhoods.session.properties");
    }

    /** Read the existing recovery record's profile even if its target package is now missing. */
    public boolean hasLoadFailure(File state) throws IOException {
        Path record = new File(state, "neighborhood-recovery.properties").toPath();
        if (!exists(record)) return false;
        if (!Files.isRegularFile(record, LinkOption.NOFOLLOW_LINKS) || Files.size(record) > 8192)
            throw new IOException("Invalid neighborhood recovery record");
        Properties data = new Properties();
        try (FileInputStream in = new FileInputStream(record.toFile())) {
            data.load(in);
        }
        String failedProfile = data.getProperty("profile");
        return failedProfile != null && new File(failedProfile).getCanonicalFile()
                .equals(profile.toFile().getCanonicalFile());
    }

    /** Null permits mirroring. Failure records take priority so exactly one reason is logged. */
    public String holdReason(boolean loadFailure) throws IOException {
        if (loadFailure) { recordOutcome("held", null); return "load failure recorded"; }
        checkDirectories(backups);
        if (exists(damageHold())) {
            recordOutcome("held", "damaged live neighborhood; good backup retained");
            return "damaged live neighborhood; good backup retained";
        }
        Path marker = sessionMarker();
        if (!exists(marker)) return null; // First session of this profile.
        if (Files.isRegularFile(marker, LinkOption.NOFOLLOW_LINKS) && Files.size(marker) <= 1024) {
            Properties data = new Properties();
            try (FileInputStream in = new FileInputStream(marker.toFile())) {
                data.load(in);
            } catch (IllegalArgumentException invalid) {
                recordOutcome("held", null);
                return "previous session did not end cleanly";
            }
            if ("clean".equals(data.getProperty("state"))) return null;
        }
        recordOutcome("held", null);
        return "previous session did not end cleanly";
    }

    /** Call under the process guard, after deciding whether to refresh the backup. Returns the
     *  previous marker state ("clean", "running" for a running or unreadable marker, null when
     *  there was none) so a cancelled preparation can put the guard back exactly as it was. */
    public String beginSession() throws IOException {
        String previous = markerState();
        writeSession("running");
        return previous;
    }

    /** The engine never took over this session (a cancelled preparation): restore the marker the
     *  last real session left, so an early Back does not buy a one-start backup skip and a real
     *  unclean session stays guarded. Call under the same guard, before releasing it. */
    public void abandonSession(String previous) throws IOException {
        if (previous == null) Files.deleteIfExists(sessionMarker());
        else writeSession(previous);
    }

    private String markerState() throws IOException {
        Path marker = sessionMarker();
        if (!exists(marker)) return null;
        if (Files.isRegularFile(marker, LinkOption.NOFOLLOW_LINKS) && Files.size(marker) <= 1024) {
            try (FileInputStream in = new FileInputStream(marker.toFile())) {
                Properties data = new Properties();
                data.load(in);
                String state = data.getProperty("state");
                return "clean".equals(state) ? "clean" : "running";
            } catch (IllegalArgumentException invalid) {
                return "running";
            }
        }
        return "running";
    }

    /** Normal engine exit, or a background transition serialized with a completed native save. */
    public void finishSession() throws IOException {
        writeSession("clean");
    }

    private void writeSession(String state) throws IOException { // also restores a saved state
        checkDirectories(backups);
        Files.createDirectories(backups);
        Path temp = backups.resolve("Neighborhoods.session.properties.tmp");
        if (exists(temp) && !Files.isRegularFile(temp, LinkOption.NOFOLLOW_LINKS))
            throw new IOException("Invalid neighborhood session path");
        Properties data = new Properties();
        data.setProperty("state", state);
        try (FileOutputStream out = new FileOutputStream(temp.toFile())) {
            data.store(out, null);
            out.getFD().sync();
        }
        move(temp, sessionMarker());
    }

    public Status mirror(long timeoutMillis, Progress progress, Runnable update) throws IOException {
        long deadline = System.nanoTime() + TimeUnit.MILLISECONDS.toNanos(timeoutMillis);
        try {
            Status status = run(deadline, progress, update);
            if(status==Status.COMPLETE)try {
                Path note=backups.resolve("Neighborhoods.outcome");
                if(Files.isRegularFile(note,LinkOption.NOFOLLOW_LINKS) && Files.size(note)<=2048) {
                    Properties old=load(note);
                    if("complete".equals(old.getProperty("status"))){outcomeInMemory=old;return status;}
                }
            }catch(IOException|IllegalArgumentException unreadable){ /* Rewrite the advisory outcome. */ }
            recordOutcome(status == Status.LOW_SPACE ? "low-space"
                    : status == Status.HELD ? "held" : status == Status.NO_SOURCE ? "no-source" : "complete", null);
            return status;
        } catch (InterruptedIOException interrupted) {
            recordOutcome("partial", null);
            throw interrupted;
        } catch (IOException | RuntimeException failure) {
            recordOutcome("failed", failure.getMessage() == null ? failure.toString() : failure.getMessage());
            throw failure;
        }
    }

    /** The player-facing outcome of the last attempt, shown by the launcher's storage card. */
    public Properties lastOutcome() {
        // The safety record is authoritative even if power failed before the advisory outcome.
        if (exists(damageHold())) {
            Properties held = new Properties(); held.setProperty("status", "held");
            held.setProperty("detail", "damaged live neighborhood; good backup retained");
            return held;
        }
        if (outcomeInMemory != null) return outcomeInMemory;
        Properties data = new Properties();
        Path file = backups.resolve("Neighborhoods.outcome");
        if (!Files.isRegularFile(file, LinkOption.NOFOLLOW_LINKS) || file.toFile().length() > 2048) {
            if (exists(pending) || exists(part)) data.setProperty("status", "partial");
            return data;
        }
        try (FileInputStream in = new FileInputStream(file.toFile())) {
            data.load(in);
        } catch (IOException | IllegalArgumentException unreadable) {
            return new Properties();
        }
        if ((exists(pending) || exists(part)) && "complete".equals(data.getProperty("status"))) data.setProperty("status", "partial");
        return data;
    }

    /** Best effort: a failure to record the outcome must never fail the backup itself. */
    private void recordOutcome(String status, String detail) {
        outcomeInMemory = new Properties();
        outcomeInMemory.setProperty("status", status);
        if (detail != null) outcomeInMemory.setProperty("detail", detail);
        try {
            checkDirectories(backups);
            Files.createDirectories(backups);
            Properties data = new Properties();
            data.setProperty("time", Long.toString(System.currentTimeMillis()));
            data.setProperty("status", status);
            if (detail != null) data.setProperty("detail", detail.replace('\n', ' ').replace('\r', ' ')
                    .substring(0, Math.min(detail.length(), 200)).trim());
            Path temp = backups.resolve("Neighborhoods.outcome.tmp");
            requireOutput(temp);
            try (FileOutputStream out = new FileOutputStream(temp.toFile())) {
                data.store(out, null);
                out.getFD().sync();
            }
            move(temp, backups.resolve("Neighborhoods.outcome"));
        } catch (IOException | RuntimeException ignored) {
            /* The outcome note is advisory; the backup's own result stands. */
        }
    }

    /** Overridable for fixtures: no host test fills a real disk to force LOW_SPACE. */
    long usableSpace(Path path) { return path.toFile().getUsableSpace(); }

    private Path damageHold() { return profile.resolve("Backups/Neighborhoods.damage-hold"); }

    /** A cheap DBPF 1.x header/range check, only for changed neighborhood indexes.
     *  This is deliberately not a resource validator or a replacement for restore hashing. */
    private boolean validNeighborhoodHeader(Path file, BasicFileAttributes attr, long deadline) throws IOException {
        requireRegular(file, attr);
        if (attr.size() < 96) return false;
        byte[] header = new byte[96];
        try (FileInputStream in = new FileInputStream(file.toFile())) {
            int done = 0, count;
            while (done < header.length && (count = in.read(header, done, header.length - done)) != -1) {
                checkTime(deadline); contentRead(file, count); done += count;
            }
            if (done != header.length) return false;
        }
        if (header[0] != 'D' || header[1] != 'B' || header[2] != 'P' || header[3] != 'F') return false;
        long offset = headerU32(header, 40), size = headerU32(header, 44);
        return offset <= attr.size() && size <= attr.size() - offset && (size == 0 || offset >= 96);
    }

    private static long headerU32(byte[] header, int at) {
        return (header[at] & 255L) | (header[at+1] & 255L) << 8
            | (header[at+2] & 255L) << 16 | (header[at+3] & 255L) << 24;
    }

    /** Publish the hold before touching either complete generation. Once set it survives
     *  clean sessions, further starts and later deletion; only verified restore clears it. */
    private void holdDamagedNeighborhood(Path path, Manifest current) throws IOException {
        Properties data = new Properties();
        data.setProperty("path", path.toString());
        data.setProperty("generation", Long.toString(current.time));
        data.setProperty("reason", "invalid live DBPF header; current backup header valid");
        Path temp = backups.resolve("Neighborhoods.damage-hold.tmp");
        store(temp, data); move(temp, damageHold());
    }

    private static boolean indexPackage(Path path) {
        return path.getFileName().toString().toLowerCase(java.util.Locale.ROOT).endsWith("_neighborhood.package");
    }

    private Status run(long deadline, Progress progress, Runnable update) throws IOException {
        checkDirectories(backups);
        deleteTree(rotating);
        recoverRestore();
        if (exists(damageHold())) return Status.HELD;
        checkDirectories(live);
        if (!isDirectory(live)) return Status.NO_SOURCE;
        checkDirectories(mirror);
        Map<Path, BasicFileAttributes> source = scan(live, deadline);
        Map<Path, BasicFileAttributes> existing = scan(mirror, deadline);
        Manifest previous = readManifest(false, existing);
        checkTime(deadline);
        if ((previous==null && exists(manifest)) || exists(backups.resolve("Neighborhoods.damaged"))) {
            long total=0;for(BasicFileAttributes attr:source.values())if(attr.isRegularFile())total+=attr.size();
            if(total>usableSpace(backups)/2)return Status.LOW_SPACE;
            recordOutcome("partial",null);
            quarantine();progress.planned=progress.copied=0;return run(deadline,progress,update);
        }
        copiedHashes.clear();
        // Completed per-file receipts survive a killed pass until the manifest is published.
        if(isDirectory(part))for(Path path:source.keySet()) {
            Path temp=scratch(path), sidecar=temp.resolveSibling(temp.getFileName()+".src");
            if(!exists(temp) && Files.isRegularFile(sidecar,LinkOption.NOFOLLOW_LINKS) && Files.size(sidecar)<=2048)try {
                Properties receipt=load(sidecar);
                if("true".equals(receipt.getProperty("complete")) && existing.containsKey(path)
                    && receiptMatches(receipt,source.get(path)) && sameMetadata(source.get(path),existing.get(path)))
                    copiedHashes.put(path,receipt.getProperty("sha256"));
            }catch(IOException|IllegalArgumentException invalid){ /* Do not trust torn receipts. */ }
        }
        Manifest basis=previous;
        if(basis==null) {
            for(Path file:new Path[]{pending,this.previous.resolve("manifest")})try {
                Properties old=load(file);
                if("3".equals(old.getProperty("format")) || ("2".equals(old.getProperty("format")) && inventoryHash(old).equals(old.getProperty("inventory-sha256")))) {
                    basis=new Manifest(1,0,0,false,null);basis.inventory=old;break;
                }
            }catch(IOException|IllegalArgumentException ignored){ }
        }
        ArrayList<Path> obsolete = new ArrayList<>();
        for (Map.Entry<Path, BasicFileAttributes> item : existing.entrySet()) {
            checkTime(deadline);
            BasicFileAttributes original = source.get(item.getKey());
            if (original == null || original.isDirectory() != item.getValue().isDirectory()
                    || (!item.getValue().isDirectory() && !item.getValue().isRegularFile()))
                obsolete.add(item.getKey());
        }
        long files = 0, bytes = 0;
        ArrayList<Path> changed = new ArrayList<>();
        for (Map.Entry<Path, BasicFileAttributes> item : source.entrySet()) {
            checkTime(deadline);
            BasicFileAttributes original = item.getValue();
            if (original.isDirectory()) continue;
            requireRegular(live.resolve(item.getKey()), original);
            files++;
            bytes += original.size();
            BasicFileAttributes copy = existing.get(item.getKey());
            if (copy != null && copy.isRegularFile() && copy.size() == original.size()
                    && copy.lastModifiedTime().equals(original.lastModifiedTime())
                    && (previous!=null || copiedHashes.containsKey(item.getKey())
                        || (basis!=null && basis.inventory!=null && inventoryMatches(basis.inventory,item.getKey(),original)))) continue;
            changed.add(item.getKey());
            progress.planned += original.size();
        }
        // An absent package is a normal player deletion. New packages and already-invalid
        // backups keep the historical behavior. Read no payload at all on unchanged starts.
        if (previous != null) {
            for (Path path : changed) {
                BasicFileAttributes old = existing.get(path);
                if (indexPackage(path) && old != null && old.isRegularFile()
                        && !validNeighborhoodHeader(live.resolve(path), source.get(path), deadline)
                        && validNeighborhoodHeader(mirror.resolve(path), old, deadline)) {
                    holdDamagedNeighborhood(path, previous);
                    return Status.HELD;
                }
            }
        } else if (exists(this.previous.resolve("manifest"))) {
            // The pending inventory only authorizes copy reuse. A completed receipt may
            // already describe damaged bytes copied by an older release before it died.
            Manifest healthy = complete(true);
            if (healthy != null) {
                Map<Path, Path> originals = restoreSources(true);
                for (Path path : source.keySet()) {
                    Path old = originals.get(path);
                    if (old != null && indexPackage(path) && source.get(path).isRegularFile()
                            && !validNeighborhoodHeader(live.resolve(path),source.get(path),deadline)
                            && validNeighborhoodHeader(old,Files.readAttributes(old,BasicFileAttributes.class,LinkOption.NOFOLLOW_LINKS),deadline)) {
                        holdDamagedNeighborhood(path,healthy);
                        return Status.HELD;
                    }
                }
            }
        }
        // Scratch directories have a suffix distinct from file temps and sidecars.
        Map<Path, Boolean> retained = new LinkedHashMap<>();
        if(previous==null)for(Path path:copiedHashes.keySet()) {
            Path temp=scratch(path), sidecar=temp.resolveSibling(temp.getFileName()+".src");
            retained.put(sidecar,true);
            for(Path dir=temp.getParent();!dir.equals(part);dir=dir.getParent())retained.put(dir,true);
        }
        for (Path path : changed) {
            Path temp = part;
            if (path.getParent() != null)
                for (Path directory : path.getParent()) temp = temp.resolve(directory.toString() + ".dir");
            temp = temp.resolve(path.getFileName().toString() + ".tmp");
            Path sidecar = temp.resolveSibling(temp.getFileName().toString() + ".src");
            BasicFileAttributes original = source.get(path);
            boolean valid = false;
            checkDirectories(temp.getParent());
            if (Files.isRegularFile(temp, LinkOption.NOFOLLOW_LINKS)
                    && Files.isRegularFile(sidecar, LinkOption.NOFOLLOW_LINKS) && Files.size(sidecar) <= 1024) {
                Properties data = new Properties();
                try (FileInputStream in = new FileInputStream(sidecar.toFile())) {
                    data.load(in);
                    long length = Files.size(temp);
                    valid = Long.toString(original.size()).equals(data.getProperty("size"))
                            && Long.toString(original.lastModifiedTime().toMillis()).equals(data.getProperty("mtime"))
                            && length <= original.size()
                            && (data.getProperty("sha256")==null || digest(live.resolve(path), deadline).equals(data.getProperty("sha256")))
                            && prefixMatches(temp, live.resolve(path), deadline);
                    if (valid) progress.planned -= length;
                } catch (IOException | IllegalArgumentException invalid) {
                    // A torn or malformed sidecar cannot authorize a resume.
                }
            }
            if (valid) {
                retained.put(temp, true);
                retained.put(sidecar, true);
                for (Path dir = temp.getParent(); !dir.equals(part); dir = dir.getParent()) retained.put(dir, true);
            }
        }
        ArrayList<Path> scratch = new ArrayList<>(scan(part, deadline).keySet());
        Collections.reverse(scratch);
        for (Path path : scratch) if (!retained.containsKey(part.resolve(path))) Files.delete(part.resolve(path));
        if (retained.isEmpty()) Files.deleteIfExists(part); // Keeps the unchanged early return reachable.
        Path space = isDirectory(backups) ? backups : profile;
        checkTime(deadline);
        if (previous != null && previous.files == files && previous.bytes == bytes && changed.isEmpty()
                && obsolete.isEmpty() && !exists(part) && source.keySet().equals(existing.keySet())) {
            if(previous.inventory!=null && "2".equals(previous.inventory.getProperty("format"))) {
                Path upgrade=backups.resolve("Neighborhoods.inventory-upgrade.tmp");storeInventory(upgrade,previous.inventory);move(upgrade,manifest);
            }
            return Status.COMPLETE;
        }

        if (progress.planned > usableSpace(space) / 2) return Status.LOW_SPACE;

        recordOutcome("partial",null); // Intent precedes generation rotation/publication, not a read-only scan.
        Files.createDirectories(backups);
        if (previous != null) {
            // An old release could even publish a bad retry. Before discarding its
            // predecessor, check indexes that have a distinct, preserved delta file.
            for (Path path : existing.keySet()) if (indexPackage(path) && existing.get(path).isRegularFile()) {
                Path old = this.previous.resolve("Neighborhoods").resolve(path);
                if (Files.isRegularFile(old,LinkOption.NOFOLLOW_LINKS)
                        && !validNeighborhoodHeader(mirror.resolve(path),existing.get(path),deadline)) {
                    Manifest older = complete(true);
                    if (older != null && old.equals(restoreSources(true).get(path))
                            && validNeighborhoodHeader(old,Files.readAttributes(old,BasicFileAttributes.class,LinkOption.NOFOLLOW_LINKS),deadline)) {
                        // A verified restore may have repaired live while the published
                        // mirror is still bad. Preserve the delta intact before rebuilding.
                        BasicFileAttributes repaired = source.get(path);
                        if (repaired != null && repaired.isRegularFile()
                                && validNeighborhoodHeader(live.resolve(path),repaired,deadline)) {
                            if (bytes > usableSpace(backups)/2) return Status.LOW_SPACE;
                            quarantine();
                            progress.planned=progress.copied=0;
                            return run(deadline,progress,update);
                        }
                        holdDamagedNeighborhood(path,older);
                        return Status.HELD;
                    }
                }
            }
            long oldFiles = 0, oldBytes = 0;
            for (BasicFileAttributes old : existing.values())
                if (!old.isDirectory()) { oldFiles++; oldBytes += old.size(); }
            if (oldFiles == previous.files && oldBytes == previous.bytes) rotate(previous, existing, source, deadline);
            else if (complete(true) == null) deleteTree(this.previous); // Neither generation is restorable: rebuild.
        }
        workInventory=inventory(source,basis);
        activeDelta = delta();
        if (activeDelta != null) {
            // Retries may discover additional source files. Publish their exclusion before I/O.
            for (Path path : source.keySet())
                if (!activeDelta.containsKey("entry." + path)) activeDelta.setProperty("added." + path, "true");
            store(this.previous.resolve("delta.tmp"), activeDelta);
            move(this.previous.resolve("delta.tmp"), this.previous.resolve("delta"));
        }
        // Withdraw the old manifest before touching its tree. The pending file survives interruption.
        if (exists(manifest)) move(manifest, pending);
        else if (!exists(pending)) Files.createFile(pending);
        Files.createDirectories(mirror);
        Collections.reverse(obsolete); // Children precede their parent directories.
        for (Path path : obsolete) {
            checkTime(deadline);
            preserve(path);
            Files.deleteIfExists(mirror.resolve(path));
        }
        for (Map.Entry<Path, BasicFileAttributes> item : source.entrySet()) {
            checkTime(deadline);
            if (item.getValue().isDirectory()) Files.createDirectories(mirror.resolve(item.getKey()));
        }
        update.run();
        byte[] buffer = new byte[BUFFER_SIZE];
        Files.createDirectories(part);
        for (Path path : changed)
            copy(live.resolve(path), mirror.resolve(path), source.get(path), buffer, deadline, progress, update);
        checkTime(deadline);
        // Content was hashed while changed bytes were copied. The final pass is metadata only.
        Map<Path, BasicFileAttributes> fresh = scan(live, deadline);
        if(!fresh.keySet().equals(source.keySet()))throw new IOException("Save tree changed during backup");
        for(Path path:source.keySet())if(!sameMetadata(source.get(path),fresh.get(path)))throw new IOException("Save changed during backup: "+path);
        for(Map.Entry<Path,String> item:copiedHashes.entrySet())workInventory.setProperty("hash."+item.getKey(),item.getValue());
        writeManifest(files,bytes,workInventory);
        deleteTree(part);
        return Status.COMPLETE;
    }

    /** Publish a durable reverse-delta inventory before withdrawing current. Only changed
     * old files move to the delta; unchanged files remain shared with current. On retry
     * current is incomplete, so this inventory and all already preserved files survive.
     */
    private void rotate(Manifest expected, Map<Path, BasicFileAttributes> entries,
            Map<Path, BasicFileAttributes> source, long deadline) throws IOException {
        Files.createDirectory(rotating);
        Files.createDirectory(rotating.resolve("Neighborhoods"));
        Properties index = new Properties();
        long files = 0, bytes = 0;
        for (Map.Entry<Path, BasicFileAttributes> item : entries.entrySet()) {
            checkTime(deadline);
            BasicFileAttributes attr = item.getValue();
            if (!attr.isDirectory()) {
                requireRegular(mirror.resolve(item.getKey()), attr);
                files++;
                bytes += attr.size();
            }
            index.setProperty("entry." + item.getKey(), attr.isDirectory() ? "D" : Long.toString(attr.size()));
        }
        if (files != expected.files || bytes != expected.bytes)
            throw new IOException("Backup contents differ from its manifest");
        // Recording the original inventory also excludes additions on interrupted retries.
        for (Path path : source.keySet())
            if (!entries.containsKey(path)) index.setProperty("added." + path, "true");
        store(rotating.resolve("delta"), index);
        Properties data = new Properties();
        data.setProperty("time", Long.toString(expected.time));
        data.setProperty("files", Long.toString(expected.files));
        data.setProperty("bytes", Long.toString(expected.bytes));
        if(expected.hash!=null)data.setProperty("sha256",expected.hash);
        // Even a pre-inventory generation needs metadata on its reverse delta: a killed
        // first upgrade must not turn every unchanged legacy file into a fresh copy.
        Properties oldInventory=expected.inventory==null?inventory(entries,null):expected.inventory;
        for(String key:oldInventory.stringPropertyNames())if(key.startsWith("entry.")||key.startsWith("mtime.")||key.startsWith("hash."))data.setProperty(key,oldInventory.getProperty(key));
        data.setProperty("format","2");data.setProperty("inventory-sha256",inventoryHash(data));
        store(rotating.resolve("manifest"), data);
        checkTime(deadline);
        deleteTree(previous); // Current is still complete throughout rotation.
        move(rotating, previous);
    }

    private void store(Path path, Properties data) throws IOException {
        requireOutput(path);
        checkpoint("before-store:" + profile.relativize(path));
        try (FileOutputStream out = new FileOutputStream(path.toFile())) {
            data.store(out, null);
            out.getFD().sync();
        }
        checkpoint("store:" + profile.relativize(path));
    }

    private Properties delta() throws IOException {
        Path path = previous.resolve("delta");
        checkDirectories(previous);
        if (!Files.isRegularFile(path, LinkOption.NOFOLLOW_LINKS)) return null;
        Properties data = new Properties();
        try (FileInputStream in = new FileInputStream(path.toFile())) { data.load(in); }
        return data;
    }

    private Path deltaPath(String name) throws IOException {
        Path path = mirror.getFileSystem().getPath(name);
        if (path.isAbsolute() || path.getRoot() != null || path.toString().isEmpty() || !path.normalize().equals(path)
                || path.startsWith("..")) throw new IOException("Invalid delta path");
        return path;
    }

    private void preserve(Path path) throws IOException {
        Properties index = activeDelta;
        if (index == null || !index.containsKey("entry." + path)
                || "D".equals(index.getProperty("entry." + path))) return;
        Path target = previous.resolve("Neighborhoods").resolve(path);
        checkDirectories(target.getParent());
        if (exists(target)) return; // Already preserved by this interrupted pass.
        Path old = mirror.resolve(path);
        if (!Files.isRegularFile(old, LinkOption.NOFOLLOW_LINKS))
            throw new IOException("Missing previous-generation file: " + path);
        Files.createDirectories(target.getParent());
        move(old, target);
    }

    /** A null source denotes a directory, including an empty directory removed by this pass. */
    private Map<Path, Path> restoreSources(boolean older) throws IOException {
        Map<Path, Path> result = new LinkedHashMap<>();
        Properties index = older ? delta() : null;
        Path tree = older ? previous.resolve("Neighborhoods") : mirror;
        if (index == null) {
            for (Map.Entry<Path, BasicFileAttributes> item : scan(tree, NO_DEADLINE).entrySet()) {
                if (!item.getValue().isDirectory()) requireRegular(tree.resolve(item.getKey()), item.getValue());
                result.put(item.getKey(), item.getValue().isDirectory() ? null : tree.resolve(item.getKey()));
            }
        } else {
            ArrayList<String> names = new ArrayList<>(index.stringPropertyNames());
            Collections.sort(names);
            for (String key : names) {
                if (!key.startsWith("entry.")) continue;
                Path path = deltaPath(key.substring(6));
                if ("D".equals(index.getProperty(key))) { result.put(path, null); continue; }
                Path file = tree.resolve(path);
                if (!exists(file)) file = mirror.resolve(path);
                checkDirectories(file.getParent());
                if (!Files.isRegularFile(file, LinkOption.NOFOLLOW_LINKS)
                        || Files.size(file) != Long.parseLong(index.getProperty(key)))
                    throw new IOException("Previous generation is incomplete: " + path);
                result.put(path, file);
            }
        }
        return result;
    }

    private String verifyGeneration(Manifest expected, Map<Path, Path> sources) throws IOException {
        long files = 0, bytes = 0;
        for (Path path : sources.values()) if (path != null) { files++; bytes += Files.size(path); }
        String hash = verifiedTreeHash(expected,sources);
        if (files != expected.files || bytes != expected.bytes
                || (expected.hash != null && !expected.hash.equals(hash)))
            throw new IOException("Backup contents differ from its manifest");
        return hash;
    }

    /** Finishes publication if a restore stopped between the two directory renames. The backup's
     *  own scratch tree (part) stays: an interrupted backup resumes from its synced copies, and
     *  mirror() prunes whatever no sidecar authorizes. */
    public void recoverRestore() throws IOException {
        recoverLocalRestore();
        // Old launchers published archived restores beside their source. Only an
        // owned quarantine with an interrupted publication can supply missing live.
        if (!exists(live) && isDirectory(profile)) try (java.nio.file.DirectoryStream<Path> dirs =
                Files.newDirectoryStream(profile, "Backups.damaged-*")) {
            for (Path dir : dirs) if (ownedQuarantine(dir) && exists(dir.resolve("Neighborhoods.restore-manifest"))) {
                new NeighborhoodBackup(profile, live, dir).recoverLocalRestore();
                if (exists(live)) break;
            }
        }
    }

    private void recoverLocalRestore() throws IOException {
        if (!isDirectory(backups)) return;
        checkDirectories(backups);
        Path publication=backups.resolve("Neighborhoods.restore-manifest");
        if(!exists(ready) && Files.isRegularFile(publication,LinkOption.NOFOLLOW_LINKS)) {
            Properties receipt=load(publication);
            if("2".equals(receipt.getProperty("protocol"))) {
                String name=receipt.getProperty("displaced","");
                if (!exists(live) && isDirectory(staging)) {
                    // A restore into an empty profile died after syncing the receipt.
                    move(staging,ready); // The normal hash check below still applies.
                } else if (name.matches("Neighborhoods[.]replaced(?:-[0-9a-f-]{36})?") && !exists(staging) && isDirectory(backups.resolve(name))) {
                    if (exists(live)) finishRestore(receipt);
                    else {
                        checkDirectories(live);
                        Files.createDirectories(live.getParent());
                        move(backups.resolve(name),live);
                        Files.delete(publication);
                    }
                }
                else Files.delete(publication); // Died before displacement: original live is authoritative.
            }
        }
        if (exists(ready)) {
            checkDirectories(ready);
            Path receipt = backups.resolve("Neighborhoods.restore-manifest");
            Properties data = new Properties();
            if (!exists(receipt)) {
                // Upgrade from the older restore protocol, which had no integrity receipt.
                // Its fixed replaced directory is the exact pre-restore live tree.
                checkDirectories(live);
                checkDirectories(replaced);
                if (!exists(live) && isDirectory(replaced)) move(replaced, live);
                if (!exists(live)) {
                    Map<Path, Path> candidate = new LinkedHashMap<>();
                    for (Map.Entry<Path, BasicFileAttributes> item : scan(ready, NO_DEADLINE).entrySet())
                        candidate.put(item.getKey(), item.getValue().isDirectory() ? null : ready.resolve(item.getKey()));
                    String hash = treeHash(candidate);
                    for (Manifest generation : generations()) {
                        if (hash.equals(treeHash(restoreSources(generation.previous)))) { move(ready, live); return; }
                    }
                    throw new IOException("Unverified legacy restore retained; live save was not replaced");
                }
                move(ready, backups.resolve("Neighborhoods.restore-unverified-" + java.util.UUID.randomUUID()));
                return;
            }
            if (!Files.isRegularFile(receipt, LinkOption.NOFOLLOW_LINKS) || Files.size(receipt) > 1024)
                throw new IOException("Restore publication has no integrity receipt; recovery copies retained");
            try (FileInputStream in = new FileInputStream(receipt.toFile())) { data.load(in); }
            Map<Path, Path> staged = new LinkedHashMap<>();
            for (Map.Entry<Path, BasicFileAttributes> item : scan(ready, NO_DEADLINE).entrySet())
                staged.put(item.getKey(), item.getValue().isDirectory() ? null : ready.resolve(item.getKey()));
            if (!treeHash(staged).equals(data.getProperty("sha256"))) {
                // A damaged staged restore must not shadow the displaced good live save.
                String name = data.getProperty("displaced", "");
                if (!name.matches("Neighborhoods[.]replaced(?:-[0-9a-fA-F-]{36})?"))
                    throw new IOException("Restore publication is damaged; recovery copies retained");
                Path rollback = backups.resolve(name);
                checkDirectories(live);
                checkDirectories(rollback);
                if (!exists(live)) {
                    if (!isDirectory(rollback)) throw new IOException("Restore rollback is unavailable; recovery copies retained");
                    move(rollback, live);
                }
                move(ready, backups.resolve("Neighborhoods.restore-damaged-" + java.util.UUID.randomUUID()));
                return;
            }
            checkDirectories(live);
            if (!exists(live)) {
                Files.createDirectories(live.getParent());
                move(ready, live);
                if("2".equals(data.getProperty("protocol")))finishRestore(data);
            } else {
                deleteTree(ready);
                Files.deleteIfExists(receipt);
            }
        }
        deleteTree(staging);
        deleteTree(rotating);
    }

    public void restore(Manifest expected) throws IOException { restore(expected,new Progress(),()->{}); }

    public void restore(Manifest expected,Progress progress,Runnable update)throws IOException {
        NeighborhoodBackup owner = this;
        if(expected!=null && expected.ownerRoot!=null && !expected.ownerRoot.equals(backups)) {
            if(!ownedQuarantine(expected.ownerRoot))throw new IOException("Invalid archived backup root");
            owner = new NeighborhoodBackup(profile,live,expected.ownerRoot);
        }
        verificationProgress=progress;verificationUpdate=update;
        try { restoreVerified(owner,expected,progress,update); }
        finally { verificationProgress=null;verificationUpdate=null; }
    }

    private void restoreVerified(NeighborhoodBackup owner,Manifest expected,Progress progress,Runnable update)throws IOException {
        activeDelta = null;
        Manifest current = expected == null ? null : owner.complete(expected.previous);
        if (expected == null || !expected.matches(current)) throw new IOException("Backup is incomplete or has changed");
        recoverRestore();
        checkDirectories(live);
        checkDirectories(backups);
        Files.createDirectories(backups);
        Map<Path, Path> entries = owner.restoreSources(expected.previous);
        progress.planned=current.bytes*5;progress.copied=0;update.run();
        String expectedHash;
        try {expectedHash = verifyGeneration(current, entries);}
        catch(IOException damaged) {
            if(!current.previous)try {Properties flag=new Properties();flag.setProperty("time",Long.toString(current.time));store(owner.backups.resolve("Neighborhoods.damaged"),flag);}
            catch(IOException noteFailure){damaged.addSuppressed(noteFailure);}
            throw damaged;
        }
        if (current.bytes > usableSpace(backups)) throw new IOException("Not enough free space to restore neighborhoods");
        Files.createDirectories(live.getParent());
        Files.createDirectory(staging);
        Path displaced = replaced;
        try {
            byte[] buffer = new byte[BUFFER_SIZE];
            deleteTree(part); // A restore never resumes a backup copy: the mirror tree is the source.
            Files.createDirectory(part);
            for (Map.Entry<Path, Path> item : entries.entrySet()) {
                Path target = staging.resolve(item.getKey());
                if (item.getValue() == null) Files.createDirectories(target);
                else {
                    Files.createDirectories(target.getParent());
                    copy(item.getValue(), target, Files.readAttributes(item.getValue(), BasicFileAttributes.class,
                            LinkOption.NOFOLLOW_LINKS), buffer, NO_DEADLINE, progress, update);
                }
            }
            Files.delete(part);
            // Verify staging, then retain every displaced live save. Never recycle recovery data.
            Map<Path, Path> staged = new LinkedHashMap<>();
            for (Map.Entry<Path, Path> item : entries.entrySet())
                staged.put(item.getKey(), item.getValue() == null ? null : staging.resolve(item.getKey()));
            if (!expectedHash.equals(treeHash(staged)) || !expectedHash.equals(treeHash(entries)))
                throw new IOException("Restore copy differs from the verified backup");
            if (exists(displaced)) displaced = backups.resolve("Neighborhoods.replaced-" + java.util.UUID.randomUUID());
            Properties receipt = new Properties();
            receipt.setProperty("sha256", expectedHash);
            receipt.setProperty("protocol","2");
            receipt.setProperty("displaced", displaced.getFileName().toString());
            receipt.setProperty("owner",java.util.UUID.randomUUID().toString());
            store(backups.resolve("Neighborhoods.restore-manifest.tmp"), receipt);
            move(backups.resolve("Neighborhoods.restore-manifest.tmp"), backups.resolve("Neighborhoods.restore-manifest"));
            move(staging, ready);
            if (exists(live)) {
                move(live, displaced);
            }
            move(ready, live);
            finishRestore(receipt);
        } catch (IOException failure) {
            try {
                // On an ordinary rename failure put the original back immediately.
                if (!exists(live) && exists(ready) && isDirectory(displaced)) move(displaced,live);
                if (exists(live)) deleteTree(ready);
                deleteTree(staging);
                deleteTree(part);
            } catch (IOException cleanup) {
                failure.addSuppressed(cleanup);
            }
            throw failure;
        }
    }

    private void ownDisplaced(Path tree,Properties receipt)throws IOException {
        if(tree.equals(replaced))return; // Preserve the fixed legacy recovery tree indefinitely.
        if(!tree.getParent().equals(backups) || !tree.getFileName().toString().matches("Neighborhoods[.]replaced-[0-9a-f-]{36}"))throw new IOException("Invalid displaced-tree path");
        Path marker=tree.resolve(".port-restore-owner");
        if(exists(marker) && !receipt.getProperty("owner").equals(load(marker).getProperty("owner")))return;
        Properties mark=new Properties();mark.setProperty("owner",receipt.getProperty("owner"));
        store(marker,mark);
        Path ledger=backups.resolve("Neighborhoods.restore-owned");
        Properties owned=Files.isRegularFile(ledger,LinkOption.NOFOLLOW_LINKS)?load(ledger):new Properties();
        owned.setProperty(tree.getFileName().toString(),receipt.getProperty("owner"));
        store(backups.resolve("Neighborhoods.restore-owned.tmp"),owned);
        move(backups.resolve("Neighborhoods.restore-owned.tmp"),ledger);
    }

    private void finishRestore(Properties receipt)throws IOException {
        Map<Path,Path> published=new LinkedHashMap<>();
        for(Map.Entry<Path,BasicFileAttributes> item:scan(live,NO_DEADLINE).entrySet())published.put(item.getKey(),item.getValue().isDirectory()?null:live.resolve(item.getKey()));
        if(!treeHash(published).equals(receipt.getProperty("sha256")))throw new IOException("Published restore differs; displaced saves retained");
        // Retention bookkeeping must never stand between the two publication renames.
        try { retainDisplaced(receipt); }
        catch (IOException | IllegalArgumentException unavailable) {
            // The restore is verified. Leave unregistered copies alone on ledger failure.
        }
        // Keep the receipt until after clearing: recovery can repeat verification after death
        // at either boundary, and a failed/torn restore can never release the damage hold.
        checkpoint("before-clear-damage-hold");
        Files.deleteIfExists(damageHold());
        checkpoint("clear-damage-hold");
        Files.deleteIfExists(backups.resolve("Neighborhoods.restore-manifest"));
    }

    private void retainDisplaced(Properties receipt)throws IOException {
        String displaced = receipt.getProperty("displaced","");
        if (displaced.matches("Neighborhoods[.]replaced-[0-9a-f-]{36}") && isDirectory(backups.resolve(displaced))) {
            ownDisplaced(backups.resolve(displaced),receipt);
        }
        Path ledger=backups.resolve("Neighborhoods.restore-owned");
        if(Files.isRegularFile(ledger,LinkOption.NOFOLLOW_LINKS)) {
            Properties owned=load(ledger);String newest=receipt.getProperty("displaced","");
            // Only a completed restore with a real, port-owned newest displacement authorizes pruning.
            if(owned.containsKey(newest) && ownsDisplaced(backups.resolve(newest),owned.getProperty(newest))) {
                for(String name:new ArrayList<>(owned.stringPropertyNames()))if(!name.equals(newest)) {
                    Path tree=backups.resolve(name);
                    if(ownsDisplaced(tree,owned.getProperty(name)))deleteTree(tree);
                    if(!exists(tree))owned.remove(name);
                }
                store(backups.resolve("Neighborhoods.restore-owned.tmp"),owned);
                move(backups.resolve("Neighborhoods.restore-owned.tmp"),ledger);
            }
        }
    }

    private boolean ownsDisplaced(Path path,String token) {
        try {return path.getParent().equals(backups) && path.getFileName().toString().matches("Neighborhoods[.]replaced-[0-9a-f-]{36}")
            && isDirectory(path) && token!=null && token.equals(load(path.resolve(".port-restore-owner")).getProperty("owner"));}
        catch(IOException|IllegalArgumentException invalid){return false;}
    }

    private String copy(Path source, Path target, BasicFileAttributes original, byte[] buffer, long deadline,
            Progress progress, Runnable update) throws IOException {
        // A real save named <file>.tmp lives outside this scratch tree.
        Path relative = (target.startsWith(mirror) ? mirror : staging).relativize(target);
        Path temp = part;
        if (relative.getParent() != null)
            for (Path directory : relative.getParent()) temp = temp.resolve(directory.toString() + ".dir");
        Files.createDirectories(temp);
        temp = temp.resolve(relative.getFileName().toString() + ".tmp");
        Path sidecar = temp.resolveSibling(temp.getFileName().toString() + ".src");
        Properties data = new Properties();
        data.setProperty("size", Long.toString(original.size()));
        data.setProperty("mtime", Long.toString(original.lastModifiedTime().toMillis()));
        java.security.MessageDigest streamed=sha256();
        String hash;
        try {
            long offset = exists(temp) ? Files.size(temp) : 0;
            // Persist identity before copying: even SIGKILL can resume after verifying every prefix byte.
            if (offset > original.size() || !prefixMatches(temp, source, deadline)) {
                Files.delete(temp); offset = 0;
            }
            storeScratch(sidecar, data);
            boolean resumed=offset>0;
            if(resumed) {
                // Feed the verified retained prefix to the same digest as the new tail.
                try(FileInputStream prefix=new FileInputStream(temp.toFile())){int n;while((n=prefix.read(buffer))!=-1){contentRead(temp,n);streamed.update(buffer,0,n);}}
            }
            requireOutput(temp);
            try (FileInputStream in = new FileInputStream(source.toFile());
                    FileOutputStream out = new FileOutputStream(temp.toFile(), true)) {
                try {
                    checkTime(deadline);
                    // FileInputStream's channel positions without reading the skipped prefix.
                    in.getChannel().position(offset);
                    int read;
                    while ((read = in.read(buffer)) != -1) {
                        checkTime(deadline);
                        contentRead(source,read);
                        out.write(buffer, 0, read);
                        streamed.update(buffer,0,read);
                        checkpoint("copy:" + profile.relativize(temp));
                        progress.copied += read;
                        update.run();
                    }
                    checkTime(deadline);
                    hash=hex(streamed.digest());
                    BasicFileAttributes now = Files.readAttributes(source, BasicFileAttributes.class, LinkOption.NOFOLLOW_LINKS);
                    if (Files.size(temp) != original.size() || now.size() != original.size()
                            || !now.lastModifiedTime().equals(original.lastModifiedTime())
                            || (resumed && (!hash.equals(digest(temp, deadline)) || !hash.equals(digest(source, deadline)))))
                        throw new IOException("Save changed while it was copied: " + source);
                    Files.setLastModifiedTime(temp, original.lastModifiedTime());
                    out.flush();
                    out.getFD().sync();
                } catch (InterruptedIOException interrupted) {
                    out.flush();
                    out.getFD().sync();
                    data.setProperty("length", Long.toString(Files.size(temp)));
                    store(sidecar, data);
                    throw interrupted;
                }
            }
            checkTime(deadline);
            data.setProperty("sha256",hash);data.setProperty("complete","true");
            storeScratch(sidecar,data);
            if (target.startsWith(mirror)) preserve(mirror.relativize(target));
            move(temp, target);
            if (target.startsWith(mirror)) {copiedHashes.put(mirror.relativize(target),hash);return hash;}
            Files.deleteIfExists(sidecar);
            if (target.startsWith(mirror)) return hash; // mirror() deletes the whole scratch tree at its end.
            // Restore still requires Files.delete(part) to see an empty scratch root.
            for (Path dir = temp.getParent(); !dir.equals(part); dir = dir.getParent()) {
                try (java.nio.file.DirectoryStream<Path> entries = Files.newDirectoryStream(dir)) {
                    if (entries.iterator().hasNext()) break;
                }
                Files.delete(dir);
            }
            return hash;
        } catch (InterruptedIOException interrupted) {
            throw interrupted;
        } catch (IOException failure) {
            try {
                Files.deleteIfExists(temp);
                Files.deleteIfExists(sidecar);
            } catch (IOException cleanup) { failure.addSuppressed(cleanup); }
            throw failure;
        }
    }

    private void writeManifest(long files, long bytes, Properties data) throws IOException {
        data.setProperty("time",Long.toString(System.currentTimeMillis()));data.setProperty("files",Long.toString(files));data.setProperty("bytes",Long.toString(bytes));
        data.setProperty("inventory-sha256",inventoryHash(data));
        String hash=contentTreeHash(data);if(hash!=null)data.setProperty("sha256",hash);
        if(!Files.isRegularFile(pending,LinkOption.NOFOLLOW_LINKS))throw new IOException("Invalid manifest path");
        storeInventory(pending,data);move(pending,manifest);
    }

    private Path scratch(Path relative) {
        Path temp=part;
        if(relative.getParent()!=null)for(Path dir:relative.getParent())temp=temp.resolve(dir.toString()+".dir");
        return temp.resolve(relative.getFileName()+".tmp");
    }

    private static boolean sameMetadata(BasicFileAttributes a,BasicFileAttributes b) {
        return a.isDirectory()==b.isDirectory() && (a.isDirectory() || (a.isRegularFile()&&b.isRegularFile()&&a.size()==b.size()&&a.lastModifiedTime().equals(b.lastModifiedTime())));
    }

    private static boolean receiptMatches(Properties data,BasicFileAttributes attr) {
        return attr.isRegularFile() && Long.toString(attr.size()).equals(data.getProperty("size"))
            && Long.toString(attr.lastModifiedTime().toMillis()).equals(data.getProperty("mtime"))
            && data.getProperty("sha256","").matches("[0-9a-f]{64}");
    }

    private static Map<Path, BasicFileAttributes> scan(Path root, long deadline) throws IOException {
        Map<Path, BasicFileAttributes> entries = new LinkedHashMap<>();
        checkTime(deadline);
        if (!exists(root)) return entries;
        Files.walkFileTree(root, new SimpleFileVisitor<Path>() {
            @Override public FileVisitResult preVisitDirectory(Path path, BasicFileAttributes attrs) throws IOException {
                if (path.equals(root)) return FileVisitResult.CONTINUE;
                return visitFile(path, attrs);
            }

            @Override public FileVisitResult visitFile(Path path, BasicFileAttributes attrs) throws IOException {
                checkTime(deadline);
                entries.put(root.relativize(path), attrs);
                return FileVisitResult.CONTINUE;
            }
        });
        return entries;
    }

    private static void deleteTree(Path path) throws IOException {
        ArrayList<Path> entries = new ArrayList<>(scan(path, NO_DEADLINE).keySet());
        Collections.reverse(entries);
        for (Path entry : entries) Files.delete(path.resolve(entry));
        Files.deleteIfExists(path);
    }

    private void checkDirectories(Path path) throws IOException {
        for (Path dir = path; dir.startsWith(profile); dir = dir.getParent())
            if (exists(dir) && !isDirectory(dir)) throw new IOException("Invalid directory: " + dir);
    }

    private static void checkTime(long deadline) throws InterruptedIOException {
        if (Thread.currentThread().isInterrupted() || (deadline != NO_DEADLINE && System.nanoTime() - deadline >= 0))
            throw new InterruptedIOException("Neighborhood backup timed out or was cancelled");
    }

    private static void requireRegular(Path path, BasicFileAttributes attrs) throws IOException {
        if (!attrs.isRegularFile()) throw new IOException("Invalid save file: " + path);
    }

    private static boolean exists(Path path) {
        return Files.exists(path, LinkOption.NOFOLLOW_LINKS);
    }

    private static boolean isDirectory(Path path) {
        return Files.isDirectory(path, LinkOption.NOFOLLOW_LINKS);
    }

    /** Fixture boundary: production does no extra work. A killed process cannot execute cleanup. */
    void checkpoint(String phase) throws IOException { }

    private static void requireOutput(Path path) throws IOException {
        if (exists(path) && !Files.isRegularFile(path, LinkOption.NOFOLLOW_LINKS))
            throw new IOException("Invalid output path: " + path);
    }

    private void move(Path from, Path to) throws IOException {
        checkpoint("before-move:" + profile.relativize(from));
        // All publications are sibling/same-volume renames. Never fall back to a partial copy.
        Files.move(from, to, StandardCopyOption.ATOMIC_MOVE, StandardCopyOption.REPLACE_EXISTING);
        checkpoint("move:" + profile.relativize(from));
    }

    private static java.security.MessageDigest sha256() {
        try { return java.security.MessageDigest.getInstance("SHA-256"); }
        catch (java.security.NoSuchAlgorithmException impossible) { throw new AssertionError(impossible); }
    }

    private static String hex(byte[] bytes) {
        char[] text=new char[bytes.length*2];
        final String digits="0123456789abcdef";
        for(int i=0;i<bytes.length;i++){int value=bytes[i]&255;text[2*i]=digits.charAt(value>>>4);text[2*i+1]=digits.charAt(value&15);}
        return new String(text);
    }

    private String digest(Path path, long deadline) throws IOException {
        if (!Files.isRegularFile(path, LinkOption.NOFOLLOW_LINKS)) throw new IOException("Invalid save file: " + path);
        java.security.MessageDigest digest = sha256();
        byte[] buffer = new byte[BUFFER_SIZE];
        try (FileInputStream in = new FileInputStream(path.toFile())) {
            int count;
            while ((count = in.read(buffer)) != -1) { checkTime(deadline); contentRead(path,count); digest.update(buffer, 0, count);
                if(verificationProgress!=null){verificationProgress.copied+=count;verificationUpdate.run();} }
        }
        return hex(digest.digest());
    }

    private boolean prefixMatches(Path partial, Path source, long deadline) throws IOException {
        if (!exists(partial)) return true;
        requireOutput(partial);
        byte[] a = new byte[BUFFER_SIZE], b = new byte[BUFFER_SIZE];
        try (java.io.DataInputStream left = new java.io.DataInputStream(new FileInputStream(partial.toFile()));
             java.io.DataInputStream right = new java.io.DataInputStream(new FileInputStream(source.toFile()))) {
            int count;
            while ((count = left.read(a)) != -1) {
                checkTime(deadline);
                contentRead(partial,count);
                try { right.readFully(b, 0, count); contentRead(source,count); } catch (java.io.EOFException shortSource) { return false; }
                for (int i = 0; i < count; ++i) if (a[i] != b[i]) return false;
            }
        }
        return true;
    }

    /** Counts save payload reads only; metadata/manifest reads are deliberately excluded. */
    void contentRead(Path path,long bytes) { }

    private String verifiedTreeHash(Manifest expected,Map<Path,Path> sources)throws IOException {
        java.security.MessageDigest hash=sha256();
        ArrayList<Path> paths=new ArrayList<>(sources.keySet());paths.sort(java.util.Comparator.comparing(path->path.toString().replace('\\','/')));
        for(Path path:paths) {
            Path file=sources.get(path);String digest=file==null?"D":digest(file,NO_DEADLINE);
            String known=expected.inventory==null?null:expected.inventory.getProperty("hash."+path);
            if(known!=null && !known.equals("?") && !known.equals(digest))throw new IOException("Backup content differs: "+path);
            hash.update((path.toString().replace('\\','/')+"\0"+digest+"\n").getBytes(java.nio.charset.StandardCharsets.UTF_8));
        }
        return hex(hash.digest());
    }

    private String treeHash(Map<Path, Path> sources) throws IOException {
        java.security.MessageDigest hash = sha256();
        ArrayList<Path> paths = new ArrayList<>(sources.keySet());
        paths.sort(java.util.Comparator.comparing(path -> path.toString().replace('\\', '/')));
        for (Path path : paths) {
            Path file = sources.get(path);
            String row = path.toString().replace('\\', '/') + "\0" + (file == null ? "D" : digest(file, NO_DEADLINE)) + "\n";
            hash.update(row.getBytes(java.nio.charset.StandardCharsets.UTF_8));
        }
        return hex(hash.digest());
    }
}
