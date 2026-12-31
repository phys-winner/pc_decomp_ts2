"""Preserve old Extender intro intent without overwriting current global/edition choices."""
from pathlib import Path
import subprocess
import tempfile
from check_touch import ROOT, JDK, method

LAUNCHER = ROOT/'android/launcher/android/src/port/launcher'
SOURCES = {
'android/content/Context.java': '''package android.content;public class Context {
 public java.io.File files;public Context(java.io.File f){files=f;}public java.io.File getFilesDir(){return files;}}''',
'android/content/ActivityNotFoundException.java':'package android.content;public class ActivityNotFoundException extends RuntimeException {public ActivityNotFoundException(String s){super(s);}}',
'android/content/Intent.java':'''package android.content;public class Intent {
 public static final int FLAG_ACTIVITY_NEW_TASK=1;public java.util.Map<String,Object> extras=new java.util.HashMap<>();
 public Intent setClassName(String p,String a){return this;}public Intent addFlags(int f){return this;}
 public Intent putExtra(String k,String v){extras.put(k,v);return this;}public Intent putExtra(String k,boolean v){extras.put(k,v);return this;}
 public String getStringExtra(String k){return (String)extras.get(k);}
 public boolean getBooleanExtra(String k,boolean fallback){Object v=extras.get(k);return v==null?fallback:(Boolean)v;}}''',
'android/app/Activity.java':'''package android.app;public class Activity extends android.content.Context {
 public android.content.Intent intent;public Activity(java.io.File f){super(f);}public String getPackageName(){return "org.sims2.port";}
 public android.content.Intent getIntent(){return intent==null?new android.content.Intent():intent;}
 public void startActivity(android.content.Intent i){intent=i;}}''',
'port/launcher/PortHooks.java':'package port.launcher;class PortHooks {void prepare(android.app.Activity a,String d,android.content.Intent i){}}',
'port/launcher/Work.java':'package port.launcher;class Work {static void warn(String s,Throwable e){}}',
'port/launcher/Spec.java':'''package port.launcher;import java.util.*;import java.io.*;
class Spec {
 static final Spec INSTANCE=new Spec();static Spec get(android.content.Context c){return INSTANCE;}
 boolean sharedEditionSettings=true;List<Distribution> distributions=Arrays.asList(new Distribution("legacy"),new Distribution("castaway"),new Distribution("petstories"),new Distribution("lifestories"));
 static class Distribution {String id,activity;boolean intro=true,introDefault;Distribution(String s){id=s;activity="Game"+s;}}
 static class Option {String key,storageKey;List<String> choices=new ArrayList<>();}
 static class Mode {String id;}
 Option option(String k){return k.equals("ts2_extender")?new Option():null;}
 Distribution distribution(String k){for(Distribution d:distributions)if(d.id.equals(k))return d;return null;}
 List<Option> options(String k){return Collections.emptyList();}Mode mode(String k){return null;}
 File resolve(android.content.Context c,String path){assert path.equals("{storage}/userdata");return new File(c.files,"old-profile");}
}''',
'port/launcher/LegacyIntroCheck.java':'''package port.launcher;import java.io.*;import java.nio.file.*;import java.util.*;import java.util.zip.*;
class LegacyIntroCheck {
 static int cases;static Spec spec=new Spec();static File root;
 static android.content.Context context()throws Exception{
  File f=new File(root,"case"+(++cases));f.mkdirs();android.content.Context c=new android.content.Context(f);
  assert State.put(c,State.CHOICES,"option.ts2_extender","1");
  assert State.put(c,State.CHOICES,"option.global_game_language","russian");
  return c;
 }
 static File profile(android.content.Context c){File p=spec.resolve(c,"{storage}/userdata");p.mkdirs();return p;}
 static void ini(android.content.Context c,String text)throws Exception{Files.write(new File(profile(c),"TS2Extender.ini").toPath(),text.getBytes("UTF-8"));}
 static String value(android.content.Context c){return State.get(c,State.CHOICES,"intro.global",null);}
 static void migrate(android.content.Context c){assert State.update(c,State.CHOICES,v->EditionChoices.migrate(v,spec));assert LegacyIntro.migrate(c,spec);}
 static void zip(android.content.Context c,String text)throws Exception{zip(c,text,"TSBin/TS2Extender.ini");}
 static void zip(android.content.Context c,String text,String entry)throws Exception{
  try(ZipOutputStream z=new ZipOutputStream(new FileOutputStream(new File(profile(c),"TS2Extender.zip")))){
   z.putNextEntry(new ZipEntry(entry));z.write(text.getBytes("UTF-8"));z.closeEntry();
  }
 }
 public static void main(String[] args)throws Exception{
  root=new File(args[0]);root.mkdirs();android.content.Context c=context();ini(c,"[General]\\nSkipIntro=true");
  assert State.put(c,State.CHOICES,"intro.global","0");migrate(c);assert value(c).equals("0");
  c=context();ini(c,"[General]\\nSkipIntro=false");migrate(c);assert value(c).equals("0");
  assert new String(Files.readAllBytes(new File(profile(c),"TS2Extender.ini").toPath()),"UTF-8").endsWith("false");
  c=context();zip(c,"[General]\\nSkipIntro=false");migrate(c);assert value(c)==null;
  c=context();zip(c,"[General]\\nSkipIntro=false","TSBin\\\\TS2Extender.ini");migrate(c);assert value(c)==null;
  c=context();zip(c,"[General]\\nSkipIntro=true");ini(c,"[General]\\nSkipIntro=false");migrate(c);assert value(c).equals("0");
  c=context();profile(c);migrate(c);assert value(c)==null; // runtime default only
  c=context();ini(c,"[General]\\nSkipIntro=false");
  assert State.update(c,State.CHOICES,v->{v.setProperty("last","castaway");v.setProperty("intro.legacy","0");v.setProperty("intro.castaway","1");});
  migrate(c);assert value(c).equals("1");assert State.get(c,State.CHOICES,"intro.legacy",null).equals("0");
  c=context();ini(c,"[General]\\nSkipIntro=true");assert State.put(c,State.CHOICES,"controls.global.v1","1");
  assert State.put(c,State.CHOICES,EditionChoices.VERSION,"1");migrate(c);assert value(c).equals("1");
  assert State.get(c,State.CHOICES,"option.global_game_language",null).equals("russian");
  c=context();ini(c,"[General]\\nSkipIntro=true");assert State.put(c,State.CHOICES,"option.ts2_extender","0");migrate(c);assert value(c)==null;
  c=context();ini(c,new String(new char[65537]).replace('\\0','x'));assert !LegacyIntro.migrate(c,spec);assert value(c)==null;
  ini(c,"[General]\\nSkipIntro=false");migrate(c);assert value(c).equals("0"); // failed read did not block retry
  assert LegacyIntro.choice("[General]\\nSkipIntro=TRUE\\nSkipIntro=invalid").equals("1");
  assert LegacyIntro.choice("\\uFEFF[general]\\r\\nSkipIntro=0 ; note\\r\\n[Other]\\r\\nSkipIntro=1").equals("0");
  assert LegacyIntro.choice("[General]\\nSkipIntro=1\\nSkipIntro=false").equals("0");
  assert LegacyIntro.choice("[General]\\n[Other] invalid\\nSkipIntro=0").equals("1");
  assert LegacyIntro.choice("[General]\\nSkipIntro=0"+new String(new char[1024]).replace('\\0',' ')).equals("1");
  assert LegacyIntro.choice("[General]\\n\\uFEFFSkipIntro=0").equals("1");
  android.app.Activity activity=new android.app.Activity(new File(root,"handoff"));activity.files.mkdirs();
  assert State.update(activity,State.CHOICES,v->{v.setProperty("intro.global","0");for(Spec.Distribution d:Spec.INSTANCE.distributions)v.setProperty("intro."+d.id,"1");});
  for(Spec.Distribution d:Spec.INSTANCE.distributions){LaunchStartCheck.start(activity,d,"gles",new PortHooks());assert !activity.intent.getBooleanExtra("skipIntro",true);}
  assert State.update(activity,State.CHOICES,v->{v.setProperty("intro.global","1");for(Spec.Distribution d:Spec.INSTANCE.distributions)v.setProperty("intro."+d.id,"0");});
  for(Spec.Distribution d:Spec.INSTANCE.distributions){LaunchStartCheck.start(activity,d,"gles",new PortHooks());assert activity.intent.getBooleanExtra("skipIntro",false);}
  System.out.println("PASS actual launch intents in all four editions use global intro choice despite conflicting retained legacy keys");
  System.out.println("PASS legacy intro import: shared choices preserved, existing MRU migration first, only explicit loose INI stored, bounded reads/retry, all old keys/files retained ("+cases+" scenarios)");
 }
}'''
}


