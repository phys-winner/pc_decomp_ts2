"""Offline gallery contract checks, including the actual Java folder walk on a JVM.

Android service stubs record scans. Only /sdcard literals in the helper are
redirected to a temporary fixture; no device or real game profile is accessed.
"""
import ctypes
import importlib.util
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile


ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "android/app/src/org/sims2/port"
FOLDERS = {"SC4Terrains", "Paintings", "Thumbnails", "Storytelling"}

STUBS = {
    "android/content/Context.java": """package android.content;
public class Context {
 public static final int MODE_PRIVATE=0;
 public Context getApplicationContext(){return this;}
 public ContentResolver getContentResolver(){return new ContentResolver();}
 private static final SharedPreferences preferences=new SharedPreferences();
 public SharedPreferences getSharedPreferences(String name,int mode){return preferences;}
}""",
    "android/content/SharedPreferences.java": """package android.content;
import java.util.*;
public class SharedPreferences {
 private final Map<String,Object> values=new HashMap<>();
 public synchronized long getLong(String key,long fallback){return (Long)values.getOrDefault(key,fallback);}
 public synchronized String getString(String key,String fallback){return (String)values.getOrDefault(key,fallback);}
 @SuppressWarnings("unchecked")
 public synchronized Set<String> getStringSet(String key,Set<String> fallback){
  return new HashSet<>((Set<String>)values.getOrDefault(key,fallback));
 }
 public Editor edit(){return new Editor();}
 public class Editor {
  private final Map<String,Object> updates=new HashMap<>();
  public Editor putLong(String key,long value){updates.put(key,value);return this;}
  public Editor putString(String key,String value){updates.put(key,value);return this;}
  public Editor putStringSet(String key,Set<String> value){updates.put(key,new HashSet<>(value));return this;}
  public Editor remove(String key){updates.put(key,null);return this;}
  public void apply(){synchronized(SharedPreferences.this){
   for(Map.Entry<String,Object> e:updates.entrySet()){
    if(e.getValue()==null)values.remove(e.getKey());else values.put(e.getKey(),e.getValue());
   }
  }}
 }
}""",
    "android/os/Build.java": """package android.os;
public class Build {public static class VERSION {public static int SDK_INT=30;}}
""",
    "android/net/Uri.java": """package android.net;
public class Uri {}
""",
    "android/util/Log.java": """package android.util;
public class Log {public static int i(String tag,String message){return 0;}}
""",
    "android/database/Cursor.java": """package android.database;
public interface Cursor extends AutoCloseable {boolean moveToNext();String getString(int n);void close();}
""",
    "android/provider/MediaStore.java": """package android.provider;
public class MediaStore {public static class Files {public static android.net.Uri getContentUri(String s){return new android.net.Uri();}}}
""",
    "android/content/ContentResolver.java": r"""package android.content;
import java.util.*;
public class ContentResolver {
 public static final Set<String> rows=new LinkedHashSet<>();
 public static final Map<String,Integer> queries=new HashMap<>();
 public static final Set<String> denied=new HashSet<>();
 public static boolean holdRows;
 public static final Set<String> skipDirectories=new HashSet<>();
 public static final List<String> events=new ArrayList<>();
 public android.database.Cursor query(android.net.Uri uri,String[] columns,String selection,String[] args,String sort){
  if(!selection.equals("media_type IN (1,2,3) AND _data LIKE ? ESCAPE '\\'"))throw new AssertionError("unsafe MediaStore selection: "+selection);
  String pattern=args[0],prefix="";for(int i=0;i<pattern.length()-1;i++){char c=pattern.charAt(i);if(c=='\\')c=pattern.charAt(++i);prefix+=c;}
  events.add("query:"+prefix);queries.put(prefix,queries.getOrDefault(prefix,0)+1);
  if(denied.contains(prefix))throw new SecurityException("fixture unavailable query");
  List<String> matches=new ArrayList<>();for(String p:rows)if(p.startsWith(prefix))matches.add(p);
  return new android.database.Cursor(){int at=-1;public boolean moveToNext(){return ++at<matches.size();}public String getString(int n){return matches.get(at);}public void close(){}};
 }
 public static boolean hidden(java.io.File file){
  for(java.io.File dir=file.getParentFile();dir!=null;dir=dir.getParentFile())if(new java.io.File(dir,".nomedia").isFile())return true;
  return false;
 }
 public static void scanned(String path){
  events.add("complete:"+path);if(holdRows)return;
  java.io.File file=new java.io.File(path);
  if(!file.exists())return; // A callback for a nonexistent file is not proof of row removal.
  if(file.isFile()&&file.getName().equals(".nomedia")&&android.os.Build.VERSION.SDK_INT<=28){
   String prefix=file.getParent()+java.io.File.separator;rows.removeIf(p->p.startsWith(prefix));return;
  }
  if(file.isDirectory()){
   if(skipDirectories.contains(path))return;
   String prefix=path+java.io.File.separator;
   rows.removeIf(p->p.startsWith(prefix)&&new java.io.File(p).isFile()&&hidden(new java.io.File(p)));
  }else if(android.os.Build.VERSION.SDK_INT>28&&hidden(file))rows.remove(path);
 }
}
""",
    "org/sims2/port/launcher/Launch.java": """package org.sims2.port.launcher;
import java.io.*;
import java.util.*;
import java.nio.file.Files;
public class Launch {
 public static final List<File> dataRoots=new ArrayList<>();
 public static final Spec spec=new Spec();
 public static List<File> gameDataFolders(android.content.Context c){return new ArrayList<>(dataRoots);}
 public static final class GameDataTarget {
  public final String distribution,partId,relative;public final File part,folder;
  GameDataTarget(String distribution,String partId,File part,String relative,File folder){this.distribution=distribution;this.partId=partId;this.part=part;this.relative=relative;this.folder=folder;}
 }
 public static List<GameDataTarget> gameDataFolders(android.content.Context c,List<File> parts){return Install.verifiedGameData(c,spec,parts);}
 public static boolean markGameData(android.content.Context c,GameDataTarget target){return Install.revalidateGameData(c,spec,target);}
 public static int verifications(File part){return PortHooks.calls.getOrDefault(part.getAbsolutePath(),0);}
 public static List<File> currentRoots(android.content.Context c){return Install.gameDataRoots(c,spec);}
 public static void currentFolder(File folder){for(Spec.Distribution d:spec.distributions)for(Spec.Part p:d.parts)p.folder=folder.getPath();}
}
class Install {
 __PACK_CONSTANT__
 static boolean isLink(File f){return Files.isSymbolicLink(f.toPath());}
 static boolean ambiguous(android.content.Context c,Spec s,Spec.Distribution d,Spec.Part p){return false;}
 static String mount(android.content.Context c,Spec.Distribution d,Spec.Part p){return "";}
 static File folder(android.content.Context c,Spec s,Spec.Distribution d,Spec.Part p){return new File(p.folder);}
 __INSTALL_METHODS__
}
class Spec {
 static class Part {String id="game",folder="missing";List<String> required=new ArrayList<>();}
 static class Distribution {String id;List<Part> parts=new ArrayList<>();Part part(String id){for(Part p:parts)if(p.id.equals(id))return p;return null;}}
 List<Distribution> distributions=new ArrayList<>();
 Distribution distribution(String id){for(Distribution d:distributions)if(d.id.equals(id))return d;return null;}
 Spec(){__EDITION_PARTS__}
}
class PortHooks {
 static Map<String,Integer> calls=new HashMap<>();
 static PortHooks of(android.content.Context c){return new PortHooks();}
 List<String> missing(android.content.Context c,String d,String p,File f){return Collections.emptyList();}
 String installationProblem(android.content.Context c,String d,String p,File f){return null;}
 void verifyInstallation(android.content.Context c,String d,String p,File f)throws IOException{calls.put(f.getAbsolutePath(),calls.getOrDefault(f.getAbsolutePath(),0)+1);if(new File(f,"reject-verification").exists())throw new IOException("rejected test installation");}
}
class Work {static void warn(String message,Throwable failure){}}
""",
    "android/media/MediaScannerConnection.java": """package android.media;
import java.util.*;
public class MediaScannerConnection {
 public interface OnScanCompletedListener {void onScanCompleted(String path,android.net.Uri uri);}
 public static final List<String> scans=Collections.synchronizedList(new ArrayList<>());
 private static final List<Runnable> deferred=Collections.synchronizedList(new ArrayList<>());
 public static boolean deferCallbacks, rejectNext, rejectAll, failSnapshots, failHidden;
 public static String failedPath="";
 public static int largestBatch;
 public static void scanFile(android.content.Context c,String[] paths,String[] mime,OnScanCompletedListener cb){
  if(rejectNext||rejectAll){rejectNext=false;throw new SecurityException("fixture scanner unavailable");}
  largestBatch=Math.max(largestBatch,paths.length);
  for(String p:paths){
   scans.add(p);android.content.ContentResolver.events.add("request:"+p);
   // Null callbacks are explicit failures; both public and hidden paths may fail.
   boolean failed=p.contains("Pictures")?(failSnapshots||p.equals(failedPath)):failHidden;
   android.net.Uri uri=failed?null:new android.net.Uri();
   if(cb!=null){Runnable done=()->{android.content.ContentResolver.scanned(p);cb.onScanCompleted(p,uri);};
    if(deferCallbacks)deferred.add(done);else done.run();
   }
  }
 }
 public static void completeOne(){Runnable done; synchronized(deferred){done=deferred.remove(0);}done.run();}
 public static void completeDeferred(){
  List<Runnable> ready;
  synchronized(deferred){ready=new ArrayList<>(deferred);deferred.clear();}
  for(Runnable done:ready)done.run();
 }
}
""",
}

