"""The real Vulkan-report key must separate ABI/install paths without changing choices."""
import subprocess
import tempfile
from pathlib import Path
from build_game_apk import ROOT, JAVA_HOME


def main():
    source = (ROOT / 'android/launcher/android/src/port/launcher/Probe.java').read_text(encoding='utf-8')
    start = source.index('    private static String key(Context context, Spec spec, File turnip, File panvk)')
    opening = source.index('{', start)
    closing = source.index('\n    }', opening) + len('\n    }')
    method = source[start:closing]
    fixture = '''import java.io.File;
public class CheckProbeCache {
 static class Info {String nativeLibraryDir;}
 static class Context {Info info=new Info();Info getApplicationInfo(){return info;}}
 static class Build {static String FINGERPRINT="system-a";}
 static class Launch {static String value="app-a";static String build(Context c){return value;}}
 static class VulkanDriver {static String identity(File f){return f==null?"":f.getPath();}}
 static class Spec {String modes="requirements-a";boolean pan=true;}
 static Object panvkMode(Spec s){return s.pan?new Object():null;}
 static String requirements(String modes){return modes;}
 METHOD
 public static void main(String[] args){
  Context c=new Context();Spec s=new Spec();File t=new File("turnip-a"),p=new File("panvk-a");
  c.info.nativeLibraryDir="/data/app/test/lib/arm64";String arm64=key(c,s,t,p);
  assert arm64.equals(key(c,s,t,p));
  c.info.nativeLibraryDir="/data/app/test/lib/arm";assert !arm64.equals(key(c,s,t,p)):"cross-ABI cached report";
  c.info.nativeLibraryDir="/data/app/test/lib/arm64";
  assert !arm64.equals(key(c,s,new File("turnip-b"),p));
  assert !arm64.equals(key(c,s,t,new File("panvk-b")));
  s.modes="requirements-b";assert !arm64.equals(key(c,s,t,p));s.modes="requirements-a";
  Build.FINGERPRINT="system-b";assert !arm64.equals(key(c,s,t,p));Build.FINGERPRINT="system-a";
  Launch.value="app-b";assert !arm64.equals(key(c,s,t,p));Launch.value="app-a";
  c.info.nativeLibraryDir="/data/app/updated/lib/arm64";assert !arm64.equals(key(c,s,t,p));
  s.pan=false;assert key(c,s,t,p).equals(key(c,s,t,new File("unused-panvk")));
  System.out.println("PASS production Vulkan cache key separates native ABI/install, app/system, driver identity and requirements; unused driver ignored");
 }
}'''.replace(' METHOD', method)
    with tempfile.TemporaryDirectory(prefix='probe-cache-') as folder:
        out = Path(folder)
        path = out / 'CheckProbeCache.java'
        path.write_text(fixture, encoding='utf-8')
        subprocess.run([str(JAVA_HOME / 'bin/javac.exe'), '--release', '8', '-d', str(out), str(path)], check=True)
        subprocess.run([str(JAVA_HOME / 'bin/java.exe'), '-ea', '-cp', str(out), 'CheckProbeCache'], check=True)


if __name__ == '__main__':
    main()
