"""Run actual Stories backup lease and lifecycle admission methods on the JVM."""
from pathlib import Path
import subprocess,tempfile
from check_touch import JDK,method
root=Path(__file__).resolve().parents[1]
engine=(root/'android/app/src/org/sims2/port/StoriesEngine.java').read_text(encoding='utf-8')
activity=(root/'android/app/src/org/sims2/port/StoriesActivity.java').read_text(encoding='utf-8')
controls=(root/'android/app/src/org/sims2/port/StoriesControls.java').read_text(encoding='utf-8')
low_memory=method(controls,'    void lowMemory(')
game=(root/'android/app/src/org/sims2/port/GameActivity.java').read_text(encoding='utf-8')
entry=(root/'android/app/src/org/sims2/port/StoriesEntryActivity.java').read_text(encoding='utf-8')
posted=game.split("final NeighborhoodBackup.Guard startupLock",1)[1].split("posted = true;",1)[0]
assert 'abandonStartup(' in posted and 'abandonSession(' not in posted and 'launch.failed(' not in posted
cancel=method(entry,'    static final class Preparation ')
startup=method(game,'    private void reportStartupFailure(')+method(game,'    private void abandonStartup(')+method(game,'    private void cleanupStartup(')+method(game,'    private static void closeBackupLock(')
prepared=method(engine,'    static final class Prepared ')
life='\n'.join(method(activity,s) for s in ('    private void attachControls(', '    @Override protected void onResume(', '    @Override public void onUserInteraction(', '    @Override protected void onStop(', '    @Override protected void onDestroy(', '    public final void storiesExited('))
engine_callbacks={s:method(activity,s) for s in ('    public final void storiesPictureReady(', '    public final void storiesFirstFrame(', '    public final void storiesRendererFailed(', '    public final void nativeGameAlert(', '    public final void storiesExited(')}
for name,body in engine_callbacks.items():
 while 'runOnUiThread(' in body:
  at=body.index('runOnUiThread(');depth=0
  for end in range(at+len('runOnUiThread'),len(body)):
   depth+={'(':1,')':-1}.get(body[end],0)
   if not depth:break
  body=body[:at]+body[end+1:]
 views=[word for word in ('controls','startupPopup','startupCover','updateStartupCover','attachControls','findViewById','getWindow','setContentView','AlertDialog','Toast') if word in body]
 assert not views,name.strip()+' runs on the engine thread and reaches views: '+', '.join(views)
