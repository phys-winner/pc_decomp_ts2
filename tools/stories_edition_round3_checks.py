"""A-G review fixtures; no device and no native game engine compilation."""
import argparse
from contextlib import redirect_stderr
import io
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
from unittest.mock import patch
import zipfile
import build_game_apk as build
import stories_editions as stories
from check_touch import JDK, method
from verify_stories_edition_apk import verify_restore_helper


def bridge(fixture):
    good = {}
    for abi, folder in (('arm64','arm64-v8a'),('arm32','armeabi-v7a')):
        good['lib/'+folder+'/libstoriesrestore.so'] = fixture(abi=abi, marked=False).read_bytes()
    def archive(files):
        data=io.BytesIO()
        with zipfile.ZipFile(data,'w') as output:
            for name, body in files.items(): output.writestr(name,body)
        return zipfile.ZipFile(io.BytesIO(data.getvalue()))
    with archive(good) as apk:
        for abi in ('arm64','arm32'):verify_restore_helper(apk,abi)
    name='lib/armeabi-v7a/libstoriesrestore.so'
    bads=[{key:value for key,value in good.items() if key!=name},dict(good, **{name:good['lib/arm64-v8a/libstoriesrestore.so']}),
          dict(good, **{name:fixture(abi='arm32',visible=False,marked=False).read_bytes()})]
    for files in bads:
        with archive(files) as apk:
            try:verify_restore_helper(apk,'arm32')
            except (KeyError,AssertionError,ValueError):pass
            else:raise AssertionError('missing/wrong-ABI/hidden-export restore helper accepted')
    print('PASS mandatory restore helper for both ABIs; missing/ARM64-as-ARM/hidden-entry fixtures reject')


def inputs():
    with tempfile.TemporaryDirectory(prefix='stories-round3-inputs-') as temporary:
        root=Path(temporary)
        manifest=root/'android/app/AndroidManifest.xml';manifest.parent.mkdir(parents=True)
        manifest.write_bytes((build.ROOT/'android/app/AndroidManifest.xml').read_bytes())
        key=root/'build/android/debug.keystore';key.parent.mkdir(parents=True);key.write_bytes(b'preserve')
        for abi,klass,machine in (('arm64',2,183),('arm32',1,40)):
            path=root/('build/'+abi+'/libsims2.so');path.parent.mkdir(parents=True)
            data=bytearray(20);data[:6]=b'\x7fELF'+bytes((klass,1));struct.pack_into('<HH',data,16,3,machine);path.write_bytes(data)
        output=root/'build/work';child,marker,_=stories.owned_workspace(output,[],argparse.ArgumentParser())
        castaway=child/'castaway';castaway.mkdir();sentinel=castaway/'data';sentinel.write_bytes(b'Castaway must survive')
        module=child/'module.exe';module.write_bytes(b'PE input must survive')
        game=root/'game';game.mkdir()
        cases=[(output, {'S2_CASTAWAY_DATA':str(castaway)}),
               (root/'build/overlay',{}),(root/'build/overlay/nested',{}),(root/'build/overlay-castaway',{}),
               (output, {})]
        for index,(candidate,extra) in enumerate(cases):
            (root/'port.example.json').write_text(json.dumps({'modules':[{'source':str(module)}] if index==4 else []}))
            with patch.object(build,'ROOT',root),patch.object(build,'OUT',root/'build/apk'), \
                    patch.dict(os.environ,dict(S2_GAME_DATA=str(game),S2_CASTAWAY_DATA=str(root/'castaway'),**extra) if not extra else
                               {'S2_GAME_DATA':str(game),'S2_CASTAWAY_DATA':str(castaway)}), \
                    patch.object(sys,'argv',['build_game_apk.py','--abi','both','--skip-native','--work-dir',str(candidate)]), \
                    patch.object(build.shutil,'rmtree',side_effect=AssertionError('protected input reached cleanup')),redirect_stderr(io.StringIO()):
                try:build.main()
                except SystemExit as error:assert error.code==2
                else:raise AssertionError('Castaway/overlay/module overlap accepted')
            assert sentinel.read_bytes()==b'Castaway must survive' and module.read_bytes()==b'PE input must survive' and marker.is_file()
    print('PASS actual CLI rejects Castaway inside owned scratch, both overlay trees and individual PE module inputs')


