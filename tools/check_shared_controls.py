"""Execute real shared controls/widgets, compatibility migration and durable hint receipts."""
from pathlib import Path
import subprocess,tempfile
from check_game_preferences import STUBS,global_control_stubs,LAUNCHER
from check_touch import JDK,method
root=Path(__file__).resolve().parents[1]
sources=dict(STUBS);sources.update(global_control_stubs())
sources.update({
 'android/content/Context.java':'''package android.content;public class Context{public static final int MODE_PRIVATE=0;public java.io.File files=new java.io.File(System.getProperty("java.io.tmpdir"),"prefs-files");private android.content.SharedPreferences old=new android.content.SharedPreferences();public android.content.SharedPreferences getSharedPreferences(String k,int m){return old;}public java.io.File getFilesDir(){return files;}public android.content.res.Resources getResources(){return new android.content.res.Resources();}public Context createConfigurationContext(android.content.res.Configuration c){return this;}public String getString(int n){return n==14?"edition limits":"save failed";}}''',
 'org/sims2/port/launcher/Work.java':'''package org.sims2.port.launcher;class Work{static void warn(String s,Throwable e){}}''',
 'org/sims2/port/launcher/Spec.java':'''package org.sims2.port.launcher;class Spec{String hooks="";boolean sharedEditionSettings=true;Object option(String k){return new Object();}java.io.File resolve(android.content.Context c,String p){return new java.io.File(System.getProperty("java.io.tmpdir"),"Sims2/userdata");}static Spec get(android.content.Context c){return new Spec();}}''',
 'org/sims2/port/launcher/EditionChoices.java':'''package org.sims2.port.launcher;class EditionChoices{static final String INTRO="intro.global";}''',
 'android/view/View.java':'''package android.view;public class View{public interface Click{void click(View v);}private Click click;public void setOnClickListener(Click c){click=c;}public void performClick(){if(click!=null)click.click(this);}}''',
 'android/graphics/Color.java':'''package android.graphics;public class Color{public static final int BLACK=0;}''',
 'android/widget/TextView.java':'''package android.widget;public class TextView extends android.view.View{public CharSequence value;public TextView(android.content.Context c){}public void setText(CharSequence s){value=s;}public void setTextColor(int c){}}''',
 'android/widget/CheckBox.java':'''package android.widget;public class CheckBox extends TextView{private boolean checked;public CheckBox(android.content.Context c){super(c);}public void setChecked(boolean b){checked=b;}public boolean isChecked(){return checked;}@Override public void performClick(){checked=!checked;super.performClick();}}''',
 'android/widget/LinearLayout.java':'''package android.widget;public class LinearLayout extends android.view.View{public java.util.List<android.view.View> items=new java.util.ArrayList<>();public LinearLayout(android.content.Context c){}public void addView(android.view.View v){items.add(v);}}''',
 'android/widget/SeekBar.java':'''package android.widget;public class SeekBar extends android.view.View{public interface OnSeekBarChangeListener{void onProgressChanged(SeekBar b,int v,boolean user);void onStartTrackingTouch(SeekBar b);void onStopTrackingTouch(SeekBar b);}private OnSeekBarChangeListener listener;private int progress,max;public SeekBar(android.content.Context c){}public void setMax(int v){max=v;}public int getProgress(){return progress;}public void setProgress(int v){progress=Math.max(0,Math.min(max,v));if(listener!=null)listener.onProgressChanged(this,progress,false);}public void user(int v){progress=v;listener.onProgressChanged(this,v,true);}public void setOnSeekBarChangeListener(OnSeekBarChangeListener l){listener=l;}public void stop(){listener.onStopTrackingTouch(this);}}''',
 'android/widget/Toast.java':'''package android.widget;public class Toast{public static final int LENGTH_LONG=1;public static int shown;public static Toast makeText(android.content.Context c,int s,int n){++shown;return new Toast();}public static Toast makeText(android.content.Context c,String s,int n){++shown;return new Toast();}public void show(){}}''',
 'org/sims2/port/TouchLayer.java':'''package org.sims2.port;class TouchLayer{final boolean castaway;final android.content.Context context;TouchLayer(){this(false,new GameActivity());}TouchLayer(boolean stories,android.content.Context context){castaway=stories;this.context=context;}android.content.Context getContext(){return context;}static String old="";int area,releases;static String readText(java.io.File f){return old;}void releaseAll(){++releases;}void showTargetArea(int r){area=r;}}''',
 'org/sims2/port/GameInput.java':'''package org.sims2.port;class GameInput{static String text(int n,Object...args){return n+":"+(args.length>0?args[0]:"");}}''',
 'org/sims2/port/R.java':'''package org.sims2.port;public class R{public static class string{public static final int settings_save_failed=1,ui_swipe_controls=2,object_height_buttons=3,object_height_buttons_summary=4,show_game_tools=5,target_area_diameter=6,verbose_logging=7,single_core=8,scale_value=9,scale_busy=10,camera_sensitivity=11,camera_inertia=12,camera_inertia_summary=13,settings_edition_limits=14,game_data_incomplete=15;}}''',
})
for name in ('LegacyIntro.java',):sources['org/sims2/port/launcher/'+name]=(LAUNCHER/name).read_text(encoding='utf-8').replace('port.launcher','org.sims2.port.launcher')
sources['org/sims2/port/launcher/OriginalTasteCompat.java']=(root/'android/app/src/org/sims2/port/launcher/OriginalTasteCompat.java').read_text(encoding='utf-8')
sources['org/sims2/port/GamePreferences.java']=(root/'android/app/src/org/sims2/port/GamePreferences.java').read_text(encoding='utf-8')
sources['org/sims2/port/GameActivity.java']='package org.sims2.port;class GameActivity extends android.content.Context{}' # Legacy and Castaway run in it, the Stories do not
sources['org/sims2/port/TouchControlSettings.java']=(root/'android/app/src/org/sims2/port/TouchControlSettings.java').read_text(encoding='utf-8')
submit=method((root/'android/app/src/org/sims2/port/GameActivity.java').read_text(encoding='utf-8'),'private void submitScale()')
sources['org/sims2/port/ScaleOwner.java']='''package org.sims2.port;
class ScaleOwner{static ScaleOwner active;int desiredScale,lastSubmittedScale=-1,nativeCalls;boolean scaleRequested;
 android.widget.SeekBar scaleControl;android.widget.TextView scaleStatus;
 static int nativeTouchUiScale(){return 200;}boolean nativeTouchSetUiScale(int n){++nativeCalls;return true;}
 void touchNotice(String s){}String text(int id,Object...args){return GameInput.text(id,args);}
 METHOD
 void submit(){submitScale();}
}'''.replace(' METHOD',submit)
sources['org/sims2/port/SharedControlsCheck.java']=r'''package org.sims2.port;
import java.io.*;import android.widget.*;import org.sims2.port.launcher.*;
public class SharedControlsCheck{
 public static void main(String[] args)throws Exception{
  android.content.Context c=new android.content.Context();
  if(args.length>0&&args[0].equals("take")){GamePreferences.initControls(c);System.out.println(GamePreferences.takeTestingCheatsHint(false)?"TAKEN":"SEEN");return;}
  File profile=new File(System.getProperty("java.io.tmpdir"),"Sims2/userdata");assert profile.mkdirs();
  File ini=new File(profile,"TS2Extender.ini");try(FileOutputStream f=new FileOutputStream(ini)){f.write(("[General]\nConsole=true\n[Advanced]\nSingleCore=true\n").getBytes("UTF-8"));}
  GamePreferences.initControls(c);assert !GamePreferences.verboseLogging()&&!GamePreferences.singleCore();
  GamePreferences.prepareControls(c);assert GamePreferences.verboseLogging()&&GamePreferences.singleCore();
  assert GamePreferences.verboseLogging(false);assert OriginalTasteCompat.migrate(c);assert !GamePreferences.verboseLogging();
  assert OriginalTasteCompat.userEdit(c,"[General]\nConsole=true\n[Advanced]\nSingleCore=false\n");assert GamePreferences.verboseLogging()&&!GamePreferences.singleCore();
  assert OriginalTasteCompat.userEdit(c,"[General invalid]\nConsole=false\n[Advanced]\nSingleCore=maybe\n");assert GamePreferences.verboseLogging();
  c.getSharedPreferences("controls",0).edit().putBoolean("floor_swipe_hint_shown",true).apply();assert GamePreferences.floorHintShown();
  GamePreferences.markTimeHintShown();assert GamePreferences.timeHintShown();
  android.content.Context fresh=new android.content.Context();GamePreferences.initControls(fresh);assert GamePreferences.timeHintShown();
  TouchLayer touch=new TouchLayer();LinearLayout view=new LinearLayout(c);TouchControlSettings.append(c,view,touch,()->{});
  boolean height=GamePreferences.objectHeightButtons(),tools=GamePreferences.showGameTools();
  LinearLayout stories=new LinearLayout(c);TouchControlSettings.append(c,stories,new TouchLayer(true,new GameActivity()),()->{});
  assert stories.items.size()==11:"Castaway has the same tools switch and no object height: "+stories.items.size();
  stories=new LinearLayout(c);TouchControlSettings.append(c,stories,new TouchLayer(true,c),()->{});
  assert stories.items.size()==11:"Pet and Life Stories have the tools menu, but no object height: "+stories.items.size();
  assert GamePreferences.objectHeightButtons()==height&&GamePreferences.showGameTools()==tools;
  assert view.items.size()==13;CheckBox swipe=(CheckBox)view.items.get(0);assert swipe.isChecked();
  swipe.performClick();assert !swipe.isChecked()&&!GamePreferences.uiSwipeControls();
  assert GamePreferences.targetRadius(16);SeekBar radius=(SeekBar)view.items.get(7);TextView diameter=(TextView)view.items.get(6);
  radius.user(20);assert GamePreferences.targetRadius()==24&&touch.area==24&&diameter.value.toString().endsWith(":48");
  assert GamePreferences.cameraSensitivity()==100&&GamePreferences.cameraInertia()==0;
  SeekBar sensitivity=(SeekBar)view.items.get(9),inertia=(SeekBar)view.items.get(11);
  sensitivity.user(125);inertia.user(65);assert GamePreferences.cameraSensitivity()==150&&GamePreferences.cameraInertia()==65;
  GamePreferences.initControls(new android.content.Context());assert GamePreferences.cameraSensitivity()==150&&GamePreferences.cameraInertia()==65;
  File blocked=new File(c.getFilesDir(),"launcher/choices.tmp");assert blocked.mkdir();int warnings=Toast.shown;
  sensitivity.user(175);inertia.user(90);assert GamePreferences.cameraSensitivity()==150&&GamePreferences.cameraInertia()==65;
  assert sensitivity.getProgress()==125&&inertia.getProgress()==65;
  swipe.performClick();assert !swipe.isChecked()&&!GamePreferences.uiSwipeControls();
  radius.user(30);assert GamePreferences.targetRadius()==24&&radius.getProgress()==20&&touch.area==24&&diameter.value.toString().endsWith(":48");
  CheckBox cpu=(CheckBox)view.items.get(5);cpu.performClick();assert !cpu.isChecked()&&!GamePreferences.singleCore();assert Toast.shown>=warnings+3;
  assert !GamePreferences.takeCheatMenuHint(true);assert !GamePreferences.targetRadius(12);
  assert blocked.delete();assert GamePreferences.takeCheatMenuHint(true)&&!GamePreferences.takeCheatMenuHint(true);
  assert GamePreferences.uiScaleChoice(225);assert blocked.mkdir();ScaleOwner owner=new ScaleOwner();ScaleOwner.active=owner;
  owner.scaleControl=new SeekBar(c);owner.scaleControl.setMax(200);owner.scaleControl.setProgress(200);owner.scaleStatus=new TextView(c);owner.desiredScale=300;
  owner.submit();assert owner.desiredScale==225&&owner.scaleControl.getProgress()==125&&!owner.scaleRequested&&owner.nativeCalls==0&&owner.scaleStatus.value.toString().endsWith(":225");assert blocked.delete();
  radius.stop();assert touch.area==0&&touch.releases>=2;
  assert new GamePreferences().settingsSummary(c,"legacy")==null;
  assert new GamePreferences().settingsSummary(c,"petstories").equals("edition limits");
  System.out.println("PASS actual shared control widgets: durable failures restore checkbox/radius/preview/Base scale; explicit INI tastes migrate without overwriting shared intent; hint failures retry");
 }
}'''
sources['org/sims2/port/NativeOfferCheck.java']=r'''package org.sims2.port;
import java.io.*;import org.sims2.port.launcher.*;
public class NativeOfferCheck{
 public static void main(String[] args)throws Exception{
  android.content.Context c=new android.content.Context();c.files=new File(System.getProperty("java.io.tmpdir"),"offer-store");
  GamePreferences hooks=new GamePreferences();android.os.Build.SUPPORTED_64_BIT_ABIS=new String[0];
  if(args.length>0){assert NativeChoices.read(c,"s2MinimalGraphics")==0&&NativeChoices.minimalOfferAnswered(c);System.out.println("PASS fresh-process minimal desired state and offer receipt");return;}
  File launcher=new File(c.getFilesDir(),"launcher");assert launcher.mkdirs();File blocked=new File(launcher,"choices.tmp");assert blocked.mkdir();
  assert !hooks.startOfferAnswer(c,"petstories",true)&&!NativeChoices.minimalOfferAnswered(c);
  assert !GamePreferences.launcherFlag(c,GamePreferences.MINIMAL_GRAPHICS_ASKED).exists();assert blocked.delete();
  assert hooks.startOfferAnswer(c,"petstories",true)&&NativeChoices.read(c,"s2MinimalGraphics")==1&&NativeChoices.minimalOfferAnswered(c);
  assert NativeChoices.commit(c,"s2MinimalGraphics",0,false)==0;
  assert hooks.startOfferAnswer(c,"lifestories",true)&&NativeChoices.read(c,"s2MinimalGraphics")==0;
  for(String ed:new String[]{"legacy","castaway","petstories","lifestories"})assert hooks.startOffer(c,ed)==null;
  android.content.Context decline=new android.content.Context();decline.files=new File(System.getProperty("java.io.tmpdir"),"decline-store");
  assert hooks.startOfferAnswer(decline,"castaway",false)&&NativeChoices.read(decline,"s2MinimalGraphics")==-1&&NativeChoices.minimalOfferAnswered(decline);
  android.content.Context flags=new android.content.Context();flags.files=new File(System.getProperty("java.io.tmpdir"),"blocked-flags-store");
  File oncePart=new File(GamePreferences.launcherFlag(flags,GamePreferences.MINIMAL_GRAPHICS_ONCE).getPath()+".tmp");assert oncePart.mkdirs();
  assert hooks.startOfferAnswer(flags,"legacy",true)&&NativeChoices.read(flags,"s2MinimalGraphics")==1&&NativeChoices.minimalOfferAnswered(flags);
  System.out.println("PASS actual game offer: durable atomic receipt/desired state, save failure, newer global authority, decline and compatibility flag failure");
 }
}'''
with tempfile.TemporaryDirectory(prefix='shared-controls-',dir=root/'build/gen114/parityport/out') as name:
    folder=Path(name);paths=[]
    for path,text in sources.items():
        target=folder/path;target.parent.mkdir(parents=True,exist_ok=True);target.write_text(text,encoding='utf-8');paths.append(str(target))
    subprocess.run([str(JDK/'bin/javac.exe'),'--release','8','-encoding','UTF-8','-d',str(folder),*paths],check=True)
    command=[str(JDK/'bin/java.exe'),'-ea','-Djava.io.tmpdir='+str(folder),'-cp',str(folder),'org.sims2.port.SharedControlsCheck']
    subprocess.run(command,check=True)
    children=[subprocess.Popen(command+['take'],stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True) for _ in range(6)]
    results=[]
    for child in children:
        out,error=child.communicate(timeout=30);assert child.returncode==0,(out,error);results.append(out.strip())
    assert results.count('TAKEN')==1 and results.count('SEEN')==5,results
    print('PASS six fresh concurrent processes: exactly one durable shared hint receipt')
    offer=command[:-1]+['org.sims2.port.NativeOfferCheck']
    subprocess.run(offer,check=True)
    subprocess.run(offer+['fresh'],check=True)
