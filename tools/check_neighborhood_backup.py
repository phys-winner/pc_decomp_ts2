"""Run backup persistence-boundary, byte-integrity, resume/outcome and clean-exit guard
regression on the JVM."""
from pathlib import Path
import argparse
from concurrent.futures import ThreadPoolExecutor
import subprocess
import tempfile

from check_touch import JDK, ROOT


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, default=ROOT / 'build/test/neighborhood-backup')
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    launcher = ROOT / "android/launcher/android"
    sources = [launcher / "src/port/launcher/NeighborhoodBackup.java"]
    checks = ("CheckNeighborhoodBackup", "CheckNeighborhoodSession", "CheckNeighborhoodResume",
              "CheckNeighborhoodOutcome", "CheckNeighborhoodSafety", "CheckNeighborhoodInventory",
              "CheckNeighborhoodDamage")
    sources += [launcher / f"test/port/launcher/{name}.java" for name in checks]
    with tempfile.TemporaryDirectory(prefix="sims2-neighborhood-backup-", dir=args.out) as directory:
        out = Path(directory)
        temp = out / 'tmp'
        temp.mkdir()
        java = [str(JDK / 'bin/java.exe'), '-Djava.io.tmpdir=' + str(temp.resolve()), '-ea', '-cp', str(out)]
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
        # Each JVM owns a distinct synthetic profile. Overlap the fault suites'
        # many fsyncs without spawning a worker per case.
        cases = [(name,) for name in checks] + [
            ("CheckNeighborhoodDamage", "resume"), ("CheckNeighborhoodDamage", "archive"),
            ("CheckNeighborhoodBackup", "--castaway", "profile"),
            ("CheckStoriesBackup", str(out / 'profiles'))]
        def run(case):
            subprocess.run([*java, "port.launcher." + case[0], *case[1:]], check=True)
        with ThreadPoolExecutor(max_workers=3) as pool:
            list(pool.map(run, cases))
        print("PASS shared backup/restore regression for Castaway profile paths")


if __name__ == "__main__":
    main()
