"""Offline Stories packaging, profile, import, recovery and resource isolation checks."""
import argparse
import copy
import json
from pathlib import Path
import subprocess
import tempfile

import check_castaway_java
import check_game_assets
import check_game_preferences
import check_gallery_hygiene
import check_neighborhood_recovery
from check_touch import JDK, ROOT, method
import stories_editions


def packaging():
    import stories_edition_checks
    stories_edition_checks.packaging()


def profiles():
    # The existing preference fixture predates GalleryHygiene. Add its missing Android boundary.
    check_game_preferences.STUBS["org/sims2/port/GalleryHygiene.java"] = """package org.sims2.port;
final class GalleryHygiene {static void runGameData(android.content.Context c,java.util.List<java.io.File> f){}}"""
    test = check_game_preferences.STUBS["org/sims2/port/PreferencesCheck.java"]
    extra = """
 for(String id:new String[]{"petstories","lifestories"}){
  GamePreferences.Edition edition=GamePreferences.edition(id);
  java.io.File base=new java.io.File("Sims2");
  assert edition.profile(base,null).getName().equals(id+"-userdata");
  assert edition.profile(base,"userdata-qa-check").getName().equals(id+"-userdata-qa-check");
  assert edition.documents().equals("Documents/Electronic Arts/"+(id.equals("petstories")?"The Sims Pet Stories":"The Sims Life Stories"));
  assert prefs.logFile(c,id).replace(java.io.File.separatorChar,'/').endsWith(id+"-userdata/sims2.log");
  java.io.File identity=new java.io.File(c.getFilesDir(),"identity-"+id);
  String logo="TSData/Res/Movies/"+(id.equals("petstories")?"Sims_Pet_Stories_logo_whtie.movie":"LifeStoriesLogo.movie");
  String[] markers={logo,"TSData/Res/Config/globalProps.xml","TSData/Res/Objects/objects.package"};
  for(String path:markers){java.io.File marker=new java.io.File(identity,path);marker.getParentFile().mkdirs();java.nio.file.Files.write(marker.toPath(),new byte[]{1});}
  assert prefs.missing(c,id,"game",identity).isEmpty();
  for(String path:markers){java.io.File marker=new java.io.File(identity,path);java.nio.file.Files.write(marker.toPath(),new byte[0]);
   assert prefs.missing(c,id,"game",identity).contains(path);
   try{prefs.verifyInstallation(c,id,"game",identity);throw new AssertionError(path);}catch(java.io.IOException expected){}
   java.nio.file.Files.write(marker.toPath(),new byte[]{1});
  }
  assert prefs.failureActions(new android.app.Activity(),id,new android.app.AlertDialog.Builder())==null;

  for(String bad:new String[]{"../userdata","userdata","userdata-qa-","castaway-userdata-qa-test"}){
   try{edition.profile(base,bad);throw new AssertionError(bad);}catch(IllegalArgumentException expected){}
  }
 }
 """
    check_game_preferences.STUBS["org/sims2/port/PreferencesCheck.java"] = test.replace(" assert !GamePreferences.uiSwipeControls();", extra + " assert !GamePreferences.uiSwipeControls();", 1)
    # Anchor independent of the historical preference defaults.
    if extra not in check_game_preferences.STUBS["org/sims2/port/PreferencesCheck.java"]:
        check_game_preferences.STUBS["org/sims2/port/PreferencesCheck.java"] = test.replace("GamePreferences.initControls(c);", "GamePreferences.initControls(c);" + extra, 1)
    check_game_preferences.STUBS["org/sims2/port/PreferencesCheck.java"] = check_game_preferences.STUBS["org/sims2/port/PreferencesCheck.java"].replace("public static void main(String[] args){", "public static void main(String[] args)throws Exception{")
    check_game_preferences.main()
    check_castaway_java.main()
    print("PASS actual edition descriptor profile isolation and unchanged Legacy/CS contracts")


