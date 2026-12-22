package org.sims2.port;

import java.io.*;
import java.nio.channels.*;
import java.nio.file.*;
import java.nio.file.attribute.BasicFileAttributes;
import java.security.*;
import java.util.*;

/** Android-free native graph/cache core; the adapter supplies the XZ decoder and directory fsync. */
final class NativeGraph {
    interface Backend {
        void unpack(Module module, File destination) throws IOException;
        void syncDirectory(File directory) throws IOException;
        default void ready(Module module) { }
    }
    static final class Module {
        final String name, sha256, contract, soname;
        final long bytes;
        final int chunk;
        final int[] streams;
        final List<String> depends;
        Module(String name, Map<String,String> fields) throws IOException {
            this.name=name;
            String prefix="module."+name+".";
            sha256=required(fields,prefix+"sha256"); contract=required(fields,prefix+"contract");
            soname=required(fields,prefix+"soname");
            try {
                bytes=Long.parseLong(required(fields,prefix+"bytes"));
                chunk=Integer.parseInt(required(fields,prefix+"chunk"));
                String[] packed=csv(required(fields,prefix+"streams")); streams=new int[packed.length];
                for(int i=0;i<streams.length;i++) streams[i]=Integer.parseInt(packed[i]);
            } catch(NumberFormatException e) { throw new IOException("Invalid native graph dimensions",e); }
            depends=Collections.unmodifiableList(Arrays.asList(csv(required(fields,prefix+"depends"))));
            if(bytes<=0 || chunk<=0 || streams.length==0 || streams.length>256
                    || (long)(streams.length-1)*chunk>=bytes || (long)streams.length*chunk<bytes
                    || !sha256.matches("[a-f0-9]{64}") || !contract.matches("[A-Za-z0-9_.:+-]{1,128}")
                    || !(soname.isEmpty() || soname.equals(name)))
                throw new IOException("Invalid native graph payload "+name);
            for(int n:streams) if(n<=0) throw new IOException("Invalid packed stream size");
            if(new HashSet<String>(depends).size()!=depends.size()) throw new IOException("Duplicate dependency");
        }
    }
    static final class Prepared {
        final File engine;
        final String generation;
        final boolean development;
        Prepared(File engine,String generation,boolean development) {
            this.engine=engine; this.generation=generation; this.development=development;
        }
    }
    private static final Object PREPARE_LOCK=new Object();
    private static final Map<String,Lease> LEASES=new HashMap<>();
    private static final class Lease {
        final RandomAccessFile file; final FileLock lock;
        Lease(File path) throws IOException {
            if(Files.isSymbolicLink(path.toPath())) throw new IOException("Redirected native lease");
            file=new RandomAccessFile(path,"rw");
            lock=file.getChannel().lock(0,Long.MAX_VALUE,true);
        }
    }
    final String generation, abi;
    final Map<String,Module> modules;
    final Map<String,String> roots;

