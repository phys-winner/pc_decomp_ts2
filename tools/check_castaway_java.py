"""Check Castaway launcher wiring, profile/exit isolation and APK resource paths on the JVM."""
import json
import subprocess
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

from check_game_assets import CHECK as ASSETS_CHECK, STUB as ASSET_MANAGER
from check_game_preferences import STUBS, global_control_stubs
from check_touch import JDK, ROOT, method

JAVA = ROOT / 'android/app/src/org/sims2/port'
PKG = 'org/sims2/port/'


def main():
    spec = json.loads((ROOT / 'android/port.json').read_text(encoding='utf-8'))
    legacy, castaway = spec['distributions']
    assert (legacy['id'], castaway['id']) == ('legacy', 'castaway')
    assert legacy['parts'][0]['folder'] == '{storage}/game'
    part, = castaway['parts']
    assert (part['id'], part['folder']) == ('game', '{storage}/castaway')
    assert part['marker'] == 'TSData/Res/Sound/Island.package' and part['marker'] in part['required']
    assert 'TSData/Res/Config/globalProps.xml' in part['required']
    options = {o['key']: o for o in spec['options']}
    assert options['game_language']['only'] == options['ts2_extender']['only'] == ['legacy']
    assert options['castaway_language']['only'] == ['castaway']
    assert options['neighborhood_backups']['only'] == ['legacy', 'castaway']
    assert 'only' not in options['adaptive_ui'] and 'only' not in options['screen_resolution']
    paths = {f['path'] for f in spec['folders']}
    assert '{storage}/userdata/Documents/EA Games/The Sims 2 Legacy/Downloads' in paths
    assert '{storage}/castaway-userdata/Documents/Electronic Arts/The Sims Castaway Stories/Downloads' in paths
    ns = '{http://schemas.android.com/apk/res/android}'
    manifest = ET.parse(ROOT / 'android/app/AndroidManifest.xml').getroot()
    activities = {node.get(ns + 'name'): node for node in manifest.findall('application/activity')}
    node = activities['.CastawayActivity']
    assert manifest.get('package') + node.get(ns + 'name') == castaway['activity']
    assert node.get(ns + 'process') == ':castaway' and activities['.GameActivity'].get(ns + 'process') is None

    activity = (JAVA / 'GameActivity.java').read_text(encoding='utf-8')
    assert activity.index('putExtra(Launch.EXTRA_DISTRIBUTION,distributionId())') < activity.index('Launch.attach(this)')
    assert 'offerMinimalGraphics(' not in activity and 'answerMinimalGraphics(' not in activity
    assert 'File settings=castaway?data:base;' in activity
    assert 'String qaExtender = !castaway && qa ?' in activity
    assert 'new NeighborhoodBackup(data, castaway)' in activity
    # Both editions' save/background/foreground contracts run in check_castaway_save.py.
    assert 'if(castaway)android.system.Os.setenv("PORT_OPTION_GAME_LANGUAGE",castawayLanguage' in activity
    assert 'NativeLibrary.load(this,GamePreferences.edition(castaway?GamePreferences.CASTAWAY:GamePreferences.LEGACY).library)' in activity
    preferences = (JAVA / "GamePreferences.java").read_text(encoding="utf-8")
    assert 'new Edition(id,"CastawayActivity","simscs","castaway"' in preferences

    activity_slice = '''package org.sims2.port;
import java.io.File;
import java.io.IOException;
import org.sims2.port.launcher.NeighborhoodBackup;
class GameActivity extends android.app.Activity {
    static class R {static class string {static final int engine_start_failed=1,image_mismatch=2,neighborhood_load_failed=3,castaway_engine_missing=4;}}
    static class Launch {
        String reason,edition; int exit,opened;
        void failed(String message){reason=message;}
        void engineStopped(){}
        void exiting(int code,String ignored){exit=code;}
        String distribution(){return edition;}
        static void openLauncher(GameActivity a,String edition){assert edition.equals(a.distributionId());a.launch.opened++;}
    }
    final Launch launch=new Launch(); File base=new File("Sims2");
    static class GameAlert { void onExit(Launch launch) {} } final GameAlert gameAlert=new GameAlert();
    NeighborhoodBackup neighborhoodSession;
    static class Intent {String getStringExtra(String extra){return "userdata-qa-test";}}
    Intent getIntent(){return new Intent();}
    String nativeNeighborhoodFailure(){return "N001";}
    String text(int id){return Integer.toString(id);}
''' + '\n'.join(method(activity, sig) for sig in ('    String distributionId(', '    private boolean isCastaway(',
                                                  '    static String userdataName(', '    static File profile(',
                                                  '    protected final void nativeExited(')) + '\n}'
    profiles_check = '''package org.sims2.port;
import java.io.File;
import org.sims2.port.launcher.Launch;
public class CastawayCheck {
    public static void main(String[] args) throws Exception{
        File base=new File("Sims2");
        assert GameActivity.profile(base,false,null).equals(new File(base,"userdata"));
        assert GameActivity.profile(base,true,null).equals(new File(base,"castaway-userdata"));
        assert GameActivity.profile(base,false,"userdata-qa-test").equals(new File(base,"userdata-qa-test"));
        assert GameActivity.profile(base,true,"userdata-qa-test").equals(new File(base,"castaway-userdata-qa-test"));
        for(boolean castaway:new boolean[]{false,true}) for(String bad:new String[]{"userdata","castaway-userdata-qa-test","userdata-qa-../test","userdata-qa-"}){
            try{GameActivity.profile(base,castaway,bad);throw new AssertionError(bad);}catch(IllegalArgumentException expected){}
        }
        for(GameActivity a:new GameActivity[]{new GameActivity(),new CastawayActivity()}){
            a.launch.edition=a.distributionId(); boolean castaway=a instanceof CastawayActivity;
            assert a.distributionId().equals(castaway?"castaway":"legacy");
            for(int code=65;code<=68;code++){
                a.nativeExited(code);assert a.launch.exit==code && a.launch.opened==code-64;
                assert a.launch.reason.equals(code==68?"3":castaway||code<67?"1":"2");
            }
            a.launch.reason=null;
            a.nativeExited(77);
            assert a.launch.exit==77 && a.launch.opened==(castaway?5:4);
            assert castaway?a.launch.reason.equals("4"):a.launch.reason==null;
        }
        assert NeighborhoodRecovery.records==2;
        for(GameActivity a:new GameActivity[]{new GameActivity(),new CastawayActivity()}){
            java.nio.file.Path profile=java.nio.file.Files.createTempDirectory("edition-clean-exit-");
            a.neighborhoodSession=new org.sims2.port.launcher.NeighborhoodBackup(profile.toFile(),a instanceof CastawayActivity);
            a.neighborhoodSession.beginSession();
            a.nativeExited(1);
            assert a.neighborhoodSession.holdReason(false)!=null;
            a.nativeExited(0);
            assert a.neighborhoodSession.holdReason(false)==null;
        }
        GamePreferences prefs=new GamePreferences(); TouchLayer.old="german";
        prefs.migrate(new CastawayActivity()); assert Launch.choices.get("option.game_language").equals("german");
        android.content.Context context=new android.content.Context();
        prefs.migrate(context); assert Launch.choices.get("option.game_language").equals("german");
        assert !Launch.choices.containsKey("option.castaway_language");
        assert prefs.failureActions(null,"castaway",null)!=null && NeighborhoodRecovery.actions==1;
        assert prefs.failureActions(null,"legacy",null)!=null && NeighborhoodRecovery.actions==2;
        android.os.Build.SUPPORTED_64_BIT_ABIS=new String[0];
        // Compare both titles on the same eligible device and shared launcher state.
        java.io.File flags=new java.io.File(context.getFilesDir(),"launcher");
        java.io.File asked=new java.io.File(flags,GamePreferences.MINIMAL_GRAPHICS_ASKED);
        java.io.File once=new java.io.File(flags,GamePreferences.MINIMAL_GRAPHICS_ONCE);
        assert prefs.startOffer(context,"unknown")==null;
        assert prefs.startOfferAnswer(context,"unknown",true);
        assert !asked.exists()&&!once.exists();
        for(String id:new String[]{"legacy","castaway","petstories","lifestories"}){
            assert prefs.startOffer(context,id)!=null;
            assert prefs.startOfferEtc2(context,id)!=null;
            assert prefs.offerEtc2(context,id,true,true,true,false,true);
        }
        assert prefs.startOfferAnswer(context,"castaway",true);
        assert asked.isFile()&&once.isFile();
        for(String id:new String[]{"legacy","castaway","petstories","lifestories"}){
            assert prefs.startOffer(context,id)==null&&prefs.startOfferEtc2(context,id)==null;
            assert !prefs.offerEtc2(context,id,true,true,true,false,true);
        }
        assert prefs.startOfferAnswer(context,"lifestories",false);
        assert asked.isFile()&&!once.exists();
        System.out.println("PASS Castaway profile names, title-specific exit/recovery, shared language adoption and one four-edition graphics/ETC2 offer acknowledgement");
    }
}'''
    extra_archive_cases = '''
  assets.version=new String(new char[64]).replace('\\0','d');
  assets.zip=archive("castaway/","","castaway/TSBin/","","castaway/TSBin/SimsCS.exe","exe",
                     "castaway/TSData/Res/Config/globalProps.xml","overlay","overlay/legacy.package","legacy",
                     "shaders/s2r_shaderlib.bin","shader");
  GameAssets.prepare(assets,files);
  for(String good:new String[]{"castaway/TSBin/SimsCS.exe","castaway/TSData/Res/Config/globalProps.xml",
                               "overlay/legacy.package","shaders/s2r_shaderlib.bin"})assert new File(root,good).isFile();
  assets.version=new String(new char[64]).replace('\\0','e');
  for(String bad:new String[]{"castaway/TSBin/other.exe","/castaway/TSBin/SimsCS.exe","castaway/TSData/../../escaped",
                              "castaway/TSData/../TSBin/other.exe","castaway/TSData/..\\\\TSBin\\\\other.exe"}){
    assets.zip=archive(bad,"bad");
    try{GameAssets.prepare(assets,files);throw new AssertionError(bad);}catch(IOException expected){}
    assert new File(root,GameAssets.CASTAWAY_EXE).isFile();
  }
  System.out.println("PASS Castaway executable/overlay paths coexist with Legacy and shaders; rejected unknown paths and traversal");
'''
    stubs = {name: text for name, text in STUBS.items() if not name.endswith('/PreferencesCheck.java')}
    stubs[PKG+'GalleryHygiene.java'] = 'package org.sims2.port; final class GalleryHygiene {static void runGameData(android.content.Context c,java.util.List<java.io.File> roots){}}'
    stubs.update({PKG + 'GameActivity.java': activity_slice, PKG + 'CastawayCheck.java': profiles_check,
                  'android/content/res/AssetManager.java': ASSET_MANAGER,
                  PKG + 'AssetsCheck.java': ASSETS_CHECK.replace('  System.out.println(', extra_archive_cases + '  System.out.println(', 1),
                  PKG + 'NeighborhoodRecovery.java': '''package org.sims2.port;
final class NeighborhoodRecovery {
    static int records,actions;
    static void clear(GameActivity a){}
    static void record(android.app.Activity a,java.io.File profile,String info){
        String name=profile.getName();
        assert (name.equals("userdata-qa-test")||name.equals("castaway-userdata-qa-test")) && info.equals("N001");records++;
    }
    static java.util.function.Consumer<android.app.AlertDialog> addAction(android.app.Activity a,android.app.AlertDialog.Builder d){
        actions++;return ignored->{};
    }
}'''})
    backup=(ROOT/'android/launcher/android/src/port/launcher/NeighborhoodBackup.java').read_text(encoding='utf-8')
    stubs[PKG+'launcher/NeighborhoodBackup.java']=backup.replace('package port.launcher;','package org.sims2.port.launcher;',1)
    stubs['android/util/Log.java']='package android.util; public class Log {public static int e(String t,String m){return 0;}public static int w(String t,String m,Throwable e){return 0;}}'
    stubs.update(global_control_stubs())
    with tempfile.TemporaryDirectory(prefix='s2-castaway-java-') as directory:
        out = Path(directory)
        for name, text in stubs.items():
            path = out / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding='utf-8')
        sources = [out / name for name in stubs] + [JAVA / name for name in ('GamePreferences.java', 'CastawayActivity.java', 'GameAssets.java')]
        subprocess.run([str(JDK / 'bin/javac.exe'), '--release', '8', '-encoding', 'UTF-8', '-d', str(out), *map(str, sources)], check=True)
        java = [str(JDK / 'bin/java.exe'), '-ea', f'-Djava.io.tmpdir={out}', '-cp', str(out)]
        subprocess.run(java + ['org.sims2.port.CastawayCheck'], check=True)
        files = out / 'files'
        files.mkdir()
        subprocess.run(java + ['org.sims2.port.AssetsCheck', str(files)], check=True)


if __name__ == '__main__':
    main()