source=r'''
import java.io.*;
class R {static class string {static int engine_start_failed,stories_engine_exit_code;}}
class android {
 static class R {static class string {static int ok;}}
 static class util {static class Log {static void w(String a,String b,Throwable e){}}}
 static class app {static class AlertDialog {static class Builder {
  interface Click {void click(Object d,int w);}
  Builder(Object a){}Builder setTitle(int r){return this;}Builder setMessage(String s){return this;}
  Builder setPositiveButton(int r,Click c){return this;}
  Builder setOnCancelListener(java.util.function.Consumer<Object> c){return this;}void show(){}
 }}}
}
class GamePreferences {static class Edition {}}
class NeighborhoodBackup {
 int finishes,abandons;boolean fail;
 final Thread ui=Thread.currentThread();
 final java.util.concurrent.CountDownLatch entered=new java.util.concurrent.CountDownLatch(1),resume=new java.util.concurrent.CountDownLatch(1);
 void abandonSession(String previous)throws IOException{
  assert Thread.currentThread()!=ui:"marker sync on UI";
  assert "clean".equals(previous);++abandons;entered.countDown();
  try{assert resume.await(5,java.util.concurrent.TimeUnit.SECONDS);}catch(InterruptedException e){throw new AssertionError(e);}
 }
 void finishSession()throws IOException{++finishes;if(fail)throw new IOException("expected");}
 static class Guard {int closes;final java.util.concurrent.CountDownLatch closed=new java.util.concurrent.CountDownLatch(1);
 void close()throws IOException{++closes;closed.countDown();}}
}
class StoriesEngine {static class Receipt{} PREPARED }
class Launch {
 boolean stopped;void engineStopped(){stopped=true;}void failed(String s){}String distribution(){return "";}
 static void openLauncher(Object a,String d){}void releaseStories(){}
}
class Entry { CANCEL }
class Game {
 Game active=this;Launch launch=new Launch();boolean startupCancelled;
 NeighborhoodBackup.Guard guard;
 final java.util.concurrent.CountDownLatch released=new java.util.concurrent.CountDownLatch(1);
 void releaseStartup(){assert guard.closes==1&&launch.stopped;released.countDown();}
 boolean isFinishing(){return false;}boolean isDestroyed(){return false;}
 void runOnUiThread(Runnable job){job.run();}void finish(){}
 STARTUP
}
class StoriesInput {
 static boolean permit=true;static String events="";
 static boolean available=true;
 static int lowMemories;static void nativeLowMemory(){++lowMemories;}
 static String nativeCapabilities(){if(!available)throw new UnsatisfiedLinkError("not registered yet");return "save-session-v1;";}
 static boolean nativeNeighborhoodActive(boolean input){events+=input?"input;":"active;";return permit;}
 static boolean nativeNeighborhoodBackground(){events+="background;";return false;}
}
class Parent {
 protected void onResume(){StoriesInput.events+="super-resume;";}
 protected void onStop(){StoriesInput.events+="super-stop;";}
 protected void onDestroy(){StoriesInput.events+="super-destroy;";}
 public void onUserInteraction(){StoriesInput.events+="super-input;";}
}
class StoriesActivity extends Parent {
 boolean created=true,nativeSaveSession=true,pictureReady,inputBridgePendingLogged;StoriesControls controls;
 static class Launch {
  final StringBuffer events=new StringBuffer();
  void releaseStories(){events.append("release;");}void failed(String s){events.append("failed ").append(s).append(";");}
  void exiting(int code,String next){assert next==null;events.append("exiting ").append(code).append(";");}
 }
 static class Alert {void onExit(Launch launch){launch.events.append("alert;");}}Alert gameAlert=new Alert();
 static Thread ui=Thread.currentThread();static final java.util.concurrent.LinkedBlockingQueue<Runnable> posted=new java.util.concurrent.LinkedBlockingQueue<>();
 void runOnUiThread(Runnable job){if(Thread.currentThread()==ui)job.run();else posted.add(job);}
 String getString(int id,Object...a){return "code "+a[0];}
 Launch launch=new Launch();StoriesEngine.Prepared prepared;static StoriesActivity owner;
 static class Popup {void dismiss(){}}Popup startupPopup;
 boolean isFinishing(){return false;}
 static class View {void post(Runnable r){}}
 static class Window {View getDecorView(){return new View();}}
 Window getWindow(){return new Window();}void hideSystemUi(){}void updateStartupCover(){}
 LIFECYCLE
}
class StoriesControls {
 static int instances;boolean running,closed;StoriesControls(StoriesActivity a,Object launch){++instances;}void show(){}
 void close(){if(Thread.currentThread()!=StoriesActivity.ui)throw new IllegalStateException("CalledFromWrongThreadException: the controls are views");closed=true;}
 static class Input {int calls;void cancel(){++calls;}void releaseAll(){++calls;}void release(){++calls;}}
 Input cameraDrag=new Input(),touch=new Input(),gamepad=new Input(),desktop=new Input();
 LOW_MEMORY
}
class CheckStoriesSession {
 public static void main(String[] args)throws Exception{
  for(boolean clean:new boolean[]{false,true})for(boolean fail:new boolean[]{false,true}){
   NeighborhoodBackup backup=new NeighborhoodBackup();backup.fail=fail;NeighborhoodBackup.Guard guard=new NeighborhoodBackup.Guard();
   StoriesEngine.Prepared p=new StoriesEngine.Prepared(null,null,null,null,null,null,"system",backup,guard,"clean");
   p.close(clean);p.close(!clean);assert guard.closes==1&&backup.finishes==(clean?1:0);
  }
  for(int mode=0;mode<3;mode++){
   NeighborhoodBackup hold=new NeighborhoodBackup();NeighborhoodBackup.Guard lease=new NeighborhoodBackup.Guard();
   Game game=new Game();game.guard=lease;game.startupCancelled=mode==1;
   if(mode==0){
    Entry.Preparation job=new Entry.Preparation("a","petstories",null,null,"b");job.done=true;
    job.result=new StoriesEngine.Prepared(null,null,null,null,null,null,"system",hold,lease,"clean");
    job.cancel();job.cancel();assert job.result==null&&job.cancelled;
   }else game.abandonStartup(hold,lease,true,"clean",mode==1?null:"failed");
   assert hold.entered.await(5,java.util.concurrent.TimeUnit.SECONDS)&&lease.closes==0&&!game.launch.stopped;
   hold.resume.countDown();assert lease.closed.await(5,java.util.concurrent.TimeUnit.SECONDS);
   if(mode!=0)assert game.released.await(5,java.util.concurrent.TimeUnit.SECONDS);
   assert hold.abandons==1&&lease.closes==1;
  }
  StoriesActivity a=new StoriesActivity();a.onResume();assert StoriesInput.events.equals("active;super-resume;");
  StoriesInput.events="";a.onStop();assert StoriesInput.events.equals("super-stop;background;");
  StoriesInput.events="";a.onUserInteraction();assert StoriesInput.events.equals("input;super-input;");
  StoriesInput.permit=false;StoriesInput.events="";
  try{a.onResume();throw new AssertionError("resume admitted");}catch(IllegalStateException expected){}
  assert StoriesInput.events.equals("active;");
  a.nativeSaveSession=false;StoriesInput.events="";a.onResume();assert StoriesInput.events.equals("super-resume;");
  StoriesInput.permit=true;StoriesInput.available=false;StoriesActivity b=new StoriesActivity();b.nativeSaveSession=false;
  int before=StoriesControls.instances;b.onResume();assert b.controls==null&&b.inputBridgePendingLogged;
  StoriesInput.available=true;b.onResume();assert b.controls!=null&&b.nativeSaveSession&&StoriesControls.instances==before+1;
  b.onResume();assert StoriesControls.instances==before+1;
  b.controls.lowMemory();assert StoriesInput.lowMemories==1&&b.controls.touch.calls==0;
  b.controls.running=true;b.controls.lowMemory();assert StoriesInput.lowMemories==2&&b.controls.touch.calls==1&&b.controls.cameraDrag.calls==1;
  b.controls.closed=true;b.controls.lowMemory();assert StoriesInput.lowMemories==2;
  NeighborhoodBackup.Guard alive=new NeighborhoodBackup.Guard();b.prepared=new StoriesEngine.Prepared(null,null,null,null,null,null,"system",new NeighborhoodBackup(),alive,"running");
  b.onDestroy();assert !b.created&&alive.closes==0:"Activity destruction must not unlock a detached live guest";
  b.prepared.close(false);assert alive.closes==1; // Model the later native exit callback.
  StoriesActivity neverStarted=new StoriesActivity();neverStarted.created=false;NeighborhoodBackup.Guard unused=new NeighborhoodBackup.Guard();
  neverStarted.prepared=new StoriesEngine.Prepared(null,null,null,null,null,null,"system",new NeighborhoodBackup(),unused,"clean");
  neverStarted.onDestroy();
  NeighborhoodBackup held=neverStarted.prepared.backup;assert held.entered.await(5,java.util.concurrent.TimeUnit.SECONDS);
  neverStarted.prepared.abandon();neverStarted.prepared.close(false);assert unused.closes==0;
  held.resume.countDown();assert unused.closed.await(5,java.util.concurrent.TimeUnit.SECONDS);
  assert unused.closes==1&&neverStarted.prepared.backup.abandons==1;
  // The engine thread calls storiesExited and ends the process as soon as it returns; the UI thread is busy meanwhile.
  for(int code:new int[]{0,68}){
   StoriesActivity quit=new StoriesActivity();quit.onResume();StoriesActivity.owner=quit;StoriesActivity.posted.clear();
   NeighborhoodBackup played=new NeighborhoodBackup();NeighborhoodBackup.Guard guard=new NeighborhoodBackup.Guard();
   quit.prepared=new StoriesEngine.Prepared(null,null,null,null,null,null,"system",played,guard,"clean");
   final Throwable[] thrown={null};
   Thread engine=new Thread(()->{try{quit.storiesExited(code);}catch(Throwable error){thrown[0]=error;}},"engine");
   engine.start();engine.join(5000);assert !engine.isAlive():"the exit callback waits for the UI thread";
   assert thrown[0]==null:"exit "+code+" on the engine thread: "+thrown[0]+", recorded only \""+quit.launch.events+"\"";
   String events=quit.launch.events.toString();
   assert events.equals((code==0?"":"failed code 68;")+"release;alert;exiting "+code+";"):events;
   assert guard.closes==1&&played.finishes==(code==0?1:0)&&StoriesActivity.owner==null;
   assert !quit.controls.closed;for(Runnable job;(job=StoriesActivity.posted.poll())!=null;)job.run();
   assert quit.controls.closed:"the controls stay open after the exit";
  }
  System.out.println("PASS actual Stories backup lease and deferred JNI attachment: clean/abnormal/failing exits, exactly-once close/overlay, lifecycle admission, delayed registration and older bridge compatibility");
 }
}
'''.replace('PREPARED',prepared).replace('CANCEL',cancel).replace('STARTUP',startup).replace('LIFECYCLE',life).replace('LOW_MEMORY',low_memory)
with tempfile.TemporaryDirectory(prefix='sims2-stories-session-') as name:
 out=Path(name);file=out/'CheckStoriesSession.java';file.write_text(source,encoding='utf-8')
 subprocess.run([str(JDK/'bin/javac.exe'),'--release','8','-d',str(out),str(file)],check=True)
 subprocess.run([str(JDK/'bin/java.exe'),'-ea','-cp',str(out),'CheckStoriesSession'],check=True)