def run_java(sources,main):
    with tempfile.TemporaryDirectory(prefix='stories-round3-java-') as temporary:
        root=Path(temporary);paths=[]
        for name,body in sources.items():
            path=root/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_text(body,encoding='utf-8');paths.append(str(path))
        subprocess.run([str(JDK/'bin/javac.exe'),'--release','8','-d',str(root),*paths],check=True)
        subprocess.run([str(JDK/'bin/java.exe'),'-ea','-cp',str(root),main,str(root/'data')],check=True)


CONTEXT='''package android.content;public class Context {
 public java.io.File root,game,index;public String mount="";
 public java.io.File getFilesDir(){return root;}
}'''
WORK='''package port.launcher;class Work {static boolean running;static boolean busy(){return running;}static void warn(String s,Throwable e){}}'''


def recovery():
    install=(build.ROOT/'android/launcher/android/src/port/launcher/Install.java').read_text(encoding='utf-8')
    launcher=(build.ROOT/'android/launcher/android/src/port/launcher/LauncherActivity.java').read_text(encoding='utf-8')
    signatures=('    static boolean stories(', '    static File storiesScratch(', '    static boolean storiesReplacement(',
                '    static boolean storiesRecoveryPending(', '    static boolean recover(File target, String edition)',
                '    static boolean recover(File target)', '    static void delete(', '    static boolean isLink(', '    static File child(')
    java='''package port.launcher;import java.io.*;import java.util.*;
class Spec {
 static class Part {}static class Distribution {String id;File folder;List<Part>parts=new ArrayList<>();}
 List<Distribution>distributions=new ArrayList<>();
}
class Storage {static boolean allFiles(Object c){return true;}}
class Install {
 static final String PART=".part",OLD=".old";
 static String mount(Object c,Spec.Distribution d,Spec.Part p){return "";}
 static File folder(Object c,Spec s,Spec.Distribution d,Spec.Part p){return d.folder;}
 __INSTALL__
}
public class StoriesRecoveryCheck extends android.content.Context {
 final Spec spec=new Spec();
 __RECOVER__
 static void file(File p)throws Exception{p.getParentFile().mkdirs();java.nio.file.Files.write(p.toPath(),new byte[]{1});}
 static void identity(File root,String id)throws Exception{
  file(new File(root,"TSData/Res/Movies/"+(id.equals("petstories")?"Sims_Pet_Stories_logo_whtie.movie":"LifeStoriesLogo.movie")));
  file(new File(root,"TSData/Res/Config/globalProps.xml"));file(new File(root,"TSData/Res/Objects/objects.package"));
 }
 public static void main(String[] args)throws Exception{
  StoriesRecoveryCheck check=new StoriesRecoveryCheck();check.root=new File(args[0]);check.root.mkdirs();
  for(String id:new String[]{"petstories","lifestories"}){
   Spec.Distribution d=new Spec.Distribution();d.id=id;d.folder=new File(check.root,id);d.parts.add(new Spec.Part());check.spec.distributions.add(d);
   File old=Install.storiesScratch(d.folder,id,Install.OLD);identity(old,id);d.folder.mkdirs();
   String pending=id+"\\t"+d.folder.getAbsolutePath();State.put(check,State.CHOICES,"stories.importing",pending);
   assert check.recover()&&old.isDirectory();assert State.get(check,State.CHOICES,"stories.importing","").contains(pending);
   identity(d.folder,id);assert check.recover()&&!old.exists();assert State.get(check,State.CHOICES,"stories.importing","").isEmpty();
  }
  System.out.println("PASS actual launcher preserves ambiguous Stories backups and private retry state; validated replacements complete recovery");
 }
}'''.replace('__INSTALL__','\n'.join(method(install,s) for s in signatures)).replace('__RECOVER__',method(launcher,'    private boolean recover()'))
    run_java({'android/content/Context.java':CONTEXT,'port/launcher/Work.java':WORK,
              'port/launcher/State.java':(build.ROOT/'android/launcher/android/src/port/launcher/State.java').read_text(encoding='utf-8'),
              'port/launcher/StoriesRecoveryCheck.java':java},'port.launcher.StoriesRecoveryCheck')


