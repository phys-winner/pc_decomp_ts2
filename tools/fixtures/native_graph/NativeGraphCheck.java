package org.sims2.port;

import java.io.*;
import java.nio.file.*;
import java.util.*;

/** Host JVM exercises the actual Android-free graph cache implementation. */
public final class NativeGraphCheck {
    private static File payloads;
    private static int decoded;
    private static String fail;
    private static boolean failPublish;
    private static NativeGraph.Backend backend(final File log) {
        return new NativeGraph.Backend() {
            public void unpack(NativeGraph.Module module, File destination) throws IOException {
                if (module.name.equals(fail)) {
                    Files.write(destination.toPath(), new byte[] {1});
                    throw new InterruptedIOException("fixture interruption");
                }
                decoded++;
                if (log != null) Files.write(log.toPath(), (module.name+"\n").getBytes("US-ASCII"),
                        StandardOpenOption.CREATE, StandardOpenOption.APPEND);
                try { Thread.sleep(25); } catch (InterruptedException e) { throw new IOException(e); }
                Files.copy(new File(payloads,module.name).toPath(),destination.toPath());
            }
            public void syncDirectory(File directory) throws IOException {
                if(failPublish && directory.getName().equals("lib")) throw new InterruptedIOException("fixture interrupted before atomic publish");
            }
        };
    }
    private static void require(boolean value,String message) {
        if (!value) throw new AssertionError(message);
    }
    private static void write(File file,byte[] bytes) throws IOException {
        file.getParentFile().mkdirs(); file.setWritable(true); Files.write(file.toPath(),bytes);
    }
    private static int count(File directory,String name) {
        File[] children=directory.listFiles();if(children==null) return 0;
        int total=0;
        for(File child:children) total+=child.isDirectory()?count(child,name):child.getName().equals(name)?1:0;
        return total;
    }
    private static NativeGraph read(File manifest) throws IOException {
        return new NativeGraph(Files.readAllBytes(manifest.toPath()),"arm64-v8a");
    }
    public static void main(String[] args) throws Exception {
        String mode=args[0]; File manifest=new File(args[1]),files=new File(args[2]);payloads=new File(args[3]);
        NativeGraph graph=read(manifest);
        if (mode.equals("prepare") || mode.equals("hold")) {
            NativeGraph.Prepared ready=graph.prepare(files,"libsimsps.so",null,backend(new File(args[4])));
            require(ready.engine.isFile(),"published engine");
            if(mode.equals("hold")) { System.out.println("LEASED");System.out.flush();System.in.read(); }
            return;
        }
        require(graph.closure("libsims2.so").size()==3,"two common libraries in Legacy");
        require(graph.closure("libsimsps.so").size()==4,"Stories-only common closure");
        require(graph.closure("libsimscs.so").size()==4,"Castaway Stories closure");
        File legacy=new File(files,"native/libsims2.so");write(legacy,new byte[]{9});legacy.setReadOnly();
        write(new File(files,"native/libsims2.so.sha256"),new byte[]{9});
        File user=new File(files,"userdata/keep.sav");write(user,new byte[]{7});
        fail="libsimsps.so";
        try { graph.prepare(files,"libsimsps.so",null,backend(null));throw new AssertionError("interruption accepted"); }
        catch(InterruptedIOException expected) { }
        require(legacy.isFile(),"test8 files retained after interrupted preparation");
        fail=null;
        NativeGraph.Prepared ps=graph.prepare(files,"libsimsps.so",null,backend(null));
        require(!legacy.exists() && user.isFile(),"test8 cleanup only after publication");
        require(!graph.hasBundle(files,"libsims2.so",null),"other edition remains cold");
        int warm=decoded;
        NativeGraph.Prepared again=graph.prepare(files,"libsimsps.so",null,backend(null));
        require(decoded==warm && ps.engine.equals(again.engine),"warm load has no decoding");
        NativeGraph.Prepared base=graph.prepare(files,"libsims2.so",null,backend(null));
        require(decoded==warm+1,"common content reused across editions");
        require(base.engine.getParentFile().equals(ps.engine.getParentFile()),"all editions load from one directory (ORIGIN resolves commons there)");
        require(count(new File(files,"native-v2"),"libcommon0.so")==1 && count(new File(files,"native-v2"),"libsimsps.so")==1,"each module stored once on disk");
        require(!new File(ps.engine.getParentFile().getParentFile(),"objects").exists(),"no objects/ duplicate store");
        File damaged=new File(ps.engine.getParentFile(),"libcommon1.so");
        byte[] bad=Files.readAllBytes(damaged.toPath());bad[bad.length-1]^=1;write(damaged,bad);
        graph.prepare(files,"libsimsps.so",null,backend(null));
        require(decoded==warm+2,"corrupted shared object is decoded once");
        require(NativeGraph.sha256(damaged).equals(graph.modules.get("libcommon1.so").sha256),"corruption repaired");
        File override=new File(files,"libsimsps.so");
        byte[] dev=Files.readAllBytes(new File(payloads,"libsimsps.so").toPath());dev[dev.length-1]^=2;write(override,dev);
        NativeGraph.Prepared development=graph.prepare(files,"libsimsps.so",override,backend(null));
        require(development.development && NativeGraph.sha256(development.engine).equals(NativeGraph.sha256(override)),"development override staged with dependencies");
        require(!development.engine.equals(ps.engine) && override.isFile(),"development root cannot mutate production generation");
        require(graph.hasBundle(files,"libsimsps.so",override),"development warm lookup");
        File oldLs=new File(files,"native/libsimsls.so");write(oldLs,new byte[]{8});oldLs.setReadOnly();
        failPublish=true;
        try { graph.prepare(files,"libsimsls.so",null,backend(null));throw new AssertionError("publication interruption accepted"); }
        catch(InterruptedIOException expected) { }
        require(oldLs.isFile(),"old test8 engine kept until preparation fully succeeded");
        failPublish=false;
        graph.prepare(files,"libsimsls.so",null,backend(null));
        require(!oldLs.exists(),"retry publishes and removes old readonly test8 engine");
        File foreignAbi=new File(files,"native-v2/"+String.join("",Collections.nCopies(64,"9"))+"/armeabi-v7a");foreignAbi.mkdirs();
        graph.prepare(files,"libsimsls.so",null,backend(null));
        require(foreignAbi.isDirectory(),"other ABI generation preserved for its own cold-start cleanup");
        // Migration: a v2 layout (objects/ + one directory of copies per root) becomes the shared layout without decoding.
        File v2=new File(files,"migrate");
        File v2Abi=new File(v2,"native-v2/"+graph.generation+"/"+graph.abi);
        for(NativeGraph.Module m:graph.modules.values()) {
            File object=new File(v2Abi,"objects/"+m.sha256+".so");write(object,Files.readAllBytes(new File(payloads,m.name).toPath()));object.setReadOnly();
        }
        for(String root:new String[]{"libsims2.so","libsimsps.so"}) for(NativeGraph.Module m:graph.closure(root)) {
            File copy=new File(v2Abi,root+"/"+m.name);write(copy,Files.readAllBytes(new File(payloads,m.name).toPath()));copy.setReadOnly();
        }
        write(new File(v2Abi,"libsimsps.so/complete"),new byte[]{1});
        write(new File(v2Abi,"libsims2.so-dev-"+String.join("",Collections.nCopies(64,"a"))+"/libsims2.so"),new byte[]{5});
        require(count(new File(v2,"native-v2"),"libcommon0.so")==2 && new File(v2Abi,"objects").list().length==7,"fixture really has the duplicating layout");
        int before=decoded;
        NativeGraph.Prepared migrated=graph.prepare(v2,"libsimsps.so",null,backend(null));
        require(decoded==before,"migration decodes nothing");
        require(count(new File(v2,"native-v2"),"libcommon0.so")==1 && count(new File(v2,"native-v2"),"libsimsps.so")==1,"migration leaves one copy per module");
        require(count(new File(v2,"native-v2"),"libsimscs.so")==1,"modules of editions not started yet are kept too");
        require(!new File(v2Abi,"objects").exists() && !new File(v2Abi,"libsimsps.so").exists() && !new File(v2Abi,"libsims2.so").exists(),"old layout deleted");
        require(new File(v2Abi,"lib").equals(migrated.engine.getParentFile()),"engine is in the shared directory");
        byte[] encoded=Files.readAllBytes(manifest.toPath());
        for(String invalid:new String[]{new String(encoded,"US-ASCII")+"unknown=x\n",
                new String(encoded,"US-ASCII").replace("format=1","format=2"),
                new String(encoded,"US-ASCII").replace("module.libcommon0.so.depends=","module.libcommon0.so.depends=libsimsps.so"),
                new String(encoded,"US-ASCII").replace("libcommon0.so","../outside.so")}) {
            try { new NativeGraph(invalid.getBytes("US-ASCII"),"arm64-v8a");throw new AssertionError("invalid graph accepted"); }
            catch(IOException expected) { }
        }
        try { new NativeGraph(encoded,"armeabi-v7a");throw new AssertionError("wrong ABI accepted"); }
        catch(IOException expected) { }
        System.out.println("PASS cold/warm, arbitrary closures, interruption/retry, corruption, test8 update, one stored copy per module, v2 migration, development override, strict parser");
    }
}