    NativeGraph(byte[] encoded,String expectedAbi) throws IOException {
        if(encoded.length>1<<20) throw new IOException("Native graph too large");
        for(byte b:encoded) if(b<0 || b==0) throw new IOException("Native graph must be ASCII");
        generation=hash(encoded);
        Map<String,String> fields=new LinkedHashMap<>();
        for(String line:new String(encoded,java.nio.charset.StandardCharsets.US_ASCII).split("\n")) {
            if(line.isEmpty()) continue;
            int equal=line.indexOf('=');
            if(equal<=0) throw new IOException("Invalid native graph line");
            String key=line.substring(0,equal),value=line.substring(equal+1);
            if(!key.matches("[A-Za-z0-9_.+-]+") || fields.put(key,value)!=null)
                throw new IOException("Invalid or duplicate native graph key");
        }
        if(!"1".equals(required(fields,"format"))) throw new IOException("Unsupported native graph version");
        abi=required(fields,"abi");
        if(!abi.equals(expectedAbi) || !(abi.equals("arm64-v8a") || abi.equals("armeabi-v7a")))
            throw new IOException("Native graph ABI mismatch");
        Map<String,Module> all=new LinkedHashMap<>();
        Set<String> allowed=new HashSet<>(Arrays.asList("format","abi","modules"));
        for(String name:csv(required(fields,"modules"))) {
            if(!safeName(name) || all.containsKey(name)) throw new IOException("Invalid native graph library");
            Module module=new Module(name,fields);
            if(abi.equals("armeabi-v7a") && module.bytes>Integer.MAX_VALUE) throw new IOException("ARMv7 native file too large");
            all.put(name,module);
            for(String suffix:new String[]{"bytes","sha256","chunk","streams","depends","contract","soname"})
                allowed.add("module."+name+"."+suffix);
        }
        Map<String,String> selected=new LinkedHashMap<>();
        for(Map.Entry<String,String> entry:fields.entrySet()) if(entry.getKey().startsWith("root.")) {
            String edition=entry.getKey().substring(5);
            if(!edition.matches("[a-z][a-z0-9_-]*") || !all.containsKey(entry.getValue())) throw new IOException("Invalid native graph root");
            selected.put(edition,entry.getValue()); allowed.add(entry.getKey());
        }
        if(all.isEmpty() || selected.isEmpty() || !allowed.equals(fields.keySet())) throw new IOException("Unknown/incomplete native graph fields");
        modules=Collections.unmodifiableMap(all); roots=Collections.unmodifiableMap(selected);
        for(String name:modules.keySet()) closure(name);
    }
    private static String required(Map<String,String> fields,String name) throws IOException {
        String s=fields.get(name); if(s==null) throw new IOException("Missing native graph field "+name); return s;
    }
    private static String[] csv(String text) throws IOException {
        if(text.isEmpty()) return new String[0];
        String[] result=text.split(",",-1);
        for(String s:result) if(s.isEmpty()) throw new IOException("Empty native graph list item");
        return result;
    }
    static boolean safeName(String name) { return name.matches("lib[A-Za-z0-9_+.-]+\\.so"); }
    List<Module> closure(String root) throws IOException {
        List<Module> done=new ArrayList<>(); visit(root,new HashSet<String>(),new HashSet<String>(),done); return done;
    }
    private void visit(String name,Set<String> active,Set<String> visited,List<Module> done) throws IOException {
        if(active.contains(name)) throw new IOException("Native dependency cycle");
        if(visited.contains(name)) return;
        Module module=modules.get(name); if(module==null) throw new IOException("Missing native dependency "+name);
        active.add(name); for(String dependency:module.depends) visit(dependency,active,visited,done);
        active.remove(name); visited.add(name); done.add(module);
    }
    /** Layout (v3): native-v2/<generation>/<abi>/lib/<soname> holds every module of the build ONCE, whichever
     *  edition needs it. The ELF DT_RUNPATH of each root is $ORIGIN, so its common libraries resolve from this same
     *  directory; no per-edition copy, link or symlink exists. Only a development override root gets its own
     *  directory dev-<sha256>-<root>. v2 (objects/ plus per-root directories of copies) is migrated by rename. */
    static final String SHARED_DIRECTORY="lib";
    private File abiDirectory(File files) { return new File(new File(new File(files,"native-v2"),generation),abi); }
    private File bundle(File files,String root,String overrideHash) {
        File abiDir=abiDirectory(files);
        return overrideHash==null?new File(abiDir,SHARED_DIRECTORY):new File(abiDir,"dev-"+overrideHash+"-"+root);
    }
    boolean hasBundle(File files,String root,File override) throws IOException {
        if(!modules.containsKey(root)) throw new IOException("Root missing from native graph");
        String dev=override==null?null:sha256(override);
        File directory=bundle(files,root,dev);
        if(dev!=null && !new File(directory,"complete").isFile()) return false;
        for(Module m:closure(root)) if(!new File(directory,m.name).isFile()) return false;
        return true;
    }
    Prepared prepare(File files,String root,File override,Backend backend) throws IOException {
        if(!roots.containsValue(root)) throw new IOException("Library is not a native graph root");
        synchronized(PREPARE_LOCK) {
            files=files.getCanonicalFile();
            File cache=new File(files,"native-v2"); ensureDirectory(cache);
            if(Files.isSymbolicLink(new File(cache,"prepare.lock").toPath())) throw new IOException("Redirected native lock");
            try(RandomAccessFile lockFile=new RandomAccessFile(new File(cache,"prepare.lock"),"rw");
                FileLock ignored=lockFile.getChannel().lock()) {
                File generationDir=new File(cache,generation); ensureDirectory(generationDir);
                synchronized(LEASES) {
                    String key=generationDir.getCanonicalPath();
                    if(!LEASES.containsKey(key)) LEASES.put(key,new Lease(new File(generationDir,"inuse.lock")));
                }
                File abiDir=new File(generationDir,abi); ensureDirectory(abiDir);
                cleanupInterrupted(cache,abiDir);
                String dev=override==null?null:sha256(override);
                long devBytes=override==null?0:override.length();
                if(override!=null) { checkElf(override); checkDevelopmentDependencies(override,modules.get(root)); }
                File shared=new File(abiDir,SHARED_DIRECTORY); ensureDirectory(shared);
                File[] remnants=shared.listFiles();
                if(remnants!=null) for(File remnant:remnants)
                    if(remnant.getName().matches("lib[A-Za-z0-9_+.-]+\\.so\\.part")) deleteOwnedFile(remnant.toPath());
                adopt(cache,abiDir,shared);
                List<Module> required=closure(root);
                for(Module module:required) {
                    if(Thread.currentThread().isInterrupted()) throw new InterruptedIOException("Native graph preparation interrupted");
                    if(dev!=null && module.name.equals(root)) continue;
                    File target=new File(shared,module.name);
                    if(!validFile(target,module.bytes,module.sha256)) {
                        File part=new File(shared,module.name+".part");
                        if(Files.isSymbolicLink(part.toPath())) throw new IOException("Redirected native partial file");
                        deleteOwnedFile(part.toPath());
                        backend.unpack(module,part);
                        if(!validFile(part,module.bytes,module.sha256)) throw new IOException("Native payload hash/size mismatch: "+module.name);
                        checkElf(part);
                        try(RandomAccessFile sync=new RandomAccessFile(part,"rw")) { sync.getFD().sync(); }
                        if(!part.setReadOnly()) throw new IOException("Cannot protect native library");
                        if(Files.exists(target.toPath(),LinkOption.NOFOLLOW_LINKS)) deleteOwnedFile(target.toPath());
                        Files.move(part.toPath(),target.toPath(),StandardCopyOption.ATOMIC_MOVE);
                        backend.syncDirectory(shared);
                    }
                    backend.ready(module);
                }
                File destination=bundle(files,root,dev);
                if(dev!=null && !validDevelopmentBundle(destination,required,root,dev,devBytes)) {
                    File staging=new File(abiDir,destination.getName()+".staging");
                    removeTree(cache,staging); ensureDirectory(staging);
                    for(Module module:required) {
                        File member=new File(staging,module.name);
                        if(module.name.equals(root)) Files.copy(override.toPath(),member.toPath());
                        else {
                            // Development-only: a per-bundle member is allowed here, production never reaches this.
                            File source=new File(shared,module.name);
                            try { Files.createLink(member.toPath(),source.toPath()); }
                            catch(IOException|UnsupportedOperationException unavailable) { Files.copy(source.toPath(),member.toPath()); }
                        }
                        if(!member.setReadOnly()) throw new IOException("Cannot protect native library");
                    }
                    try(FileOutputStream marker=new FileOutputStream(new File(staging,"complete"))) {
                        marker.write((generation+"\n").getBytes(java.nio.charset.StandardCharsets.US_ASCII)); marker.getFD().sync();
                    }
                    backend.syncDirectory(staging);
                    File obsolete=null;
                    if(destination.exists()) {
                        obsolete=new File(abiDir,destination.getName()+".obsolete-"+UUID.randomUUID());
                        Files.move(destination.toPath(),obsolete.toPath(),StandardCopyOption.ATOMIC_MOVE);
                    }
                    Files.move(staging.toPath(),destination.toPath(),StandardCopyOption.ATOMIC_MOVE);
                    backend.syncDirectory(abiDir);
                    if(obsolete!=null) removeTree(cache,obsolete);
                }
                if(dev==null?!validShared(shared,required):!validDevelopmentBundle(destination,required,root,dev,devBytes))
                    throw new IOException("Incomplete native graph publication");
                // Persist newly created parent directory entries before deleting test8 code.
                backend.syncDirectory(generationDir);
                backend.syncDirectory(cache);
                backend.syncDirectory(files);
                cleanupOldLayout(cache,abiDir);
                cleanupGenerations(cache,generation,abi);
                cleanupLegacy(files);
                return new Prepared(new File(destination,root),generation+(dev==null?"":":dev:"+dev),override!=null);
            }
        }
    }
    /** Moves modules this build already has (same sha256 and size) out of an unused older directory into
     *  the shared one by atomic rename, so an update decodes only the modules that changed and the v2 layout
     *  (objects/) is migrated without a second copy. A generation held by a process is never touched. */
    private void adopt(File cache,File abiDir,File shared) throws IOException {
        List<Module> missing=new ArrayList<>();
        for(Module module:modules.values()) if(!new File(shared,module.name).exists()) missing.add(module);
        if(missing.isEmpty()) return;
        adoptFrom(abiDir,missing,shared);
        File[] children=cache.listFiles(); if(children==null) return;
        for(File old:children) {
            if(missing.isEmpty()) return;
            if(!old.getName().matches("[a-f0-9]{64}") || old.getName().equals(generation)) continue;
            File oldAbi=new File(old,abi), leaseFile=new File(old,"inuse.lock");
            if(Files.isSymbolicLink(old.toPath()) || Files.isSymbolicLink(oldAbi.toPath()) || !oldAbi.isDirectory()
                    || Files.isSymbolicLink(leaseFile.toPath()) || !leaseFile.isFile()) continue;
            synchronized(LEASES) { if(LEASES.containsKey(old.getCanonicalPath())) continue; }
            try(RandomAccessFile file=new RandomAccessFile(leaseFile,"rw"); FileLock lock=file.getChannel().tryLock()) {
                if(lock!=null) adoptFrom(oldAbi,missing,shared);
            } catch(OverlappingFileLockException active) { continue; }
        }
    }
    private void adoptFrom(File abiDir,List<Module> missing,File shared) {
        for(Iterator<Module> it=missing.iterator();it.hasNext();) {
            Module module=it.next();
            File[] candidates={new File(new File(abiDir,SHARED_DIRECTORY),module.name),new File(new File(abiDir,"objects"),module.sha256+".so")};
            for(File candidate:candidates) try {
                if(!validFile(candidate,module.bytes,module.sha256)) continue;
                checkElf(candidate);
                if(!candidate.setReadOnly()) continue;
                Files.move(candidate.toPath(),new File(shared,module.name).toPath(),StandardCopyOption.ATOMIC_MOVE);
                it.remove(); break;
            } catch(IOException unusable) { /* it is decoded from the APK instead */ }
        }
    }
    private boolean validShared(File shared,List<Module> required) throws IOException {
        if(!shared.isDirectory() || Files.isSymbolicLink(shared.toPath())) return false;
        for(Module module:required) if(!validFile(new File(shared,module.name),module.bytes,module.sha256)) return false;
        return true;
    }
    private boolean validDevelopmentBundle(File directory,List<Module> required,String root,String dev,long devBytes) throws IOException {
        if(!directory.isDirectory() || Files.isSymbolicLink(directory.toPath())) return false;
        File marker=new File(directory,"complete");
        if(!marker.isFile() || marker.length()!=65 || Files.isSymbolicLink(marker.toPath()) || !new String(Files.readAllBytes(marker.toPath()),java.nio.charset.StandardCharsets.US_ASCII).equals(generation+"\n")) return false;
        for(Module module:required) {
            boolean override=module.name.equals(root);
            if(!validFile(new File(directory,module.name),override?devBytes:module.bytes,override?dev:module.sha256)) return false;
        }
        return true;
    }
    private static boolean validFile(File file,long bytes,String expected) throws IOException {
        return !Files.isSymbolicLink(file.toPath()) && file.isFile() && file.length()==bytes && sha256(file).equals(expected);
    }
    private void checkElf(File file) throws IOException {
        byte[] head=new byte[20];
        try(DataInputStream in=new DataInputStream(new FileInputStream(file))) { in.readFully(head); }
        int machine=(head[18]&255)|((head[19]&255)<<8);
        if(head[0]!=127 || head[1]!='E' || head[2]!='L' || head[3]!='F' || head[5]!=1 || head[16]!=3 || head[17]!=0
                || head[4]!=(abi.equals("arm64-v8a")?2:1) || machine!=(abi.equals("arm64-v8a")?183:40))
            throw new IOException("Native payload ELF/ABI mismatch");
    }
    /** A root-only development override must bind the exact packaged project dependency set.
     * An old monolith cannot silently replace a new shared-runtime graph. */
    private void checkDevelopmentDependencies(File file,Module root) throws IOException {
        final Set<String> system=new HashSet<>(Arrays.asList("libc.so","libm.so","libdl.so","liblog.so",
                "libandroid.so","libEGL.so","libGLESv2.so","libGLESv3.so","libOpenSLES.so","libaaudio.so",
                "libz.so","libvulkan.so","libstdc++.so"));
        boolean wide=abi.equals("arm64-v8a");
        try(RandomAccessFile in=new RandomAccessFile(file,"r")) {
            long phoff=number(in,wide?32:28,wide?8:4);
            int entry=(int)number(in,wide?54:42,2),count=(int)number(in,wide?56:44,2);
            if(count<=0 || count>512 || entry<(wide?56:32) || phoff<0 || phoff>in.length()-(long)entry*count)
                throw new IOException("Invalid development ELF program headers");
            List<long[]> loads=new ArrayList<>(); long dynamic=-1,dynamicSize=0;
            for(int i=0;i<count;i++) {
                long at=phoff+(long)i*entry,type=number(in,at,4);
                long offset=number(in,at+(wide?8:4),wide?8:4),address=number(in,at+(wide?16:8),wide?8:4);
                long bytes=number(in,at+(wide?32:16),wide?8:4);
                if(type==7) throw new IOException("Development graph requires emulated TLS");
                if(offset<0 || bytes<0 || offset>in.length()-bytes) throw new IOException("Invalid development ELF segment");
                if(type==1) loads.add(new long[]{offset,address,bytes});
                if(type==2) { dynamic=offset;dynamicSize=bytes; }
            }
            int word=wide?8:4;long strings=-1,stringBytes=0,soname=-1;List<Long> needed=new ArrayList<>();
            if(dynamic<0 || dynamicSize>1<<20 || dynamicSize%(word*2)!=0) throw new IOException("Missing development ELF dynamic table");
            for(long at=dynamic;at<dynamic+dynamicSize;at+=word*2) {
                long tag=number(in,at,word),value=number(in,at+word,word);
                if(tag==0) break;
                if(tag==1) needed.add(value);
                if(tag==5) strings=value;
                if(tag==10) stringBytes=value;
                if(tag==14) soname=value;
                if(tag==22 || (tag==30 && (value&4)!=0)) throw new IOException("Development ELF has text relocations");
            }
            long stringOffset=-1;
            for(long[] load:loads) if(strings>=load[1] && strings-load[1]<load[2]
                    && stringBytes>0 && stringBytes<=load[2]-(strings-load[1])) stringOffset=load[0]+strings-load[1];
            if(stringOffset<0) throw new IOException("Missing development ELF string table");
            Set<String> dependencies=new HashSet<>();
            for(long index:needed) {
                String name=elfString(in,stringOffset,stringBytes,index);
                if(modules.containsKey(name)) dependencies.add(name);
                else if(!system.contains(name)) throw new IOException("Development dependency is not packaged: "+name);
            }
            if(!dependencies.equals(new HashSet<>(root.depends))) throw new IOException("Development root dependencies differ; rebuild with the packaged native graph");
            if(soname>=0 && !root.name.equals(elfString(in,stringOffset,stringBytes,soname))) throw new IOException("Development root SONAME mismatch");
        }
    }
    private static long number(RandomAccessFile in,long offset,int bytes) throws IOException {
        if(offset<0 || offset>in.length()-bytes) throw new IOException("Truncated development ELF");
        in.seek(offset);long value=0;for(int i=0;i<bytes;i++) value|=(long)in.readUnsignedByte()<<(8*i);return value;
    }
    private static String elfString(RandomAccessFile in,long offset,long size,long index) throws IOException {
        if(index<0 || index>=size) throw new IOException("Invalid development ELF string");
        in.seek(offset+index);StringBuilder text=new StringBuilder();
        for(int i=0;i<256 && index+i<size;i++) {
            int b=in.readUnsignedByte();if(b==0) { String name=text.toString();if(!safeName(name)) break;return name; }
            if(b<32 || b>126) break;text.append((char)b);
        }
        throw new IOException("Invalid development ELF library name");
    }
    private static void ensureDirectory(File file) throws IOException {
        if(Files.isSymbolicLink(file.toPath()) || (!file.isDirectory() && !file.mkdirs() && !file.isDirectory())) throw new IOException("Invalid native cache directory "+file);
        if(!file.getCanonicalFile().equals(file.getAbsoluteFile())) throw new IOException("Redirected native cache path");
    }
    private static void removeTree(File cache,File file) throws IOException {
        Path base=cache.getCanonicalFile().toPath(),target=file.getAbsoluteFile().toPath().normalize();
        if(!target.startsWith(base) || target.equals(base)) throw new IOException("Native cleanup escaped its cache");
        if(!Files.exists(target,LinkOption.NOFOLLOW_LINKS)) return;
        Files.walkFileTree(target,new SimpleFileVisitor<Path>() {
            @Override public FileVisitResult visitFile(Path path,BasicFileAttributes attributes) throws IOException {
                try { Files.delete(path); }
                catch(AccessDeniedException denied) {
                    if(attributes.isSymbolicLink() || !path.toFile().setWritable(true)) throw denied;
                    Files.delete(path);
                }
                return FileVisitResult.CONTINUE;
            }
            @Override public FileVisitResult postVisitDirectory(Path path,IOException error) throws IOException {
                if(error!=null) throw error; Files.delete(path); return FileVisitResult.CONTINUE;
            }
        });
    }
    private static void deleteOwnedFile(Path path) throws IOException {
        try { Files.deleteIfExists(path); }
        catch(AccessDeniedException denied) {
            if(Files.isSymbolicLink(path) || !path.toFile().setWritable(true)) throw denied;
            Files.delete(path);
        }
    }
    private static void cleanupInterrupted(File cache,File abiDir) throws IOException {
        File[] entries=abiDir.listFiles(); if(entries==null) return;
        for(File entry:entries) if(entry.getName().matches("dev-[a-f0-9]{64}-lib[A-Za-z0-9_+.-]+\\.so(?:\\.staging|\\.obsolete-[a-f0-9-]{36})")
                || entry.getName().matches("lib[A-Za-z0-9_+.-]+\\.so(?:-dev-[a-f0-9]{64})?(?:\\.staging|\\.obsolete-[a-f0-9-]{36})"))
            removeTree(cache,entry);
    }
    /** v2 layout (objects/ and one directory of copies per root, also lib<name>.so-dev-<sha>) is deleted once
     *  the shared directory is complete; objects/ was already emptied of reusable modules by adopt(). */
    private static void cleanupOldLayout(File cache,File abiDir) throws IOException {
        File[] entries=abiDir.listFiles(); if(entries==null) return;
        for(File entry:entries) {
            String name=entry.getName();
            if(name.equals("objects") || name.matches("lib[A-Za-z0-9_+.-]+\\.so(?:-dev-[a-f0-9]{64})?") && entry.isDirectory()
                    && !Files.isSymbolicLink(entry.toPath()))
                removeTree(cache,entry);
        }
    }
    private static void cleanupGenerations(File cache,String current,String abi) throws IOException {
        File[] children=cache.listFiles(); if(children==null) return;
        for(File generation:children) {
            if(!generation.getName().matches("[a-f0-9]{64}") || generation.getName().equals(current)) continue;
            if(Files.isSymbolicLink(generation.toPath())) throw new IOException("Redirected native generation");
            // The other ABI has a different manifest digest even within this APK.
            // Its cache is collected on its own next cold start.
            if(!new File(generation,abi).isDirectory()) continue;
            synchronized(LEASES) { if(LEASES.containsKey(generation.getCanonicalPath())) continue; }
            boolean remove=false;
            if(Files.isSymbolicLink(new File(generation,"inuse.lock").toPath())) throw new IOException("Redirected obsolete native lease");
            try(RandomAccessFile file=new RandomAccessFile(new File(generation,"inuse.lock"),"rw")) {
                try(FileLock lock=file.getChannel().tryLock()) { remove=lock!=null; }
                catch(OverlappingFileLockException active) { continue; }
            }
            if(remove) removeTree(cache,generation);
        }
    }
    private static void cleanupLegacy(File files) throws IOException {
        File legacy=new File(files,"native");
        if(Files.isSymbolicLink(legacy.toPath())) throw new IOException("Redirected old native cache");
        File[] entries=legacy.listFiles(); if(entries==null) return;
        for(File entry:entries) if(entry.getName().matches("lib[A-Za-z0-9_+.-]+\\.so(?:\\.sha256|\\.part)?") && !entry.isDirectory())
            deleteOwnedFile(entry.toPath());
    }
    static String sha256(File file) throws IOException {
        try(InputStream in=new FileInputStream(file)) {
            MessageDigest digest=digest(); byte[] buffer=new byte[1<<20]; int count;
            while((count=in.read(buffer))!=-1) digest.update(buffer,0,count); return hex(digest.digest());
        }
    }
    static String hash(byte[] bytes) { return hex(digest().digest(bytes)); }
    private static MessageDigest digest() {
        try { return MessageDigest.getInstance("SHA-256"); }
        catch(NoSuchAlgorithmException impossible) { throw new AssertionError(impossible); }
    }
    private static String hex(byte[] bytes) {
        char[] result=new char[bytes.length*2],digits="0123456789abcdef".toCharArray();
        for(int i=0;i<bytes.length;i++) { result[2*i]=digits[(bytes[i]>>>4)&15]; result[2*i+1]=digits[bytes[i]&15]; }
        return new String(result);
    }
}
