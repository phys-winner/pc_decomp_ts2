"""Execute the launcher's actual queue/admission and scan-completion methods on the JVM."""
from pathlib import Path
import subprocess
import tempfile
from check_touch import ROOT, JDK, method


def main():
    source = (ROOT / 'android/launcher/android/src/port/launcher/LauncherActivity.java').read_text(encoding='utf-8')
    play = method(source, '    private void play(Spec.Distribution d)')
    play = play[:play.index('        if (!playReady()) return;')] + '        starts++;\n    }'
    production = '\n'.join(method(source, signature) for signature in (
        '    @Override public void onConfigurationChanged(', '    @Override public boolean dispatchTouchEvent(',
        '    private boolean launchWhenReady(', '    private void clearTexturePlayCheckingNote(',
        '    private void resumeTexturePlay(', '    private void textureScanFinished('))
    assert 'useMigratedSelection && !playRequestedPending && texturePlay == null' in source
    save = source[source.index('        if (playRequestedPending)',source.index('state.putBoolean("misplacedShown"')):].split('\n    }',1)[0]
    restore = source[source.index('            queuedTexturePlay = state.getString("texturePlay")'):].split('        if (Build.VERSION.SDK_INT >= 33)',1)[0]
    production += 'void save(Bundle state){'+save+'}\nvoid recreate(Bundle state){String queuedTexturePlay=null;boolean queuedPlayRequest=false;if(state!=null){'+restore+'}'
    fixture = r'''package port.launcher;
class Bundle extends java.util.Properties {
 void putString(String k,String s){setProperty(k,s);}String getString(String k){return getProperty(k);}
 void putBoolean(String k,boolean b){putString(k,""+b);}boolean getBoolean(String k){return Boolean.parseBoolean(getString(k));}
}
class Spec {Distribution ps=new Distribution("petstories");Distribution distribution(String id){return ps.id.equals(id)?ps:null;}
 static class Distribution {String id;Distribution(String id){this.id=id;}}}
class TextureBackend {static class Scan {}}
class Texts {static int PLAY=1,CHECKING=2,TEXTURES=3,RENDERER=4;static String t(Object c,int id){return "checking";}}
class Parent {
 java.util.function.Consumer<MotionEvent> dispatch;
 public void onConfigurationChanged(android.content.res.Configuration config){}
 public boolean dispatchTouchEvent(MotionEvent event){if(dispatch!=null)dispatch.accept(event);return true;}
}
class MotionEvent {static final int ACTION_DOWN=0,ACTION_UP=1,ACTION_CANCEL=3;int action;MotionEvent(int action){this.action=action;}int getActionMasked(){return action;}}
public class PlayQueueCheck extends Parent {
 Spec spec=new Spec();String built;
 boolean touching,layoutWide,rebuildPending;int builds,touchSequence;String order="";
 static final int[] ALL_SECTIONS={1,2};java.util.Set<Integer> refreshPending=new java.util.HashSet<>();
 static class Ui {boolean wide(){return true;}}Ui ui=new Ui();
 static class Handler {java.util.List<Runnable> jobs=new java.util.ArrayList<>();void post(Runnable r){jobs.add(r);}void drain(){while(!jobs.isEmpty())jobs.remove(0).run();}}Handler handler=new Handler();
 void build(){built=selected.id;builds++;order+="build;";layoutWide=ui.wide();}
 boolean initializing,scanningFiles,autoLaunchPending,playRequestedPending,textureScanning,texturePlayCheckingNote,finishAfterLaunch,saveScanAgain;
 Object busy,gpu=new Object();Spec.Distribution selected,texturePlay;String textureSource="source";long textureEpoch=2;
 TextureBackend.Scan textureScan;int starts,notes;boolean focused=true;
 static class Work {static boolean blocksPlay(){return false;}}
 boolean failureOffer(){return false;}boolean needsGpu(Spec.Distribution d){return true;}boolean hyperOsTip(){return false;}
 boolean autoLaunch(){return false;}void playRequested(){play(selected);}void scheduleSaveScan(){}
 boolean isFinishing(){return false;}boolean isDestroyed(){return false;}boolean hasWindowFocus(){return focused;}
 String textureSourceKey(){return "source";}void refresh(int...sections){}
 static class Message {String getText(){return "checking";}}Message message(int section){return new Message();}
 void note(int section,String value,boolean error){if(value!=null)notes++;}
 /* METHODS */
 public static void main(String[] args) {
  for(boolean texture:new boolean[]{false,true}){
   PlayQueueCheck old=new PlayQueueCheck();old.selected=old.spec.ps;
   if(texture)old.texturePlay=old.selected;else{old.scanningFiles=true;old.play(old.selected);}
   Bundle state=new Bundle();old.save(state);
   PlayQueueCheck fresh=new PlayQueueCheck();fresh.selected=new Spec.Distribution("legacy");fresh.recreate(state);
   assert fresh.selected==fresh.spec.ps&&fresh.built.equals("petstories"):"restored wrong edition";
   if(texture)fresh.textureScanFinished("source",2,new TextureBackend.Scan());else fresh.launchWhenReady();
   fresh.launchWhenReady();fresh.resumeTexturePlay();assert fresh.starts==1;
  }
  PlayQueueCheck q=new PlayQueueCheck();Spec.Distribution ps=new Spec.Distribution("petstories");q.selected=ps;
  q.initializing=true;q.play(ps);assert q.playRequestedPending&&q.notes==1&&q.starts==0;
  assert !q.launchWhenReady()&&q.starts==0;q.initializing=false;q.scanningFiles=true;q.launchWhenReady();assert q.starts==0;
  q.scanningFiles=false;q.launchWhenReady();assert q.starts==1&&!q.playRequestedPending;q.launchWhenReady();assert q.starts==1;
  q.texturePlay=ps;q.textureScanning=true;q.texturePlayCheckingNote=true;
  q.textureScanFinished("source",1,new TextureBackend.Scan());assert q.textureScanning&&q.starts==1;
  q.focused=false;q.textureScanFinished("source",2,new TextureBackend.Scan());assert q.texturePlay==ps&&q.starts==1;
  q.focused=true;q.resumeTexturePlay();assert q.texturePlay==null&&!q.texturePlayCheckingNote&&q.starts==2;
  q.textureScanFinished("source",2,new TextureBackend.Scan());q.resumeTexturePlay();assert q.starts==2;
  q.texturePlay=ps;q.selected=new Spec.Distribution("castaway");q.textureScanFinished("source",2,new TextureBackend.Scan());assert q.texturePlay==null&&q.starts==2;
  q.selected=ps;q.initializing=true;q.layoutWide=false;q.builds=0;
  q.dispatchTouchEvent(new MotionEvent(MotionEvent.ACTION_DOWN));
  q.onConfigurationChanged(new android.content.res.Configuration());assert q.rebuildPending&&q.builds==0;
  q.dispatch=e->{if(e.action==MotionEvent.ACTION_UP)q.handler.post(()->{q.order+="click;";q.play(ps);});};
  q.dispatchTouchEvent(new MotionEvent(MotionEvent.ACTION_UP));q.handler.drain();
  assert q.order.equals("click;build;")&&q.builds==1&&q.playRequestedPending;
  System.out.println("PASS orientation root rebuild runs after posted Play click; actual early Play note, file-scan admission, texture scan epoch, focus regain, edition cancellation and exactly-once resume; recreation state saved/restored");
 }
}'''.replace('/* METHODS */', play + production)
    with tempfile.TemporaryDirectory(prefix='launcher-play-') as name:
        out=Path(name)
        config=out/'android/content/res/Configuration.java';config.parent.mkdir(parents=True);config.write_text('package android.content.res;public class Configuration {}',encoding='utf-8')
        log=out/'android/util/Log.java';log.parent.mkdir(parents=True)
        log.write_text('package android.util;public class Log {public static int i(String tag,String message){return 0;}}',encoding='utf-8')
        java=out/'PlayQueueCheck.java';java.write_text(fixture,encoding='utf-8')
        subprocess.run([str(JDK/'bin/javac.exe'),'--release','8','-d',str(out),str(config),str(log),str(java)],check=True)
        subprocess.run([str(JDK/'bin/java.exe'),'-ea','-cp',str(out),'port.launcher.PlayQueueCheck'],check=True)


if __name__ == '__main__':
    main()