FIXTURE = r"""package org.sims2.port;
import java.io.*;
import java.nio.file.*;
import java.util.*;
import android.content.Context;
import android.content.SharedPreferences;
import android.media.MediaScannerConnection;
import android.os.Build;
import java.lang.reflect.*;
import java.util.concurrent.*;
import java.util.concurrent.atomic.AtomicBoolean;
public class GalleryHygieneCheck {
 static Method clean;
 static ExecutorService worker;
 static Set<String> active;
 static void cleanOnce(Context context,File profile)throws Exception{
  worker.submit(()->{try{clean.invoke(null,context,profile);}
   catch(Exception e){throw new RuntimeException(e);}}).get(10,TimeUnit.SECONDS);
 }
 static boolean idle()throws Exception{
  Field continuations=GalleryHygiene.class.getDeclaredField("continuations");continuations.setAccessible(true);
  Field requests=GalleryHygiene.class.getDeclaredField("REQUESTS");requests.setAccessible(true);
  return worker.submit(()->{
   Map<?,?> pending=(Map<?,?>)requests.get(null);
   synchronized(pending){return active.isEmpty()&&continuations.getInt(null)==0&&pending.isEmpty();}
  }).get(10,TimeUnit.SECONDS);
 }
 static void drain()throws Exception{
  for(int i=0;i<10000;i++){
   MediaScannerConnection.completeDeferred();
   if(idle())return;
  }
  throw new AssertionError("scanner callbacks did not drain");
 }
 static void runClean(Context context,File profile)throws Exception{cleanOnce(context,profile);drain();}
 static void require(boolean value,String what){if(!value)throw new AssertionError(what);}
 static File dir(File p,String name)throws Exception{
  File f=new File(p,name);Files.createDirectories(f.toPath());return f;
 }
 static File image(File p,String name)throws Exception{
  File f=new File(p,name);Files.write(f.toPath(),new byte[]{1,2,3});return f;
 }
 static void modern(File sd)throws Exception{
  File profile=dir(sd,"Sims2/userdata-qa-gallery");
  File game=dir(profile,"Documents/EA Games/The Sims 2 Legacy");
  File cs=dir(profile,"Documents/Electronic Arts/The Sims Castaway Stories");
  String[] names={"SC4Terrains","Paintings","Thumbnails","Storytelling"};
  List<File> hidden=new ArrayList<>();
  for(File g:new File[]{game,cs}){
   for(String n:names)hidden.add(dir(g,n));
   File hood=dir(g,"Neighborhoods/N001");hidden.add(dir(hood,"storytelling"));
   image(hood,"preview.png");image(dir(hood,"Screenshots"),"snapshot_keep.jpg");
  }
  File album=dir(sd,"Pictures/The Sims 2");
  File snapshot=image(album,"SNAPSHOT_123.JPG");require(snapshot.setLastModified(1000),"mtime");
  image(album,"thumbnail_123.jpg");image(album,".gallery-unfinished");
  File abandoned=image(album,".snapshot_abandoned.jpg.part");
  require(abandoned.setLastModified(System.currentTimeMillis()-11*60*1000),"old part timestamp");
  File recent=image(album,".snapshot_recent.jpg.part"),visiblePart=image(album,"visible.part");
  File unrelated=image(album,".family-backup.zip.part"),notJpeg=image(album,".snapshot_backup.zip.part");
  require(unrelated.setLastModified(1000)&&notJpeg.setLastModified(1000),"unrelated old part timestamps");
  Context context=new Context();
  runClean(context,profile);
  require(!abandoned.exists()&&recent.exists()&&visiblePart.exists()&&unrelated.exists()&&notJpeg.exists(),"stale hidden part cleanup scope");
  for(File f:hidden){
   File marker=new File(f,".nomedia");
   require(marker.isFile()&&marker.length()==0,"missing or nonempty marker: "+f);
   require(MediaScannerConnection.scans.contains(f.getPath()),"new folder not scanned: "+f);
  }
  require(MediaScannerConnection.scans.size()==hidden.size()+1,"folder/snapshot scan counts");
  require(MediaScannerConnection.scans.contains(snapshot.getPath()),"uppercase snapshot not scanned");
  try(java.util.stream.Stream<Path> paths=Files.walk(profile.toPath())){
   require(paths.filter(p->p.getFileName().toString().equals(".nomedia")).count()==hidden.size(),
     "unexpected markers in profile, game, Neighborhoods, neighborhood or screenshot roots");
  }
  for(File g:new File[]{game,cs}){
   for(String n:new String[]{".nomedia","Neighborhoods/.nomedia","Neighborhoods/N001/.nomedia",
       "Neighborhoods/N001/Screenshots/.nomedia"})
    require(!new File(g,n).exists(),"protected directory "+n);
  }
  require(!new File(profile,".nomedia").exists(),"profile root marker");
  MediaScannerConnection.scans.clear();runClean(context,profile);
  require(MediaScannerConnection.scans.isEmpty(),"second run rescans old exports/markers");
  File fresh=image(album,"snapshot_fresh.jpg");
  require(album.setLastModified(System.currentTimeMillis()+2000),"album publication timestamp");
  runClean(context,profile);
  require(MediaScannerConnection.scans.equals(Arrays.asList(fresh.getPath())),
    "scan fresh snapshots only; exclude thumbnails and temporary files");
  MediaScannerConnection.scans.clear();
  File outside=dir(sd,"unrelated");File forbidden=dir(outside,"Documents/EA Games/Game/Storytelling");
  runClean(context,outside);
  require(MediaScannerConnection.scans.isEmpty()&&!new File(forbidden,".nomedia").exists(),
    "must not modify profiles outside Sims2");
  System.out.println("PASS Java marker placement, protected roots, snapshot scanning and watermark");
  MediaScannerConnection.scans.clear();
  File later=dir(game,"Neighborhoods/N002/Storytelling");
  runClean(context,profile);
  require(!new File(later,".nomedia").exists()&&MediaScannerConnection.scans.isEmpty(),"ten-minute walk throttle");
  // Native CreateDirectory has already made this marker: Java must still reconcile it.
  require(new File(later,".nomedia").createNewFile(),"native marker fixture");
  SharedPreferences prefs=context.getSharedPreferences("gallery_hygiene",0);
  prefs.edit().putLong("walk:"+profile.getAbsolutePath(),0).apply();
  runClean(context,profile);
  require(MediaScannerConnection.scans.equals(Arrays.asList(later.getPath())),"native marker reconciliation");
 }
 static void legacy(File sd)throws Exception{
  Build.VERSION.SDK_INT=26;
  Context context=new Context();
  File profile=dir(sd,"Sims2/userdata-qa-legacy");
  File story=dir(profile,"Documents/Electronic Arts/Game/Neighborhoods/N001/Storytelling");
  List<File> images=new ArrayList<>();
  for(int i=0;i<300;i++)images.add(image(story,String.format(Locale.ROOT,"snapshot_%04d.jpg",i)));
  images.add(image(story,"UPPER.PNG"));
  File text=image(story,"keep.txt");
  MediaScannerConnection.scans.clear();
  MediaScannerConnection.largestBatch=0;
  MediaScannerConnection.deferCallbacks=true;
  cleanOnce(context,profile);
  SharedPreferences prefs=context.getSharedPreferences("gallery_hygiene",0);
  String pendingKey="pending:"+profile.getAbsolutePath();
  require(prefs.getStringSet(pendingKey,new HashSet<>()).equals(Collections.singleton(story.getPath())),
    "pending folder must be persisted before scanner acknowledgement");
  require(prefs.getLong("reconciled:"+story.getPath(),0)==0,"unacknowledged reconciliation completed");
  int before=MediaScannerConnection.scans.size();
  cleanOnce(context,profile);
  require(MediaScannerConnection.scans.size()==before,"in-flight reconciliation duplicated");
  // Multiple lifecycle requests while one is queued must share that queued run.
  Field busyField=GalleryHygiene.class.getDeclaredField("BUSY");busyField.setAccessible(true);
  AtomicBoolean busy=(AtomicBoolean)busyField.get(null);
  CountDownLatch blocked=new CountDownLatch(1),release=new CountDownLatch(1);
  worker.submit(()->{blocked.countDown();try{release.await();}catch(InterruptedException e){Thread.currentThread().interrupt();}});
  require(blocked.await(10,TimeUnit.SECONDS),"worker did not block");
  try{
   for(int i=0;i<20;i++)GalleryHygiene.run(context,profile);
   require(busy.get(),"queued lifecycle run not coalesced");
  }finally{release.countDown();}
  worker.submit(()->{}).get(10,TimeUnit.SECONDS);
  require(!busy.get()&&MediaScannerConnection.scans.size()==before,"pause requeued active scans");
  drain();MediaScannerConnection.deferCallbacks=false;
  require(prefs.getStringSet(pendingKey,new HashSet<>()).isEmpty(),"confirmed reconciliation remained pending");
  require(prefs.getLong("reconciled:"+story.getPath(),0)>0,"completed reconciliation not recorded");
  require(MediaScannerConnection.largestBatch<=128,"legacy scanner batch is unbounded");
  require(MediaScannerConnection.scans.contains(new File(story,".nomedia").getPath()),"legacy marker was not scanned");
  for(File f:images)require(Collections.frequency(MediaScannerConnection.scans,f.getPath())==1,"legacy image not scanned exactly once: "+f);
  require(!MediaScannerConnection.scans.contains(text.getPath()),"non-image scanned");
  require(Arrays.equals(Files.readAllBytes(text.toPath()),new byte[]{1,2,3}),"reconciliation modified a file");
  MediaScannerConnection.scans.clear();runClean(context,profile);
  require(MediaScannerConnection.scans.isEmpty(),"acknowledged legacy images rescanned");
  File retry=dir(profile,"Documents/Electronic Arts/Game/Paintings");image(retry,"painting.bmp");
  prefs.edit().putLong("walk:"+profile.getAbsolutePath(),0).apply();
  MediaScannerConnection.deferCallbacks=true;MediaScannerConnection.rejectNext=true;cleanOnce(context,profile);
  require(prefs.getStringSet(pendingKey,new HashSet<>()).contains(retry.getPath()),"scanner failure lost pending work");
  drain();MediaScannerConnection.deferCallbacks=false;
  require(worker.submit(()->active.isEmpty()).get(10,TimeUnit.SECONDS),"scanner exception left an active run stuck");
  runClean(context,profile);
  require(prefs.getStringSet(pendingKey,new HashSet<>()).isEmpty(),"scanner failure was not retryable");
  // A null URI means failure for public photos, unlike hidden artwork.
  File album=dir(sd,"Pictures/The Sims 2"),photo=image(album,"snapshot_retry.jpg");
  require(album.setLastModified(System.currentTimeMillis()+4000),"retry publication timestamp");
  MediaScannerConnection.scans.clear();MediaScannerConnection.failSnapshots=true;runClean(context,profile);
  require(MediaScannerConnection.scans.equals(Arrays.asList(photo.getPath())),"new public photo not submitted");
  MediaScannerConnection.scans.clear();MediaScannerConnection.failSnapshots=false;runClean(context,profile);
  require(MediaScannerConnection.scans.equals(Arrays.asList(photo.getPath())),"failed public scan not retried");
  MediaScannerConnection.scans.clear();runClean(context,profile);
  require(MediaScannerConnection.scans.isEmpty(),"successfully retried photo rescanned");
  System.out.println("PASS legacy marker/image scans, bounded batches, persisted acknowledgements, retry and pause coalescing");
 }
 static long generation(String id)throws Exception{
  Field scansField=GalleryHygiene.class.getDeclaredField("SCANS");scansField.setAccessible(true);
  return worker.submit(()->{
   Object state=((Map<?,?>)scansField.get(null)).get(id);
   if(state==null)return -1L;
   Field g=state.getClass().getDeclaredField("generation");g.setAccessible(true);return g.getLong(state);
  }).get(10,TimeUnit.SECONDS);
 }
 static void expire(String id,long gen)throws Exception{
  Method expire=GalleryHygiene.class.getDeclaredMethod("expireScan",String.class,long.class);expire.setAccessible(true);
  worker.submit(()->{try{expire.invoke(null,id,gen);}catch(Exception e){throw new RuntimeException(e);}}).get(10,TimeUnit.SECONDS);
 }
 static void timeouts(File sd)throws Exception{
  Context context=new Context();File profile=dir(sd,"Sims2/userdata-qa-timeout");
  File game=dir(profile,"Documents/EA Games/Game"),folder=dir(game,"Storytelling");image(folder,"snapshot.jpg");
  SharedPreferences prefs=context.getSharedPreferences("gallery_hygiene",0);
  File album=dir(sd,"Pictures/The Sims 2");String albumKey="album_mtime:"+profile.getAbsolutePath();
  Field startedField=GalleryHygiene.class.getDeclaredField("PUBLIC_STARTED");startedField.setAccessible(true);
  worker.submit(()->{((Set<String>)startedField.get(null)).add(profile.getAbsolutePath());return null;}).get();
  prefs.edit().putLong(albumKey,album.lastModified()).putLong(albumKey+":checked",System.currentTimeMillis()).apply();
  String pendingKey="pending:"+profile.getAbsolutePath();
  MediaScannerConnection.deferCallbacks=true;cleanOnce(context,profile);
  long old=generation(folder.getPath());require(old>0,"missing scan generation");expire(folder.getPath(),old);
  long next=generation(folder.getPath());require(next>old,"timeout did not permit a new generation");
  MediaScannerConnection.completeOne();MediaScannerConnection.completeOne();worker.submit(()->{}).get();
  require(generation(folder.getPath())==next&&prefs.getLong("reconciled:"+folder.getPath(),0)==0,
    "late callback acknowledged a timed-out generation");
  drain();MediaScannerConnection.deferCallbacks=false;
  require(prefs.getStringSet(pendingKey,new HashSet<>()).isEmpty(),"replacement generation did not finish");
  File missing=dir(game,"Paintings");image(missing,"painting.bmp");
  prefs.edit().putLong("walk:"+profile.getAbsolutePath(),0).apply();
  MediaScannerConnection.deferCallbacks=true;cleanOnce(context,profile);
  for(int i=0;i<3;i++){long g=generation(missing.getPath());require(g>0,"retry ended too early");expire(missing.getPath(),g);}
  require(generation(missing.getPath())==-1&&worker.submit(()->active.isEmpty()).get(),"unbounded callback retries");
  require(prefs.getStringSet(pendingKey,new HashSet<>()).contains(missing.getPath()),"timeout lost pending work");
  int count=MediaScannerConnection.scans.size();cleanOnce(context,profile);
  require(MediaScannerConnection.scans.size()==count,"exhausted reconciliation retried before next full walk");
  drain();MediaScannerConnection.deferCallbacks=false;
  require(prefs.getStringSet(pendingKey,new HashSet<>()).contains(missing.getPath()),"stale callbacks cleared pending work");
  prefs.edit().putLong("walk:"+profile.getAbsolutePath(),0).apply();runClean(context,profile);
  require(prefs.getStringSet(pendingKey,new HashSet<>()).isEmpty(),"next walk did not retry timed-out work");
  File failed=dir(game,"Thumbnails");image(failed,"image.png");
  prefs.edit().putLong("walk:"+profile.getAbsolutePath(),0).apply();
  MediaScannerConnection.failHidden=true;MediaScannerConnection.scans.clear();runClean(context,profile);
  require(prefs.getLong("reconciled:"+failed.getPath(),0)>0&&
    !prefs.getStringSet(pendingKey,new HashSet<>()).contains(failed.getPath()),"hidden null URI was not accepted");
  require(Collections.frequency(MediaScannerConnection.scans,new File(failed,".nomedia").getPath())==1,"successful hidden null scan retried");
  MediaScannerConnection.failHidden=false;prefs.edit().putLong("walk:"+profile.getAbsolutePath(),0).apply();runClean(context,profile);
  require(prefs.getStringSet(pendingKey,new HashSet<>()).isEmpty(),"null URI failure did not recover");
  File nullFolder=dir(game,"SC4Terrains");List<File> nullImages=new ArrayList<>();
  for(int i=0;i<600;i++)nullImages.add(image(nullFolder,String.format(Locale.ROOT,"image_%04d.png",i)));
  prefs.edit().putLong("walk:"+profile.getAbsolutePath(),0).apply();
  MediaScannerConnection.failHidden=true;MediaScannerConnection.scans.clear();runClean(context,profile);
  for(File file:nullImages)require(MediaScannerConnection.scans.contains(file.getPath()),"null first batch starved later images");
  require(!prefs.getStringSet(pendingKey,new HashSet<>()).contains(nullFolder.getPath()),"hidden null batch progression stalled");
  MediaScannerConnection.failHidden=false;prefs.edit().putLong("walk:"+profile.getAbsolutePath(),0).apply();runClean(context,profile);
  require(prefs.getStringSet(pendingKey,new HashSet<>()).isEmpty(),"failed enumeration never recovered");
  System.out.println("PASS missing/null callbacks, timeout generations, stale callback rejection and three-attempt reconciliation limit");
 }
 static void queuedPublic(File sd)throws Exception{
  Context context=new Context();File profile=dir(sd,"Sims2/userdata-qa-queued");
  dir(profile,"Documents/EA Games/Game/Storytelling");File album=dir(sd,"Pictures/The Sims 2");
  SharedPreferences prefs=context.getSharedPreferences("gallery_hygiene",0);
  String albumKey="album_mtime:"+profile.getAbsolutePath();
  Field startedField=GalleryHygiene.class.getDeclaredField("PUBLIC_STARTED");startedField.setAccessible(true);
  worker.submit(()->{((Set<String>)startedField.get(null)).add(profile.getAbsolutePath());return null;}).get();
  prefs.edit().putLong(albumKey,album.lastModified()).putLong(albumKey+":checked",System.currentTimeMillis()).apply();
  MediaScannerConnection.deferCallbacks=true;MediaScannerConnection.scans.clear();
  GalleryHygiene.run(context,profile);worker.submit(()->{}).get();
  require(!worker.submit(()->active.isEmpty()).get(),"queue fixture needs an active hidden scan");
  File fresh=image(album,"snapshot_while_busy.jpg");require(album.setLastModified(System.currentTimeMillis()+9000),"queued publication timestamp");
  for(int i=0;i<20;i++)GalleryHygiene.run(context,profile);
  worker.submit(()->{}).get();require(!MediaScannerConnection.scans.contains(fresh.getPath()),"public scan bypassed active generation");
  MediaScannerConnection.deferCallbacks=false;drain();
  require(Collections.frequency(MediaScannerConnection.scans,fresh.getPath())==1,"public lifecycle request was dropped or duplicated");
  // Repeated synchronous rejection must post continuations, regardless of folder count.
  File many=dir(sd,"Sims2/userdata-qa-rejections"),game=dir(many,"Documents/EA Games/Game");
  for(int i=0;i<600;i++)dir(game,"Neighborhoods/N"+i+"/Storytelling");
  MediaScannerConnection.rejectAll=true;runClean(context,many);MediaScannerConnection.rejectAll=false;
  require(idle(),"synchronous rejection did not settle without recursion");
  require(prefs.getStringSet("pending:"+many.getAbsolutePath(),new HashSet<>()).size()==600,"rejection lost pending folders");
  System.out.println("PASS stale part cleanup, queued/deduplicated public requests and posted synchronous-failure continuations");
 }
 static String publicRetryKey(File file){return "public_retry:"+file.getAbsolutePath()+"\n"+file.lastModified()+":"+file.length();}
 static void firePublicRetry(File profile)throws Exception{
  Field retries=GalleryHygiene.class.getDeclaredField("PUBLIC_RETRIES");retries.setAccessible(true);
  Runnable retry=worker.submit(()->(Runnable)((Map<?,?>)retries.get(null)).get(profile.getAbsolutePath())).get();
  require(retry!=null,"retry missing before per-file budget exhausted");retry.run();drain();
 }
 static void publicBudget(File sd)throws Exception{
  Context context=new Context();File profile=dir(sd,"Sims2/userdata-qa-budget"),album=dir(sd,"Pictures/The Sims 2");
  SharedPreferences prefs=context.getSharedPreferences("gallery_hygiene",0);
  String key="last_scan:"+profile.getAbsolutePath(),albumKey="album_mtime:"+profile.getAbsolutePath();
  Set<String> acknowledged=new HashSet<>();
  for(File file:album.listFiles())acknowledged.add(file.getName()+"\n"+file.lastModified()+":"+file.length());
  prefs.edit().putStringSet(key+":names",acknowledged).apply();
  File bad=image(album,"snapshot_unscannable.jpg"),good=image(album,"snapshot_good.jpg");
  MediaScannerConnection.failedPath=bad.getPath();MediaScannerConnection.scans.clear();
  runClean(context,profile);
  require(Collections.frequency(MediaScannerConnection.scans,good.getPath())==1,"healthy photo blocked by failing sibling");
  for(int attempt=1;attempt<=3;attempt++){
   if(attempt>1)firePublicRetry(profile);
   require(prefs.getLong(publicRetryKey(bad)+":attempts",0)==attempt,"attempt budget not persisted before callback");
  }
  Field retries=GalleryHygiene.class.getDeclaredField("PUBLIC_RETRIES");retries.setAccessible(true);
  require(worker.submit(()->!((Map<?,?>)retries.get(null)).containsKey(profile.getAbsolutePath())).get(),"exhausted file kept self-rescheduling");
  require(prefs.getLong(albumKey,-1)==album.lastModified(),"exhausted file held album watermark");
  require(Collections.frequency(MediaScannerConnection.scans,bad.getPath())==3,"permanent failure did not stop at three scans");
  MediaScannerConnection.scans.clear();prefs.edit().putLong(albumKey+":checked",0).apply();runClean(context,profile);
  require(MediaScannerConnection.scans.isEmpty(),"exhausted file retried in same app session");
  require(bad.setLastModified(bad.lastModified()+5000),"changed file timestamp");
  runClean(context,profile);require(prefs.getLong(publicRetryKey(bad)+":attempts",0)==1,"changed file did not get a fresh budget");
  firePublicRetry(profile);firePublicRetry(profile);
  Field session=GalleryHygiene.class.getDeclaredField("PUBLIC_SESSION");session.setAccessible(true);
  // Model persisted attempts from the preceding process, with unchanged album metadata.
  prefs.edit().putLong(publicRetryKey(bad)+":session",session.getLong(null)-1).apply();
  Field started=GalleryHygiene.class.getDeclaredField("PUBLIC_STARTED");started.setAccessible(true);
  worker.submit(()->{((Set<?>)started.get(null)).remove(profile.getAbsolutePath());return null;}).get();
  runClean(context,profile);require(prefs.getLong(publicRetryKey(bad)+":attempts",0)==1,"next app start failed to reset budget");
  MediaScannerConnection.failedPath="";firePublicRetry(profile);
  require(prefs.getStringSet(key+":names",new HashSet<>()).contains(bad.getName()+"\n"+bad.lastModified()+":"+bad.length()),"eventual success not acknowledged");
  System.out.println("PASS persisted per-file public retry cap, watermark progress, metadata changes and next-start reset");
 }
 static File castaway(File sd,String name)throws Exception{
  File part=dir(sd,name);image(dir(part,"TSData/Res/Config"),"globalProps.xml");image(dir(part,"TSData/Res/Sound"),"Island.package");return part;
 }
 static File pack(File legacy,String name)throws Exception{
  File pack=dir(legacy,name);image(dir(pack,"TSData/Res/Config"),"globalProps.xml");image(dir(pack,"TSData/Res/Objects"),"objects.package");return pack;
 }
 static void dataBarrier()throws Exception{worker.submit(()->{}).get();worker.submit(()->{}).get();}
 static void automaticData(Context context,List<File> parts)throws Exception{
  Method m=GalleryHygiene.class.getDeclaredMethod("repairGameData",Context.class,List.class);m.setAccessible(true);
  worker.submit(()->{try{m.invoke(null,context,parts);}catch(Exception e){throw new RuntimeException(e);}}).get();drain();
 }
 static void dataRoots(File sd)throws Exception{
  Build.VERSION.SDK_INT=30;Context context=new Context();
  List<File> roots=org.sims2.port.launcher.Launch.dataRoots;
  File legacy=dir(sd,"picked-mixed/Legacy"),base=pack(legacy,"Base"),ep9=pack(legacy,"EP9");
  File castaway=castaway(sd,"TSData"),ts=new File(castaway,"TSData"); // Picked root itself is named TSData.
  File icon=image(ep9,"Sims2EP9.ico"),binIcon=image(dir(ep9,"TSBin"),"Sims3.ico");
  File personal=image(castaway,"family.jpg"),backup=dir(castaway,"Backups/TSData");image(backup,"family.jpg");
  File legacyBackup=dir(legacy,"Backups/TSData");image(legacyBackup,"family.jpg");
  File wrongPack=dir(legacy,"EP1");image(dir(wrongPack,"TSData/Res/Config"),"globalProps.xml");
  File stale=dir(sd,"Sims2/game");image(stale,"family.png");dir(stale,"TSData");
  File rejected=castaway(sd,"rejected");image(rejected,"reject-verification");
  Collections.addAll(roots,legacy,castaway,stale,rejected);
  List<File> forbidden=new ArrayList<>(Arrays.asList(legacy,castaway,stale,rejected,backup,legacyBackup,wrongPack));
  for(String name:Arrays.asList("Download","DCIM","Pictures","Music","Movies","game.part","Sims2/userdata","Sims2/userdata/Documents/EA Games/Game/Neighborhoods/N001","Sims2/userdata/Documents/EA Games/Game/Downloads","Pictures/The Sims 2")){
   File root=dir(sd,name);forbidden.add(root);roots.add(root);
  }
  org.sims2.port.launcher.Launch.currentFolder(stale);
  require(org.sims2.port.launcher.Launch.currentRoots(context).isEmpty(),"repurposed current/default folder eligible");
  org.sims2.port.launcher.Launch.currentFolder(castaway);
  require(org.sims2.port.launcher.Launch.currentRoots(context).contains(castaway),"verified current install omitted");
  Set<String> rows=android.content.ContentResolver.rows;Map<String,Integer> queries=android.content.ContentResolver.queries;
  File old=image(dir(ts,"Res"),"old.png");Collections.addAll(rows,old.getCanonicalPath(),icon.getCanonicalPath(),binIcon.getCanonicalPath(),personal.getCanonicalPath());
  MediaScannerConnection.failHidden=true;MediaScannerConnection.scans.clear();GalleryHygiene.runGameData(context,roots);drain();
  for(File f:Arrays.asList(ts,base,ep9))require(new File(f,".nomedia").isFile(),"expected owned boundary marker missing: "+f);
  for(File f:forbidden)require(!new File(f,".nomedia").exists(),"picked/player/unrelated boundary marked: "+f);
  require(!rows.contains(icon.getCanonicalPath())&&!rows.contains(binIcon.getCanonicalPath()),"pack marker failed to cover sibling ICO files");
  require(rows.contains(personal.getCanonicalPath())&&!rows.contains(old.getCanonicalPath()),"repair escaped owned boundary or hidden-null success ignored");
  require(!new File(rejected,"TSData/.nomedia").exists(),"failed verification still marked");
  int before=queries.values().stream().mapToInt(Integer::intValue).sum();automaticData(context,roots);
  require(queries.values().stream().mapToInt(Integer::intValue).sum()==before,"automatic duplicate re-queried clean targets");
  File fresh=image(dir(ts,"Res"),"fresh.jpg");rows.add(fresh.getCanonicalPath());
  GalleryHygiene.runGameData(context,Collections.singletonList(castaway));drain();
  require(!rows.contains(fresh.getCanonicalPath()),"verified re-pick after completion skipped new media rows");
  File marker=new File(ts,".nomedia");require(marker.delete(),"fixture remove marker");
  File renewed=image(dir(ts,"Res"),"renewed.jpg");rows.add(renewed.getCanonicalPath());automaticData(context,Collections.singletonList(castaway));
  require(marker.isFile()&&!rows.contains(renewed.getCanonicalPath()),"marker creation failed to invalidate clean state");
  // Coalesce several in-flight notifications into one follow-up query.
  File queued=image(dir(ts,"Res"),"queued.jpg");rows.add(queued.getCanonicalPath());
  String prefix=ts.getCanonicalPath()+File.separator;int previous=queries.get(prefix);
  MediaScannerConnection.deferCallbacks=true;MediaScannerConnection.scans.clear();
  GalleryHygiene.runGameData(context,Collections.singletonList(castaway));dataBarrier();
  for(int i=0;i<4;i++)GalleryHygiene.runGameData(context,Collections.singletonList(castaway));dataBarrier();
  require(queries.get(prefix)==previous+1,"in-flight requests started parallel queries");
  MediaScannerConnection.deferCallbacks=false;MediaScannerConnection.completeDeferred();drain();
  require(queries.get(prefix)==previous+3,"in-flight requests did not coalesce one follow-up");
  require(Collections.frequency(MediaScannerConnection.scans,ts.getCanonicalPath())==1,"follow-up duplicated completed scanner work");
  // API 26-28 registers the marker before its first query, and awaits the callback.
  for(int api:new int[]{26,28}){
   Build.VERSION.SDK_INT=api;File part=castaway(sd,"legacy-provider-"+api),target=new File(part,"TSData");
   File photo=image(dir(target,"Res"),"indexed.png");rows.add(photo.getCanonicalPath());
   MediaScannerConnection.deferCallbacks=true;MediaScannerConnection.scans.clear();android.content.ContentResolver.events.clear();
   GalleryHygiene.runGameData(context,Collections.singletonList(part));dataBarrier();
   String expected=new File(target,".nomedia").getCanonicalPath();
   require(MediaScannerConnection.scans.equals(Collections.singletonList(expected)),"legacy marker was not scanned first");
   require(!queries.containsKey(target.getCanonicalPath()+File.separator),"legacy query ran before marker callback");
   MediaScannerConnection.deferCallbacks=false;MediaScannerConnection.completeDeferred();drain();
   List<String> events=android.content.ContentResolver.events;
   require(events.indexOf("complete:"+expected)<events.indexOf("query:"+target.getCanonicalPath()+File.separator),"legacy callback/query order");
   require(!rows.contains(photo.getCanonicalPath()),"legacy marker registration did not clear old classification");
  }
  // API 29 batches real queried files, including audio/video, with wildcard-bearing paths.
  Build.VERSION.SDK_INT=29;File nested=dir(sd,"chosen_%_games/legacy"),nb=pack(nested,"Base");pack(nested,"EP9");
  List<String> indexed=new ArrayList<>();for(int i=0;i<301;i++)indexed.add(image(dir(nb,"TSData/Res"),"row_"+i+(i%3==0?".wav":i%3==1?".avi":".cur")).getCanonicalPath());
  rows.addAll(indexed);MediaScannerConnection.scans.clear();MediaScannerConnection.largestBatch=0;
  GalleryHygiene.runGameData(context,Collections.singletonList(nested));drain();
  for(String path:indexed)require(Collections.frequency(MediaScannerConnection.scans,path)==1&&!rows.contains(path),"legacy real queried path omitted or repeated");
  require(MediaScannerConnection.largestBatch<=128,"query scan batches exceed 128");
  // Modern clean-marker directory skipping must switch to exact files on its next attempt.
  Build.VERSION.SDK_INT=30;File modern=castaway(sd,"modern-skip"),mt=new File(modern,"TSData");
  File preserved=image(mt,".nomedia");Files.write(preserved.toPath(),new byte[12000]);byte[] original=Files.readAllBytes(preserved.toPath());
  File skipped=image(dir(mt,"Res"),"skipped.png");rows.add(skipped.getCanonicalPath());android.content.ContentResolver.skipDirectories.add(mt.getCanonicalPath());
  MediaScannerConnection.scans.clear();int unrelated=org.sims2.port.launcher.Launch.verifications(legacy.getCanonicalFile());
  GalleryHygiene.runGameData(context,Collections.singletonList(modern));drain();Thread.sleep(2600);drain();
  require(Collections.frequency(MediaScannerConnection.scans,mt.getCanonicalPath())==1&&Collections.frequency(MediaScannerConnection.scans,skipped.getCanonicalPath())==1,"modern retry repeated skipped directory instead of exact file fallback");
  require(!rows.contains(skipped.getCanonicalPath())&&Arrays.equals(original,Files.readAllBytes(preserved.toPath())),"fallback failed or rewrote existing large marker");
  require(org.sims2.port.launcher.Launch.verifications(legacy.getCanonicalFile())==unrelated,"retry rediscovered unrelated installation parts");
  // Missing-file callbacks are insufficient: rows remain, three passes exhaust, and explicit
  // requests may re-query but cannot replenish a failed target's scanner budget.
  File retry=castaway(sd,"query-missing"),rt=new File(retry,"TSData"),good=castaway(sd,"query-good"),denied=castaway(sd,"query-denied");
  String missing=new File(rt,"Res/missing.mp3").getCanonicalPath();rows.add(missing);
  File goodFile=image(dir(good,"TSData/Res"),"good.png");rows.add(goodFile.getCanonicalPath());
  android.content.ContentResolver.denied.add(new File(denied,"TSData").getCanonicalPath()+File.separator);
  MediaScannerConnection.scans.clear();GalleryHygiene.runGameData(context,Arrays.asList(retry,good,denied));drain();Thread.sleep(7500);drain();
  require(rows.contains(missing)&&!rows.contains(goodFile.getCanonicalPath()),"fake scanner removed missing row or query error starved other target");
  require(Collections.frequency(MediaScannerConnection.scans,rt.getCanonicalPath())==1&&Collections.frequency(MediaScannerConnection.scans,missing)==2,"failed target did not stop after directory + two file passes");
  int requests=MediaScannerConnection.scans.size();GalleryHygiene.runGameData(context,Arrays.asList(retry,denied));drain();
  require(MediaScannerConnection.scans.size()==requests,"explicit request replenished exhausted scanner budget");
  require(context.getSharedPreferences("gallery_hygiene",0).getStringSet("game_data_pending",new HashSet<>()).isEmpty(),"game-data state persisted in preferences");
  MediaScannerConnection.failHidden=false;roots.clear();
  System.out.println("PASS expected edition boundaries, pack ICO coverage, refresh/follow-up, legacy marker ordering, modern exact-file fallback and per-target retry cap");
 }
 @SuppressWarnings("unchecked")
 public static void main(String[] args)throws Exception{
  clean=GalleryHygiene.class.getDeclaredMethod("clean",Context.class,File.class);clean.setAccessible(true);
  Field field=GalleryHygiene.class.getDeclaredField("WORKER");field.setAccessible(true);worker=(ExecutorService)field.get(null);
  field=GalleryHygiene.class.getDeclaredField("ACTIVE_SCANS");field.setAccessible(true);active=(Set<String>)field.get(null);
  try{modern(new File(args[0]));legacy(new File(args[0]));timeouts(new File(args[0]));queuedPublic(new File(args[0]));publicBudget(new File(args[0]));dataRoots(new File(args[0]));}
  finally{worker.shutdownNow();}
 }
}
"""


