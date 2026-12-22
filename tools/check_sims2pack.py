#!/usr/bin/env python3
"""Compile the production Sims2Pack installer and test fixtures plus available real packs."""
from pathlib import Path
import os
import shutil
import struct
import subprocess
import tempfile
import zlib

ROOT = Path(__file__).resolve().parents[1]
JAVA = Path(os.environ.get("JAVA_HOME", "")) / "bin" / "javac.exe"
if not JAVA.is_file():
    JAVA = Path(shutil.which("javac") or "javac")
JAVA_RUN = JAVA.with_name("java.exe")
if not JAVA_RUN.is_file():
    JAVA_RUN = Path(shutil.which("java") or "java")

HARNESS = r'''package org.sims2.port;
import java.io.*;
import java.util.Arrays;
public final class Sims2PackSelfTest {
  private static void copy(File source, File target) throws Exception {
    try (InputStream in = new FileInputStream(source); OutputStream out = new FileOutputStream(target)) {
      byte[] buffer = new byte[4096]; int count;
      while ((count = in.read(buffer)) > 0) out.write(buffer, 0, count);
    }
  }
  private static void requireBytes(File file, byte[] bytes) throws Exception {
    if (!file.isFile() || !Arrays.equals(read(file), bytes)) throw new AssertionError("missing/wrong payload: " + file);
  }
  private static byte[] read(File file) throws Exception {
    ByteArrayOutputStream out = new ByteArrayOutputStream();
    try (InputStream in = new FileInputStream(file)) { byte[] b = new byte[4096]; int n; while ((n=in.read(b))>0) out.write(b,0,n); }
    return out.toByteArray();
  }
  public static void main(String[] args) throws Exception {
    File root = new File(args[0]), fixtures = new File(args[1]);
    File profile = new File(root, "profile"); profile.mkdirs();
    File docs = new File(profile, "Documents/EA Games/The Sims 2 Legacy");
    File relative = new File(profile, "relative.Sims2Pack"), absolute = new File(profile, "absolute.Sims2Pack"), invalid = new File(profile, "invalid.Sims2Pack");
    copy(new File(fixtures, "relative.pack"), relative); copy(new File(fixtures, "absolute.pack"), absolute); copy(new File(fixtures, "invalid.pack"), invalid);
    Sims2PackInstaller.installPending(profile, new File(root, "sims2.log"));
    requireBytes(new File(docs, "LotCatalog/cx_" + String.format("%08x", new java.util.zip.CRC32() {{ update("DBPF lot".getBytes()); }}.getValue()) + ".package"), "DBPF lot".getBytes("UTF-8"));
    requireBytes(new File(docs, "Teleport/family.Sims2Tmp"), "DBPF family".getBytes("UTF-8"));
    requireBytes(new File(docs, "SavedSims/sim.package"), "DBPF sim".getBytes("UTF-8"));
    requireBytes(new File(docs, "Downloads/object.package"), "DBPF object".getBytes("UTF-8"));
    requireBytes(new File(docs, "SavedSims/character.package"), "DBPF character".getBytes("UTF-8"));
    if (!new File(relative.getPath()+".installed").isFile() || !new File(absolute.getPath()+".installed").isFile()) throw new AssertionError("sources not marked");
    if (!invalid.isFile() || new File(docs,"Downloads/invalid.package").exists()) throw new AssertionError("invalid DBPF accepted");
    for(String[] edition:new String[][]{{"castaway","The Sims Castaway Stories"},{"petstories","The Sims Pet Stories"},{"lifestories","The Sims Life Stories"}}){
      File target=new File(root,edition[0]+"-userdata-qa-content");target.mkdirs();
      Sims2PackInstaller.installFile(new File(fixtures,"relative.pack"),target,new File(root,"stories.log"));
      File folder=new File(target,"Documents/Electronic Arts/"+edition[1]);
      requireBytes(new File(folder,"Downloads/object.package"),"DBPF object".getBytes("UTF-8"));
      requireBytes(new File(folder,"SavedSims/sim.package"),"DBPF sim".getBytes("UTF-8"));
      if(new File(target,"Documents/EA Games").exists())throw new AssertionError("cross-edition profile write");
      Sims2PackInstaller.installFile(new File(fixtures,"stories-data.pack"),target,new File(root,"stories.log"));
      requireBytes(new File(root,edition[0]+"/TSData/Res/fixture.package"),"DBPF fixture".getBytes("UTF-8"));
      boolean refused=false;try{Sims2PackInstaller.installFile(new File(fixtures,"legacy-data.pack"),target,new File(root,"stories.log"));}catch(IOException expected){refused=true;}
      if(!refused)throw new AssertionError("Legacy GameData was accepted for Stories");
    }
    System.out.println("Sims2Pack synthetic real-header offsets, DBPF validation and routing passed");
    for (int i=2; i<args.length; i++) {
      File pack = new File(args[i]), realProfile = new File(root, "real-"+i); realProfile.mkdirs();
      java.util.List<String> paths = Sims2PackInstaller.installFile(pack, realProfile, new File(root,"real.log"));
      System.out.println("REAL " + pack + " -> " + paths);
    }
  }
}'''


