"""Run the unchanged backup regression and the clean-exit guard regression on the JVM."""
from pathlib import Path
import subprocess
import tempfile

from check_touch import JDK, ROOT


def main():
    launcher = ROOT / "android/launcher/android"
    sources = [launcher / "src/port/launcher/NeighborhoodBackup.java"]
    checks = ("CheckNeighborhoodBackup", "CheckNeighborhoodSession", "CheckNeighborhoodResume")
    sources += [launcher / f"test/port/launcher/{name}.java" for name in checks]
    with tempfile.TemporaryDirectory(prefix="sims2-neighborhood-backup-") as directory:
        out = Path(directory)
        stories=out/'CheckStoriesBackup.java'
        stories.write_text('''package port.launcher;
import java.nio.file.*;
public class CheckStoriesBackup {
 public static void main(String[] args)throws Exception {
  for(String edition:new String[]{"petstories","lifestories"}){
   Path profile=Files.createDirectories(Paths.get(args[0],edition));
   String product=edition.equals("petstories")?"The Sims Pet Stories":"The Sims Life Stories";
   Path live=Files.createDirectories(profile.resolve("Documents/Electronic Arts/"+product+"/Neighborhoods"));
   Path save=Files.write(live.resolve("N001.package"),new byte[]{1});
   NeighborhoodBackup b=new NeighborhoodBackup(profile.toFile(),edition);
   assert b.holdReason(false)==null;b.recoverRestore();
   assert b.mirror(10000,new NeighborhoodBackup.Progress(),()->{})==NeighborhoodBackup.Status.COMPLETE;
   Path copy=profile.resolve("Backups/Neighborhoods/N001.package");assert Files.readAllBytes(copy)[0]==1;
   b.beginSession();Files.write(save,new byte[]{2,3});assert b.holdReason(false)!=null;
   assert Files.readAllBytes(copy)[0]==1; // An unclean startup must hold the previous generation.
   b.finishSession();assert b.holdReason(false)==null;
   assert b.mirror(10000,new NeighborhoodBackup.Progress(),()->{})==NeighborhoodBackup.Status.COMPLETE;
   assert Files.readAllBytes(copy)[0]==2&&b.generations().size()>=1;
  }
  System.out.println("PASS actual PS/LS generic backup roots, incremental generation, crash hold and clean rearm");
 }
}''',encoding='utf-8')
        subprocess.run([str(JDK / "bin/javac.exe"), "--release", "8", "-encoding", "UTF-8",
                        "-d", str(out), *map(str, sources),str(stories)], check=True)
        for name in checks:
            subprocess.run([str(JDK / "bin/java.exe"), "-ea", "-cp", str(out),
                            f"port.launcher.{name}"], check=True)
        subprocess.run([str(JDK / "bin/java.exe"), "-ea", "-cp", str(out),
                        "port.launcher.CheckNeighborhoodBackup", "--castaway", "profile"], check=True)
        print("PASS shared backup/restore regression for Castaway profile paths")
        subprocess.run([str(JDK/'bin/java.exe'),'-ea','-cp',str(out),'port.launcher.CheckStoriesBackup',str(out/'profiles')],check=True)


if __name__ == "__main__":
    main()