LAUNCHER_FIXTURE = r"""package port.launcher;
import java.io.*;
import java.nio.file.*;
import java.nio.channels.FileChannel;
import java.util.*;
import java.util.zip.*;
public class GameDataInstallCheck {
 static void require(boolean value,String what){if(!value)throw new AssertionError(what);}
 static File dir(File p,String path)throws Exception{File f=new File(p,path);Files.createDirectories(f.toPath());return f;}
 static File file(File p,String path)throws Exception{File f=new File(p,path);f.getParentFile().mkdirs();Files.write(f.toPath(),new byte[]{1,2});return f;}
 static void link(File link,File target)throws Exception{
  try{Files.createSymbolicLink(link.toPath(),target.toPath());}
  catch(FileSystemException privilege){
   if(!System.getProperty("os.name").startsWith("Windows"))throw privilege;
   Process p=new ProcessBuilder("cmd.exe","/c","mklink","/J",link.getPath(),target.getPath()).redirectErrorStream(true).start();
   if(p.waitFor()!=0)throw new IOException("fixture junction creation failed");
  }
 }
 static void mark(String edition,File part)throws Exception{for(File dir:Install.gameDataDirectories(edition,part))require(Install.ensureMarker(dir),"marker creation failed");}
 static void marker(File root)throws Exception{File f=new File(root,".nomedia");require(f.isFile()&&f.length()==0,"missing empty install marker: "+root);}
 static Spec.Part part(String id,String marker,String... required){Spec.Part p=new Spec.Part();p.id=id;p.marker=marker;p.required.addAll(Arrays.asList(required));return p;}
 static class GogValidation {
  Gog.Info info;Spec.Part part;
  void check(){}
  __GOG_VALIDATE__
 }
 public static void main(String[] args)throws Exception{
  File cases=dir(new File(args[0]),"install");
  File legacy=new File(cases,"game"),staged=Install.staging(legacy);require(!new File(staged,".nomedia").exists(),"staging root marked");
  file(staged,"Base/TSData/Res/Config/globalProps.xml");file(staged,"Base/TSData/Res/Objects/objects.package");file(staged,"EP9/TSData/Res/Config/globalProps.xml");file(staged,"EP9/TSData/Res/Objects/objects.package");file(staged,"EP9/Sims2EP9.ico");file(staged,"EP9/TSBin/Sims3.ico");Install.commit(staged,legacy);mark("legacy",legacy);marker(new File(legacy,"Base"));marker(new File(legacy,"EP9"));require(!new File(legacy,".nomedia").exists(),"install root marked");
  Spec.Part lp=part("game","EP9/TSData/Res/Config/globalProps.xml","Base/TSData/","EP9/TSData/");
  require(Install.present(lp,legacy)&&Install.missing(lp,legacy).isEmpty(),"marker changed Legacy required-file verification");
  File copied=new File(cases,"copied-game");
  Install.CopyJob copy=new Install.CopyJob(null,Collections.singletonList(legacy),Collections.singletonList(copied),Collections.singletonList(Collections.emptyList()));
  copy.work();require(Install.present(lp,copied),"copied content invalid");mark("legacy",copied);marker(new File(copied,"Base"));require(copy.itemsTotal==6&&copy.itemsDone==6,"root marker entered folder-copy file counts");
  File moveSource=dir(cases,"move-source");file(moveSource,"TSData/Res/UI/Cursors/cursor.cur");File moved=new File(cases,"moved-game");
  new Install.MoveJob(null,Collections.singletonList(moveSource),Collections.singletonList(moved)).work();mark("castaway",moved);marker(new File(moved,"TSData"));
  File archive=new File(cases,"castaway.zip");
  try(ZipOutputStream zip=new ZipOutputStream(new FileOutputStream(archive))){
   for(String path:Arrays.asList("TSData/Res/Sound/Island.package","TSData/Res/Config/globalProps.xml",".nomedia","TSData/.nomedia")){
    zip.putNextEntry(new ZipEntry(path));zip.write(path.endsWith(".nomedia")?new byte[5000]:new byte[]{1,2});zip.closeEntry();
   }
  }
  Spec.Distribution cs=new Spec.Distribution();cs.id="castaway";
  cs.parts.add(part("game","TSData/Res/Sound/Island.package","TSData/Res/Sound/Island.package","TSData/Res/Config/globalProps.xml"));
  try(FileChannel channel=new FileInputStream(archive).getChannel()){
   Zip zip=new Zip(channel);List<Install.ArchivePart> plans=Install.plan(zip,Collections.singletonList(cs));
   require(plans.size()==1&&plans.get(0).entries.size()==2&&plans.get(0).size==4,"ZIP game-root marker entered verification plan/counts");
   StoredArchive.Plan mounted=StoredArchive.plan(zip,"",Collections.emptyList());
   require(mounted.items.size()==2,"root marker entered mounted archive index");
   File castaway=new File(cases,"castaway");new Install.UnpackJob(null,zip,plans,Collections.singletonList(castaway)).work();
   mark("castaway",castaway);marker(new File(castaway,"TSData"));require(Install.present(cs.parts.get(0),castaway),"Castaway verification rejected marker");
  }
  File documentChoice=dir(cases,"Documents/picked-mixed");file(documentChoice,"family.png");
  File data=dir(documentChoice,"tSdAtA");
  mark("castaway",documentChoice);marker(data);
  require(!new File(documentChoice,".nomedia").exists(),"mixed picked root marked");
  File tooDeep=dir(documentChoice,"Backups/TSData");mark("castaway",documentChoice);
  require(!new File(tooDeep,".nomedia").exists(),"discovery exceeded depth two");
  File marker=new File(data,".nomedia");Files.write(marker.toPath(),data.getCanonicalPath().getBytes("UTF-8"));
  byte[] written=Files.readAllBytes(marker.toPath());long time=marker.lastModified();
  require(Install.ensureMarker(data)&&Arrays.equals(written,Files.readAllBytes(marker.toPath()))&&marker.lastModified()==time,"scanner-written marker rejected or changed");
  Files.write(marker.toPath(),new byte[4097]);require(Install.ensureMarker(data)&&marker.length()==4097,"large regular marker rejected or changed");
  File bad=dir(cases,"invalid/TSData");dir(bad,".nomedia");require(!Install.ensureMarker(bad),"directory marker accepted");
  File linked=dir(cases,"linked/TSData"),outside=dir(cases,"external-marker");
  link(new File(linked,".nomedia"),outside);
  require(!Install.ensureMarker(linked),"linked marker accepted");
  File linkedPart=dir(cases,"linked-part");link(new File(linkedPart,"TSData"),data);
  require(Install.gameDataDirectories("castaway",linkedPart).isEmpty(),"linked TSData traversed");
  for(String path:Arrays.asList("Download","DCIM","Pictures","Music","Movies","game.part","userdata","userdata/Documents/EA Games/Game/Downloads")){
   File root=dir(cases,path);mark("castaway",root);require(!new File(root,".nomedia").exists(),"non-TSData root marked: "+path);
  }
  require(Install.rootMarker("EP9/.nomedia")&&Install.rootMarker("EP9/TSData/.nomedia")&&Install.rootMarker("tsdata/.nomedia")&&Install.rootMarker(".nomedia")&&!Install.rootMarker("TSData/Res/.nomedia"),"metadata exclusion scope");
  Files.write(new File(legacy,".nomedia").toPath(),legacy.getCanonicalPath().getBytes("UTF-8"));
  GogValidation gog=new GogValidation();gog.info=new Gog.Info(new File(cases,"setup.exe"));gog.part=lp;
  for(String path:Arrays.asList("base/tsdata/res/config/globalprops.xml","base/tsdata/res/objects/objects.package","ep9/tsdata/res/config/globalprops.xml","ep9/tsdata/res/objects/objects.package","ep9/sims2ep9.ico","ep9/tsbin/sims3.ico"))gog.info.files.put(path,2L);
  Files.write(new File(legacy,"Base/TSData/.nomedia").toPath(),new byte[5000]);
  gog.validate(legacy,"");
  File rootMarker=new File(legacy,".nomedia");Files.delete(rootMarker.toPath());Files.createDirectory(rootMarker.toPath());
  boolean badRoot=false;try{gog.validate(legacy,"");}catch(Failure expected){badRoot=true;}require(badRoot,"GOG directory marker accepted");Files.delete(rootMarker.toPath());
  link(rootMarker,outside);badRoot=false;try{gog.validate(legacy,"");}catch(Failure expected){badRoot=true;}require(badRoot,"GOG linked marker accepted");Files.delete(rootMarker.toPath());
  Files.write(rootMarker.toPath(),new byte[16000]);gog.validate(legacy,"");
  File extra=file(legacy,"unexpected.png");boolean rejected=false;
  try{gog.validate(legacy,"");}catch(Failure expected){rejected=true;}
  require(rejected,"GOG verification weakened beyond root marker exclusion");require(extra.delete(),"fixture cleanup");
  System.out.println("PASS actual launcher subtree markers, nonempty/link metadata, ZIP/copy/mount exclusions and tolerant GOG verification");
 }
}
"""


