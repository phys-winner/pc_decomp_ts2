"""Execute the Android locale mapping and one-time launcher migration on the JVM."""
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import xml.etree.ElementTree as ET

from check_touch import JDK, ROOT

LAUNCHER = ROOT / 'android/launcher/android/src/port/launcher'
STUBS = {
    'org/sims2/port/GalleryHygiene.java': 'package org.sims2.port; final class GalleryHygiene {static void runGameData(android.content.Context c,java.util.List<java.io.File> roots){}}',
    'android/app/Activity.java': 'package android.app; public class Activity extends android.content.Context {}',
    'android/app/AlertDialog.java': 'package android.app; public class AlertDialog {public static class Builder {}}',
    'org/sims2/port/NeighborhoodRecovery.java': 'package org.sims2.port; final class NeighborhoodRecovery {static java.util.function.Consumer<android.app.AlertDialog> addAction(android.app.Activity a,android.app.AlertDialog.Builder d){return null;}}',
    'android/content/Intent.java': 'package android.content; public class Intent {}',
    'android/view/View.java': 'package android.view; public class View {}',
    'android/content/Context.java': 'package android.content; public class Context {public static final int MODE_PRIVATE=0;private String language="system";public android.content.res.Resources getResources(){return new android.content.res.Resources();}public Context createConfigurationContext(android.content.res.Configuration c){Context next=new Context();next.language=c.locale.toLanguageTag();return next;}public String getString(int r){return r==2?"limits "+language:"warning";}final android.content.SharedPreferences p=new android.content.SharedPreferences();public android.content.SharedPreferences getSharedPreferences(String n,int mode){return p;}public java.io.File getFilesDir(){return new java.io.File(System.getProperty("java.io.tmpdir"),"prefs-files");}}',
    'android/content/res/Configuration.java': 'package android.content.res; public class Configuration {public java.util.Locale locale;public Configuration(){}public Configuration(Configuration c){locale=c.locale;}public void setLocale(java.util.Locale l){locale=l;}}',
    'android/content/res/Resources.java': 'package android.content.res; public class Resources {public Configuration getConfiguration(){return new Configuration();}}',
    'android/os/Build.java': 'package android.os; public class Build { public static String[] SUPPORTED_64_BIT_ABIS = new String[]{"arm64-v8a"}; }',
    'android/content/SharedPreferences.java': 'package android.content; public class SharedPreferences {java.util.Map<String,Object> values=new java.util.HashMap<>();public boolean getBoolean(String k,boolean v){return (Boolean)values.getOrDefault(k,v);}public int getInt(String k,int v){return (Integer)values.getOrDefault(k,v);}public SharedPreferences edit(){return this;}public SharedPreferences putBoolean(String k,boolean v){values.put(k,v);return this;}public SharedPreferences putInt(String k,int v){values.put(k,v);return this;}public void apply(){}}',
    'android/os/Environment.java': 'package android.os; public class Environment {public static java.io.File getExternalStorageDirectory(){return new java.io.File(System.getProperty("java.io.tmpdir"));}}',
    'android/widget/LinearLayout.java': 'package android.widget; public class LinearLayout extends android.view.View {}',
    'android/util/Log.java': 'package android.util; public class Log {public static int e(String tag,String message){return 0;}}',
    'org/sims2/port/launcher/Spec.java': 'package org.sims2.port.launcher; class Spec {String hooks="";static Spec get(android.content.Context c){return new Spec();}}',
    'org/sims2/port/launcher/PortHooks.java': (LAUNCHER / 'PortHooks.java').read_text(encoding='utf-8').replace('package port.launcher;', 'package org.sims2.port.launcher;', 1),
    'org/sims2/port/ExtenderSettings.java': 'package org.sims2.port; final class ExtenderSettings {static android.view.View button(android.content.Context c){return new android.view.View();}static boolean importResult(android.app.Activity a,int q,int r,android.content.Intent i){return false;}}',
    'org/sims2/port/launcher/Launch.java': '''package org.sims2.port.launcher;
public class Launch {public String distribution(){return "legacy";}public java.io.File folder(String p){return null;}public java.util.Map<String,Long> mountedGameFiles(String p){return null;}public static java.util.Map<String,String> choices=new java.util.HashMap<>();
public static String languageCode="en";
public static void forwardQaProfile(android.content.Context c,android.content.Intent i){}
public static String language(android.content.Context c){return languageCode;}
public static String option(android.content.Context c,String key){return choices.getOrDefault("option."+key,"0");}
public static void adopt(android.content.Context c,java.util.Map<String,String> values){for(String key:values.keySet())choices.putIfAbsent(key,values.get(key));}}''',
    'org/sims2/port/launcher/PortOptions.java': 'package org.sims2.port.launcher; public class PortOptions {public static int upscaler;public static void migrateUpscaler(android.content.Context c){upscaler++;}}',
    'org/sims2/port/TouchLayer.java': 'package org.sims2.port; class TouchLayer {static String old="";static String readText(java.io.File f){return old;}}',
    'org/sims2/port/PreferencesCheck.java': '''package org.sims2.port;
import java.util.Locale;import android.content.Context;import org.sims2.port.launcher.Launch;import org.sims2.port.launcher.PortHooks;
public class PreferencesCheck {public static void main(String[] args){
 String[] tags={"en","fr","de","it","es","sv","fi","nl","da","pt-BR","cs","ja","ko","ru","zh-CN","zh-TW","pl","th","no","pt-PT","hu"};
 for(int i=0;i<tags.length;i++)assert GamePreferences.systemLanguage(Locale.forLanguageTag(tags[i])).equals(GamePreferences.CODES[i]):tags[i];
 int[] ids={1,2,3,4,5,6,7,8,9,10,11,14,15,16,17,18,20,21,22,23,25};
 for(int i=0;i<tags.length;i++){
  String code=GamePreferences.CODES[i];Locale resolved=GamePreferences.gameLocale(code,Locale.FRENCH);
  assert GamePreferences.systemLanguage(resolved).equals(code):code;
  assert GamePreferences.gameLocale(code.toUpperCase(Locale.ROOT),Locale.FRENCH).equals(resolved):code;
  assert GamePreferences.gameLocale(Integer.toString(ids[i]),Locale.FRENCH).equals(resolved):code;
  assert GamePreferences.gameLocale("system",Locale.forLanguageTag(tags[i])).equals(resolved):code;
 }
 for(String bad:new String[]{null,"","invalid","99"})assert GamePreferences.gameLocale(bad,Locale.FRENCH).equals(Locale.ENGLISH);
 for(String tag:new String[]{"zh-Hant","zh-HK","zh-MO"})assert GamePreferences.systemLanguage(Locale.forLanguageTag(tag)).equals("tchinese");
 for(String tag:new String[]{"nb-NO","nn-NO"})assert GamePreferences.systemLanguage(Locale.forLanguageTag(tag)).equals("norwegian");
 for(String tag:new String[]{"ar","uk","und",""})assert GamePreferences.systemLanguage(Locale.forLanguageTag(tag)).equals("english");
 GamePreferences prefs=new GamePreferences();android.content.Context c=new android.content.Context();
 for(String tag:new String[]{"de","zh-Hant"}){Launch.languageCode=tag;for(String edition:new String[]{"petstories","lifestories"})assert prefs.settingsSummary(c,edition).equals("limits "+tag):tag;}
 Launch.languageCode="en";assert prefs.settingsSummary(c,"legacy")==null&&prefs.settingsSummary(c,"castaway")==null;
 assert GamePreferences.uiSwipeControls();GamePreferences.prepareControls(c);GamePreferences.initControls(c);assert GamePreferences.uiSwipeControls();
 GamePreferences.uiSwipeControls(false);assert !GamePreferences.uiSwipeControls();GamePreferences.initControls(c);assert !GamePreferences.uiSwipeControls();GamePreferences.uiSwipeControls(true);assert GamePreferences.uiSwipeControls();
 assert GamePreferences.cameraSensitivity()==100&&GamePreferences.cameraInertia()==0;
 assert GamePreferences.cameraSensitivity(175)&&GamePreferences.cameraInertia(75);
 GamePreferences.initControls(c);assert GamePreferences.cameraSensitivity()==175&&GamePreferences.cameraInertia()==75;
 assert !GamePreferences.cameraSensitivity(201)&&!GamePreferences.cameraInertia(91);
 assert GamePreferences.cameraSensitivity(100)&&GamePreferences.cameraInertia(0);
 assert GamePreferences.objectHeightButtons();
 GamePreferences.objectHeightButtons(false);GamePreferences.initControls(c);assert !GamePreferences.objectHeightButtons();
 GamePreferences.objectHeightButtons(true);GamePreferences.initControls(c);assert GamePreferences.objectHeightButtons();
 assert !GamePreferences.showGameTools();
 GamePreferences.showGameTools(true);GamePreferences.initControls(c);assert GamePreferences.showGameTools();
 GamePreferences.showGameTools(false);GamePreferences.initControls(c);
 assert !GamePreferences.showGameTools();
 assert !GamePreferences.floorHintShown();GamePreferences.markFloorHintShown();
 assert GamePreferences.takeCheatMenuHint(true)&&!GamePreferences.takeCheatMenuHint(true);
 assert GamePreferences.takeCheatMenuHint(false)&&!GamePreferences.takeCheatMenuHint(false);
 GamePreferences.initControls(c);assert !GamePreferences.takeCheatMenuHint(true)&&!GamePreferences.takeCheatMenuHint(false);
 GamePreferences.initControls(c);assert GamePreferences.floorHintShown()&&!GamePreferences.timeHintShown();
 assert !GamePreferences.timeHintShown();GamePreferences.markTimeHintShown();assert GamePreferences.timeHintShown()&&GamePreferences.uiSwipeControls();GamePreferences.initControls(c);assert GamePreferences.timeHintShown();
 assert GamePreferences.targetRadius()==16&&GamePreferences.targetRadius()*3==GamePreferences.MAX_TARGET_RADIUS;
 assert !GamePreferences.targetRadiusHintShown();GamePreferences.markTargetRadiusHintShown();
 GamePreferences.initControls(c);assert GamePreferences.targetRadiusHintShown();
 GamePreferences.targetRadius(24);
 GamePreferences.initControls(c);assert GamePreferences.targetRadius()==24;
 GamePreferences.targetRadius(-1);assert GamePreferences.targetRadius()==4;
 GamePreferences.targetRadius(100);assert GamePreferences.targetRadius()==48;
 assert prefs.optionWarning(c,"adaptive_ui","0")==null&&prefs.optionWarning(c,"ui_fsr","1")==null;
 assert prefs.optionWarning(c,"adaptive_ui","1")==null;
 prefs.migrate(c);assert Launch.choices.isEmpty()&&org.sims2.port.launcher.PortOptions.upscaler==1;
 TouchLayer.old="russian\\n";prefs.migrate(c);assert Launch.choices.get("option.game_language").equals("russian");
 Launch.choices.put("option.game_language","system");prefs.migrate(c);assert Launch.choices.get("option.game_language").equals("system");
 Launch.choices.clear();TouchLayer.old="unrecognized";prefs.migrate(c);assert Launch.choices.isEmpty();
 c.getSharedPreferences("controls",0).edit().putBoolean("show_fps",true).apply();
 prefs.migrate(c);assert Launch.choices.get("option.fps_counter").equals("1");
 for(String mode:new String[]{"0","2"}){
  Launch.choices.put("option.fps_counter",mode);prefs.migrate(c);assert Launch.choices.get("option.fps_counter").equals(mode);
 }
 assert !GamePreferences.wantsMinimalGraphicsOffer(new String[]{"arm64-v8a"}, false);
 assert !GamePreferences.wantsMinimalGraphicsOffer(new String[]{"armeabi-v7a","arm64-v8a"}, false);
 assert !GamePreferences.wantsMinimalGraphicsOffer(new String[]{}, true);
 assert GamePreferences.wantsMinimalGraphicsOffer(null, false);
 assert GamePreferences.wantsMinimalGraphicsOffer(new String[]{"armeabi-v7a"}, false);
 assert GamePreferences.wantsMinimalGraphicsOffer(new String[]{"x86_64"}, false);
 assert GamePreferences.wantsEtc2Offer(true, true, true, true, false, true);
 assert !GamePreferences.wantsEtc2Offer(false, true, true, true, false, true);
 assert !GamePreferences.wantsEtc2Offer(true, false, true, true, false, true);
 assert !GamePreferences.wantsEtc2Offer(true, true, false, true, false, true);
 assert !GamePreferences.wantsEtc2Offer(true, true, true, false, false, true);
 assert !GamePreferences.wantsEtc2Offer(true, true, true, true, true, true);
 assert !GamePreferences.wantsEtc2Offer(true, true, true, true, false, false);
 java.io.File dir=new java.io.File(System.getProperty("java.io.tmpdir"), "min-gfx-"+System.nanoTime());
 assert dir.mkdirs();
 java.io.File asked=new java.io.File(dir,"asked"), once=new java.io.File(dir,"once"), backup=new java.io.File(dir,"backup");
 assert GamePreferences.saveMinimalGraphicsAnswer(asked, once, false)&&asked.isFile()&&!once.isFile();
 asked.delete();
 assert GamePreferences.saveMinimalGraphicsAnswer(asked, once, true)&&asked.isFile()&&once.isFile();
 asked.delete();
 assert GamePreferences.saveMinimalGraphicsAnswer(asked, once, false)&&asked.isFile()&&!once.isFile();
 asked.delete(); once.delete();
 assert GamePreferences.saveMinimalGraphicsAnswer(asked, once, true)&&once.isFile();
 assert GamePreferences.armMinimalGraphics(once, backup);
 try { assert backup.createNewFile(); } catch (java.io.IOException e) { throw new AssertionError(e); }
 assert !GamePreferences.armMinimalGraphics(once, backup)&&!once.isFile();
 android.os.Build.SUPPORTED_64_BIT_ABIS=new String[0];
 new java.io.File(c.getFilesDir(),"launcher/"+GamePreferences.MINIMAL_GRAPHICS_ASKED).delete();
 new java.io.File(c.getFilesDir(),"launcher/"+GamePreferences.MINIMAL_GRAPHICS_ONCE).delete();
 PortHooks hooks=prefs;
 String legacy="legacy";
 Launch.languageCode="ru";
 String[] offer=hooks.startOffer(c, legacy);
 assert offer!=null&&offer.length==4&&offer[0].equals("Минимальная графика")&&offer[2].equals("Включить")&&offer[3].equals("Не сейчас");
 String[] etc=hooks.startOfferEtc2(c, legacy);
 assert etc!=null&&etc.length==5&&etc[0].equals("32-битное устройство")&&etc[2].equals("Продолжить")&&etc[3].equals("Минимальная графика")&&etc[4].equals("Конвертировать текстуры в ETC2");
 assert hooks.offerEtc2(c, legacy, true, true, true, false, true)&&!hooks.offerEtc2(c, legacy, true, true, false, false, true);
 Launch.languageCode="de"; offer=hooks.startOffer(c, legacy); assert offer[0].equals("Minimale Grafik")&&offer[2].equals("Aktivieren");
 etc=hooks.startOfferEtc2(c, legacy); assert etc[0].equals("32-Bit-Gerät")&&etc[2].equals("Weiter")&&etc[4].equals("Texturen nach ETC2 umwandeln");
 Launch.languageCode="pl"; offer=hooks.startOffer(c, legacy); assert offer[0].equals("Minimalna grafika")&&offer[2].equals("Włącz");
 etc=hooks.startOfferEtc2(c, legacy); assert etc[0].equals("Urządzenie 32-bitowe")&&etc[2].equals("Kontynuuj")&&etc[4].equals("Konwertuj tekstury do ETC2");
 Launch.languageCode="en"; offer=hooks.startOffer(c, legacy); assert offer[0].equals("Minimal graphics")&&offer[2].equals("Turn on")&&offer[3].equals("Not now");
 etc=hooks.startOfferEtc2(c, legacy); assert etc[0].equals("32-bit device")&&etc[2].equals("Continue")&&etc[4].equals("Convert textures to ETC2")&&etc[1].contains("ETC2");
 assert hooks.startOfferAnswer(c, legacy, true);
 assert GamePreferences.launcherFlag(c, GamePreferences.MINIMAL_GRAPHICS_ONCE).isFile();
 java.io.File launcherAsked=GamePreferences.launcherFlag(c, GamePreferences.MINIMAL_GRAPHICS_ASKED);
 assert launcherAsked.isFile();
 assert hooks.startOffer(c, legacy)==null&&hooks.startOfferEtc2(c, legacy)==null;
 assert !hooks.offerEtc2(c, legacy, true, true, true, false, true);
 assert launcherAsked.delete();
 android.os.Build.SUPPORTED_64_BIT_ABIS=new String[]{"arm64-v8a"};
 assert hooks.startOffer(c, legacy)==null&&hooks.startOfferEtc2(c, legacy)==null;
 assert !hooks.offerEtc2(c, legacy, true, true, true, false, true);
 PortHooks oldHooks=new PortHooks(){
  @Override public String[] startOffer(Context context){assert context==c;return new String[]{"old offer"};}
  @Override public boolean startOfferAnswer(Context context,boolean accept){assert context==c;return accept;}
  @Override public boolean offerEtc2(Context context,boolean probed,boolean etc2,boolean bcMissing,boolean converted,boolean converter){
   assert context==c;return probed&&etc2&&bcMissing&&!converted&&converter;
  }
  @Override public String[] startOfferEtc2(Context context){assert context==c;return new String[]{"old ETC2 offer"};}
 };
 assert oldHooks.startOffer(c, "any-edition")[0].equals("old offer");
 assert oldHooks.startOfferAnswer(c, "any-edition", true)&&!oldHooks.startOfferAnswer(c, "any-edition", false);
 assert oldHooks.offerEtc2(c, "any-edition", true, true, true, false, true);
 assert !oldHooks.offerEtc2(c, "any-edition", true, true, true, true, true);
 assert oldHooks.startOfferEtc2(c, "any-edition")[0].equals("old ETC2 offer");
 System.out.println("PASS system locales and migration of language and FPS preferences without overwriting launcher choices");
 System.out.println("PASS Legacy 32-bit graphics/ETC2 offer, eligibility and localization; backward-compatible launcher hook delegation");
}}''',
}