def resources():
    extra = """
  assets.version=new String(new char[64]).replace('\\0','f');
  assets.zip=archive("petstories/TSBin/SimsPS.exe","ps","lifestories/TSBin/SimsLS.exe","ls",
   "lifestories/TSBin/ijl15.dll","ijl","petstories/TSData/Res/Config/globalProps.xml","config");
  GameAssets.prepare(assets,files);
  for(String good:new String[]{"petstories/TSBin/SimsPS.exe","lifestories/TSBin/SimsLS.exe","lifestories/TSBin/ijl15.dll"})assert new File(root,good).isFile();
  assets.version=new String(new char[64]).replace('\\0','e');
  for(String bad:new String[]{"petstories/TSBin/ijl15.dll","lifestories/TSBin/unknown.dll","petstories/../../escape","lifestories/TSData/../TSBin/unknown.dll"}){
   assets.zip=archive(bad,"bad");try{GameAssets.prepare(assets,files);throw new AssertionError(bad);}catch(IOException expected){}
  }
 """
    original = check_game_assets.CHECK
    check_game_assets.CHECK = original.replace('  System.out.println(', extra + '  System.out.println(', 1)
    check_game_assets.main()
    check_game_assets.CHECK = original
    print("PASS actual Stories runtime image allowlist and traversal/unknown-DLL rejection")


def recovery():
    extra = """
 for(String id:new String[]{"petstories","lifestories"}){
  File storyState=new File(work,id+"-state");storyState.mkdirs();
  File storyProfile=new File(base,id+"-userdata-qa-test");
  String product=id.equals("petstories")?"The Sims Pet Stories":"The Sims Life Stories";
  File storyData=new File(storyProfile,"Documents/Electronic Arts/"+product+"/Neighborhoods/N001/N001_Neighborhood.package");
  write(storyData,id);NeighborhoodRecovery.save(storyState,base,storyProfile,"N001");
  NeighborhoodRecovery.Entry storyEntry=NeighborhoodRecovery.load(storyState,base);assert storyEntry.file.equals(storyData);
  File dest=NeighborhoodRecovery.destination(storyEntry,false);NeighborhoodRecovery.move(storyState,base,storyEntry,false,dest);
  assert read(dest).equals(id)&&read(other).equals("other town")&&read(sentinel).equals("player save");
 }
 """
    check_neighborhood_recovery.CHECK = check_neighborhood_recovery.CHECK.replace(' System.out.println("PASS actual recovery:', extra + ' System.out.println("PASS actual recovery:', 1)
    preferences = (ROOT / 'android/app/src/org/sims2/port/GamePreferences.java').read_text(encoding='utf-8')
    action = method(preferences, '    @Override public java.util.function.Consumer<android.app.AlertDialog> failureActions(').replace('@Override ', '')
    check_neighborhood_recovery.STUBS['org/sims2/port/GamePreferences.java'] = 'package org.sims2.port;class GamePreferences {static final String LEGACY="legacy",CASTAWAY="castaway";' + action + '}'
    check_neighborhood_recovery.CHECK = check_neighborhood_recovery.CHECK.replace(' System.out.println("PASS actual recovery:', '''
 NeighborhoodRecovery.save(state,base,profile,"N001");NeighborhoodRecovery.Entry beforeStories=NeighborhoodRecovery.load(state,base);
 for(String edition:new String[]{"petstories","lifestories"}){
  assert new GamePreferences().failureActions(activity,edition,new AlertDialog.Builder(activity,0))==null;
  assert NeighborhoodRecovery.load(state,base).token.equals(beforeStories.token);
 }
''' + ' System.out.println("PASS actual recovery:', 1)
    check_neighborhood_recovery.main()
    print("PASS actual Stories recovery file moves stay within their selected profile")