NATIVE_FIXTURE = r"""
#define __ANDROID__ 1
#define GALLERY_MAX_BYTES (8u << 20)
#define GALLERY_COMPARE_LIMIT (8u << 20)
#define GALLERY_MAX_NAMES 100u
typedef unsigned long long size_t;
typedef long long ssize_t;
typedef long long off_t;
typedef unsigned long long uint64_t;
typedef unsigned int uint32_t;
struct timespec { long long tv_sec, tv_nsec; };
struct stat { long long st_dev, st_ino, st_size; int st_mode; struct timespec st_mtim; };
#define NULL ((void*)0)
#define S_ISREG(m) ((m)==1)
#define O_RDONLY 0
#define O_WRONLY 1
#define O_CREAT 2
#define O_EXCL 4
#define O_CLOEXEC 8
#define O_NOFOLLOW 16
#define O_DIRECTORY 32
#define EEXIST 17
#define ENOENT 2
#define ENOTEMPTY 39
#define EINVAL 22
#define ENOSYS 38
#define EPERM 1
#define SYS_renameat2 123
#define AT_SYMLINK_NOFOLLOW 256
#define CLOCK_REALTIME 0
static int clock_gettime(int c,struct timespec*t){t->tv_sec=123;t->tv_nsec=456000000;return 0;}
#define EINTR 4
#define EIO 5
#define ERROR_PATH_NOT_FOUND_ 3
#define VSTAT_BEGIN(...)
#define VSTAT_END(...)
static int errno;
static size_t strlen(const char*p){size_t n=0;while(p[n])n++;return n;}
static int strcmp(const char*a,const char*b){while(*a&&*a==*b){a++;b++;}return (unsigned char)*a-(unsigned char)*b;}
static char *strrchr(const char*p,int c){char*r=NULL;do{if(*p==c)r=(char*)p;}while(*p++);return r;}
static void *memcpy(void*d,const void*s,size_t n){for(size_t i=0;i<n;i++)((char*)d)[i]=((const char*)s)[i];return d;}
static void *memset(void*d,int v,size_t n){for(size_t i=0;i<n;i++)((char*)d)[i]=(char)v;return d;}
static int memcmp(const void*a,const void*b,size_t n){for(size_t i=0;i<n;i++)if(((const unsigned char*)a)[i]!=((const unsigned char*)b)[i])return ((const unsigned char*)a)[i]-((const unsigned char*)b)[i];return 0;}
static void copy(char*d,const char*s){memcpy(d,s,strlen(s)+1);}
static int snprintf(char*out,size_t cap,const char*fmt,...){
 char tmp[2048];size_t n=0;__builtin_va_list args;__builtin_va_start(args,fmt);
 while(*fmt){
  if(*fmt!='%'){tmp[n++]=*fmt++;continue;}++fmt;
  if(*fmt=='s'){const char*p=__builtin_va_arg(args,const char*);while(*p)tmp[n++]=*p++;++fmt;}
  else if(*fmt=='.'){fmt+=3;int length=__builtin_va_arg(args,int);const char*p=__builtin_va_arg(args,const char*);for(int i=0;i<length&&p[i];i++)tmp[n++]=p[i];}
  else if(*fmt=='u'||*fmt=='l'){unsigned long long v;if(*fmt=='l'){fmt+=2;v=__builtin_va_arg(args,unsigned long long);}else v=__builtin_va_arg(args,unsigned);char digits[24];int m=0;do{digits[m++]=(char)('0'+v%10);v/=10;}while(v);while(m)tmp[n++]=digits[--m];++fmt;}
  else return -1;
 }
 __builtin_va_end(args);if(cap){size_t m=n<cap-1?n:cap-1;memcpy(out,tmp,m);out[m]=0;}return (int)n;
}
static const char source_path[]="/sdcard/Sims2/userdata/Documents/EA Games/Game/Storytelling/snapshot_test.jpg";
static const char folder_path[]="/sdcard/Sims2/userdata/Documents/EA Games/Game/Storytelling";
static const char data_root[]="/sdcard/Sims2/userdata";
static unsigned char source_data[8]={255,216,1,2,255,217},heap[32];
static size_t source_size=6;
static int failures, exported, sync_source_fail, close_source_fail, sync_public_fail, close_public_fail, write_fail, read_fail, identity_changed, opens, removed, source_closed;
static int marker_present, real_entry, recreate, rmdir_calls, last_error;
static int replace_part,rename_fail,identity_counter,atomic_error,atomic_calls,fallback_calls,atomic_race,overwritten;
static long long fd_identity[101];
static void *malloc(size_t n){return n<=sizeof heap?heap:NULL;}
static void free(void*p){}
static void void_log(const char *fmt,...){if(!strcmp(fmt,"[gallery] snapshot export failed: %.120s"))failures++;else exported++;}
/* files.c descriptor accounting (P5): the extracted file_destroy reports closes; the probe tracks them here. */
static int probe_fd_closes, fd_accounting_broken;
void void_fs_fd_closed(void){++probe_fd_closes;}
void void_fs_fd_opened(void){}
static char *realpath(const char*p,char*out){copy(out,p);return out;}
static int path_below(const char*p,const char*r){return 1;}
static int gallery_snapshot_path(const char*p){return 1;}
static int gallery_image_folder(const char*p){return 1;}
static int mkdir(const char*p,int mode){return 0;}
typedef struct {char name[520];unsigned char data[32];off_t size;long long inode;int exists,writing;} public_file;
static public_file photos[101];
static int open(const char*p,int flags,...){if(flags&O_DIRECTORY)return !strcmp(p,folder_path)?201:200;return 11;}
static int openat(int fd,const char*name,int flags,...){
 int slot=-1;
 for(int i=0;i<101;i++){if(photos[i].exists&&!strcmp(photos[i].name,name)){errno=EEXIST;fd_identity[i]=photos[i].inode;return flags&O_CREAT?-1:1000+i;}if(!photos[i].exists&&slot<0)slot=i;}
 if(!(flags&O_CREAT)){errno=ENOENT;return -1;}
 if(!(flags&O_EXCL)||slot<0){errno=EIO;return -1;}
 opens++;public_file*p=&photos[slot];copy(p->name,name);p->exists=p->writing=1;p->size=0;p->inode=++identity_counter;fd_identity[slot]=p->inode;return 1000+slot;
}
static int fstat(int fd,struct stat*st){
 memset(st,0,sizeof *st);st->st_dev=1;st->st_mode=1;
 if(fd<1000){st->st_ino=fd==11&&identity_changed?99:42;st->st_size=(off_t)source_size;return 0;}
 st->st_ino=fd_identity[fd-1000];st->st_size=photos[fd-1000].size;return 0;
}
static int fstatat(int fd,const char*name,struct stat*st,int flags){
 for(int i=0;i<101;i++)if(photos[i].exists&&!strcmp(photos[i].name,name)){
  memset(st,0,sizeof *st);st->st_dev=1;st->st_ino=photos[i].inode;st->st_size=photos[i].size;st->st_mode=1;return 0;
 }errno=ENOENT;return -1;
}
static int move_photo(const char*a,const char*b){
 if(rename_fail){errno=EIO;return -1;}
 for(int i=0;i<101;i++)if(photos[i].exists&&!strcmp(photos[i].name,a)){
  for(int j=0;j<101;j++)if(photos[j].exists&&!strcmp(photos[j].name,b)){photos[j].exists=0;overwritten++;}
  copy(photos[i].name,b);return 0;
 }errno=ENOENT;return -1;
}
static int renameat(int olddir,const char*a,int newdir,const char*b){
 fallback_calls++;if(olddir!=200||newdir!=200){errno=EIO;return -1;}return move_photo(a,b);
}
static long syscall(long number,int olddir,const char*a,int newdir,const char*b,unsigned flags){
 atomic_calls++;if(number!=SYS_renameat2||olddir!=200||newdir!=200||flags!=1u){errno=EIO;return -1;}
 if(atomic_error){errno=atomic_error;return -1;}
 if(atomic_race){atomic_race=0;copy(photos[1].name,b);photos[1].exists=1;photos[1].inode=999;photos[1].data[0]=77;}
 for(int i=0;i<101;i++)if(photos[i].exists&&!strcmp(photos[i].name,b)){errno=EEXIST;return -1;}
 return move_photo(a,b);
}
static ssize_t pread(int fd,void*out,size_t n,off_t at){
 if(fd==11){if(read_fail){errno=EIO;return -1;}if(n>source_size-(size_t)at)n=source_size-(size_t)at;memcpy(out,source_data+at,n);return (ssize_t)n;}
 public_file*p=&photos[fd-1000];if(n>(size_t)(p->size-at))n=(size_t)(p->size-at);memcpy(out,p->data+at,n);return (ssize_t)n;
}
static ssize_t write(int fd,const void*bytes,size_t n){
 if(write_fail){if(replace_part)photos[fd-1000].inode=9999;errno=EIO;return -1;}public_file*p=&photos[fd-1000];if(n>sizeof p->data-(size_t)p->size)return -1;memcpy(p->data+p->size,bytes,n);p->size+=(off_t)n;return (ssize_t)n;
}
static int sync_file_data(int fd,void*ns){return fd==10?sync_source_fail:sync_public_fail;}
static int close(int fd){
 if(fd==10){source_closed++;return close_source_fail?-1:0;}
 if(fd>=1000&&photos[fd-1000].writing){photos[fd-1000].writing=0;return close_public_fail?-1:0;}
 return 0;
}
static int unlinkat(int fd,const char*name,int flags){
 if(fd==201){marker_present=0;return 0;}
 for(int i=0;i<101;i++)if(photos[i].exists&&!strcmp(photos[i].name,name)){photos[i].exists=0;removed++;return 0;}return -1;
}
typedef struct {int index;} DIR;
struct dirent {char d_name[32];};
static DIR listing;
static DIR *fdopendir(int fd){listing.index=0;return &listing;}
static struct dirent *readdir(DIR*d){static struct dirent e;
 while(d->index<4){int i=d->index++;const char*n=i==0?".":i==1?"..":i==2?(marker_present?".nomedia":NULL):(real_entry?"keep.jpg":NULL);if(n){copy(e.d_name,n);return &e;}}return NULL;
}
static int dirfd(DIR*d){return 201;}
static int closedir(DIR*d){return 0;}
static int rmdir(const char*p){rmdir_calls++;if(recreate){marker_present=1;recreate--;}if(marker_present||real_entry){errno=ENOTEMPTY;return -1;}return 0;}
static char *to_host(const char*p,void*a,void*b){return (char*)p;}
static int original_game_object(const char*p){return 0;}
static int refuse_game_path(const char*p){return 0;}
static int neighborhood_mutation(const char*p,void*f){return 1;}
static void dircache_removed(const char*p){}
static void void_set_last_error(unsigned e){last_error=e;}
static unsigned void_errno_to_win32(int e){return (unsigned)e;}
typedef struct file_t {int fd,std_stream,cache_wrote,gallery_snapshot,gallery_written,gallery_write_failed,delete_on_close,werr,direct_read_fd,writable;uint64_t path_key;char*host_path;void*wbuf,*package_prefix;struct file_t*file_next;} file_t;
typedef struct {void*data;} void_object;
static file_t*live_files;
static int file_flush(file_t*f){return 0;}
static void void_readcache_flush_key(uint64_t key){}
static int void_readcache_size(uint64_t key,off_t*size){return 0;}
static void file_unlist(file_t*f){}
static void dircache_writer(const char*p,int delta){}
static int refuse_download(const char*p){return 0;}
static int neighborhood_scratch(const char*p){return 0;}
static int package_refuse_unlink(const char*p){return 0;}
static int unlink(const char*p){return 0;}
static void package_note_removed(const char*p){}
static void void_readcache_changed(const char*p){}
__FUNCTIONS__
static void reset(void){
 memset(photos,0,sizeof photos);failures=exported=sync_source_fail=close_source_fail=sync_public_fail=close_public_fail=write_fail=read_fail=identity_changed=opens=removed=source_closed=0;
 marker_present=1;real_entry=recreate=rmdir_calls=replace_part=rename_fail=identity_counter=atomic_error=atomic_calls=fallback_calls=atomic_race=overwritten=0;last_error=77;source_size=6;source_data[5]=217;
}
static int find(const char*name){for(int i=0;i<101;i++)if(photos[i].exists&&!strcmp(photos[i].name,name))return i;return -1;}
static void destroy(int sticky){file_t f;memset(&f,0,sizeof f);f.fd=10;f.direct_read_fd=-1;f.host_path=(char*)source_path;f.gallery_snapshot=f.gallery_written=1;f.gallery_write_failed=sticky;void_object o={&f};int before=probe_fd_closes;file_destroy(&o);if(source_closed&&probe_fd_closes!=before+1)fd_accounting_broken=1;}
#ifdef _WIN32
/* Freestanding Windows fixture: probe large extracted POSIX stack frames. */
__attribute__((naked)) void ___chkstk_ms(void){
 __asm__("pushq %rcx\n\tpushq %rax\n\tleaq 24(%rsp),%rcx\n\t"
         "cmpq $4096,%rax\n\tjb 2f\n\t1: subq $4096,%rcx\n\t"
         "testq %rcx,(%rcx)\n\tsubq $4096,%rax\n\tcmpq $4096,%rax\n\tja 1b\n\t"
         "2: subq %rax,%rcx\n\ttestq %rcx,(%rcx)\n\tpopq %rax\n\tpopq %rcx\n\tret");
}
#define EXPORT __declspec(dllexport)
int gallery_entry(void*a,unsigned b,void*c){return 1;}
#else
#define EXPORT __attribute__((visibility("default")))
#endif
EXPORT int gallery_fixture(void){
 reset();destroy(0);if(exported!=1||failures||opens!=1||source_closed!=1||find("snapshot_test.jpg")<0)return 1;
 destroy(0);if(exported!=1||failures||opens!=1)return 2;
 source_data[2]=9;destroy(0);if(find("snapshot_test_2.jpg")<0||photos[0].data[2]!=1||exported!=2)return 3;
 source_data[2]=8;destroy(0);if(find("snapshot_test_3.jpg")<0||exported!=3)return 4;source_data[2]=1;
 reset();write_fail=1;destroy(0);if(failures!=1||removed!=1||find("snapshot_test.jpg")>=0)return 5;
 reset();sync_public_fail=1;destroy(0);if(failures!=1||removed!=1||exported)return 6;
 reset();close_public_fail=1;destroy(0);if(failures!=1||removed!=1||exported)return 7;
 reset();sync_source_fail=1;destroy(0);if(failures!=1||opens||source_closed!=1)return 8;
 reset();close_source_fail=1;destroy(0);if(failures!=1||opens||source_closed!=1)return 9;
 reset();destroy(1);if(failures!=1||opens)return 10;
 reset();identity_changed=1;destroy(0);if(failures!=1||opens)return 11;
 reset();source_data[5]=0;destroy(0);if(failures!=1||opens)return 12;
 reset();read_fail=1;destroy(0);if(failures!=1||opens)return 13;
 reset();source_size=GALLERY_MAX_BYTES+1;destroy(0);if(failures!=1||opens)return 14;
 reset();for(unsigned i=1;i<=100;i++){public_file*p=&photos[i-1];if(i==1)copy(p->name,"snapshot_test.jpg");else snprintf(p->name,sizeof p->name,"snapshot_test_%u.jpg",i);p->exists=1;p->size=6;p->inode=++identity_counter;memcpy(p->data,source_data,6);p->data[2]=9;}
 destroy(0);if(failures||opens!=1||!photos[100].exists||find("snapshot_test_101.jpg")>=0||exported!=1)return 15;
 reset();recreate=1;if(!remove_directory(folder_path)||rmdir_calls!=2||marker_present||last_error!=77)return 16;
 reset();recreate=2;if(remove_directory(folder_path)||rmdir_calls!=2||last_error!=ENOTEMPTY)return 17;
 reset();real_entry=1;if(remove_directory(folder_path)||!marker_present||last_error!=ENOTEMPTY)return 18;
 if(!s2_gallery_marker_name(".nomedia")||s2_gallery_marker_name(".NOMEDIA"))return 19;
 reset();replace_part=write_fail=1;destroy(0);if(failures!=1||removed||!photos[0].exists||photos[0].inode!=9999)return 20;
 reset();rename_fail=1;destroy(0);if(failures!=1||removed!=1||find("snapshot_test.jpg")>=0)return 21;
 reset();copy(photos[0].name,".snapshot_test.jpg.part");photos[0].exists=1;photos[0].inode=900;destroy(0);
 if(failures||exported!=1||!photos[0].exists||photos[0].inode!=900)return 22;
 reset();atomic_error=EINVAL;destroy(0);if(failures||exported!=1||atomic_calls!=1||fallback_calls!=1)return 23;
 reset();atomic_error=ENOSYS;destroy(0);if(failures||exported!=1||fallback_calls!=1)return 24;
 reset();atomic_error=EPERM;destroy(0);if(failures||exported!=1||fallback_calls!=1)return 25;
 reset();atomic_error=EIO;destroy(0);if(failures!=1||fallback_calls||exported)return 26;
 reset();atomic_race=1;destroy(0);if(failures||exported!=1||fallback_calls||atomic_calls!=2||overwritten||photos[1].data[0]!=77)return 27;
 /* descriptor accounting: every destroy that closed the source reported it exactly once */
 if(fd_accounting_broken)return 28;
 return 0;
}
"""