def global_control_stubs():
    """Use the real global store in every JVM fixture compiling GamePreferences."""
    values={}
    values['org/sims2/port/launcher/State.java']=(LAUNCHER/'State.java').read_text(encoding='utf-8').replace('port.launcher','org.sims2.port.launcher')
    values['org/sims2/port/launcher/ControlChoices.java']=(ROOT/'android/app/src/org/sims2/port/launcher/ControlChoices.java').read_text(encoding='utf-8')
    values['org/sims2/port/launcher/NativeChoices.java']=(ROOT/'android/app/src/org/sims2/port/launcher/NativeChoices.java').read_text(encoding='utf-8')
    values['org/sims2/port/NativeSettings.java']=(ROOT/'android/app/src/org/sims2/port/NativeSettings.java').read_text(encoding='utf-8')
    values['org/sims2/port/launcher/OriginalTasteCompat.java']='package org.sims2.port.launcher;public class OriginalTasteCompat{public static void recoverPending(android.content.Context c){}static boolean importLoose(java.io.File d,java.util.Properties v)throws java.io.IOException{return false;}}'
    values['org/sims2/port/launcher/Work.java']='package org.sims2.port.launcher;final class Work{static void warn(String text,Throwable error){throw new AssertionError(text,error);}}'
    values['android/os/Handler.java']='package android.os;public class Handler{public Handler(Looper l){}public boolean post(Runnable r){r.run();return true;}}'
    values['android/os/Looper.java']='package android.os;public class Looper{public static Looper getMainLooper(){return new Looper();}}'
    values['android/widget/Toast.java']='package android.widget;public class Toast{public static final int LENGTH_LONG=1;public static Toast makeText(android.content.Context c,String s,int n){throw new AssertionError(s);}public static Toast makeText(android.content.Context c,int s,int n){throw new AssertionError(s);}public void show(){}}'
    values['org/sims2/port/R.java']='package org.sims2.port;public final class R{public static class string{public static final int settings_save_failed=1,settings_edition_limits=2,game_data_incomplete=3;}}'
    return values