def imports():
    extra = """
  for(String id:Arrays.asList("petstories","lifestories")){
   String movie=id.equals("petstories")?"Sims_Pet_Stories_logo_whtie.movie":"LifeStoriesLogo.movie";
   String config="TSData/Res/Config/globalProps.xml",objects="TSData/Res/Objects/objects.package",logo="TSData/Res/Movies/"+movie;
   Spec.Part story=part("game",logo,logo,config,objects);
   File selected=dir(cases,id+"/nested/TSData");file(selected,config);file(selected,objects);
   require(!Install.present(story,selected),"wrong Stories edition accepted");file(selected,logo);
   require(Install.present(story,selected),"nested selected TSData root rejected");
   for(String emptyName:Arrays.asList(logo,config,objects)){
    File invalid=new File(cases,id+"-zero-"+emptyName.substring(emptyName.lastIndexOf('/')+1)+".zip");
    try(ZipOutputStream output=new ZipOutputStream(new FileOutputStream(invalid))){
     for(String path:Arrays.asList(logo,config,objects)){
      output.putNextEntry(new ZipEntry(path));if(!path.equals(emptyName))output.write(new byte[]{1,2});output.closeEntry();
     }
    }
    Spec.Distribution invalidDistribution=new Spec.Distribution();invalidDistribution.id=id;invalidDistribution.parts.add(story);
    try(java.nio.channels.FileChannel channel=new FileInputStream(invalid).getChannel()){
     require(Install.plan(new Zip(channel),Collections.singletonList(invalidDistribution)).isEmpty(),"zero-byte Stories ZIP marker accepted: "+emptyName);
    }
   }

   mark(id,selected);marker(new File(selected,"TSData"));
   require(!new File(selected,".nomedia").exists(),"selected root itself marked");
   File personal=dir(selected,"Backups/TSData");mark(id,selected);
   require(!new File(personal,".nomedia").exists(),"backup traversed");
   File archiveFile=new File(cases,id+".zip");
   try(ZipOutputStream zip=new ZipOutputStream(new FileOutputStream(archiveFile))){
    for(String name:Arrays.asList(logo,config,objects)){
     zip.putNextEntry(new ZipEntry("nested/"+name));zip.write(new byte[]{1,2});zip.closeEntry();
    }
   }
   Spec.Distribution distribution=new Spec.Distribution();distribution.id=id;distribution.parts.add(story);
   require(Install.discover(distribution,new File(selected,"TSData")).get(0).folder.getCanonicalFile().equals(selected.getCanonicalFile()),"selected TSData did not resolve to install root");
   try(java.nio.channels.FileChannel channel=new FileInputStream(archiveFile).getChannel()){
    Zip zip=new Zip(channel);
    java.util.List<Install.ArchivePart> plans=Install.plan(zip,Collections.singletonList(distribution));
    File extracted=new File(cases,id+"-extracted");
    new Install.UnpackJob(null,zip,plans,Collections.singletonList(extracted)).work();
    require(Install.present(story,extracted),"Stories ZIP markers missing");mark(id,extracted);marker(new File(extracted,"TSData"));
   }
  }
 """
    check_gallery_hygiene.LAUNCHER_FIXTURE = check_gallery_hygiene.LAUNCHER_FIXTURE.replace('  System.out.println("PASS actual launcher', extra + '  System.out.println("PASS actual launcher', 1)
    check_gallery_hygiene.launcher_fixture()
    print("PASS actual Stories folder/ZIP imports and bounded gallery marker ownership")


def backups():
    source = ROOT / "android/launcher/android/src/port/launcher/NeighborhoodBackup.java"
    test = """package port.launcher;
import java.io.*;import java.nio.file.*;
public class StoriesBackupCheck {public static void main(String[] args)throws Exception{
 for(String edition:new String[]{"petstories","lifestories"}){
  File profile=new File(args[0],edition+"-userdata");
  String product=edition.equals("petstories")?"The Sims Pet Stories":"The Sims Life Stories";
  Path folder=profile.toPath().resolve("Documents/Electronic Arts/"+product+"/Neighborhoods/N001");
  Files.createDirectories(folder);Files.write(folder.resolve("N001_Neighborhood.package"),edition.getBytes("UTF-8"));
  NeighborhoodBackup backup=new NeighborhoodBackup(profile,edition);
  assert backup.mirror(10000,new NeighborhoodBackup.Progress(),()->{})==NeighborhoodBackup.Status.COMPLETE;
  assert new File(profile,"Backups/Neighborhoods/N001/N001_Neighborhood.package").isFile();
 }
 System.out.println("PASS actual Stories neighborhood backup paths");
}}"""
    with tempfile.TemporaryDirectory(prefix="stories-backup-") as temporary:
        folder = Path(temporary)
        java = folder / "StoriesBackupCheck.java"
        java.write_text(test, encoding="utf-8")
        subprocess.run([str(JDK / "bin/javac.exe"), "--release", "8", "-d", str(folder), str(source), str(java)], check=True)
        subprocess.run([str(JDK / "bin/java.exe"), "-ea", "-cp", str(folder), "port.launcher.StoriesBackupCheck", str(folder / "profiles")], check=True)


def activity():
    import stories_edition_checks
    stories_edition_checks.ownership()
    stories_edition_checks.activity()


def main():
    packaging()
    profiles()
    resources()
    recovery()
    imports()
    backups()
    activity()


if __name__ == "__main__":
    main()