def c_function(source, signature):
    """Extract one C function while ignoring braces in literals and comments."""
    match = re.search(signature + r"\s*\{", source)
    assert match, "missing C function: " + signature
    start = match.end() - 1
    depth = 0
    tokens = r'//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'|[{}]'
    for token in re.finditer(tokens, source[start:], re.S):
        if token.group() == "{":
            depth += 1
        elif token.group() == "}":
            depth -= 1
            if depth == 0:
                return source[start:start + token.end()]
    raise AssertionError("unterminated C function: " + signature)


def source_contract(java, native):
    match = re.search(r"IMAGE_FOLDERS\s*=\s*\{(.*?)\}", java, re.S)
    assert match, "missing image folder allowlist"
    assert set(re.findall(r'"([^"]+)"', match[1])) == FOLDERS, "incorrect marker folder list"
    assert not re.search(r"getContentResolver\(\)\s*\.delete\s*\(", java), "MediaStore deletion can delete player files"
    assert "Executors.newSingleThreadExecutor()" in java and "WORKER.execute(" in java
    activity = (APP / "GameActivity.java").read_text(encoding="utf-8")
    assert activity.count("GalleryHygiene.run(this, galleryProfile);") == 2
    pause = activity.split("void onPause()", 1)[1].split("super.onPause();", 1)[0]
    assert "GalleryHygiene.run(this, galleryProfile);" in pause
    assert "extends GameActivity" in (APP / "CastawayActivity.java").read_text(encoding="utf-8")

    predicate = native.split("static int gallery_snapshot_path(", 1)[1].split(
        "static void gallery_export_snapshot(", 1)[0]
    assert 'strncasecmp(name + 1, "snapshot_", 9)' in predicate, "must reject thumbnail_ names"
    assert 'strcasecmp(name + 1 + length - 4, ".jpg")' in predicate
    assert 'strlen("Storytelling")' in predicate and 'strncasecmp(parent, "Storytelling"' in predicate
    assert '"Storytelling"' in java and "Storytelling" in FOLDERS
    for shared in ('"/sdcard/Pictures/The Sims 2"', '"snapshot_"', '".jpg"'):
        assert shared in java and shared in native, "Java/native names differ: " + shared
    assert 'name.startsWith("snapshot_")' in java and 'name.endsWith(".jpg")' in java
    assert "toLowerCase(Locale.ROOT)" in java
    create = native.split("static uint32_t create_file_uncounted(", 2)[2].split(
        "WINAPI_EXPORT(K32, CreateFileA", 1)[0]
    candidate = re.search(r"f->gallery_snapshot\s*=\s*write\s*&&\s*gallery_snapshot_path\(host\);", create)
    assert candidate, "missing writable snapshot path classification"
    gate = re.search(r"if\s*\(!\((.*?)\)\)\s*f->gallery_snapshot\s*=\s*0;", create[candidate.end():], re.S)
    assert gate, "capture eligibility must reject handles without a creation/truncation disposition"
    for disposition in ("CREATE_NEW_", "CREATE_ALWAYS_", "TRUNCATE_EXISTING_"):
        assert re.search(r"disposition\s*==\s*" + disposition, gate[1])
    assert re.search(r"disposition\s*==\s*OPEN_ALWAYS_\s*&&\s*!exists", gate[1])
    assert "OPEN_EXISTING_" not in gate[1], "premade OPEN_EXISTING edits must not export"
    assert "gallery_exclusive" in create and "oflags |= O_EXCL" in create
    assert re.search(r"errno == EEXIST && gallery_exclusive.*?exists = 1;", create, re.S), \
        "OPEN_ALWAYS must distinguish actual creation from an externally existing file"
    close = native.split("static void file_destroy(", 1)[1].split("static uint32_t file_handle(", 1)[0]
    assert close.index("file_flush(f)") < close.index("void_readcache_flush_key") < close.index("gallery_export_snapshot")
    assert "f->gallery_written || f->gallery_write_failed" in close
    copy = native.split("static uint32_t copy_file_uncounted(", 2)[2].split("WINAPI_EXPORT(K32, CopyFileA", 1)[0]
    assert "gallery_" not in copy, "template copies must never export premade snapshots"
    export = native.split("static void gallery_export_snapshot(", 1)[1].split("static void file_destroy(", 1)[0]
    assert "GALLERY_MAX_NAMES 100u" in native and "suffix <= GALLERY_MAX_NAMES" in export
    assert "GALLERY_MAX_BYTES (8u << 20)" in native and "GALLERY_COMPARE_LIMIT (8u << 20)" in native
    assert "O_WRONLY | O_CREAT | O_EXCL" in export and "openat(directory, part" in export
    assert '".%s.part"' in export
    assert "gallery_publish(directory, part, name)" in export
    assert export.index("close(out)") < export.index("gallery_publish(directory, part, name)")
    publication = c_function(native, r"static int gallery_publish\([^)]*\)")
    assert "SYS_renameat2, directory, part, directory, name, 1u" in publication
    assert "errno != EINVAL && errno != ENOSYS && errno != EPERM" in publication
    assert publication.index("SYS_renameat2") < publication.index("fstatat(directory, name") < publication.index("renameat(directory, part, directory, name)")
    assert "if (errno != EEXIST) goto failed" in export
    assert "rename(temporary" not in export and "destination[" not in export
    unique = c_function(native, r"static void gallery_unique_name\([^)]*\)")
    assert "CLOCK_REALTIME" in unique and "_%llu_%u.jpg" in unique
    assert "if (!selected) gallery_unique_name" in export
    cleanup = c_function(native, r"static void gallery_unlink_part\([^)]*\)")
    assert "current.st_dev == owned->st_dev" in cleanup and "current.st_ino == owned->st_ino" in cleanup
    assert "fstatat(directory, part" in cleanup and "unlinkat(directory, part, 0)" in cleanup
    assert "unlinkat(directory, name" not in export and "unlink(destination)" not in export
    assert "link(" not in export, "hidden staging must remain independent of hard-link support"
    assert "errno != EEXIST" in export and '"%.*s_%u.jpg"' in export
    assert "output.st_size == (off_t)size" in export and "memcmp(bytes + at, other, want)" in export
    assert "if (identical) { close(directory); return; }" in export
    assert "GALLERY_COMPARE_LIMIT - compared" in export, "collision comparisons must be bounded"
    assert 'mkdir("/sdcard/Pictures", 0775)' in export and "mkdir(album, 0775)" in export
    assert "sync_file_data(out, NULL)" in export and "close(out)" in export
    assert "if (partial && owned_valid) gallery_unlink_part" in export
    assert "fstat(out, &owned)" in export
    assert "gallery_export_failure(failure)" in export
    failure = c_function(native, r"static void gallery_export_failure\([^)]*\)")
    assert 'snapshot export failed: %.120s' in failure, "failure log must be one bounded line"
    capture = c_function(native, r"static unsigned char \*gallery_read_snapshot\([^)]*\)")
    for clause in ("input.st_dev != identity.st_dev", "input.st_ino != identity.st_ino", "input.st_size > GALLERY_MAX_BYTES"):
        assert clause in capture
    for byte in ("bytes[0] != 0xff", "bytes[1] != 0xd8", "bytes[*size - 2] != 0xff", "bytes[*size - 1] != 0xd9"):
        assert byte in capture, "staged JPEG validation missing: " + byte
    assert "flush_failed || f->werr || f->gallery_write_failed" in close
    assert "!f->delete_on_close" in close
    assert close.index("sync_file_data(f->fd, NULL)") < close.index("gallery_read_snapshot(f") < close.index("source_close_failed = close(f->fd)") < close.index("gallery_export_snapshot")
    assert "if (source_close_failed) gallery_export_failure" in close
    for api in ("FlushFileBuffers", "SetEndOfFile"):
        body = c_function(native, r"WINAPI_EXPORT\(K32, " + api + r", 1\)")
        assert "f->gallery_write_failed = 1" in body, "failed source finalization must remain sticky"
    write = c_function(native, r"WINAPI_EXPORT\(K32, WriteFile, 5\)")
    assert write.index("f->gallery_write_failed = 1") < write.index("void_vm_readable"), \
        "all early WriteFile failures must stick, including invalid guest buffers"
    assert "previous_failure || (put != (ssize_t)size)" in write, "short writes must permanently disqualify a capture"
    assert "f->gallery_write_failed = 0" not in write
    flush = c_function(native, r"static int file_flush\([^)]*\)")
    assert "if (rc) f->gallery_write_failed = 1;" in flush
    key = c_function(native, r"static uint64_t file_path_key\([^)]*\)")
    assert "if (gallery_snapshot_path(path)) return 0;" in key, \
        "snapshots must bypass cache writeback because its flush API cannot report failure"
    assert "if (f->path_key && size" in write, "zero-key snapshots must bypass cache writes"

    image_folder = c_function(native, r"static int gallery_image_folder\([^)]*\)")
    names = re.search(r"names\[\]\s*=\s*\{(.*?)\}", image_folder, re.S)
    assert names and set(re.findall(r'"([^"]+)"', names[1])) == FOLDERS, "native/Java marker allowlists differ"
    assert "path_below(path, data_root)" in image_folder
    for part in ("/Documents/EA Games/", "/Documents/Electronic Arts/", "Neighborhoods/"):
        assert part in image_folder, "native markers must follow the same profile walk as Java"
    assert "gallery_image_folder(folder)" in predicate, "capture export must stay in recognized profile Storytelling folders"
    marker = c_function(native, r"static void gallery_mark_directory\([^)]*\)")
    assert "gallery_image_folder(path)" in marker and "path_below(resolved, root)" in marker
    assert '"%s/.nomedia"' in marker and "O_EXCL" in marker and "O_NOFOLLOW" in marker
    for encoding in ("A", "W"):
        mkdir = c_function(native, r"WINAPI_EXPORT\(K32, CreateDirectory" + encoding + r", 2\)")
        assert re.search(r"!mkdir\(host, 0775\).*?gallery_mark_directory\(host\)", mkdir, re.S)
    remove = c_function(native, r"static uint32_t remove_directory\([^)]*\)")
    assert "readdir(directory)" in remove, "Java-created markers must be observed outside cached listings"
    assert "s2_gallery_marker_name(entry->d_name)" in remove and "only_marker = 0" in remove
    assert "attempt < 2" in remove and "removal_error != ENOTEMPTY" in remove
    assert "errno = removal_error" in remove
    assert re.search(r"only_marker && seen && !unlinkat\(dirfd\(directory\), \".nomedia\", 0\)", remove)
    assert remove.index("unlinkat(") < remove.index("rmdir(host)")
    assert "dircache_removed(marker)" in remove and "dircache_removed(host)" in remove
    gather = c_function(native, r"static void find_gather\([^)]*\)")
    assert "if (s2_gallery_marker_name(name)) return;" in gather
    marker_name = c_function(native, r"int s2_gallery_marker_name\([^)]*\)")
    assert '!strcmp(name, ".nomedia")' in marker_name, "marker filtering must be exact-case"
    cache = (ROOT / "android/host/dircache.c").read_text(encoding="utf-8")
    for signature in (r"static void zip_child\([^)]*\)", r"static dc_dir \*get_dir\([^)]*\)",
                      r"void dircache_created\([^)]*\)", r"void dircache_renamed\([^)]*\)"):
        assert "s2_gallery_marker_name(" in c_function(cache, signature)

    assert "Build.VERSION.SDK_INT < 30" in java
    assert "scans.add(marker.getPath())" in java and "image(file)" in java
    assert "SCAN_BATCH = 128" in java and "scans.size() == SCAN_BATCH" in java
    assert "putStringSet(pendingKey, pending)" in java and "getStringSet(pendingKey" in java
    assert "SCAN_TIMEOUT_MS = 60_000" in java and "TIMEOUTS.schedule(" in java
    assert "MAX_RECONCILE_ATTEMPTS = 3" in java and "RECONCILE_ATTEMPTS.clear()" in java
    assert "SCANS.get(id) != state" in java and "state.generation == generation" in java
    assert "if (state.hidden || uri != null) state.confirmed.add(path)" in java
    finish = java.split("private static void finishScan",1)[1].split("private static void expireScan",1)[0]
    assert finish.index("WORKER.execute(") < finish.index("state.finished.finish(confirmed)")
    assert "REQUESTS.put(profile.getAbsolutePath()" in java and "scheduleRequests()" in java
    assert "PUBLIC_RETRIES" in java and "run(app, profile)" in java
    assert "cleanParts(scanTime)" in java and "if (stagingPart(name)" in java
    assert 'image.startsWith("snapshot_") && image.endsWith(".jpg") && image.length() > 13' in java
    assert 'name.endsWith(".part")' in java
    assert "MAX_PUBLIC_ATTEMPTS = 3" in java and '"public_retry:" + file.getAbsolutePath()' in java
    assert 'publicAttempts(prefs, retryKey) < MAX_PUBLIC_ATTEMPTS' in java
    assert 'putLong(retryKey + ":attempts", publicAttempts(prefs, retryKey) + 1)' in java
    assert 'if (!retryable) edit.putLong(key, scanTime)' in java
    assert 'boolean firstPublicPass = PUBLIC_STARTED.add' in java
    assert '!PUBLIC_DIRTY.contains(profile.getAbsolutePath())' in java
    assert 'boolean changedFailure = changedExhausted(exhausted)' in java
    assert "now - file.lastModified() > WALK_INTERVAL" in java and "file.delete()" in java
    assert "confirmed.size() == scans.size()" in java
    assert activity.index("neighborhoodBackup.beginSession()") < activity.index("GalleryHygiene.run(this, galleryProfile);")
    # Preparation may hold a session while Back is cancelling extraction.
    # Gallery writes begin only after native startup (presetfix/rev3afix).
    assert "if (started && neighborhoodSession != null) GalleryHygiene.run(this, galleryProfile);" in pause
    assert "BUSY.compareAndSet(false, true)" in java and "finally { BUSY.set(false); scheduleRequests(); }" in java
    assert "WALK_INTERVAL = 10 * 60 * 1000" in java and "scanTime - lastWalk >= WALK_INTERVAL" in java
    assert "albumTime == prefs.getLong(albumKey" in java and "!scannedNames.contains(stamp)" in java
    assert "[gallery] exported %s %lld" in export
    launcher = ROOT / "android/launcher/android/src/port/launcher"
    install = (launcher / "Install.java").read_text(encoding="utf-8")
    gog = (launcher / "Gog.java").read_text(encoding="utf-8")
    activity_launcher = (launcher / "LauncherActivity.java").read_text(encoding="utf-8")
    assert install.count('markInstalledGameData(context, target);') == 3
    assert 'Install.markInstalledGameData(context, target)' in gog
    assert 'markGameData(staged);' not in install and 'markGameData(stagedSidecar)' not in activity_launcher
    assert 'rootMarker(path) || !wanted(path, p.needed)' in install
    assert 'if (rootMarker(path)) continue;' in install
    assert 'Install.ensureMarker(staged)' in gog
    assert 'nomedia.length()' not in gog and 'marker.length()' not in install
    assert 'Install.isLink(nomedia)' in gog and '!nomedia.isFile()' in gog
    assert 'Install.rootMarker(path)' in gog
    assert 'Install.rootMarker(path)' in (launcher / "StoredArchive.java").read_text(encoding="utf-8")
    discovery = c_function(install, r'static List<Launch.GameDataTarget> verifiedGameData\(Context context, Spec spec, List<File> candidates\)')
    verify = c_function(install, r'private static boolean verifiedGamePart\(Context context, Spec.Distribution d, Spec.Part p,\s*File part, PortHooks hooks\) throws IOException')
    assert 'present(p, part)' in verify and 'hooks.verifyInstallation' in verify
    assert 'hooks.missing' in verify and 'hooks.installationProblem' in verify
    assert 'gameDataDirectories(d.id, candidate)' in discovery
    assert 'LEGACY_PACKS' in install and 'TSData/Res/Objects/objects.package' in install
    assert 'collectGameData' not in install and 'canonical.equals(boundary)' in install
    assert 'hooks.reconcileGameData(this, Install.gameDataRoots(this, spec))' in activity_launcher
    assert 'Install.markInstalledGameData(this, f.folder)' in activity_launcher
    assert 'GalleryHygiene.runGameData(context, roots)' in (APP / "GamePreferences.java").read_text(encoding="utf-8")
    assert 'repairGameData(app, Launch.gameDataFolders(app))' in java
    data = java[java.index('private static final class DataScan'):java.index('private static String publicRetryKey')]
    assert 'SharedPreferences' not in data and 'game_data_pending' not in java and 'dataImages' not in java
    assert 'MediaStore.Files.getContentUri("external")' in data and 'getContentResolver().query' in data
    assert 'media_type IN (1,2,3)' in data and 'dataPrefix(folder)' in data
    assert 'indexedData(app, state.folder).isEmpty()' in data
    assert 'Launch.markGameData(app, state.target)' in data and 'state.parts' not in data
    revalidate = c_function(install, r'static boolean revalidateGameData\(Context context, Spec spec, Launch.GameDataTarget target\)')
    assert 'target.distribution' in revalidate and 'target.partId' in revalidate
    assert 'gameDataDirectory(d.id, target.part, target.relative)' in revalidate
    assert 'verifiedGameData(' not in revalidate and 'gameDataDirectories(' not in revalidate
    assert 'state.followUp = true' in data and '!refresh && !missingMarker' in data
    assert 'Build.VERSION.SDK_INT <= 28 && !state.markerScanned' in data
    assert 'state.markerScanned = confirmed.contains(marker)' in data
    assert 'Build.VERSION.SDK_INT >= 30 && !state.filesOnly' in data and 'state.filesOnly = true' in data
    assert 'offset + SCAN_BATCH' in data and 'paths.subList(offset, end)' in data
    assert 'state.attempts >= MAX_RECONCILE_ATTEMPTS' in data and 'TIMEOUTS.schedule' in data
    assert 'listFiles' not in data and 'walkFileTree' not in data
    assert "gallery_image_folder" not in gather, "native marker hiding must also cover imported game-data roots"
    print("PASS exclusive/bounded publication, finalized snapshots, marker retries and callback timeout generations")


