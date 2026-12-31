"""Exercise the launcher's actual edition data validator on incomplete Legacy UI."""
from pathlib import Path
import argparse, subprocess, tempfile
from check_touch import JDK, ROOT, method

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--scratch', type=Path, default=ROOT/'build/check-legacy-ui')
    args = ap.parse_args(); args.scratch.mkdir(parents=True, exist_ok=True)
    src = (ROOT/'android/app/src/org/sims2/port/GamePreferences.java').read_text(encoding='utf-8')
    actual = method(src, '    private static File installationChild(')
    actual += method(src, '    static String[] requiredGameData(')
    actual += method(src, '    static java.util.List<String> missingGameData(')
    actual += method(src, '    private static void requireGameData(')
    actual += method(src, '    @Override public java.util.List<String> missing(').replace('@Override ', '')
    actual += method(src, '    @Override public void verifyInstallation(').replace('@Override ', '')
    check = '''import java.io.*;import java.nio.file.*;import java.util.Locale;class LegacyUiCheck {
 static final String LEGACY="legacy",CASTAWAY="castaway",PETSTORIES="petstories",LIFESTORIES="lifestories";
 static class Context {String getString(int n){return "Import the game data again: %1$s";}}
 static class R {static class string {static int game_data_incomplete;}}
''' + actual + '''
 static void file(File root,String path)throws Exception {File f=new File(root,path);f.getParentFile().mkdirs();Files.write(f.toPath(),new byte[]{1});}
 public static void main(String[] a)throws Exception {
  File root=new File(a[0]);LegacyUiCheck c=new LegacyUiCheck();
  file(root,"base/tsdata/res/config/globalprops.xml");file(root,"EP9/TSData/Res/Config/globalProps.xml");
  java.util.List<String> missing=c.missing(null,"legacy","game",root);
  assert missing.size()==6:missing;
  try {c.verifyInstallation(new Context(),"legacy","game",root);throw new AssertionError("incomplete install accepted");}catch(IOException expected){assert expected.getMessage().contains("UI/ui.package");}
  for(String p:missing)file(root,p);
  c.verifyInstallation(new Context(),"legacy","game",root);
  File font=new File(root,"Base/TSData/Res/UI/Fonts/FontStyle.ini");font.getParentFile().mkdirs();Files.write(font.toPath(),new byte[0]);
  assert c.missing(null,"legacy","game",root).equals(java.util.Collections.singletonList("Base/TSData/Res/UI/Fonts/FontStyle.ini"));
  assert c.missing(null,"legacy","engine",root).isEmpty();
  System.out.println("PASS sparse Legacy rejected, required UI accepted case-insensitively, empty shared FontStyle rejected; language-specific font names optional, non-game parts unaffected");
 }
}'''
    with tempfile.TemporaryDirectory(dir=args.scratch, prefix='fixture-') as name:
        work=Path(name); source=work/'LegacyUiCheck.java'; source.write_text(check, encoding='utf-8')
        subprocess.run([str(JDK/'bin/javac.exe'), '--release','8','-d',str(work),str(source)], check=True)
        subprocess.run([str(JDK/'bin/java.exe'),'-ea','-cp',str(work),'LegacyUiCheck',str(work/'data')],check=True)

if __name__=='__main__': main()
