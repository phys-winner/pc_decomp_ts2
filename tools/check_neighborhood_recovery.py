"""Run the real recovery file operations and confirmation UI against an isolated profile."""
import json
from pathlib import Path
import subprocess
import tempfile
import xml.etree.ElementTree as ET

from check_touch import JDK, ROOT


STUBS = {
    'android/content/DialogInterface.java': 'package android.content; public interface DialogInterface {interface OnClickListener {void onClick(DialogInterface d,int which);}}',
    'android/content/Context.java': '''package android.content; public class Context {
public java.io.File files;public java.io.File getFilesDir(){return files;}
public android.content.res.Resources getResources(){return new android.content.res.Resources();}
public java.util.Locale lastLocale;public Context createConfigurationContext(android.content.res.Configuration c){lastLocale=c.locale;return this;}
public String getString(int id,Object... args){return String.format(java.util.Locale.ROOT,org.sims2.port.R.text(id),args);}}''',
    'android/app/Activity.java': '''package android.app;public class Activity extends android.content.Context {
public void runOnUiThread(Runnable r){r.run();}public boolean isFinishing(){return false;}public boolean isDestroyed(){return false;}}''',
    'android/app/AlertDialog.java': '''package android.app;import android.content.*;
public class AlertDialog {public void dismiss(){} public static class Builder {
public static Builder shown;public DialogInterface.OnClickListener negative,positive,itemsListener;
public String[] items;public String message,title;public android.view.View view;private final Context context;
public Builder(Context c,int theme){context=c;}public Context getContext(){return context;}
public Builder setTitle(int s){return this;}public Builder setTitle(CharSequence s){title=s.toString();return this;}
public Builder setMessage(int s){return this;}public Builder setMessage(CharSequence s){message=s.toString();return this;}
public Builder setView(android.view.View v){view=v;return this;}
public Builder setCancelable(boolean v){return this;}
public Builder setNeutralButton(CharSequence s,DialogInterface.OnClickListener l){return this;}
public Builder setNegativeButton(int s,DialogInterface.OnClickListener l){negative=l;return this;}
public Builder setNegativeButton(CharSequence s,DialogInterface.OnClickListener l){negative=l;return this;}
public Builder setPositiveButton(int s,DialogInterface.OnClickListener l){positive=l;return this;}
public Builder setPositiveButton(CharSequence s,DialogInterface.OnClickListener l){positive=l;return this;}
public Builder setItems(String[] s,DialogInterface.OnClickListener l){items=s;itemsListener=l;return this;}
public AlertDialog show(){shown=this;return new AlertDialog();}}}''',
    'android/os/Environment.java': 'package android.os;public class Environment {public static java.io.File root;public static java.io.File getExternalStorageDirectory(){return root;}}',
    'android/content/res/Resources.java': 'package android.content.res;public class Resources {public Configuration getConfiguration(){return new Configuration(null);}public android.util.DisplayMetrics getDisplayMetrics(){return new android.util.DisplayMetrics();}}',
    'android/util/DisplayMetrics.java': 'package android.util;public class DisplayMetrics {public float density=1;}',
    'android/view/View.java': '''package android.view;public class View {
public final java.util.List<View> children=new java.util.ArrayList<>();public interface OnClickListener {void onClick(View v);}
private OnClickListener listener;public void setOnClickListener(OnClickListener l){listener=l;}public boolean performClick(){listener.onClick(this);return true;}}''',
    'android/widget/TextView.java': '''package android.widget;public class TextView extends android.view.View {
public String text;public TextView(android.content.Context c){}public void setText(CharSequence s){text=s.toString();}
public void setTextSize(float size){}public void setTextIsSelectable(boolean v){}}''',
    'android/widget/Button.java': 'package android.widget;public class Button extends TextView {public Button(android.content.Context c){super(c);}public void setAllCaps(boolean v){}}',
    'android/widget/LinearLayout.java': '''package android.widget;public class LinearLayout extends android.view.View {
public static final int VERTICAL=1;public LinearLayout(android.content.Context c){}public void setOrientation(int v){}
public void setPadding(int a,int b,int c,int d){}public void addView(android.view.View v){children.add(v);}}''',
    'android/widget/ScrollView.java': 'package android.widget;public class ScrollView extends android.view.View {public ScrollView(android.content.Context c){}public void addView(android.view.View v){children.add(v);}}',
    'android/content/res/Configuration.java': 'package android.content.res;public class Configuration {public java.util.Locale locale;public Configuration(Configuration c){}public void setLocale(java.util.Locale l){locale=l;}}',
    'org/sims2/port/launcher/Launch.java': 'package org.sims2.port.launcher;public class Launch {public static String languageCode="en";public static String language(android.content.Context c){return languageCode;}}',
    'android/util/Log.java': 'package android.util;public class Log {public static int w(String a,String b,Throwable e){return 0;}}',
    'android/R.java': 'package android;public class R {public static class string {public static final int ok=0;}}',
}