def native_fixture(native):
    functions = []
    for name in ("s2_gallery_marker_name", "gallery_export_failure", "gallery_read_snapshot", "gallery_unique_name", "gallery_unlink_part", "gallery_publish",
                 "gallery_export_snapshot", "file_destroy", "remove_directory"):
        signature = r"(?m)^(?:static\s+)?(?:unsigned char\s*\*|void|int|uint32_t)\s*" + name + r"\([^)]*\)"
        match = re.search(signature + r"\s*\{", native)
        assert match, name
        declaration = match[0].rsplit("{", 1)[0]
        functions.append(declaration + c_function(native, signature))
    with tempfile.TemporaryDirectory(prefix="sims2-gallery-native-") as temporary:
        out = Path(temporary)
        source = out / "gallery.c"
        source.write_text(NATIVE_FIXTURE.replace("__FUNCTIONS__", "\n".join(functions)), encoding="utf-8")
        if os.name == "nt":
            from build_android import CLANG
            obj, library = out / "gallery.o", out / "gallery.dll"
            subprocess.run([str(CLANG), "--target=x86_64-w64-windows-gnu", "-ffreestanding", "-fno-builtin",
                            "-fno-stack-protector", "-c", str(source), "-o", str(obj)], check=True)
            subprocess.run([str(CLANG.with_name("ld.lld.exe")), "-m", "i386pep", "--shared", "--entry=gallery_entry",
                            str(obj), "-o", str(library)], check=True)
        else:
            compiler = shutil.which("clang") or shutil.which("cc")
            assert compiler, "a host C compiler is required"
            library = out / "gallery.so"
            subprocess.run([compiler, "-shared", "-fPIC", "-ffreestanding", "-fno-builtin", str(source),
                            "-o", str(library)], check=True)
        loaded = ctypes.CDLL(str(library))
        try:
            code = loaded.gallery_fixture()
            assert code == 0, "actual native gallery fixture failed case: " + str(code)
        finally:
            if os.name == "nt":
                release = ctypes.windll.kernel32.FreeLibrary
                release.argtypes = [ctypes.c_void_p]
                release(loaded._handle)
    print("PASS actual C publication, identical/colliding bytes, 100-name limit, failed finalization/cleanup and marker races")


