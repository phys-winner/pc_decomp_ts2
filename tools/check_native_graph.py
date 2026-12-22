"""Host checks for graph manifests, real Java cache and concurrent Android-process equivalents."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import struct
import sys
import time

import native_graph as graph

ROOT=Path(__file__).resolve().parents[1]

ADAPTER_STUBS={
 'android/content/res/AssetManager.java':'''package android.content.res;import java.io.*;
public class AssetManager {public File root;public InputStream open(String name)throws IOException{return new FileInputStream(new File(root,name));}}''',
 'android/content/pm/ApplicationInfo.java':'''package android.content.pm;public class ApplicationInfo {public static final int FLAG_DEBUGGABLE=2;public int flags=2;}''',
 'android/content/pm/PackageManager.java':'''package android.content.pm;public class PackageManager {public static class NameNotFoundException extends Exception {} public static long updated; public static class PackageInfo {public long lastUpdateTime;} public PackageInfo getPackageInfo(String s,int f)throws NameNotFoundException{PackageInfo p=new PackageInfo();p.lastUpdateTime=updated;return p;}}''',
 'android/content/Context.java':'''package android.content;import java.io.*;public class Context {
 public File files;public android.content.res.AssetManager assets=new android.content.res.AssetManager();
 public File getFilesDir(){return files;}public android.content.res.AssetManager getAssets(){return assets;}
 public android.content.pm.ApplicationInfo getApplicationInfo(){return new android.content.pm.ApplicationInfo();}
 public android.content.pm.PackageManager getPackageManager(){return new android.content.pm.PackageManager();}public String getPackageName(){return "org.sims2.port";}}''',
 'android/os/Process.java':'package android.os;public class Process {public static boolean bits64=true;public static boolean is64Bit(){return bits64;}}',
 'android/os/SystemClock.java':'package android.os;public class SystemClock {public static long elapsedRealtime(){return 0;}}',
 'android/util/Log.java':'package android.util;public class Log {public static int i(String t,String s){return 0;}}',
 'android/system/ErrnoException.java':'package android.system;public class ErrnoException extends Exception {}',
 'android/system/OsConstants.java':'package android.system;public class OsConstants {public static int O_RDONLY=0;}',
 'android/system/Os.java':'''package android.system;public class Os {
 public static java.util.Map<String,String> environment=new java.util.HashMap<>();
 public static void setenv(String k,String v,boolean replace)throws ErrnoException{environment.put(k,v);}
 public static java.io.FileDescriptor open(String p,int f,int m)throws ErrnoException{return new java.io.FileDescriptor();}
 public static void fsync(java.io.FileDescriptor f)throws ErrnoException{}public static void close(java.io.FileDescriptor f)throws ErrnoException{}}''',
 'org/sims2/port/NativeGraphAdapterCheck.java':'''package org.sims2.port;
import java.io.*;import java.nio.file.*;public class NativeGraphAdapterCheck {
 static class CastawayActivity extends android.content.Context {}
 public static void main(String[] args)throws Exception {
  File manifest=new File(args[0]),files=new File(args[1]),payloads=new File(args[2]),assets=new File(args[3]);
  File asset=new File(assets,"native/graph.properties");asset.getParentFile().mkdirs();Files.copy(manifest.toPath(),asset.toPath());
  NativeGraph graph=new NativeGraph(Files.readAllBytes(manifest.toPath()),"arm64-v8a");
  File marker=new File(assets,"native/graph.required");Files.write(marker.toPath(),(graph.generation+"\\n").getBytes("US-ASCII"));
  for(String root:graph.roots.values()) graph.prepare(files,root,null,new NativeGraph.Backend(){
   public void unpack(NativeGraph.Module m,File out)throws IOException{Files.copy(new File(payloads,m.name).toPath(),out.toPath());}
   public void syncDirectory(File d){}});
  android.content.Context context=new android.content.Context();context.files=files;context.assets.root=assets;
  assert NativeLibrary.needsUnpack(context,"sims2"); // Warm hash verification is scheduled off UI too.
  File oldDev=new File(files,"libsims2.so");Files.copy(new File(payloads,"libsims2.so").toPath(),oldDev.toPath());
  assert oldDev.setLastModified(1);android.content.pm.PackageManager.updated=System.currentTimeMillis();
  File base=NativeLibrary.prepare(context,"sims2");assert base.getName().equals("libsims2.so");
  assert !NativeLibrary.developmentGraph("sims2") && !oldDev.exists(); // test8 debug override is stale too.
  assert !NativeLibrary.needsUnpack(context,"sims2");NativeLibrary.pinPrepared(context,"sims2",base);
  CastawayActivity cs=new CastawayActivity();cs.files=files;cs.assets.root=assets;
  File castaway=NativeLibrary.prepare(cs,"sims2");assert castaway.getName().equals("libsimscs.so");
  NativeLibrary.pinPrepared(cs,"sims2",castaway);
  File logical=NativeLibrary.prepare(cs,"simscs");assert logical.equals(castaway);
  NativeLibrary.pinPrepared(cs,"simscs",logical);
  File ps=NativeLibrary.prepare(context,"simsps");assert NativeLibrary.graphFile(context,"simsps").equals(ps.getCanonicalFile());
  assert !NativeLibrary.developmentGraph("simsps");
  NativeGraph.Module psModule=graph.modules.get("libsimsps.so");
  NativeLibrary.checkGraphReceipt(context,"petstories",psModule.name,psModule.sha256,psModule.bytes,graph.generation);
  try{NativeLibrary.checkGraphReceipt(context,"petstories",psModule.name,psModule.sha256,psModule.bytes+1,graph.generation);throw new AssertionError("wrong graph receipt accepted");}catch(IOException expected){}
  byte[] bad=Files.readAllBytes(asset.toPath());bad[bad.length-2]^=1;Files.write(asset.toPath(),bad);
  assert NativeLibrary.needsUnpack(context,"simsps");
  try{NativeLibrary.pinPrepared(context,"simsps",ps);throw new AssertionError("changed manifest accepted");}catch(IOException expected){}
  Files.delete(asset.toPath());
  try{NativeLibrary.prepare(context,"simsps");throw new AssertionError("missing required graph accepted");}catch(IOException expected){}
  Files.delete(marker.toPath());assert NativeLibrary.prepare(context,"sims2")==null;
  assert NativeLibrary.prepare(cs,"simscs")==null; // combined APK fallback without a graph.
  File arm32=new File(assets,"native/armeabi-v7a");assert arm32.mkdirs();
  byte[] manifest32=new String(Files.readAllBytes(manifest.toPath()),"US-ASCII").replace("abi=arm64-v8a","abi=armeabi-v7a").getBytes("US-ASCII");
  NativeGraph graph32=new NativeGraph(manifest32,"armeabi-v7a");
  Files.write(new File(arm32,"graph.properties").toPath(),manifest32);
  Files.write(new File(arm32,"graph.required").toPath(),(graph32.generation+"\\n").getBytes("US-ASCII"));
  java.lang.reflect.Field decoder=NativeLibrary.class.getDeclaredField("unpacker");decoder.setAccessible(true);decoder.setBoolean(null,true);
  android.os.Process.bits64=false;android.system.Os.environment.clear();
  assert NativeLibrary.needsUnpack(context,"sims2");assert !android.system.Os.environment.containsKey("PORT_NATIVE_CASTAWAY_SPLIT");
  assert NativeLibrary.needsUnpack(cs,"simscs");assert "1".equals(android.system.Os.environment.get("PORT_NATIVE_CASTAWAY_SPLIT"));
  decoder.setBoolean(null,false);android.system.Os.environment.clear();
  try{NativeLibrary.graphManaged(cs);throw new AssertionError("host unexpectedly loaded Android unpacker");}
  catch(IOException expected){assert expected.getMessage().contains("unpacker is unavailable"):expected;}
  assert "1".equals(android.system.Os.environment.get("PORT_NATIVE_CASTAWAY_SPLIT"));
  android.os.Process.bits64=true;
  System.out.println("PASS real NativeLibrary adapter: worker scheduling, split Castaway selection, prepared binding, generation pinning, fail-closed changed graph");
 }}'''
}

def fixture(directory,version=1,changed=None):
    payloads=directory/'payloads';payloads.mkdir(parents=True,exist_ok=True)
    names=['libcommon0.so','libcommon1.so','libstories.so','libsims2.so','libsimscs.so','libsimsps.so','libsimsls.so']
    roots=dict(zip(['legacy','castaway','petstories','lifestories'],names[3:]))
    model=dict(abi='arm64-v8a',roots=roots,modules={});records={}
    for i,name in enumerate(names):
        depends=[] if i<2 else names[:2] if i in (2,3) else ['libstories.so']
        data=bytearray(512);data[:7]=b'\x7fELF\x02\x01\x01';data[16:20]=b'\x03\x00\xb7\x00';data[-2:]=bytes([i,version if changed is None or name in changed else 1])
        struct.pack_into('<Q',data,32,64);struct.pack_into('<HHH',data,52,64,56,2)
        struct.pack_into('<IIQQQQQQ',data,64,1,4,0,0,0,len(data),len(data),4096)
        strings=b'\0'+b''.join(n.encode()+b'\0' for n in depends);indices=[];at=1
        for n in depends:indices.append(at);at+=len(n)+1
        dynamic=[(1,index) for index in indices]+[(5,320),(10,len(strings)),(0,0)]
        struct.pack_into('<IIQQQQQQ',data,120,2,4,176,176,176,len(dynamic)*16,len(dynamic)*16,8)
        for k,(tag,value) in enumerate(dynamic):struct.pack_into('<QQ',data,176+16*k,tag,value)
        data[320:320+len(strings)]=strings
        (payloads/name).write_bytes(data)
        model['modules'][name]=dict(depends=depends,contract='fixture-v1',soname='')
        records[name]=(len(data),hashlib.sha256(data).hexdigest(),1024,'40')
    encoded,generation=graph.encode(model,records);manifest=directory/'graph.properties';manifest.write_bytes(encoded)
    parsed=graph.parse(encoded)
    assert len(graph.closure(parsed,'libsims2.so'))==3
    assert len(graph.closure(parsed,'libsimsps.so'))==4
    for bad in [encoded+b'unknown=x\n',encoded.replace(b'format=1',b'format=2'),encoded.replace(b'libcommon0.so',b'../outside.so')]:
        try:graph.parse(bad)
        except ValueError:pass
        else:raise AssertionError('Python parser accepted malformed graph')
    return manifest,payloads,generation

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--work-dir',type=Path,default=ROOT/'build/native-graph-check')
    args=parser.parse_args();work=args.work_dir.resolve()
    if not work.is_relative_to(ROOT/'build'):parser.error('private work directory must be under build/')
    work.mkdir(parents=True,exist_ok=True)
    # Never erase a supplied directory: each run has a fresh child.
    import tempfile
    run=Path(tempfile.mkdtemp(prefix='run-',dir=work));classes=run/'classes';classes.mkdir()
    java_home=os.environ.get('JAVA_HOME')
    javac=str(Path(java_home)/'bin/javac.exe') if java_home else shutil.which('javac')
    java=str(Path(java_home)/'bin/java.exe') if java_home else shutil.which('java')
    subprocess.run([javac,'-encoding','UTF-8','-d',str(classes),str(ROOT/'android/app/src/org/sims2/port/NativeGraph.java'),
                    str(ROOT/'tools/fixtures/native_graph/NativeGraphCheck.java')],check=True)
    manifest,payloads,generation=fixture(run/'v1')
    command=[java,'-ea','-cp',str(classes),'org.sims2.port.NativeGraphCheck']
    def call(mode,files,log=None,selected=manifest,sources=payloads):
        return command+[mode,str(selected),str(files),str(sources)]+([str(log)] if log else [])
    subprocess.run(call('all',run/'functional'),check=True)
    adapter=run/'adapter';adapter.mkdir()
    adapter_sources=[]
    for name,text in ADAPTER_STUBS.items():
        path=adapter/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_text(text,encoding='utf-8');adapter_sources.append(str(path))
    subprocess.run([javac,'--release','8','-encoding','UTF-8','-d',str(adapter),str(ROOT/'android/app/src/org/sims2/port/NativeGraph.java'),
                    str(ROOT/'android/app/src/org/sims2/port/NativeLibrary.java'),*adapter_sources],check=True)
    subprocess.run([java,'-ea','-cp',str(adapter),'org.sims2.port.NativeGraphAdapterCheck',str(manifest),str(run/'adapter-files'),str(payloads),str(run/'adapter-assets')],check=True)
    concurrent=run/'concurrent';log=run/'decode.log'
    processes=[subprocess.Popen(call('prepare',concurrent,log),stdout=subprocess.PIPE,stderr=subprocess.PIPE) for _ in range(2)]
    for process in processes:
        out,err=process.communicate(timeout=90);assert process.returncode==0,(out,err)
    assert len(log.read_text().splitlines())==4,'two processes decoded the same closure twice'
    lease_files=run/'lease';hold=subprocess.Popen(call('hold',lease_files,run/'lease.log'),stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    try:
        assert hold.stdout.readline().strip()==b'LEASED'
        next_manifest,next_payloads,next_generation=fixture(run/'v2',2)
        subprocess.run(call('prepare',lease_files,run/'lease-next.log',next_manifest,next_payloads),check=True)
        old=lease_files/'native-v2'/generation
        assert old.is_dir(),'active generation was removed'
        hold.communicate(b'\n',timeout=30);assert hold.returncode==0
        subprocess.run(call('prepare',lease_files,run/'lease-next.log',next_manifest,next_payloads),check=True)
        assert not old.exists(),'obsolete inactive generation was not removed'
    finally:
        if hold.poll() is None:hold.kill();hold.wait()
    print('PASS two processes share extraction lock; active generation lease survives update; obsolete generation removed after exit')
    (run/'RESULT.json').write_text(json.dumps(dict(passed=True,generation=generation,tests=['cold','warm','interrupted','corrupt','two processes','test8 update','development override','arbitrary dependency sets','active old generation','obsolete cleanup']),indent=2)+'\n')
    print('Evidence:',run)

if __name__=='__main__':main()