def main():
    launch=(LAUNCHER/'Launch.java').read_text(encoding='utf-8')
    assert launch.index('values -> EditionChoices.migrate') < launch.index('if (!LegacyIntro.migrate')
    start = method(launch, '    static void start(Activity launcher,')
    assert 'EditionChoices.introKey(Spec.get(launcher), d)' in start and '"intro." + d.id' not in start
    SOURCES['port/launcher/LaunchStartCheck.java'] = '''package port.launcher;import android.app.Activity;import android.content.*;import java.io.*;
class LaunchStartCheck {
 static final String EXTRA_DISTRIBUTION="launcher.distribution",EXTRA_RENDERER="renderer",EXTRA_SKIP_INTRO="skipIntro";
 static boolean present(Activity a,Spec.Distribution d){return true;}static String build(Activity a){return "fixture";}
 static void recordStart(File p,String id,String b,String r){}static boolean qaNoBc(Activity a){return false;}
''' + start + '\n}'
    with tempfile.TemporaryDirectory(prefix='legacy-intro-migration-') as name:
        root=Path(name);paths=[]
        for path,source in SOURCES.items():
            target=root/path;target.parent.mkdir(parents=True,exist_ok=True);target.write_text(source,encoding='utf-8');paths.append(str(target))
        subprocess.run([str(JDK/'bin/javac.exe'),'--release','8','-d',str(root),*[str(LAUNCHER/(x+'.java')) for x in ('State','EditionChoices','LegacyIntro')],*paths],check=True)
        subprocess.run([str(JDK/'bin/java.exe'),'-ea','-cp',str(root),'port.launcher.LegacyIntroCheck',str(root/'data')],check=True)


if __name__=='__main__':main()
