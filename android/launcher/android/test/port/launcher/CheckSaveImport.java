package port.launcher;
import java.io.*;
import java.nio.file.*;
import java.nio.charset.StandardCharsets;
import java.util.*;
import java.util.zip.*;

public class CheckSaveImport {
    static final String LEGACY = "Documents/EA Games/The Sims 2 Legacy/";
    static final String CS = "Documents/Electronic Arts/The Sims Castaway Stories/";
    static final String PS = "Documents/Electronic Arts/The Sims Pet Stories/";
    static final String LS = "Documents/Electronic Arts/The Sims Life Stories/";
    static byte[] bytes(String s) { return s.getBytes(StandardCharsets.UTF_8); }
    static void write(Path p, String value) throws Exception { Files.createDirectories(p.getParent()); Files.write(p, bytes(value)); }
    static void make(Path zip, String... items) throws Exception {
        try(ZipOutputStream out = new ZipOutputStream(Files.newOutputStream(zip))) {
            for(int i=0;i<items.length;i+=2) { out.putNextEntry(new ZipEntry(items[i])); out.write(bytes(items[i+1])); out.closeEntry(); }
        }
    }
    static Zip open(Path p) throws Exception { return new Zip(new FileInputStream(p.toFile()).getChannel()); }
    static SaveImport.Plan one(Zip z) throws Exception { List<SaveImport.Plan> p=SaveImport.find(z); assert p.size()==1:p.size(); return p.get(0); }
    static String read(Path p) throws Exception { return new String(Files.readAllBytes(p),StandardCharsets.UTF_8); }
    static void checkRoots(Path dir) throws Exception {
        String[] prefixes={"Sims2/userdata/", "userdata/", "", "The Sims 2 Legacy/"};
        for(int i=0;i<prefixes.length;i++) {
            String doc=i==3?"":LEGACY;
            Path file=dir.resolve("shape"+i+".zip");
            make(file,prefixes[i]+doc+"Neighborhoods/N001/family.package","family",
                 prefixes[i]+doc+"Downloads/mod.package","mod");
            try(Zip zip=open(file)) {
                SaveImport.Plan p=one(zip); assert p.edition.equals("legacy"); assert p.paths.size()==2:p.paths;
                assert p.documentsOnly==(i==3);
                Path parent=dir.resolve("shape"+i); Files.createDirectories(parent);
                File target=parent.resolve("userdata").toFile(), backup=parent.resolve("userdata.before-import-20261219-123456").toFile();
                write(target.toPath().resolve("registry.txt"),"old-registry");
                if(i==3) write(target.toPath().resolve("documents/ea games/other/setting.txt"), "other");
                SaveImport.apply(zip,p,target,backup,Long.MAX_VALUE,null);
                assert read(target.toPath().resolve(LEGACY+"Neighborhoods/N001/family.package")).equals("family");
                assert read(backup.toPath().resolve("registry.txt")).equals("old-registry");
                if(i==3) {
                    assert read(target.toPath().resolve("registry.txt")).equals("old-registry");
                    assert read(target.toPath().resolve("Documents/EA Games/other/setting.txt")).equals("other");
                }
            }
        }
        System.out.println("PASS four roots, old profile retained, documents-only merge");
    }
    static void checkPlanning(Path dir) throws Exception {
        Path zipfile=dir.resolve("multi.zip");
        make(zipfile,"Sims2/userdata/"+LEGACY+"Neighborhoods/N001/a.package","a",
             "Sims2/userdata/"+LEGACY+"Downloads/mod.package","m",
             "Sims2/userdata/"+LEGACY+"Downloads/crash-qa-example.package","player data",
             "Sims2/userdata/Backups/"+LEGACY+"Neighborhoods/N001/b.package","b",
             "Sims2/userdata/sims2.log","log", "Sims2/userdata/live.txt","live",
             "Sims2/userdata/shadercache/file.bin","shader", "Sims2/userdata/"+LEGACY+"Groups.cache","cache",
             "Sims2/userdata/registry.txt","reg",
             "Sims2/userdata-qa-test/"+LEGACY+"Neighborhoods/N001/qa.package","qa",
             "Sims2/castaway-userdata/"+CS+"Neighborhoods/N001/c.package","c",
             "Sims2/petstories-userdata/"+PS+"Neighborhoods/N001/p.package","p",
             "Sims2/lifestories-userdata/"+LS+"Neighborhoods/N001/l.package","l");
        try(Zip zip=open(zipfile)) {
            List<SaveImport.Plan> plans=SaveImport.find(zip); assert plans.size()==4:plans.size();
            SaveImport.Plan legacy=plans.get(0); assert legacy.entries.size()==4:legacy.paths;
            assert legacy.paths.contains("registry.txt");
            assert legacy.paths.contains(LEGACY+"Downloads/crash-qa-example.package");
        }
        Path candidates=dir.resolve("candidates.zip");
        make(candidates,"A/"+LEGACY+"Neighborhoods/N001/a.package","bad",
             "deep/Sims2/UsErDaTa/documents/ea games/the sims 2 legacy/nEiGhBoRhOoDs/N001/a.package","good");
        try(Zip zip=open(candidates)) { SaveImport.Plan p=one(zip); assert p.sourceRoot.equals("deep/Sims2/UsErDaTa"):p.sourceRoot;
            assert p.paths.get(0).equals(LEGACY+"Neighborhoods/N001/a.package"):p.paths; }
        Path ambiguous=dir.resolve("ambiguous.zip");
        make(ambiguous,"Sims2/"+LEGACY+"Neighborhoods/N001/family.package","family",
            "Sims2/game/Base/TSData/data.package","game", "Sims2/Base/TSData/a.package","game",
            "Sims2/castaway-userdata/registry.txt","other", "Sims2/registry.txt","wanted");
        try(Zip zip=open(ambiguous)) { SaveImport.Plan p=one(zip);
            assert p.paths.size()==2:p.paths; assert p.paths.contains("registry.txt"); }
        Path empty=dir.resolve("empty-neighborhoods.zip");
        make(empty,"userdata/"+LEGACY+"Neighborhoods/","", "userdata/registry.txt","settings");
        try(Zip zip=open(empty)) { assert SaveImport.find(zip).isEmpty(); }
        assert SaveImport.profile(new File("base"),"petstories","userdata-qa-hello").getName().equals("petstories-userdata-qa-hello");
        System.out.println("PASS four editions, exclusions, QA/backup ignored, case and canonical candidate");
    }
    static void checkSafety(Path dir) throws Exception {
        Path bad=dir.resolve("unsafe.zip"); make(bad,"../escape","x",LEGACY+"Neighborhoods/N001/a.package","family");
        try(Zip zip=open(bad)) { try { SaveImport.find(zip); throw new AssertionError("unsafe accepted"); } catch(Failure expected) { assert expected.code==Failure.UNSAFE; } }
        Path file=dir.resolve("crc.zip"); make(file,LEGACY+"Neighborhoods/N001/a.package","family");
        byte[] raw=Files.readAllBytes(file);
        for(int i=0;i+20<raw.length;i++) if(raw[i]=='P'&&raw[i+1]=='K'&&raw[i+2]==1&&raw[i+3]==2) { raw[i+16]^=1; break; }
        Files.write(file,raw);
        Path parent=dir.resolve("failure"); Files.createDirectories(parent);
        File target=parent.resolve("userdata").toFile(), backup=parent.resolve("userdata.before-import-20261219-123456").toFile();
        write(target.toPath().resolve("old"),"preserved");
        try(Zip zip=open(file)) { SaveImport.Plan p=one(zip);
            try { SaveImport.apply(zip,p,target,backup,0,null); throw new AssertionError("low space"); } catch(Failure x) { assert x.code==Failure.FULL; }
            try { SaveImport.apply(zip,p,target,backup,Long.MAX_VALUE,(name,n)->{throw new IOException("cancelled fixture");}); throw new AssertionError("cancel"); }
            catch(IOException x) { assert x.getMessage().equals("cancelled fixture"); }
            assert read(target.toPath().resolve("old")).equals("preserved") && !backup.exists();
            try { SaveImport.apply(zip,p,target,backup,Long.MAX_VALUE,null); throw new AssertionError("CRC"); } catch(Failure x) { assert x.code==Failure.CRC_MISMATCH; }
            try(java.util.stream.Stream<Path> left=Files.list(parent)) { assert left.noneMatch(q->q.getFileName().toString().contains(".import-stage-")):"unpublished copy left"; }
            assert read(target.toPath().resolve("old")).equals("preserved"); assert !backup.exists(); }
        Path stage=parent.resolve("userdata.import-stage-12345678-1234-1234-1234-123456789abc"); Files.createDirectory(stage);
        Properties props=new Properties(); props.setProperty("backup",backup.getName()); props.setProperty("stage",stage.getFileName().toString()); props.setProperty("had","true");
        try(FileOutputStream out=new FileOutputStream(parent.resolve("userdata.import-pending").toFile())) { props.store(out,null); }
        Files.move(target.toPath(),backup.toPath());
        assert SaveImport.recover(target); assert read(target.toPath().resolve("old")).equals("preserved"); assert Files.isDirectory(stage);
        // Killed after both renames: preserve both the newly published profile and old backup.
        Files.move(target.toPath(),backup.toPath()); write(stage.resolve("new"),"published"); Files.move(stage,target.toPath());
        try(FileOutputStream out=new FileOutputStream(parent.resolve("userdata.import-pending").toFile())) { props.store(out,null); }
        assert SaveImport.recover(target); assert read(target.toPath().resolve("new")).equals("published");
        assert read(backup.toPath().resolve("old")).equals("preserved");
        // A foreign writer recreated the live directory after the first rename: preserve all trees and receipt.
        Path conflict=dir.resolve("intervening-writer"); Files.createDirectories(conflict);
        File live=conflict.resolve("userdata").toFile(); write(live.toPath().resolve("foreign"),"foreign");
        Path conflictOld=conflict.resolve(backup.getName()), conflictStage=conflict.resolve(stage.getFileName());
        write(conflictOld.resolve("old"),"old"); Files.createDirectory(conflictStage);
        Path conflictReceipt=conflict.resolve("userdata.import-pending");
        try(FileOutputStream out=new FileOutputStream(conflictReceipt.toFile())) { props.store(out,null); }
        try { SaveImport.recover(live); throw new AssertionError("ambiguous publication"); }
        catch(IOException expected) { assert expected.getMessage().contains("Ambiguous"); }
        SaveImport.sweep(live); // a pending receipt keeps the staged copy
        assert read(live.toPath().resolve("foreign")).equals("foreign") && read(conflictOld.resolve("old")).equals("old");
        assert Files.isDirectory(conflictStage) && Files.exists(conflictReceipt);
        Path sweep=dir.resolve("sweep"), other=sweep.resolve("userdata-qa-x.import-stage-12345678-1234-1234-1234-123456789abc");
        File swept=sweep.resolve("userdata").toFile(); write(swept.toPath().resolve("save"),"mine"); write(other.resolve("a"),"other");
        Path killed=sweep.resolve("userdata.import-stage-12345678-1234-1234-1234-123456789abc"); write(killed.resolve("sub/a"),"partial");
        SaveImport.sweep(swept);
        assert !Files.exists(killed) && Files.exists(other.resolve("a")) && read(swept.toPath().resolve("save")).equals("mine");
        SaveImport.sweep(dir.resolve("absent/userdata").toFile());
        for (int variant=0; variant<2; variant++) {
            Path altered=dir.resolve("method-"+variant+".zip");
            make(altered,LEGACY+"Neighborhoods/N001/a.package","family");
            byte[] contents=Files.readAllBytes(altered);
            for(int i=0;i+20<contents.length;i++) if(contents[i]=='P'&&contents[i+1]=='K'&&contents[i+2]==1&&contents[i+3]==2) {
                if(variant==0) contents[i+8]|=1; else contents[i+10]=99; break;
            }
            Files.write(altered,contents);
            try(Zip zip=open(altered)) {
                try { SaveImport.find(zip); throw new AssertionError("unsupported archive"); }
                catch(Failure expected) { assert expected.code==(variant==0?Failure.ENCRYPTED:Failure.METHOD); }
            }
        }
        System.out.println("PASS unsafe path, encrypted and unsupported entries, low space, cancellation, CRC, killed swap recovery");
    }
    static void mixed(Path dir) throws Exception {
        Path path=dir.resolve("mixed.zip"); make(path,"Sims2/game/Base/TSData/a.package","x", "Sims2/game/EP9/TSData/Res/Config/globalProps.xml","x", "Sims2/userdata/"+LEGACY+"Neighborhoods/N001/a.package","save");
        Spec.Distribution d=new Spec.Distribution(); d.id="legacy"; Spec.Part p=new Spec.Part(); p.id="game"; p.marker="EP9/TSData/Res/Config/globalProps.xml"; p.required.add("Base/TSData/"); p.required.add("EP9/TSData/"); d.parts.add(p);
        Zip zip=open(path);
        List<Install.ArchivePart> game=Install.plan(zip,Collections.singletonList(d));
        assert game.size()==1 && game.get(0).paths.size()==2:game;
        assert SaveImport.find(zip).size()==1;
        Path target=dir.resolve("game-target");
        new Install.UnpackJob(null,zip,game,Collections.singletonList(target.toFile())).work();
        assert read(target.resolve("Base/TSData/a.package")).equals("x");
        assert read(target.resolve("EP9/TSData/Res/Config/globalProps.xml")).equals("x");
        assert !Files.exists(target.resolve("userdata"));
        System.out.println("PASS mixed game unpack exactly as before");
    }
    static void languages() {
        assert SaveImportTexts.WORDS.length == Texts.LANGUAGES.length;
        for (int i=0;i<Texts.LANGUAGES.length;i++) {
            Locale.setDefault(Locale.forLanguageTag(Texts.LANGUAGES[i])); Texts.reset();
            String[] words=SaveImportTexts.WORDS[i]; assert words.length==6;
            for(int j=0;j<words.length;j++) {
                assert !words[j].trim().isEmpty();
                assert Texts.t(null,Texts.SAVE_IMPORT+j).equals(words[j]):Texts.LANGUAGES[i];
                if(i!=0)assert !words[j].equals(SaveImportTexts.WORDS[0][j]):Texts.LANGUAGES[i];
            }
            String formatted=Texts.fmt(null,Texts.SAVE_IMPORT_CONFIRM,"Edition",7,"10 MB","DATE","BACKUP");
            assert formatted.contains("Edition")&&formatted.contains("7")&&formatted.contains("10 MB")&&formatted.contains("DATE")&&formatted.contains("BACKUP");
            assert Texts.fmt(null,Texts.SAVE_FAILED,"CAUSE").contains("CAUSE");
        }
        System.out.println("PASS all 21 localized save-import messages and format arguments");
    }
    public static void main(String[] args) throws Exception { Path dir=Paths.get(args[0]); Files.createDirectories(dir); checkRoots(dir); checkPlanning(dir); checkSafety(dir); mixed(dir); languages(); }
}
