"""Execute the real Java exit/refusal routing after a neighborhood load fails."""
from pathlib import Path
import subprocess
import tempfile

from check_touch import JDK, ROOT


def method(source, signature):
    start = source.index(signature)
    return source[start:source.index('\n    }', start) + 6]


def main():
    activity = (ROOT / 'android/app/src/org/sims2/port/GameActivity.java').read_text(encoding='utf-8')
    launcher = ROOT / 'android/launcher/android/src/port/launcher'
    launch = (launcher / 'Launch.java').read_text(encoding='utf-8')
    state = (launcher / 'State.java').read_text(encoding='utf-8')
    source = '''import java.util.Properties;import java.io.File;import java.io.IOException;
class android {static class util {static class Log {static int w(String tag,String message,Throwable failure){return 0;}}}}
public class ExitCheck {
static class NeighborhoodBackup {boolean hasLoadFailure(File files){return false;}void finishSession() throws IOException {}}
NeighborhoodBackup neighborhoodSession;File getFilesDir(){return new File("files");}
static class NeighborhoodRecovery {static void clear(Object c){}static int records;static void record(Object c,File f,String s){assert f.getName().equals("userdata-qa-check");assert s.equals("N001");++records;}}
static class R {static class string {static final int image_mismatch=1,engine_start_failed=2,neighborhood_load_failed=3,castaway_engine_missing=4;}}
static class State {
''' + method(state, '    static long getLong(Properties values, String key, long fallback)') + '''
}
static class Launch {
String reason;int exit=-1,opened;
void engineStopped(){} void failed(String r){reason=r;}void exiting(int c,String n){assert n==null;exit=c;}
String distribution(){return "legacy";}
static void openLauncher(ExitCheck a,String d){assert d.equals("legacy");++a.launch.opened;}
''' + method(launch, '    static String refusal(Properties launch, String build)') + '''
}
Launch launch=new Launch();String text(int id){return Integer.toString(id);}
    static class GameAlert { void onExit(Launch launch) {} } final GameAlert gameAlert=new GameAlert();
File base=new File("Sims2");static class Intent {String getStringExtra(String s){return "userdata-qa-check";}}
Intent getIntent(){return new Intent();}String userdataName(String s){return s;}String nativeNeighborhoodFailure(){return "N001";}
boolean isCastaway(){return false;}
''' + method(activity, '    protected final void nativeExited(int code)') + '''
public static void main(String[] args){
 for(int code:new int[]{0,64,65,66,67,68,69}){
  ExitCheck a=new ExitCheck();a.nativeExited(code);
  assert a.launch.exit==code;
  assert a.launch.opened==(code>=65&&code<=68?1:0);
  assert java.util.Objects.equals(a.launch.reason,code==67?"1":code==65||code==66?"2":code==68?"3":null);
 }
 assert NeighborhoodRecovery.records==1;
 Properties p=new Properties();p.setProperty("build","current");
 assert Launch.refusal(p,"current")==null;
 p.setProperty("failed","neighborhood data");p.setProperty("failedTime","90");
 assert Launch.refusal(p,"current").equals("neighborhood data");
 assert Launch.refusal(p,"old")==null;
 p.setProperty("reached","1");p.setProperty("reachedTime","100");
 assert Launch.refusal(p,"current")==null;
 for(String time:new String[]{"100","110"}){
  p.setProperty("failedTime",time);assert Launch.refusal(p,"current").equals("neighborhood data");
 }
 p.remove("reachedTime");assert Launch.refusal(p,"current")==null;
 p.setProperty("reachedTime","100");p.setProperty("failedTime","bad");
 assert Launch.refusal(p,"current")==null;
 p.setProperty("failedTime","110");p.remove("failed");assert Launch.refusal(p,"current")==null;
 System.out.println("PASS neighborhood failure: actual exit callback, post-frame refusal, stale/build/timestamp guards");
}}
'''
    with tempfile.TemporaryDirectory(prefix='sims2-neighborhood-load-') as directory:
        out = Path(directory)
        java = out / 'ExitCheck.java'
        java.write_text(source, encoding='utf-8')
        subprocess.run([str(JDK / 'bin/javac.exe'), '--release', '8', '-d', str(out), str(java)], check=True)
        subprocess.run([str(JDK / 'bin/java.exe'), '-ea', '-cp', str(out), 'ExitCheck'], check=True)


if __name__ == '__main__':
    main()