def launcher_fixture():
    """Compile and execute the real local launcher import jobs against tiny files."""
    path = ROOT / "tools/build_game_apk.py"
    spec = importlib.util.spec_from_file_location("gallery_apk_build", path)
    build = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(build)
    launcher = ROOT / "android/launcher"
    spec = importlib.util.spec_from_file_location("gallery_launcher_renderer", launcher / "tools/launcher.py")
    renderer = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(renderer)
    gog = (launcher / "android/src/port/launcher/Gog.java").read_text(encoding="utf-8")
    validate = c_function(gog, r"private void validate\(File root, String prefix\) throws IOException")
    fixture = LAUNCHER_FIXTURE.replace("__GOG_VALIDATE__", "private void validate(File root,String prefix)throws IOException" + validate)
    with tempfile.TemporaryDirectory(prefix="sims2-gallery-install-") as temporary:
        out = Path(temporary)
        sources = renderer.render_sources("port.launcher", out / "src")
        source = out / "GameDataInstallCheck.java"
        source.write_text(fixture, encoding="utf-8")
        classes = out / "classes"
        classes.mkdir()
        subprocess.run([str(build.JAVA_HOME / "bin/javac.exe"), "--release", "8", "-encoding", "UTF-8",
                        "-cp", str(build.ANDROID_JAR), "-d", str(classes), *[str(p) for p in sources], str(source)], check=True)
        subprocess.run([str(build.JAVA_HOME / "bin/java.exe"), "-cp", str(classes) + os.pathsep + str(build.ANDROID_JAR),
                        "port.launcher.GameDataInstallCheck", str(out)], check=True, timeout=60)


