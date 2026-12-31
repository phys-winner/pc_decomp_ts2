"""Actual launcher writes: failed-save feedback, atomic offer and immediate process death."""
import json
from pathlib import Path
import subprocess
import tempfile

from check_touch import JDK, ROOT, method

LAUNCHER = ROOT / 'android/launcher/android/src/port/launcher'


def main():
    source = (LAUNCHER / 'LauncherActivity.java').read_text(encoding='utf-8')
    methods = method(source, '    private boolean saveChoices(') + method(source, '    private boolean saveChoice(')
    remember = method(source, '    private void rememberMisplaced(')
    assert 'background(' not in remember and 'saveChoices(' in remember
    methods += method(source, '    private static String misplacedKey(') + remember
    select_option = method(source, '    private void selectOption(')
    assert 'saveChoice(EditionChoices.optionKey(option), value)' in select_option
    methods += select_option
    offer = method(source, '    private void offerOption(')
    assert 'if (!saveChoices(' in offer and 'State.put(' not in offer
    assert 'values.setProperty("offered." + o.key, "1")' in offer
    assert 'values.setProperty(EditionChoices.optionKey(o), "1")' in offer
    for key in ('updates.auto', 'builtInBrowser', 'language'):
        assert 'saveChoice("' + key + '"' in source
    assert 'saveChoice(HudField.KEY' in source
    assert 'saveChoice(HyperOs.NEVER' in source
    assert 'saveChoice(key, on ? "1" : "0")' in source
    spec = json.loads((ROOT / 'android/port.json').read_text(encoding='utf-8'))
    audio = next(o for o in spec['options'] if o['key'] == 'audio_cubic')
    assert audio['only'] == ['legacy', 'castaway', 'petstories', 'lifestories'] and audio['default'] == '0'
    stubs = {
        'android/content/Context.java': '''package android.content;public class Context {
 public java.io.File files;public Context(java.io.File f){files=f;}public java.io.File getFilesDir(){return files;}}''',
        'android/widget/Toast.java': '''package android.widget;public class Toast {public static int count;public static final int LENGTH_LONG=1;
 public static Toast makeText(android.content.Context c,String s,int duration){assert s.equals("save failed");return new Toast();}
 public void show(){count++;}}''',
        'port/launcher/Work.java': 'package port.launcher;class Work {static void warn(String s,Throwable t){}}',
        'port/launcher/MisplacedSaves.java': 'package port.launcher;class MisplacedSaves {static class Finding {java.io.File found;long modified;Finding(java.io.File f,long m){found=f;modified=m;}}}',
        'port/launcher/Spec.java': 'package port.launcher;class Spec {static class Option {String key;boolean rendererSetting;Object title;}}',
        'port/launcher/EditionChoices.java': 'package port.launcher;class EditionChoices {static String optionKey(Spec.Option o){return "option."+o.key;}}',
        'port/launcher/PortHooks.java': '''package port.launcher;class PortHooks {
 String optionProblem(android.content.Context c,String k,String v){return null;}
 CharSequence optionWarning(android.content.Context c,String k,String v){return null;}}''',
        'port/launcher/Ui.java': '''package port.launcher;class Ui {
 interface Click {void run(Object dialog,int which);}static class Builder {
 Builder setTitle(String s){return this;}Builder setMessage(CharSequence s){return this;}
 Builder setPositiveButton(String s,Click c){return this;}Builder setNegativeButton(String s,Click c){return this;}}
 Builder dialog(){return new Builder();}void show(Builder b){}}''',
        'port/launcher/Texts.java': '''package port.launcher;enum Texts {OPTIONS,ABOUT,E_SAVE_OPTION,RENDERER,PLAY,OK,CONTINUE,CANCEL;
 static String of(android.content.Context c,Object value){return "test option";}
 static String t(android.content.Context c,Texts value){assert value==E_SAVE_OPTION;return "save failed";}}''',
        'port/launcher/SettingWritesCheck.java': '''package port.launcher;import java.io.*;import java.util.*;
class SettingWritesCheck extends android.content.Context {
 int refreshes;Ui ui=new Ui();PortHooks hooks=new PortHooks();
 SettingWritesCheck(File f){super(f);}void refresh(Texts... values){assert values.length==2;refreshes++;}
 void note(Texts section,String message,boolean error){}void rescanFiles(){}
''' + methods + '''
 public static void main(String[] args)throws Exception {
  File dir=new File(args[0]);dir.mkdirs();SettingWritesCheck ui=new SettingWritesCheck(dir);
  if(args[1].equals("halt-warning")){
   ui.rememberMisplaced(Collections.singletonList(new MisplacedSaves.Finding(new File(dir,"old-save"),42)),true);
   Runtime.getRuntime().halt(0);
  }
  if(args[1].equals("halt")){
   assert ui.saveChoices(v->{v.setProperty("offered.ts2_extender","1");v.setProperty("option.ts2_extender","1");});
   Runtime.getRuntime().halt(0);
  }
  if(args[1].equals("verify")){
   assert State.get(ui,State.CHOICES,"offered.ts2_extender","").equals("1");
   assert State.get(ui,State.CHOICES,"option.ts2_extender","").equals("1");
   assert State.get(ui,State.CHOICES,"option.audio_cubic","").equals("1");
   assert State.get(ui,State.CHOICES,"renderer.global","").equals("vulkan");
   assert State.get(ui,State.CHOICES,"option.global_game_language","").equals("russian");
   assert State.get(ui,State.CHOICES,"misplaced.never","").equals("1");
   assert State.get(ui,State.CHOICES,"misplaced.seen."+new File(dir,"old-save").getAbsolutePath(),"").equals("42");
   System.out.println("PASS fresh JVM after immediate Runtime.halt: offer and choice both durable; previous renderer/language/audio preserved");return;
  }
  assert State.update(ui,State.CHOICES,v->{v.setProperty("renderer.global","vulkan");v.setProperty("option.global_game_language","russian");v.setProperty("option.audio_cubic","1");});
  assert ui.saveChoice("updates.auto","0");assert ui.refreshes==0&&android.widget.Toast.count==0;
  SettingWritesCheck other=new SettingWritesCheck(dir);
  assert State.get(other,State.CHOICES,"updates.auto","").equals("0");
  File blocker=new File(dir,"not-a-directory");assert blocker.createNewFile();ui.files=blocker;
  assert !ui.saveChoice("updates.auto","1");assert ui.refreshes==1&&android.widget.Toast.count==1;
  assert !ui.saveChoices(v->{v.setProperty("offered.ts2_extender","1");v.setProperty("option.ts2_extender","1");});
  assert ui.refreshes==2&&android.widget.Toast.count==2;
  assert State.get(other,State.CHOICES,"updates.auto","").equals("0");
  assert State.get(other,State.CHOICES,"offered.ts2_extender",null)==null;
  assert State.get(other,State.CHOICES,"option.ts2_extender",null)==null;
  assert State.put(other,State.CHOICES,"option.frame_rate_limit","60");
  Spec.Option frame=new Spec.Option();frame.key="frame_rate_limit";
  int previousToasts=android.widget.Toast.count;
  ui.selectOption(frame,"30");
  assert android.widget.Toast.count==previousToasts+1:"choice failure needs an always-visible toast even when its note is offscreen";
  assert State.get(other,State.CHOICES,"option.frame_rate_limit",null).equals("60");
  System.out.println("PASS actual choice callback preserves failed FPS choice and emits translated toast independently of scroll position");
  // Invalid existing data must survive any attempted edit/migration byte-for-byte.
  ui.files=dir;File store=new File(State.folder(ui),"choices.properties");
  byte[] valid=java.nio.file.Files.readAllBytes(store.toPath());
  byte[] invalid=("renderer.global=vulkan\\nbroken="+(char)92+"uXXXX\\n").getBytes("US-ASCII");
  java.nio.file.Files.write(store.toPath(),invalid);
  boolean[] called={false};assert !ui.saveChoices(v->{called[0]=true;v.setProperty("renderer.global","gles");});
  assert !called[0]&&java.util.Arrays.equals(invalid,java.nio.file.Files.readAllBytes(store.toPath()));
  java.nio.file.Files.write(store.toPath(),valid);
  assert State.get(other,State.CHOICES,"renderer.global",null).equals("vulkan");
  System.out.println("PASS malformed existing store is never reset/replaced and mutation callback is not invoked");
  System.out.println("PASS actual launcher helpers: fresh shared reads, rejected writes warn/refresh, atomic offer failure preserves all choices");
 }
}''',
    }
    with tempfile.TemporaryDirectory(prefix='launcher-setting-writes-') as name:
        folder = Path(name);paths=[]
        for path, text in stubs.items():
            target=folder/path;target.parent.mkdir(parents=True,exist_ok=True);target.write_text(text,encoding='utf-8');paths.append(str(target))
        subprocess.run([str(JDK/'bin/javac.exe'),'--release','8','-d',str(folder),str(LAUNCHER/'State.java'),*paths],check=True)
        for action in ('check','halt-warning','halt','verify'):
            subprocess.run([str(JDK/'bin/java.exe'),'-ea','-cp',str(folder),'port.launcher.SettingWritesCheck',str(folder/'data'),action],check=True)


if __name__ == '__main__':
    main()