def owner_handoff():
    source=(build.ROOT/'android/launcher/android/src/port/launcher/Launch.java').read_text(encoding='utf-8')
    signatures=('    public synchronized void claimStoriesOwner(', '    public static boolean storiesOwnerAlive(',
                '    public synchronized void releaseStories(', '    static boolean storiesAvailable(',
                '    static boolean invalidateStoriesPreparations(', '    static void finishStoriesWork(',
                '    private String storiesPartIdentity(', '    private String storiesProblem(', '    public String storiesHandoffProblem(')
    java='''package port.launcher;import java.io.*;import java.util.*;import android.content.Context;
class Spec {
 static Spec instance=new Spec();static Spec get(Context c){return instance;}
 static class Part {String id="game";}static class Distribution {String id;List<Part>parts=new ArrayList<>();Distribution(String id){this.id=id;parts.add(new Part());}}
 List<Distribution>distributions=new ArrayList<>();Distribution distribution(String id){for(Distribution d:distributions)if(d.id.equals(id))return d;return null;}
}
class Install {
 static String mount(Context c,Spec.Distribution d,Spec.Part p){return c.mount;}
 static File folder(Context c,Spec s,Spec.Distribution d,Spec.Part p){return c.game;}
 static File archiveIndex(Context c,Spec.Distribution d,Spec.Part p){return c.index;}
 static boolean storiesReplacement(File f,String edition){return f.isDirectory();}
}
class Launch {
 Context activity;Spec spec;Spec.Distribution distribution;List<Integer>storiesDescriptors;String storiesEpoch;Map<String,String>storiesParts;boolean storiesReleased;
 java.io.RandomAccessFile storiesOwnerFile;java.nio.channels.FileLock storiesOwnerLock;static volatile Launch storiesLive;
 static final Set<String>activeGames=new HashSet<>();
 static boolean processRunning(Context c,Spec.Distribution d){return activeGames.contains(d.id);}String archiveProblem(){return null;}
 static Launch prepared(Context c,String id)throws Exception{
  Launch l=new Launch();l.activity=c;l.spec=Spec.get(c);l.distribution=l.spec.distribution(id);l.storiesDescriptors=new ArrayList<>();l.storiesParts=new HashMap<>();
  l.storiesEpoch=State.get(c,"stories-pending","epoch","");for(Spec.Part p:l.distribution.parts)l.storiesParts.put(p.id,l.storiesPartIdentity(p));return l;
 }
 __METHODS__
}
public class StoriesOwnerHandoffCheck {
 static void refused(Launch l)throws Exception{l.storiesDescriptors.add(123);int closed=android.os.ParcelFileDescriptor.closed;
  try{l.claimStoriesOwner();throw new AssertionError("stale handoff claimed");}catch(IOException expected){}
  assert android.os.ParcelFileDescriptor.closed==closed+1;
 }
 public static void main(String[] args)throws Exception{
  Context c=new Context();c.root=new File(args[0]);c.root.mkdirs();c.game=new File(c.root,"game");c.game.mkdirs();c.index=new File(c.root,"mount.zmi");
  Spec.get(c).distributions.add(new Spec.Distribution("legacy"));
  assert Launch.invalidateStoriesPreparations(c,"legacy",false);assert !new File(State.folder(c),"stories-pending.properties").exists();
  Spec.get(c).distributions.add(new Spec.Distribution("petstories"));Spec.get(c).distributions.add(new Spec.Distribution("lifestories"));
  Launch old=Launch.prepared(c,"petstories");assert old.storiesHandoffProblem()==null;
  assert Launch.invalidateStoriesPreparations(c,"legacy",false);assert old.storiesHandoffProblem().contains("invalidated");refused(old);
  Launch pendingStart=Launch.prepared(c,"petstories");assert pendingStart.storiesHandoffProblem().contains("starting");State.put(c,"stories-pending","starting",null);
  Launch.activeGames.add("legacy");assert pendingStart.storiesHandoffProblem().contains("running");Launch.activeGames.clear();
  c.mount="content:old";java.nio.file.Files.write(c.index.toPath(),new byte[]{1});Launch mounted=Launch.prepared(c,"petstories");
  c.mount="content:new";assert mounted.storiesHandoffProblem().contains("changed");c.mount="content:old";
  File replacement=new File(c.root,"new-index");java.nio.file.Files.write(replacement.toPath(),new byte[]{1});java.nio.file.Files.move(replacement.toPath(),c.index.toPath(),java.nio.file.StandardCopyOption.REPLACE_EXISTING);
  assert mounted.storiesHandoffProblem().contains("changed");refused(mounted);
  assert Launch.invalidateStoriesPreparations(c,null,true);Launch duringWork=Launch.prepared(c,"petstories");assert duringWork.storiesHandoffProblem().contains("operation");
  Work.running=true;Launch.finishStoriesWork(c);assert State.get(c,"stories-pending","workPending","").equals("1");
  Work.running=false;Launch.finishStoriesWork(c);assert State.get(c,"stories-pending","workPending","").isEmpty();refused(duringWork);
  final File owner=new File(State.folder(c),"stories-petstories.owner");final java.util.concurrent.CountDownLatch held=new java.util.concurrent.CountDownLatch(1);
  Thread transientProbe=new Thread(()->{try(RandomAccessFile f=new RandomAccessFile(owner,"rw");java.nio.channels.FileLock lock=f.getChannel().lock()){
   held.countDown();Thread.sleep(70);
  }catch(Exception e){throw new RuntimeException(e);}});transientProbe.start();held.await();
  Launch ready=Launch.prepared(c,"petstories");ready.claimStoriesOwner();transientProbe.join();assert Launch.storiesOwnerAlive(c,"petstories");
  assert !Launch.invalidateStoriesPreparations(c,"legacy",false);assert !Launch.invalidateStoriesPreparations(c,null,true);ready.releaseStories();
  Launch life=Launch.prepared(c,"lifestories");life.claimStoriesOwner();Launch pet=Launch.prepared(c,"petstories");
  assert pet.storiesHandoffProblem().contains("running");refused(pet);life.releaseStories();
  java.util.concurrent.ExecutorService pool=java.util.concurrent.Executors.newFixedThreadPool(12);List<java.util.concurrent.Future<Boolean>> probes=new ArrayList<>();
  for(int i=0;i<200;i++)probes.add(pool.submit(()->Launch.storiesOwnerAlive(c,"petstories")));
  for(java.util.concurrent.Future<Boolean> result:probes)assert !result.get();pool.shutdown();
  System.out.println("PASS actual generation/game/start/work/mount-index rechecks, atomic switch-vs-owner exclusion, transient claim retry and 200 serialized idle probes");
 }
}'''.replace('__METHODS__','\n'.join(method(source,s) for s in signatures))
    run_java({'android/content/Context.java':CONTEXT,'port/launcher/Work.java':WORK,
              'android/os/ParcelFileDescriptor.java':'package android.os;public class ParcelFileDescriptor {public static int closed;public static ParcelFileDescriptor adoptFd(int fd){return new ParcelFileDescriptor();}public void close()throws java.io.IOException{closed++;}}',
              'port/launcher/State.java':(build.ROOT/'android/launcher/android/src/port/launcher/State.java').read_text(encoding='utf-8'),
              'port/launcher/StoriesOwnerHandoffCheck.java':java},'port.launcher.StoriesOwnerHandoffCheck')


def run():
    inputs();recovery();owner_handoff()