def main():
    java = (APP / "GalleryHygiene.java").read_text(encoding="utf-8")
    native = (ROOT / "android/host/files.c").read_text(encoding="utf-8")
    source_contract(java, native)
    native_fixture(native)
    launcher_fixture()
    home = Path(os.environ.get("JAVA_HOME", r"C:\Portable\jdk-24.0.1"))
    suffix = ".exe" if os.name == "nt" else ""
    javac = str(home / "bin" / ("javac" + suffix))
    jvm = str(home / "bin" / ("java" + suffix))
    if not Path(javac).is_file():
        javac, jvm = shutil.which("javac"), shutil.which("java")
    assert javac and jvm, "a JDK is required for the offline Java fixture"
    with tempfile.TemporaryDirectory(prefix="sims2-gallery-") as temporary:
        out = Path(temporary)
        sdcard = out / "sdcard"
        sources = dict(STUBS)
        install = (ROOT / "android/launcher/android/src/port/launcher/Install.java").read_text(encoding="utf-8")
        signatures = [
            r'static File child\(File root, String path\)', r'static List<String> missing\(Spec.Part part, File folder\)',
            r'static boolean present\(Spec.Part part, File folder\)', r'static boolean rootMarker\(String path\)',
            r'private static boolean legacyPack\(String name\)', r'static boolean gameDataLink\(File file\) throws IOException',
            r'private static File gameDataChild\(File root, String relative\) throws IOException',
            r'private static boolean gameDataFile\(File root, String relative\) throws IOException',
            r'static File gameDataDirectory\(String edition, File part, String relative\) throws IOException',
            r'static List<File> gameDataDirectories\(String edition, File part\)',
            r'static boolean ensureMarker\(File root\)',
            r'private static boolean verifiedGamePart\(Context context, Spec.Distribution d, Spec.Part p,\s*File part, PortHooks hooks\) throws IOException',
            r'static List<Launch.GameDataTarget> verifiedGameData\(Context context, Spec spec, List<File> candidates\)',
            r'static boolean revalidateGameData\(Context context, Spec spec, Launch.GameDataTarget target\)',
            r'static List<File> gameDataRoots\(Context context, Spec spec\)',
        ]
        methods = []
        for signature in signatures:
            match = re.search(signature, install)
            methods.append(match[0] + c_function(install, signature))
        import json
        edition_parts = []
        for d in json.loads((ROOT / "android/port.json").read_text(encoding="utf-8"))["distributions"]:
            if d["id"] not in ("legacy", "castaway"):
                continue
            for part in d["parts"]:
                edition_parts.append('{Distribution d=new Distribution();d.id=' + json.dumps(d["id"]) + ';Part p=new Part();p.required.addAll(Arrays.asList('
                                     + ','.join(json.dumps(x) for x in part["required"]) + '));d.parts.add(p);distributions.add(d);}')
        bridge = sources["org/sims2/port/launcher/Launch.java"].replace('__INSTALL_METHODS__', '\n'.join(methods))
        bridge = bridge.replace('__PACK_CONSTANT__', re.search(r'private static final String\[\] LEGACY_PACKS = \{[^}]+\};', install)[0])
        bridge = bridge.replace('__EDITION_PARTS__', ''.join(edition_parts)).replace('import java.io.*;', 'import java.io.*;\nimport android.content.Context;')
        sources["org/sims2/port/launcher/Launch.java"] = bridge
        sources["org/sims2/port/GalleryHygiene.java"] = java.replace("/sdcard", sdcard.as_posix())
        sources["org/sims2/port/GalleryHygieneCheck.java"] = FIXTURE
        paths = []
        for name, body in sources.items():
            path = out / "src" / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(body, encoding="utf-8")
            paths.append(str(path))
        classes = out / "classes"
        classes.mkdir()
        subprocess.run([javac, "--release", "8", "-encoding", "UTF-8", "-d", str(classes), *paths], check=True)
        subprocess.run([jvm, "-cp", str(classes), "org.sims2.port.GalleryHygieneCheck", str(sdcard)], check=True, timeout=60)


if __name__ == "__main__":
    main()
