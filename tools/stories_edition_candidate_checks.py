"""Candidate QA forwarding checks against production hook and launch method bodies."""
import json
from pathlib import Path
import subprocess
import tempfile
from check_touch import ROOT,JDK,method

def run():
    source=(ROOT/'android/launcher/android/src/port/launcher/Launch.java').read_text(encoding='utf-8')
    hooks=(ROOT/'android/launcher/android/src/port/launcher/PortHooks.java').read_text(encoding='utf-8')
    before=(ROOT/'build/gen102/int1/before/android/launcher/android/src/port/launcher/Launch.java').read_text(encoding='utf-8')
    assert method(source,'    static void start(')==method(before,'    static void start('),'Legacy/CS cold start body changed'
    spec=json.loads((ROOT/'android/port.json').read_text(encoding='utf-8'))
    assert set(spec['app']['subtitle'])==set(spec['app']['languages']) and all('ARM64' not in text and 'ARMv7' not in text for text in spec['app']['subtitle'].values())
    sources={
      'android/content/pm/ApplicationInfo.java':'package android.content.pm;public class ApplicationInfo {public static final int FLAG_DEBUGGABLE=2;public int flags;}',
      'android/content/pm/PackageManager.java':'''package android.content.pm;public class PackageManager {public String version;public static class NameNotFoundException extends Exception {}public static class Info {public String versionName;}
       public Info getPackageInfo(String p,int f)throws NameNotFoundException {Info i=new Info();i.versionName=version;return i;}}''',
      'android/content/Context.java':'''package android.content;public class Context {
       public android.content.pm.ApplicationInfo app=new android.content.pm.ApplicationInfo();public android.content.pm.PackageManager pm=new android.content.pm.PackageManager();
       public android.content.pm.ApplicationInfo getApplicationInfo(){return app;}public android.content.pm.PackageManager getPackageManager(){return pm;}public String getPackageName(){return "org.sims2.port";}}''',
      'android/content/Intent.java':'''package android.content;public class Intent {
       public static final int FLAG_ACTIVITY_NEW_TASK=1,FLAG_ACTIVITY_CLEAR_TASK=2;public int flags;public String component;public final java.util.Map<String,Object>extras=new java.util.HashMap<>();
       public Intent(){}public Intent(Context c,Class<?>type){component=type.getName();}public Intent setClassName(String p,String c){component=c;return this;}
       public Intent addFlags(int f){flags|=f;return this;}public Intent putExtra(String k,String v){extras.put(k,v);return this;}public Intent putExtra(String k,boolean v){extras.put(k,v);return this;}
       public String getStringExtra(String k){return (String)extras.get(k);}public boolean getBooleanExtra(String k,boolean fallback){Object v=extras.get(k);return v==null?fallback:(Boolean)v;}}''',
      'android/app/Activity.java':'''package android.app;public class Activity extends android.content.Context {public android.content.Intent intent=new android.content.Intent(),started;public android.content.Intent getIntent(){return intent;}public void startActivity(android.content.Intent i){started=i;}}''',
    }
    code='''package port.launcher;import android.app.Activity;import android.content.*;import java.io.*;
class ActivityNotFoundException extends RuntimeException {ActivityNotFoundException(String s){super(s);}}
class LauncherActivity {static final String EXTRA_SHOW="show";}
class Spec {static class Distribution {String id,activity;boolean intro,introDefault;Distribution(String id){this.id=id;activity=id+".Activity";}}}
class State {static final String CHOICES="choices";static File folder(Object c){return new File("unused");}static boolean put(Object c,String n,String k,String v){return true;}static String get(Object c,String n,String k,String d){return d;}}
interface PortHooks {__HOOK__}
class Launch {
 static final String EXTRA_DISTRIBUTION="launcher.distribution",EXTRA_RENDERER="renderer",EXTRA_SKIP_INTRO="skipIntro",EXTRA_PLAY="launcher.play";
 static String monitoredEdition;static boolean present(Object a,Object d){return true;}static void recordStart(File f,String id,String b,String r){}static String build(Object c){return "fixture";}
 __METHODS__
}
public class StoriesCandidateCheck {
 public static void main(String[] args){
  PortHooks hook=new PortHooks(){};Activity a=new Activity();a.pm.version="0.5.3-dev";
  for(String edition:new String[]{"legacy","castaway","petstories","lifestories"}){
   a.intent.putExtra("userdata","userdata-qa-cold-play");Launch.start(a,new Spec.Distribution(edition),"gles",hook);
   assert "userdata-qa-cold-play".equals(a.started.getStringExtra("userdata"));
   assert a.started.getStringExtra(Launch.EXTRA_DISTRIBUTION).equals(edition)&&a.started.getStringExtra(Launch.EXTRA_RENDERER).equals("gles");
  }
  for(String bad:new String[]{"userdata","userdata-qa-","../userdata-qa-test","castaway-userdata-qa-test","userdata-qa-a/../b","userdata-qa-"+new String(new char[65]).replace('\\0','x')}){
   a.intent.putExtra("userdata",bad);Launch.start(a,new Spec.Distribution("petstories"),"gles",hook);assert a.started.getStringExtra("userdata")==null;
  }
  String max="userdata-qa-"+new String(new char[64]).replace('\\0','x');a.intent.putExtra("userdata",max);Launch.start(a,new Spec.Distribution("lifestories"),"gles",hook);assert max.equals(a.started.getStringExtra("userdata"));
  a.pm.version="0.5.3";Launch.start(a,new Spec.Distribution("lifestories"),"gles",hook);assert a.started.getStringExtra("userdata")==null;
  a.app.flags=2;Launch.start(a,new Spec.Distribution("lifestories"),"gles",hook);assert max.equals(a.started.getStringExtra("userdata"));
  a.app.flags=0;a.pm.version="0.5.3-dev";a.intent.putExtra("userdata","userdata-qa-return");
  for(String edition:new String[]{"legacy","castaway","petstories","lifestories"}){
   Launch.monitoredEdition=edition;Launch.openLauncher(a,edition,false);assert "userdata-qa-return".equals(a.started.getStringExtra("userdata"));
   assert (a.started.flags&Intent.FLAG_ACTIVITY_CLEAR_TASK)!=0;
  }
  a.intent=null;Launch.monitoredEdition="petstories";Launch.openLauncher(a,"petstories",false);assert a.started.getStringExtra("userdata")==null;
  Launch.forwardQaProfile(new Context(),new Intent());
  System.out.println("PASS actual cold Play hook, QA validation/dev gate and return carryover for all four editions");
 }
}'''
    signatures=('    public static void forwardQaProfile(', '    private static boolean qaBuild(', '    public static boolean qaNoBc(',
                '    public static String currentEdition(', '    static void start(', '    public static void openLauncher(Activity activity, String distribution, boolean play)')
    code=code.replace('__HOOK__',method(hooks,'    default void prepare(')).replace('__METHODS__','\n'.join(method(source,s) for s in signatures))
    sources['port/launcher/StoriesCandidateCheck.java']=code
    with tempfile.TemporaryDirectory(prefix='stories-candidate-qa-') as temporary:
        root=Path(temporary);paths=[]
        for name,body in sources.items():
            path=root/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_text(body,encoding='utf-8');paths.append(str(path))
        subprocess.run([str(JDK/'bin/javac.exe'),'--release','8','-d',str(root),*paths],check=True)
        subprocess.run([str(JDK/'bin/java.exe'),'-ea','-cp',str(root),'port.launcher.StoriesCandidateCheck'],check=True)
    print('PASS ABI-neutral subtitle in all 21 locales')

if __name__=='__main__':run()
