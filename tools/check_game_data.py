"""Run the actual shared startup validator on four editions, folders and mounted indices."""
import argparse
from pathlib import Path
import subprocess
import tempfile
import xml.etree.ElementTree as ET
import zipfile

from check_touch import JDK, ROOT, method


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--scratch', type=Path, default=ROOT/'build/check-game-data')
    ap.add_argument('--archives', type=Path, help='Read-only directory containing the four supplied ZIPs')
    args = ap.parse_args()
    args.scratch.mkdir(parents=True, exist_ok=True)
    source = (ROOT/'android/app/src/org/sims2/port/GamePreferences.java').read_text(encoding='utf-8')
    actual = ''.join(method(source, marker) for marker in (
        '    private static File installationChild(',
        '    static String[] requiredGameData(',
        '    static java.util.List<String> missingGameData(',
        '    private static void requireGameData(',
        '    static void verifyStartup(',
        '    @Override public java.util.List<String> missing(',
        '    @Override public void verifyInstallation(')).replace('@Override ', '')
    stored = (ROOT/'android/launcher/android/src/port/launcher/StoredArchive.java').read_text(encoding='utf-8')
    index_method = method(stored, '    static java.util.Map<String,Long> files(')
    activity = (ROOT/'android/app/src/org/sims2/port/GameActivity.java').read_text(encoding='utf-8')
    stories = (ROOT/'android/app/src/org/sims2/port/StoriesEngine.java').read_text(encoding='utf-8')
    assert activity.index('GamePreferences.verifyStartup(this, launch)') < activity.index('engineStarted = nativeStart(')
    assert stories.index('GamePreferences.verifyStartup(context, launch)') < stories.index('NativeLibrary.prepare(context, edition.library)')
    failure = method(activity, '    private void reportStartupFailure(')
    assert 'AlertDialog.Builder' in failure and '.setMessage(error)' in failure
    resources = list((ROOT/'android/app/res').glob('values*/strings.xml'))
    for path in resources:
        node = ET.parse(path).find(".//string[@name='game_data_incomplete']")
        assert node is not None and '%1$s' in node.text, path
    check = '''package org.sims2.port;
import java.io.*;import java.nio.file.*;import java.util.*;import java.nio.charset.StandardCharsets;
class Context {String getString(int id){return "Game data is incomplete or unreadable. Missing file(s):\\n%1$s\\n\\nImport the game data again in the launcher.";}}
class R {static class string {static int game_data_incomplete;}}
class Launch {String edition;File root;Map<String,Long> mounted;
 String distribution(){return edition;}File folder(String part){return root;}Map<String,Long> mountedGameFiles(String part){return mounted;}}
class GamePreferences {
 static final String LEGACY="legacy",CASTAWAY="castaway",PETSTORIES="petstories",LIFESTORIES="lifestories";
''' + actual + '''
 static void file(File root,String name,String text)throws Exception {
  File f=new File(root,name);f.getParentFile().mkdirs();Files.write(f.toPath(),text.getBytes(StandardCharsets.UTF_8));
 }
 static void complete(File root,String edition,boolean lower)throws Exception {
  for(String p:requiredGameData(edition))file(root,lower?p.toLowerCase(Locale.ROOT):p,"modded content accepted");
 }
 static void refuses(Launch launch,String path)throws Exception {
  try {verifyStartup(new Context(),launch);throw new AssertionError("accepted missing "+path);}
  catch(IOException expected){assert expected.getMessage().contains(path):expected;assert expected.getMessage().contains("Import the game data again"):expected;}
 }
 public static void main(String[] args)throws Exception {
  File base=new File(args[0]);GamePreferences prefs=new GamePreferences();
  for(String edition:new String[]{LEGACY,CASTAWAY,PETSTORIES,LIFESTORIES}){
   Launch launch=new Launch();launch.edition=edition;launch.root=new File(base,edition+"-complete");complete(launch.root,edition,false);
   verifyStartup(new Context(),launch);prefs.verifyInstallation(new Context(),edition,"game",launch.root);
   for(String path:requiredGameData(edition)){
    System.out.println("REQUIRED\\t"+edition+"\\t"+path);
    assert !path.contains("Locale/")&&!path.contains(".mxf")&&!path.contains("Movies/");
   }
   launch.root=new File(base,edition+"-incomplete");complete(launch.root,edition,false);
   for(String path:requiredGameData(edition)){
    File f=new File(launch.root,path),away=new File(f+".qa-away");Files.move(f.toPath(),away.toPath());
    assert prefs.missing(null,edition,"game",launch.root).equals(Collections.singletonList(path));
    refuses(launch,path);Files.move(away.toPath(),f.toPath());
    Files.write(f.toPath(),new byte[0]);refuses(launch,path);Files.write(f.toPath(),new byte[]{1});
    Files.delete(f.toPath());Files.createDirectory(f.toPath());refuses(launch,path);Files.delete(f.toPath());Files.write(f.toPath(),new byte[]{1});
   }
   String ui=(edition.equals(LEGACY)?"Base/":"")+"TSData/Res/UI";
   File dir=new File(launch.root,ui),away=new File(dir+".qa-away");Files.move(dir.toPath(),away.toPath());
   refuses(launch,ui+"/ui.package");Files.move(away.toPath(),dir.toPath());verifyStartup(new Context(),launch);
   dir=new File(launch.root,ui+"/Fonts");away=new File(dir+".qa-away");Files.move(dir.toPath(),away.toPath());
   refuses(launch,ui+"/Fonts/FontStyle.ini");Files.move(away.toPath(),dir.toPath());verifyStartup(new Context(),launch);
   launch.root=new File(base,edition+"-modded");complete(launch.root,edition,true);
   file(launch.root,"Downloads/custom.package","changed");file(launch.root,"TSData/Res/Locale/Japanese/UI/Fonts/replacement.mxf","font");
   verifyStartup(new Context(),launch);assert prefs.missing(null,edition,"engine",new File(base,"absent")).isEmpty();
   launch.root=new File(base,edition+"-virtual");launch.mounted=new HashMap<>();
   for(String p:requiredGameData(edition))launch.mounted.put(p.toLowerCase(Locale.ROOT),1L);
   verifyStartup(new Context(),launch);
   String p=requiredGameData(edition)[0];launch.mounted.remove(p.toLowerCase(Locale.ROOT));refuses(launch,p);
   // A compressed member is absent from the virtual map and needs a real sidecar.
   file(launch.root,p,"sidecar");verifyStartup(new Context(),launch);
   System.out.println("PASS "+edition+": complete, every missing/empty/directory input, missing UI folder, modded/other language, virtual files and sidecar");
  }
 }
}
class StoredArchive {
 static String key(String p){return p.toLowerCase(Locale.ROOT);}
''' + index_method + '''
 static void le(DataOutputStream out,long n,int bytes)throws Exception {for(int i=0;i<bytes;i++)out.write((int)(n>>>(8*i)));}
 public static void main(String[] args)throws Exception {
  File f=new File(args[0],"index.zmi");
  try(DataOutputStream out=new DataOutputStream(new FileOutputStream(f))){
   out.writeBytes("ZMI1");le(out,3,4);out.write(new byte[40]);
   String[] names={"TSDATA/Sys/default.ini","TSData/Res/UI/ui.package","empty"};
   for(int i=0;i<3;i++){le(out,0,8);le(out,i==2?0:1,8);le(out,0,4);le(out,i==1?1:0,4);le(out,0,8);
    byte[] name=names[i].getBytes(StandardCharsets.UTF_8);le(out,name.length,2);out.write(name);}
  }
  assert files(f).equals(Collections.singletonMap("tsdata/sys/default.ini",1L));
  try(RandomAccessFile out=new RandomAccessFile(f,"rw")){out.setLength(f.length()-1);}
  try{files(f);throw new AssertionError("truncated index accepted");}catch(IOException expected){}
  System.out.println("PASS actual mounted index reader: case, sidecar, empty member, truncated index");
 }
}'''
    with tempfile.TemporaryDirectory(dir=args.scratch, prefix='fixture-') as name:
        work = Path(name)
        src = work/'GamePreferences.java'
        src.write_text(check, encoding='utf-8')
        subprocess.run([str(JDK/'bin/javac.exe'), '--release', '8', '-d', str(work), str(src)], check=True)
        run = subprocess.run([str(JDK/'bin/java.exe'), '-ea', '-cp', str(work), 'org.sims2.port.GamePreferences', str(work/'data')],
                             check=True, capture_output=True, text=True, encoding='utf-8')
        print(run.stdout, end='')
        subprocess.run([str(JDK/'bin/java.exe'), '-ea', '-cp', str(work), 'org.sims2.port.StoredArchive', str(work)], check=True)
    if args.archives:
        editions = {}
        for path in args.archives.glob('*.zip'):
            edition = 'castaway' if '_cs_' in path.name else 'petstories' if '_ps_' in path.name else 'lifestories' if '_ls_' in path.name else 'legacy'
            with zipfile.ZipFile(path) as archive:
                # Central-directory metadata only; never extract or read game payloads.
                names = {i.filename.replace('\\', '/').lower(): i.file_size for i in archive.infolist()}
                editions[edition] = names
        assert set(editions) == {'legacy','castaway','petstories','lifestories'}, editions.keys()
        for line in run.stdout.splitlines():
            if not line.startswith('REQUIRED\t'):
                continue
            _, edition, relative = line.split('\t')
            prefix = {'legacy':'','castaway':'Castaway Stories/','petstories':'Pet Stories/','lifestories':'Life Stories/'}[edition]
            assert editions[edition].get((prefix+relative).lower(), 0) > 0, (edition,relative)
        print('PASS all required paths are nonempty members of their supplied archives (metadata only)')
    print(f'PASS both activity paths guard startup; failure dialog; {len(resources)} localized strings')


if __name__ == '__main__':
    main()
