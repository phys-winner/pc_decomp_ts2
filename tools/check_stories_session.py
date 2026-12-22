"""Run actual Stories backup lease and lifecycle admission methods on the JVM."""
from pathlib import Path
import subprocess,tempfile
from check_touch import JDK,method
root=Path(__file__).resolve().parents[1]
engine=(root/'android/app/src/org/sims2/port/StoriesEngine.java').read_text(encoding='utf-8')
activity=(root/'android/app/src/org/sims2/port/StoriesActivity.java').read_text(encoding='utf-8')
controls=(root/'android/app/src/org/sims2/port/StoriesControls.java').read_text(encoding='utf-8')
low_memory=method(controls,'    void lowMemory(')
prepared=method(engine,'    static final class Prepared ')
life='\n'.join(method(activity,s) for s in ('    private void attachControls(', '    @Override protected void onResume(', '    @Override public void onUserInteraction(', '    @Override protected void onStop(', '    @Override protected void onDestroy('))
source=r'''
import java.io.*;
class android {static class util {static class Log {static void w(String a,String b,Throwable e){}}}}
class GamePreferences {static class Edition {}}
class NeighborhoodBackup {
 int finishes;boolean fail;
 void finishSession()throws IOException{++finishes;if(fail)throw new IOException("expected");}
 static class Guard {int closes;void close()throws IOException{++closes;}}
}
class StoriesEngine {static class Receipt{} PREPARED }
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
 static class Launch {void releaseStories(){}}
 Launch launch=new Launch();StoriesEngine.Prepared prepared;static StoriesActivity owner;
 static class Popup {void dismiss(){}}Popup startupPopup;
 boolean isFinishing(){return false;}
 static class View {void post(Runnable r){}}
 static class Window {View getDecorView(){return new View();}}
 Window getWindow(){return new Window();}void hideSystemUi(){}void updateStartupCover(){}
 LIFECYCLE
}
class StoriesControls {
 static int instances;boolean running,closed;StoriesControls(StoriesActivity a,Object launch){++instances;}void show(){}void close(){closed=true;}
 static class Input {int calls;void cancel(){++calls;}void releaseAll(){++calls;}void release(){++calls;}}
 Input cameraDrag=new Input(),touch=new Input(),gamepad=new Input(),desktop=new Input();
 LOW_MEMORY
}
class CheckStoriesSession {
 public static void main(String[] args){
  for(boolean clean:new boolean[]{false,true})for(boolean fail:new boolean[]{false,true}){
   NeighborhoodBackup backup=new NeighborhoodBackup();backup.fail=fail;NeighborhoodBackup.Guard guard=new NeighborhoodBackup.Guard();
   StoriesEngine.Prepared p=new StoriesEngine.Prepared(null,null,null,null,null,null,"system",backup,guard);
   p.close(clean);p.close(!clean);assert guard.closes==1&&backup.finishes==(clean?1:0);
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
  NeighborhoodBackup.Guard alive=new NeighborhoodBackup.Guard();b.prepared=new StoriesEngine.Prepared(null,null,null,null,null,null,"system",new NeighborhoodBackup(),alive);
  b.onDestroy();assert !b.created&&alive.closes==0:"Activity destruction must not unlock a detached live guest";
  b.prepared.close(false);assert alive.closes==1; // Model the later native exit callback.
  StoriesActivity neverStarted=new StoriesActivity();neverStarted.created=false;NeighborhoodBackup.Guard unused=new NeighborhoodBackup.Guard();
  neverStarted.prepared=new StoriesEngine.Prepared(null,null,null,null,null,null,"system",new NeighborhoodBackup(),unused);
  neverStarted.onDestroy();assert unused.closes==1;
  System.out.println("PASS actual Stories backup lease and deferred JNI attachment: clean/abnormal/failing exits, exactly-once close/overlay, lifecycle admission, delayed registration and older bridge compatibility");
 }
}
'''.replace('PREPARED',prepared).replace('LIFECYCLE',life).replace('LOW_MEMORY',low_memory)
with tempfile.TemporaryDirectory(prefix='sims2-stories-session-') as name:
 out=Path(name);file=out/'CheckStoriesSession.java';file.write_text(source,encoding='utf-8')
 subprocess.run([str(JDK/'bin/javac.exe'),'--release','8','-d',str(out),str(file)],check=True)
 subprocess.run([str(JDK/'bin/java.exe'),'-ea','-cp',str(out),'CheckStoriesSession'],check=True)