def main():
    spec = json.loads((ROOT / 'android/port.json').read_text(encoding='utf-8'))
    options = {o['key']: o for o in spec['options']}
    assert options['adaptive_ui']['default'] == '1'
    assert options['adaptive_ui']['type'] == 'bool'
    assert 'choices' not in options['adaptive_ui']
    assert options['game_language']['default'] == 'system'
    assert len({c['value'] for c in options['game_language']['choices']}) == 22
    assert 'three_finger_settings' not in options
    activity=(ROOT/'android/app/src/org/sims2/port/GameActivity.java').read_text(encoding='utf-8')
    assert 'GamePreferences.gameLocale(selectedLanguage,java.util.Locale.getDefault())' in activity
    assert re.search(r'if\(!qa\)\{\s*File once=GamePreferences\.launcherFlag[^}]+GamePreferences\.armMinimalGraphics[^}]+PORT_OPTION_MINIMAL_GRAPHICS', activity)
    stories=(ROOT/'android/app/src/org/sims2/port/StoriesActivity.java').read_text(encoding='utf-8')
    assert 'if(request.requested==null)' in stories and 'GamePreferences.armMinimalGraphics' in stories
    launcher = (LAUNCHER / 'LauncherActivity.java').read_text(encoding='utf-8')
    assert 'offerBeforeStart(d)' in launcher and 'playAfterTextures' in launcher
    for call in ('startOffer(this, d.id)', 'startOfferAnswer(this, d.id, accept)',
                 'offerEtc2(this, d.id, true, etc2, nativeBcUnsupported, already, converter)',
                 'startOfferEtc2(this, d.id)'):
        assert 'hooks.' + call in launcher, call
    # The packaged launcher always; the shared copy of the other ports beside this checkout when there is one.
    folders = [ROOT / 'android/launcher', Path(os.environ.get('PORT_SHARED_LAUNCHER', ROOT.parent / 'launcher'))]
    if not folders[1].is_dir():
        print('NOTE no shared launcher at ' + str(folders.pop()) + ': only the packaged one is compared')
    for folder in folders:
        shared = (folder / 'android/src/port/launcher/LauncherActivity.java').read_text(encoding='utf-8')
        assert 'offerBeforeStart' in shared and 'playAfterTextures' in shared and 'rememberTextureOffer' in shared, folder
        shared_hooks = (folder / 'android/src/port/launcher/PortHooks.java').read_text(encoding='utf-8')
        assert 'startOfferEtc2' in shared_hooks and 'offerEtc2' in shared_hooks, folder
        probe = (folder / 'tools/launcher.py').read_text(encoding='utf-8')
        assert 'abi="arm64"' in probe and 'armv7a-linux-androideabi' in probe, folder
    assert 'launch.language()' not in activity
    assert activity.index('System.getenv("S2_STEAM_LANGUAGE")') < activity.index('System.getenv("S2_LANGUAGE")') < activity.index('launch.option("game_language")')
    assert spec['app']['hooks'] == 'org.sims2.port.GamePreferences'
    resources=ROOT/'android/app/res'
    folders=('values','values-fr','values-de','values-it','values-es','values-sv','values-fi',
             'values-nl','values-da','values-pt-rBR','values-cs','values-ja','values-ko','values-ru',
             'values-b+zh+Hans','values-b+zh+Hant','values-pl','values-th','values-nb','values-pt','values-hu')
    translations=[]
    for folder in folders:
        nodes=list(ET.parse(resources/folder/'strings.xml').getroot())
        rows={node.attrib['name']:node.text for node in nodes}
        assert len(rows)==len(nodes) and len(rows)>=40, folder
        assert rows.get('floor_swipe_hint'), folder
        assert all(rows.values()), folder
        translations.append(rows)
    english=translations[0]
    for folder,rows in zip(folders,translations):
        assert rows.keys() <= english.keys(), folder
        for key,value in rows.items():
            assert sorted(re.findall(r'%[12]\$[ds]|%%',value))==sorted(re.findall(r'%[12]\$[ds]|%%',english[key])), (folder,key)
            assert not re.search(r"(?<!\\)'",value), (folder,key,'unescaped Android apostrophe')
        if folder!='values':
            assert rows['gestures_help']!=english['gestures_help'] and rows['gamepad_help']!=english['gamepad_help'], folder
            assert rows.get('settings_edition_limits') not in (None,english['settings_edition_limits']), folder
    preferences=(ROOT/'android/app/src/org/sims2/port/GamePreferences.java').read_text(encoding='utf-8')
    from check_touch import method
    app=ROOT/'android/app/src/org/sims2/port'
    prefs=preferences
    ui=method(prefs,'    static void initControls(')
    assert 'migrate(' not in ui and 'recover' not in ui,ui
    prep=method(prefs,'    static void prepareControls(')
    assert prep.count('ControlChoices.migrate(')==1
    control=method((app/'launcher/ControlChoices.java').read_text(encoding='utf-8'),'    public static void migrate(')
    assert control.count('State.locked(')==control.count('OriginalTasteCompat.importLoose(')==1
    for f in ('GameActivity','StoriesEngine'):
     t=(app/(f+'.java')).read_text(encoding='utf-8')
     assert t.count('GamePreferences.prepareControls(')==1 and t.index('GamePreferences.prepareControls(')<t.index('NativeLibrary.prepare(')
     if f=='GameActivity':assert t.rindex('new Thread(',0,t.index('GamePreferences.prepareControls('))>t.index('GamePreferences.initControls(')
    assert 'GamePreferences.initControls(' not in (app/'StoriesControls.java').read_text(encoding='utf-8')
    print('PASS one import per preparation worker, before native prepare, UI initializers only bind references')
    summary=preferences[preferences.index('String settingsSummary('):];summary=summary[:summary.index('@Override')]
    assert 'R.string.settings_edition_limits' in summary and 'Launch.language(context)' in summary, 'the launcher shows this text in its own language'
    assert not re.search(r'"[^"]* [^"]*"',summary), 'no hard-coded sentence in the settings summary'
    print('PASS: base messages in all 21 game languages, with Android fallback for newer labels; Android quoting and format arguments; game locale independent of launcher locale')
    # Controls now use the same actual locked State store across game processes.
    STUBS.update(global_control_stubs())
    STUBS['org/sims2/port/GlobalControlsCheck.java']='''package org.sims2.port;
public class GlobalControlsCheck{public static void main(String[] args){
 android.content.Context c=new android.content.Context();c.getSharedPreferences("controls",0).edit().putInt("world_target_radius",5).apply();
 GamePreferences.initControls(c);assert GamePreferences.targetRadius()==48:"fresh process must preserve global choice";
 org.sims2.port.launcher.ControlChoices.put(c,"world_target_radius","12");assert GamePreferences.targetRadius()==12:"fresh read must see the shared writer";
 GamePreferences.uiScaleChoice(275);assert GamePreferences.uiScaleChoice()==275;
 System.out.println("PASS fresh-process controls migration, global authority, fresh reads and requested UI scale");
}}'''
    with tempfile.TemporaryDirectory(prefix='sims2-preferences-') as folder:
        out = Path(folder)
        sources = []
        for name, source in STUBS.items():
            path = out / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(source, encoding='utf-8')
            sources.append(str(path))
        sources.append(str(ROOT / 'android/app/src/org/sims2/port/GamePreferences.java'))
        subprocess.run([str(JDK / 'bin/javac.exe'), '--release', '8', '-encoding', 'UTF-8', '-d', str(out), *sources], check=True)
        subprocess.run([str(JDK / 'bin/java.exe'), '-ea', f'-Djava.io.tmpdir={out}', '-cp', str(out), 'org.sims2.port.PreferencesCheck'], check=True)
        subprocess.run([str(JDK / 'bin/java.exe'), '-ea', f'-Djava.io.tmpdir={out}', '-cp', str(out), 'org.sims2.port.GlobalControlsCheck'], check=True)


if __name__ == '__main__':
    main()
