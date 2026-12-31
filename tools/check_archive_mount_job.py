"""Run LauncherActivity.MountJob with the real ZIP reader, staging, index and game checks."""
import argparse
import base64
import json
from pathlib import Path
import subprocess
import tempfile

from check_touch import JDK, ROOT, method


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--legacy', type=Path, help='Also mount this supplied stored Legacy ZIP read-only')
    args = parser.parse_args()
    launcher = ROOT/'android/launcher/android/src/port/launcher'
    activity = (launcher/'LauncherActivity.java').read_text(encoding='utf-8')
    install = (launcher/'Install.java').read_text(encoding='utf-8')
    prefs = (ROOT/'android/app/src/org/sims2/port/GamePreferences.java').read_text(encoding='utf-8')
    spec = json.loads((ROOT/'android/port.json').read_text(encoding='utf-8'))
    editions = spec['distributions'] + [s['distribution'] for s in spec['storiesEditions'].values()]
    parts = [(d['id'], p) for d in editions for p in d['parts'] if p.get('mount')]
    assert len(parts) == 4
    java = """package port.launcher;
import java.io.*;
import java.util.*;
import java.util.zip.*;
import java.nio.file.*;
class Context {String getString(int resource){return "Missing %s";}}
class R {static class string {static int game_data_incomplete;}}
class Texts {static int JOB_INDEX; static String t(Context c,int id){return "";}}
class Work {
 static void warn(String msg,Throwable t){throw new AssertionError(msg,t);}
 abstract static class Job {
  long total,done; String file;
  Job(String title,File target){}
  abstract void work() throws IOException;
  void check(){}
 }
}
class Failure extends IOException {
 static final int UNSAFE=1,ENCRYPTED=2,METHOD=3,NOT_FOUND=4,CORRUPT=5,CRC_MISMATCH=6,
                  SIZE_MISMATCH=7,NOT_ZIP=8,SPLIT=9;
 Failure(int code,String path){super(code+" "+path);}
}
class Spec {
 static class Distribution {String id; List<Part> parts;}
 static class Part {
  String id="game",marker; boolean fixed;
  List<String> required; List<Glob> needed=Collections.emptyList();
 }
}
class Install {
""" + install[install.index('    private static final String[] LEGACY_PACKS'):install.index('    private static boolean legacyPack')] + '\n'.join(
        method(install, '    '+s) for s in (
            'static String relative(', 'static boolean wanted(', 'private static boolean legacyPack(',
            'static boolean rootMarker(', 'static final class ArchivePart ',
            'static List<ArchivePart> plan(Zip zip, List', 'private static void inArchiveOrder(',
            'static List<ArchivePart> merge(', 'static String strip(', 'private static String root(',
            'static void delete(', 'static boolean isLink(')) + """
}
class GamePreferences {
 static final String LEGACY="legacy",CASTAWAY="castaway",PETSTORIES="petstories",LIFESTORIES="lifestories";
""" + '\n'.join(method(prefs, '    '+s).replace('@Override ', '') for s in (
        'private static File installationChild(', 'static String[] requiredGameData(',
        'static java.util.List<String> missingGameData(', 'private static void requireGameData(',
        '@Override public void verifyInstallation(', '@Override public void verifyMount(')
        if '    '+s in prefs) + """
}
class LauncherActivity extends Context {
 final GamePreferences hooks=new GamePreferences();
 File root;
 File getCacheDir(){return root;}
""" + method(activity, '    private final class MountJob ') + method(activity, '    private static void closeQuietly(Zip') + """
 void run(String[] args) throws Exception {
  root=new File(args[0]);root.mkdirs();
  Spec.Distribution d=new Spec.Distribution(); d.id=args[1];
  Spec.Part p=new Spec.Part(); d.parts=Collections.singletonList(p);
  p.marker=args[2]; p.required=Arrays.asList(args).subList(3,args.length);
  Set<String> paths=new LinkedHashSet<>(Arrays.asList(GamePreferences.requiredGameData(d.id)));
  paths.add(p.marker);paths.addAll(p.required);
  File archive=new File(root,"game.zip"), index=new File(root,"game.zmi"), side=new File(root,"side");
  String encoded=System.getProperty("legacy");
  String supplied=encoded==null?null:new String(Base64.getDecoder().decode(encoded),"UTF-8");
  if(supplied!=null)for(boolean descriptor:new boolean[]{false,true}){
   try(RandomAccessFile source=new RandomAccessFile(supplied,"r")){
    Zip zip=new Zip(descriptor?new FileInputStream(source.getFD()).getChannel():source.getChannel());
    Install.ArchivePart part=Install.plan(zip,Collections.singletonList(d)).get(0);
    if(part.compressed!=0)throw new IOException("Expected a stored archive");
    boolean[] recorded={false};
    new MountJob(zip,part,index,side,()->recorded[0]=true).work();
    assert recorded[0];
    GamePreferences.requireGameData(this,d.id,side,StoredArchive.files(index));
    System.out.println("PASS supplied Legacy, descriptor="+descriptor+" entries="+part.entries.size());
   }
  }
  for(boolean descriptor:new boolean[]{false,true})for(int mode=0;mode<3;mode++)for(int bad=0;bad<3;bad++){
   try(ZipOutputStream out=new ZipOutputStream(new FileOutputStream(archive))){
    int i=0;
    for(String name:paths){
     if(name.endsWith("/"))continue;
     boolean ui=name.endsWith("/UI/ui.package");
     if(ui && bad==1)continue;
     ZipEntry e=new ZipEntry("Wrapper/"+name.toUpperCase(Locale.ROOT));
     byte[] data=ui && bad==2?new byte[0]:new byte[]{42};
     if(mode==0 || mode==2 && ++i%2==0){
      CRC32 crc=new CRC32();crc.update(data);
      e.setMethod(ZipEntry.STORED);e.setSize(data.length);e.setCrc(crc.getValue());
     }
     out.putNextEntry(e);out.write(data);out.closeEntry();
    }
   }
   byte[] previous=bad==0?null:Files.readAllBytes(index.toPath());
   boolean[] recorded={false};
   try(RandomAccessFile source=new RandomAccessFile(archive,"r")){
    Zip zip=new Zip(descriptor?new FileInputStream(source.getFD()).getChannel():source.getChannel());
    Install.ArchivePart part=Install.plan(zip,Collections.singletonList(d)).get(0);
    try {
     new MountJob(zip,part,index,side,()->recorded[0]=true).work();
     assert bad==0;
    } catch(IOException ex){
     if(bad==0 || !ex.getMessage().contains("/UI/ui.package"))throw ex;
     assert Arrays.equals(previous,Files.readAllBytes(index.toPath()));
    }
   }
   assert recorded[0]==(bad==0);
   GamePreferences.requireGameData(this,d.id,side,StoredArchive.files(index));
  }
  System.out.println("PASS "+d.id+" MountJob file/descriptor, stored/deflated/mixed, complete/missing/empty and rollback");
 }
 public static void main(String[] args)throws Exception {new LauncherActivity().run(args);}
}
"""
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        src = folder/'LauncherActivity.java'
        src.write_text(java, encoding='utf-8')
        files = [launcher/(name+'.java') for name in ('Zip', 'Deflate64', 'StoredArchive', 'Glob', 'MountTransaction')]
        subprocess.run([JDK/'bin/javac.exe', '--release', '8', '-encoding', 'UTF-8', '-d', folder, src, *files], check=True)
        for edition, part in parts:
            extra = []
            if args.legacy and edition == 'legacy':
                # Windows Java can lose non-ANSI path components in command line arguments.
                extra = ['-Dlegacy='+base64.b64encode(str(args.legacy).encode()).decode()]
            subprocess.run([JDK/'bin/java.exe', '-ea', *extra, '-cp', folder, 'port.launcher.LauncherActivity',
                            folder/edition, edition, part['marker'], *part['required']], check=True)


if __name__ == '__main__':
    main()