CHECK = r'''package org.sims2.port;
import java.io.*;import java.nio.file.*;import java.util.*;import android.app.*;
public class RecoveryCheck {
static int cases;interface Action {void run()throws Exception;}
static void blocked(Action a)throws Exception{try{a.run();throw new AssertionError("Unsafe action accepted");}catch(IOException expected){++cases;}}
static void write(File f,String s)throws Exception{Files.createDirectories(f.getParentFile().toPath());Files.write(f.toPath(),s.getBytes("UTF-8"));}
static String read(File f)throws Exception{return new String(Files.readAllBytes(f.toPath()),"UTF-8");}
static void property(File state,String key,String value)throws Exception{
 File f=new File(state,"neighborhood-recovery.properties");Properties p=new Properties();try(FileInputStream in=new FileInputStream(f)){p.load(in);}
 p.setProperty(key,value);try(FileOutputStream out=new FileOutputStream(f)){p.store(out,null);}
}
public static void main(String[] args)throws Exception{
 File work=new File(args[0]),state=new File(work,"state"),external=new File(work,"external"),base=new File(external,"Sims2");state.mkdirs();
 android.os.Environment.root=external;
 File profile=new File(base,"userdata-qa-recovery-check");
 File root=new File(profile,"Documents/EA Games/The Sims 2 Legacy/Neighborhoods"),folder=new File(root,"N001");
 File data=new File(folder,"N001_Neighborhood.package"),lot=new File(folder,"Lots/N001_Lot1.package"),sim=new File(folder,"Characters/N001_User0001.package");
 File other=new File(root,"N002/N002_Neighborhood.package"),sentinel=new File(base,"userdata/private-save");
 write(data,"broken NGBH");write(lot,"lot");write(sim,"sim");write(other,"other town");write(sentinel,"player save");
 NeighborhoodRecovery.save(state,base,profile,"N001\nC:\\Users\\Player\\Neighborhoods\\N001\\N001_Neighborhood.package");
 NeighborhoodRecovery.Entry entry=NeighborhoodRecovery.load(state,base);assert entry.file.equals(data);++cases;
 Activity activity=new Activity();activity.files=state;AlertDialog.Builder dialog=new AlertDialog.Builder(activity,0);
 java.util.function.Consumer<AlertDialog> bind=NeighborhoodRecovery.addAction(activity,dialog);assert bind!=null;
 bind.accept(dialog.show());assert dialog.title.equals("The game crashed");
 java.util.List<android.view.View> contents=dialog.view.children.get(0).children;
 assert contents.size()==4&&((android.widget.TextView)contents.get(0)).text.contains("N001");
 assert ((android.widget.Button)contents.get(1)).text.equals("Remove the problem file");
 assert ((android.widget.Button)contents.get(2)).text.equals("Remove the whole neighborhood");
 assert ((android.widget.TextView)contents.get(3)).text.contains(data.getPath());
 contents.get(1).performClick();AlertDialog.Builder confirm=AlertDialog.Builder.shown;
 assert confirm.positive!=null&&confirm.message.contains(data.getPath())&&confirm.message.contains("Recovery");
 assert read(data).equals("broken NGBH")&&!new File(profile,"Recovery").exists();++cases;
 for(String code:new String[]{"en","ru","de","pl"}){
  org.sims2.port.launcher.Launch.languageCode=code;assert NeighborhoodRecovery.addAction(activity,new AlertDialog.Builder(activity,0))!=null;
  assert activity.lastLocale.getLanguage().equals(code):code;
 }org.sims2.port.launcher.Launch.languageCode="en";++cases;
 File backup=NeighborhoodRecovery.destination(entry,false);
 NeighborhoodRecovery.move(state,base,entry,false,backup);
 assert !data.exists()&&read(backup).equals("broken NGBH");assert read(lot).equals("lot")&&read(sim).equals("sim");
 assert !new File(state,"neighborhood-recovery.properties").exists();++cases;
 Files.move(backup.toPath(),data.toPath());
 NeighborhoodRecovery.save(state,base,profile,"N001");entry=NeighborhoodRecovery.load(state,base);
 final NeighborhoodRecovery.Entry changed=entry;final File destination=NeighborhoodRecovery.destination(entry,false);
 write(data,"changed externally");blocked(()->NeighborhoodRecovery.move(state,base,changed,false,destination));
 assert read(data).equals("changed externally")&&!destination.getParentFile().exists();++cases;
 NeighborhoodRecovery.save(state,base,profile,"N001");final NeighborhoodRecovery.Entry stale=NeighborhoodRecovery.load(state,base);
 NeighborhoodRecovery.save(state,base,profile,"N001");
 blocked(()->NeighborhoodRecovery.move(state,base,stale,false,NeighborhoodRecovery.destination(stale,false)));
 final NeighborhoodRecovery.Entry current=NeighborhoodRecovery.load(state,base);
 blocked(()->NeighborhoodRecovery.move(state,base,current,false,new File(work,"outside/N001_Neighborhood.package")));
 File collision=NeighborhoodRecovery.destination(current,false);write(collision,"existing backup");
 blocked(()->NeighborhoodRecovery.move(state,base,current,false,collision));assert read(collision).equals("existing backup");++cases;
 property(state,"folder","../N002");blocked(()->NeighborhoodRecovery.load(state,base));
 NeighborhoodRecovery.save(state,base,profile,"N001");property(state,"package","../N002_Neighborhood.package");blocked(()->NeighborhoodRecovery.load(state,base));
 NeighborhoodRecovery.save(state,base,profile,"N001");property(state,"profile",new File(work,"userdata").getPath());blocked(()->NeighborhoodRecovery.load(state,base));
 blocked(()->NeighborhoodRecovery.save(state,base,new File(base,"game"),"N001"));
 blocked(()->NeighborhoodRecovery.save(state,base,profile,"N001_User0001.package"));
 blocked(()->NeighborhoodRecovery.save(state,base,profile,"N001_Neighborhood.package\nN002_Neighborhood.package"));
 NeighborhoodRecovery.save(state,base,profile,"N001");
 final NeighborhoodRecovery.Entry whole=NeighborhoodRecovery.load(state,base);File townBackup=NeighborhoodRecovery.destination(whole,true);
 NeighborhoodRecovery.move(state,base,whole,true,townBackup);
 assert !folder.exists()&&read(new File(townBackup,data.getName())).equals("changed externally");
 assert read(new File(townBackup,"Lots/N001_Lot1.package")).equals("lot")&&read(new File(townBackup,"Characters/N001_User0001.package")).equals("sim");++cases;
 Files.move(townBackup.toPath(),folder.toPath());
 File sub=new File(folder,"N001_Suburb001.package");write(sub,"subhood");
 NeighborhoodRecovery.save(state,base,profile,"N001\nN001_Suburb001.package");NeighborhoodRecovery.Entry district=NeighborhoodRecovery.load(state,base);
 assert district.file.equals(sub);++cases;
 File districtBackup=NeighborhoodRecovery.destination(district,false);NeighborhoodRecovery.move(state,base,district,false,districtBackup);
 assert read(data).equals("changed externally")&&read(districtBackup).equals("subhood");++cases;
 File mixedCase=new File(folder,"n001_Downtown001.package");write(mixedCase,"mixed case district");
 NeighborhoodRecovery.save(state,base,profile,"N001_DOWNTOWN001.PACKAGE");
 NeighborhoodRecovery.Entry mixed=NeighborhoodRecovery.load(state,base);assert mixed.file.equals(mixedCase);
 File mixedBackup=NeighborhoodRecovery.destination(mixed,false);NeighborhoodRecovery.move(state,base,mixed,false,mixedBackup);
 assert read(mixedBackup).equals("mixed case district")&&read(data).equals("changed externally");++cases;
 File absentFolder=new File(root,"N004");write(new File(absentFolder,"Characters/preserved.package"),"orphan sim");
 NeighborhoodRecovery.save(state,base,profile,"N004");final NeighborhoodRecovery.Entry absent=NeighborhoodRecovery.load(state,base);
 assert absent.hash.equals("missing");++cases;
 AlertDialog.Builder missing=new AlertDialog.Builder(activity,0);assert NeighborhoodRecovery.addAction(activity,missing)!=null;
 assert missing.view.children.get(0).children.size()==3;++cases;
 blocked(()->NeighborhoodRecovery.move(state,base,absent,false,NeighborhoodRecovery.destination(absent,false)));
 File absentBackup=NeighborhoodRecovery.destination(absent,true);NeighborhoodRecovery.move(state,base,absent,true,absentBackup);
 assert !absentFolder.exists()&&read(new File(absentBackup,"Characters/preserved.package")).equals("orphan sim");++cases;
 NeighborhoodRecovery.save(state,base,profile,"N001");NeighborhoodRecovery.clear(activity);blocked(()->NeighborhoodRecovery.load(state,base));
 AlertDialog.Builder unavailable=new AlertDialog.Builder(activity,0);assert NeighborhoodRecovery.addAction(activity,unavailable)==null;++cases;
 assert read(other).equals("other town")&&read(sentinel).equals("player save");++cases;
 File csState=new File(work,"cs-state");csState.mkdirs();
 File csProfile=new File(base,"castaway-userdata-qa-recovery");
 File csData=new File(csProfile,"Documents/Electronic Arts/The Sims Castaway Stories/Neighborhoods/N001/N001_Neighborhood.package");
 write(csData,"cs town");
 NeighborhoodRecovery.save(csState,base,csProfile,"N001");
 NeighborhoodRecovery.Entry cs=NeighborhoodRecovery.load(csState,base);assert cs.file.equals(csData);++cases;
 File csBackup=NeighborhoodRecovery.destination(cs,false);
 NeighborhoodRecovery.move(csState,base,cs,false,csBackup);assert read(csBackup).equals("cs town");++cases;
 blocked(()->NeighborhoodRecovery.save(csState,base,new File(base,"castaway-not-a-profile"),"N001"));
 blocked(()->NeighborhoodRecovery.save(csState,base,new File(base,"userdata"),"N001"));
 try{
  File link=new File(root,"N003");Files.createSymbolicLink(link.toPath(),folder.toPath());
  blocked(()->NeighborhoodRecovery.save(state,base,profile,"N003"));
 }catch(FileSystemException unsupported){System.out.println("Host symlinks unavailable; canonical/traversal/profile guards exercised");}
 System.out.println("PASS actual recovery: "+cases+" cases, file/folder/district preservation, confirmation, stale data, collision and path guards");
}}
'''


