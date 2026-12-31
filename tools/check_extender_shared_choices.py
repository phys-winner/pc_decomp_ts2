"""Actual preserving INI import, locked shared store and lossless signed camera choices."""
import argparse, subprocess, tempfile
from pathlib import Path
from check_touch import JDK, ROOT, method

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--scratch',type=Path,default=ROOT/'build/check-extender-shared')
    args=ap.parse_args();args.scratch.mkdir(parents=True,exist_ok=True)
    app=ROOT/'android/app/src/org/sims2/port'; launcher=ROOT/'android/launcher/android/src/port/launcher'
    editor=(app/'ExtenderSettings.java').read_text(encoding='utf-8')
    assert 'OriginalTasteCompat.userEdit(context,edited,initial)' in editor and 'file.startWrite()' not in editor
    intro=(launcher/'LegacyIntro.java').read_text(encoding='utf-8')
    intro='package org.sims2.port.launcher;import java.io.*;import java.nio.charset.StandardCharsets;import java.util.zip.*;final class LegacyIntro {static final int MAX_BYTES=65536;'+''.join(method(intro,s) for s in ('    static String editorReceipt(', '    static String contents(', '    private static String read(', '    static String booleanChoice('))+'}'
    sources={
        'android/content/Context.java':'package android.content;public class Context{public java.io.File file;public Context(java.io.File f){file=f;}public java.io.File getFilesDir(){return file;}}',
        'android/os/Environment.java':'package android.os;public class Environment{public static java.io.File root;public static java.io.File getExternalStorageDirectory(){return root;}}',
        'org/sims2/port/launcher/Work.java':'package org.sims2.port.launcher;class Work{static void warn(String s,Throwable e){}}',
        'org/sims2/port/launcher/State.java':(launcher/'State.java').read_text(encoding='utf-8').replace('package port.launcher;','package org.sims2.port.launcher;'),
        'org/sims2/port/launcher/LegacyIntro.java':intro,
        'org/sims2/port/launcher/OriginalTasteCompat.java':(app/'launcher/OriginalTasteCompat.java').read_text(encoding='utf-8'),
        'org/sims2/port/launcher/NativeChoices.java':(app/'launcher/NativeChoices.java').read_text(encoding='utf-8'),
        'org/sims2/port/launcher/ExtenderCheck.java':r'''package org.sims2.port.launcher;import java.io.*;import java.nio.file.*;import java.util.Arrays;
public class ExtenderCheck{
 static double get(android.content.Context c,String k){return NativeChoices.extenderValue(c,k,123);}
 public static void main(String[] args)throws Exception{
  File root=new File(args[0]);root.mkdirs();android.os.Environment.root=root;
  android.content.Context c=new android.content.Context(new File(root,"state"));
  File ini=new File(root,"Sims2/userdata/TS2Extender.ini");ini.getParentFile().mkdirs();
  String text="\uFEFF[Sims 3 Camera]\r\nEnabled = true\r\nXSensitivity = -1.2345678901234567\r\nYSensitivity = -0.0\r\n[Enhancements]\r\nShadowQuality=3\r\nImposterQuality=2\r\n[Legacy]\r\nOceanReflections=true\r\n";
  try(java.util.zip.ZipOutputStream z=new java.util.zip.ZipOutputStream(new FileOutputStream(new File(ini.getParentFile(),"TS2Extender.zip")))){
    z.putNextEntry(new java.util.zip.ZipEntry("TSBin/TS2Extender.ini"));z.write(text.getBytes("UTF-8"));
  }
  assert OriginalTasteCompat.migrate(c)&&get(c,"camera.x")==123;
  assert !new File(State.folder(c),"choices.properties").exists();
  Files.write(ini.toPath(),text.getBytes("UTF-8"));assert OriginalTasteCompat.migrate(c);
  File lockout=new File(State.folder(c),"choices.tmp");assert lockout.mkdir();
  assert OriginalTasteCompat.migrate(c):"unchanged migration attempted to write";assert lockout.delete();
  assert get(c,"camera.enabled")==1&&get(c,"shadow_quality")==3&&get(c,"imposter_quality")==2&&get(c,"ocean_reflections")==1;
  assert Double.doubleToRawLongBits(get(c,"camera.x"))==Double.doubleToRawLongBits(-1.2345678901234567);
  assert Double.doubleToRawLongBits(get(c,"camera.y"))==Double.doubleToRawLongBits(-0.0);
  assert new String(Files.readAllBytes(ini.toPath()),"UTF-8").equals(text);
  Files.write(ini.toPath(),"[Sims 3 Camera]\nEnabled=false\nXSensitivity=16\nYSensitivity=-16\n".getBytes("UTF-8"));
  assert OriginalTasteCompat.migrate(c)&&get(c,"camera.enabled")==1;
  assert OriginalTasteCompat.userEdit(c,"[Sims 3 Camera]\nEnabled=false\nXSensitivity=16\nYSensitivity=-16\n[Enhancements]\nShadowQuality=3\nImposterQuality=2\n");
  assert get(c,"ocean_reflections")==123:"deleted field retained";
  assert get(c,"camera.enabled")==0&&get(c,"camera.x")==16&&get(c,"camera.y")==-16;
  assert OriginalTasteCompat.userEdit(c,"[Sims 3 Camera]\nEnabled=bad\nXSensitivity=NaN\nXSensitivity=1e-9999\nXSensitivity=1e9999\nYSensitivity=16.0001\n[Enhancements]\nShadowQuality=2.5\nImposterQuality=4\n");
  assert get(c,"camera.x")==16&&get(c,"camera.y")==-16&&get(c,"shadow_quality")==3&&get(c,"imposter_quality")==2;
  assert OriginalTasteCompat.userEdit(c,"[Sims 3 Camera]\nXSensitivity=0x.Cp2\nXSensitivity=invalid\nYSensitivity=-0x1.8\n");assert get(c,"camera.x")==3&&get(c,"camera.y")==-1.5;
  assert get(c,"shadow_quality")==123&&get(c,"imposter_quality")==123&&get(c,"camera.enabled")==123;
  android.content.Context fresh=new android.content.Context(c.file);assert get(fresh,"camera.x")==3;
  assert get(c,"not_a_key")==123;
  String edit="[Enhancements]\nShadowQuality=1\n[Sims 3 Camera]\nXSensitivity=7\n";
  byte[] before=Files.readAllBytes(ini.toPath());
  File choices=new File(c.file,"launcher/choices.properties");byte[] old=Files.readAllBytes(choices.toPath());
  File unavailable=new File(root,"offline");Files.write(unavailable.toPath(),new byte[]{1});
  android.os.Environment.root=unavailable;
  assert !OriginalTasteCompat.userEdit(c,edit):"accepted inaccessible INI";
  android.os.Environment.root=root;
  assert Arrays.equals(old,Files.readAllBytes(choices.toPath()))&&Arrays.equals(before,Files.readAllBytes(ini.toPath()));
  File blocked=new File(c.file,"launcher/choices.tmp");assert blocked.mkdir();
  assert !OriginalTasteCompat.userEdit(c,edit);
  assert Arrays.equals(old,Files.readAllBytes(choices.toPath()))&&Arrays.equals(before,Files.readAllBytes(ini.toPath()));
  Files.delete(ini.toPath());
  assert !OriginalTasteCompat.userEdit(c,edit)&&!ini.exists():"new INI leaked";
  assert blocked.delete();
  assert OriginalTasteCompat.userEdit(c,edit)&&get(c,"shadow_quality")==1&&get(c,"camera.x")==7;
  assert Arrays.equals(edit.getBytes("UTF-8"),Files.readAllBytes(ini.toPath()));
  assert OriginalTasteCompat.userEdit(c,"[Sims 3 Camera]\nXSensitivity=3\n");
  // Simulate process death at each publication. Migration must undo only an uncommitted edit.
  for(boolean committed:new boolean[]{false,true}){
   File dir=State.folder(c);String id=java.util.UUID.randomUUID().toString();
   java.util.Properties journal=new java.util.Properties();
   journal.setProperty("id",id);journal.setProperty("text",edit);journal.setProperty("prior","saved");
   byte[] last=Files.readAllBytes(ini.toPath());
   Files.write(ini.toPath().resolveSibling("extender-"+id+".old"),last);
   State.write(dir,"extender-edit",journal);Files.write(ini.toPath(),edit.getBytes("UTF-8"));
   if(committed)assert State.update(c,State.CHOICES,v->{v.setProperty("mod.ts2extender.edit",id);v.setProperty("mod.ts2extender.camera.x","7");});
   OriginalTasteCompat.recoverPending(c);
   assert get(c,"camera.x")== (committed?7:3);
   assert Arrays.equals(Files.readAllBytes(ini.toPath()),committed?edit.getBytes("UTF-8"):last);
  }
  assert OriginalTasteCompat.userEdit(c,"[Sims 3 Camera]\nXSensitivity=3\n");
  assert NativeChoices.commit(c,"force12HrTime",1,false)==1&&NativeChoices.read(c,"force12HrTime")==1;
  assert NativeChoices.commit(c,"force12HrTime",0,true)==1&&NativeChoices.commit(c,"force12HrTime",2,false)==-1;
  String[] graphics={"MaterialDetail","EffectsQuality","LightingQuality","ObjectDetail","Shadows","Reflection","ObjectHiding"};
  for(String name:graphics){String key="graphics."+name;int low=name.equals("ObjectDetail")?2:name.equals("Reflection")||name.equals("ObjectHiding")?0:1;
   int high=low==0?1:3;assert NativeChoices.commit(c,key,low,true)==low;
   assert NativeChoices.read(c,key)==low;assert NativeChoices.commit(c,key,high,false)==high;
   assert NativeChoices.commit(c,key,low,true)==high&&NativeChoices.read(c,key)==high;
   assert NativeChoices.commit(c,key,high+1,false)==-1&&NativeChoices.read(c,key)==high;
  }
  File block=new File(root,"block");Files.write(block.toPath(),new byte[]{0});c.file=block;
  assert !OriginalTasteCompat.userEdit(c,"[Sims 3 Camera]\nXSensitivity=7\n");
  assert get(fresh,"camera.x")==3;
  android.content.Context empty=new android.content.Context(new File(root,"empty"));
  assert OriginalTasteCompat.userEdit(empty,"[Other]\nEnabled=true\nXSensitivity=2\n");assert get(empty,"camera.enabled")==123;
  assert get(empty,"camera.x")==123&&get(empty,"camera.y")==123&&get(empty,"shadow_quality")==123;
  String template="[General]\nSkipIntro=true\n[Sims 3 Camera]\nEnabled=true\n";
  assert OriginalTasteCompat.userEdit(empty,template+"XSensitivity=4\n",template);
  assert OriginalTasteCompat.migrate(empty)&&get(empty,"camera.enabled")==123&&get(empty,"camera.x")==4;
  assert OriginalTasteCompat.useIntroFallback(empty);
  assert OriginalTasteCompat.userEdit(empty,"[General]\nSkipIntro=false\n",template);
  assert !OriginalTasteCompat.useIntroFallback(empty);
  assert OriginalTasteCompat.userEdit(empty,"[General]\nSkipIntro=bad\n","[General]\nSkipIntro=false\n");
  assert !OriginalTasteCompat.useIntroFallback(empty);
  assert OriginalTasteCompat.userEdit(empty,"[General]\n","[General]\nSkipIntro=bad\n");
  assert OriginalTasteCompat.useIntroFallback(empty);
  System.out.println("PASS exact signed doubles/negative zero, per-key migration precedence, typed quality/bools, invalid/absent fields, fresh reader, failed transaction, original INI retained");
 }
}'''}
    with tempfile.TemporaryDirectory(dir=args.scratch,prefix='fixture-') as name:
        work=Path(name);paths=[]
        for path,text in sources.items():
            target=work/path;target.parent.mkdir(parents=True,exist_ok=True);target.write_text(text,encoding='utf-8');paths.append(str(target))
        subprocess.run([str(JDK/'bin/javac.exe'),'--release','8','-d',str(work),*paths],check=True)
        subprocess.run([str(JDK/'bin/java.exe'),'-ea','-cp',str(work),'org.sims2.port.launcher.ExtenderCheck',str(work/'data')],check=True)

if __name__=='__main__':main()