def make_pack(entries, relative):
    offsets, cursor = [], 0
    for _, _, payload in entries:
        offsets.append(cursor)
        cursor += len(payload)
    def make_xml(base):
        rows = []
        for (name, kind, payload), offset in zip(entries, offsets):
            crc = zlib.crc32(payload) & 0xffffffff
            rows.append(f"<PackagedFile><Name>{name}</Name><Length>{len(payload)}</Length><Type>{kind}</Type><Identifiers><Crc>{crc:08x}</Crc><Guid>fixture</Guid></Identifiers><Offset>{base+offset}</Offset></PackagedFile>")
        return ("<?xml version='1.0'?><Sims2Package type='Fixture'>"+"".join(rows)+"</Sims2Package>").encode()
    base = 0
    for _ in range(8):
        xml = make_xml(base)
        next_base = 0 if relative else len(b"Sims2 Packager 1.0") + 4 + len(xml)
        if next_base == base: break
        base = next_base
    xml = make_xml(base)
    return b"Sims2 Packager 1.0" + struct.pack("<I",len(b"Sims2 Packager 1.0")+4+len(xml)) + xml + b"".join(p for _,_,p in entries)

manifest = (ROOT / "android/app/AndroidManifest.xml").read_text(encoding="utf-8")
activity = (ROOT / "android/app/src/org/sims2/port/Sims2PackOpenActivity.java").read_text(encoding="utf-8")
installer = (ROOT / "android/app/src/org/sims2/port/Sims2PackInstaller.java").read_text(encoding="utf-8")
for action in ("android.intent.action.VIEW", "android.intent.action.SEND"):
    if action not in manifest: raise AssertionError(f"missing manifest action: {action}")
for mime in ("application/octet-stream", "application/x-sims2pack", "application/vnd.sims2pack"):
    if mime not in manifest: raise AssertionError(f"missing Sims2Pack MIME type: {mime}")
if manifest.count("android:pathPattern=") < 24: raise AssertionError("missing extension pathPattern variants")
if '"Sims2 Packager"' not in activity or '"Sims2 Packager"' not in installer or '"Sims2Pack"' in installer:
    raise AssertionError("open activity and installer must recognize real Packager header")
print("Sims2Pack manifest VIEW/SEND filters and real header check passed")

real_packs = sorted((ROOT / "build/gen56/w53/mods2").rglob("*.Sims2Pack"))
with tempfile.TemporaryDirectory(prefix="sims2pack-test-") as temporary:
    temp = Path(temporary); fixtures = temp / "fixtures"; fixtures.mkdir()
    (fixtures / "relative.pack").write_bytes(make_pack([("lot.package","Lot",b"DBPF lot"),("family.package","Family",b"DBPF family"),("sim.package","Sim",b"DBPF sim"),("object.package","Object",b"DBPF object")], True))
    (fixtures / "stories-data.pack").write_bytes(make_pack([("TSData/Res/fixture.package","GameData",b"DBPF fixture")],True))
    (fixtures / "legacy-data.pack").write_bytes(make_pack([("Base/TSData/Res/fixture.package","GameData",b"DBPF fixture")],True))
    (fixtures / "absolute.pack").write_bytes(make_pack([("character.package","Character",b"DBPF character")], False))
    (fixtures / "invalid.pack").write_bytes(make_pack([("invalid.package","Object",b"not a DBPF package")], True))
    harness = temp / "Sims2PackSelfTest.java"; harness.write_text(HARNESS, encoding="utf-8")
    stubs = {
      "android/util/Log.java": "package android.util; public final class Log { public static int w(String a,String b,Throwable c){return 0;} public static int i(String a,String b){return 0;} }",
      "org/sims2/port/SessionLog.java": "package org.sims2.port; import java.io.File; final class SessionLog { static void append(File f,String s){} }",
    }
    for name, content in stubs.items():
        path=temp/name; path.parent.mkdir(parents=True,exist_ok=True); path.write_text(content,encoding="utf-8")
    classes=temp/"classes"; classes.mkdir()
    source=ROOT/"android/app/src/org/sims2/port/Sims2PackInstaller.java"
    subprocess.run([str(JAVA),"-encoding","UTF-8","-d",str(classes),str(source),str(harness),*[str(temp/n) for n in stubs]],check=True)
    subprocess.run([str(JAVA_RUN),"-cp",str(classes),"org.sims2.port.Sims2PackSelfTest",str(temp/"run"),str(fixtures),*[str(p) for p in real_packs]],check=True)
if not real_packs: print("No real packs present; real-pack integration skipped")