def main():
    strings = {n.attrib['name']: n.text for n in ET.parse(ROOT/'android/app/res/values/strings.xml').getroot()
               if n.attrib.get('name', '').startswith('neighborhood_') or n.attrib.get('name') in ('cancel', 'close')}
    resources = 'package org.sims2.port;public class R {public static class style {public static final int PortDialog=1;}public static class string {'
    for number, name in enumerate(strings, 1):
        resources += f'public static final int {name}={number};'
    resources += '}public static String text(int id){switch(id){'
    for number, value in enumerate(strings.values(), 1):
        value = value.replace("\\'", "'").replace('\\n', '\n')
        resources += f'case {number}:return {json.dumps(value, ensure_ascii=False)};'
    resources += 'default:return "OK";}}}'
    with tempfile.TemporaryDirectory(prefix='sims2-neighborhood-recovery-') as directory:
        out = Path(directory)
        sources = []
        for name, source in {**STUBS, 'org/sims2/port/R.java': resources, 'org/sims2/port/RecoveryCheck.java': CHECK}.items():
            path = out/name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(source, encoding='utf-8')
            sources.append(str(path))
        sources.append(str(ROOT/'android/app/src/org/sims2/port/NeighborhoodRecovery.java'))
        subprocess.run([str(JDK/'bin/javac.exe'), '--release', '8', '-encoding', 'UTF-8', '-d', str(out), *sources], check=True)
        subprocess.run([str(JDK/'bin/java.exe'), '-ea', '-cp', str(out), 'org.sims2.port.RecoveryCheck', str(out/'work')], check=True)


if __name__ == '__main__':
    main()
