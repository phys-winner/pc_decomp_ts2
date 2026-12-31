package org.sims2.port.launcher;

import android.content.Context;
import android.os.Environment;
import java.io.File;
import java.io.IOException;
import java.io.FileOutputStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardCopyOption;
import java.util.Properties;

/** Explicit typed choices only; absent INI fields never publish mod defaults. */
public final class OriginalTasteCompat {
    private OriginalTasteCompat() {}
    private static String numericChoice(String text,String wantedSection,String wantedKey,boolean integer) {
        String section="", selected=null;boolean first=true;
        for(String source:text.split("\\n",-1)) {
            String line=first&&source.startsWith("\uFEFF")?source.substring(1):source;first=false;
            if(source.getBytes(java.nio.charset.StandardCharsets.UTF_8).length>=1023)continue;
            int semi=line.indexOf(';'),hash=line.indexOf('#'),comment=semi<0?hash:hash<0?semi:Math.min(semi,hash);
            if(comment>=0)line=line.substring(0,comment);line=line.trim();
            if(line.startsWith("[")){section=line.endsWith("]")?line.substring(1,line.length()-1).trim():"";continue;}
            int eq=line.indexOf('=');
            if(eq<0||!wantedSection.equalsIgnoreCase(section)||!wantedKey.equalsIgnoreCase(line.substring(0,eq).trim()))continue;
            String value=line.substring(eq+1).trim();
            // strtod accepts decimal/scientific and hexadecimal forms; reject Java-only suffixes.
            if(!value.matches("[+-]?(?:[0-9]+(?:\\.[0-9]*)?|\\.[0-9]+)(?:[eE][+-]?[0-9]+)?")
                    &&!value.matches("[+-]?0[xX](?:[0-9a-fA-F]+(?:\\.[0-9a-fA-F]*)?|\\.[0-9a-fA-F]+)(?:[pP][+-]?[0-9]+)?"))continue;
            try {String parsed=value;
                if(value.toLowerCase(java.util.Locale.ROOT).contains("0x")&&value.indexOf('p')<0&&value.indexOf('P')<0)parsed+="p0";
                double number=Double.parseDouble(parsed);
                String mantissa=value.toLowerCase(java.util.Locale.ROOT);
                boolean hex=mantissa.contains("0x");int exponent=mantissa.indexOf(hex?'p':'e');
                if(exponent>=0)mantissa=mantissa.substring(0,exponent);
                // Native strtod reports range errors for underflow. Never turn a rejected old value into zero.
                if(number==0&&!mantissa.replaceAll("[+\\-0.x]","").isEmpty()
                        ||number!=0&&Math.abs(number)<Double.MIN_NORMAL)continue;
                if(Double.isFinite(number)&&number>=(integer?0:-16)&&number<=(integer?3:16)&&(!integer||number==Math.rint(number)))
                    selected=integer?Integer.toString((int)number):Double.toString(number);
            }catch(NumberFormatException ignored){}
        }
        return selected;
    }
    /** A malformed assignment still owns its field. Only a genuinely
     * removed assignment clears the previous override on editor save. */
    private static boolean present(String text,String section,String field){
        boolean inside=false;
        for(String source:text.replaceFirst("^\\uFEFF","").split("\\n",-1)){
            String line=source.split("[;#]",2)[0].trim();
            if(line.startsWith("[")){
                String header=line.substring(1,line.endsWith("]")?line.length()-1:line.length()).trim();
                inside=section.equalsIgnoreCase(header)||header.regionMatches(true,0,section+" ",0,section.length()+1);
            }else if(inside&&field.equalsIgnoreCase(line.split("=",2)[0].trim()))return true;
        }
        return false;
    }
    private static final String[][] FIELDS={
        {"intro.global","General","SkipIntro"},
        {"option.verbose_logging","General","Console"},
        {"option.single_core","Advanced","SingleCore"},
        {"mod.ts2extender.camera.enabled","Sims 3 Camera","Enabled"},
        {"mod.ts2extender.camera.x","Sims 3 Camera","XSensitivity","real"},
        {"mod.ts2extender.camera.y","Sims 3 Camera","YSensitivity","real"},
        {"mod.ts2extender.shadow_quality","Enhancements","ShadowQuality","integer"},
        {"mod.ts2extender.imposter_quality","Enhancements","ImposterQuality","integer"},
        {"mod.ts2extender.ocean_reflections","Legacy","OceanReflections"}
    };
    private static String choice(String text,String[] field){
        return field.length==3?LegacyIntro.booleanChoice(text,field[1],field[2],null)
                :numericChoice(text,field[1],field[2],"integer".equals(field[3]));
    }
    private static boolean apply(Properties values,String text,boolean migrate,String initial){
        boolean changed=false;
        for(String[] field:FIELDS){
            String key=field[0];
            // LegacyIntro handles loose SkipIntro only when the mod is enabled.
            if(migrate&&(values.containsKey(key)||key.equals("intro.global")))continue;
            String value=choice(text,field);
            if(initial!=null&&java.util.Objects.equals(value,choice(initial,field))
                    &&(value!=null||!present(initial,field[1],field[2])))continue;
            if(value!=null)changed|=!value.equals(values.setProperty(key,value));
            else if(!migrate&&!present(text,field[1],field[2]))changed|=values.remove(key)!=null;
        }
        return changed;
    }

    private static final String JOURNAL="extender-edit", COMMIT="mod.ts2extender.edit";
    private static void replace(Path from,Path to)throws IOException {
        Files.move(from,to,StandardCopyOption.ATOMIC_MOVE,StandardCopyOption.REPLACE_EXISTING);
    }
    private static void stage(Path path,byte[] bytes)throws IOException {
        Files.createFile(path);
        try(FileOutputStream out=new FileOutputStream(path.toFile())){
            out.write(bytes);out.getFD().sync();
        }
    }

    // The choices rename is the commit point. A kill between the two renames
    // leaves a synced undo file and a private receipt for the next migration.
    private static void recover(File dir,Path ini,Properties values)throws IOException {
        File journal=new File(dir,JOURNAL+".properties");
        if(!journal.exists())return;
        Properties edit=State.load(dir,JOURNAL);
        String id=edit.getProperty("id","");
        if(!id.matches("[0-9a-f-]{36}")||edit.getProperty("text")==null
                ||!("saved".equals(edit.getProperty("prior"))||"absent".equals(edit.getProperty("prior"))))
            throw new IOException("Invalid INI transaction");
        if(!Files.isDirectory(ini.getParent()))throw new IOException("INI directory unavailable");
        Path old=ini.resolveSibling("extender-"+id+".old"), part=ini.resolveSibling("extender-"+id+".new");
        if(!id.equals(values.getProperty(COMMIT)) && !Files.notExists(ini,java.nio.file.LinkOption.NOFOLLOW_LINKS)
                && !Files.isRegularFile(ini,java.nio.file.LinkOption.NOFOLLOW_LINKS))throw new IOException("INI unavailable");
        if(!id.equals(values.getProperty(COMMIT)) && Files.isRegularFile(ini,java.nio.file.LinkOption.NOFOLLOW_LINKS)
                && Files.size(ini)<=65536 && java.util.Arrays.equals(Files.readAllBytes(ini),edit.getProperty("text").getBytes(StandardCharsets.UTF_8))) {
            if("absent".equals(edit.getProperty("prior")))Files.delete(ini);
            else if(!Files.notExists(old,java.nio.file.LinkOption.NOFOLLOW_LINKS))replace(old,ini);
        }
        Files.deleteIfExists(part);
        Files.deleteIfExists(old);
        Files.delete(journal.toPath());
    }

    /** The preparation worker owns the choices lock across recovery and both imports. */
    static boolean importLoose(File dir,Properties values) throws IOException {
        Path ini=new File(Environment.getExternalStorageDirectory(),"Sims2/userdata/TS2Extender.ini").toPath();
        recover(dir,ini,values);
        if(!Files.isRegularFile(ini,java.nio.file.LinkOption.NOFOLLOW_LINKS))return false;
        if(Files.size(ini)>65536)throw new IOException("INI too large");
        String text=new String(Files.readAllBytes(ini),StandardCharsets.UTF_8);
        if(LegacyIntro.editorReceipt(text).equals(values.getProperty("mod.ts2extender.editor")))return false;
        return apply(values,text,true,null);
    }

    private static boolean change(Context context,String edit,String initial) {
        File dir=State.folder(context);
        File profile=new File(Environment.getExternalStorageDirectory(),"Sims2/userdata");
        Path ini=new File(profile,"TS2Extender.ini").toPath();
        try {
            return State.locked(dir,State.CHOICES,values->{
                recover(dir,ini,values);
                byte[] bytes=edit.getBytes(StandardCharsets.UTF_8);
                if(bytes.length>65536)throw new IOException("INI too large");
                Files.createDirectories(profile.toPath());
                boolean present=!Files.notExists(ini,java.nio.file.LinkOption.NOFOLLOW_LINKS);
                if(present && (!Files.isRegularFile(ini,java.nio.file.LinkOption.NOFOLLOW_LINKS)||Files.size(ini)>65536))
                    throw new IOException("Invalid INI");
                String id=java.util.UUID.randomUUID().toString();
                Properties journal=new Properties(), next=new Properties();
                journal.setProperty("id",id);journal.setProperty("text",edit);
                journal.setProperty("prior",present?"saved":"absent");
                next.putAll(values);apply(next,edit,false,initial);next.setProperty(COMMIT,id);
                next.setProperty("mod.ts2extender.editor",LegacyIntro.editorReceipt(edit));
                Path part=ini.resolveSibling("extender-"+id+".new");
                Path prior=ini.resolveSibling("extender-"+id+".old");
                try {
                    if(present)stage(prior,Files.readAllBytes(ini));
                    stage(part,bytes);
                    State.write(dir,JOURNAL,journal);
                } catch(IOException | RuntimeException failure) {
                    Files.deleteIfExists(part);
                    Files.deleteIfExists(prior);
                    throw failure;
                }
                try {
                    replace(part,ini);
                    State.write(dir,State.CHOICES,next);
                } catch(IOException | RuntimeException failure) {
                    recover(dir,ini,values);
                    throw failure;
                }
                try {recover(dir,ini,next);}
                catch(IOException | SecurityException deferred){Work.warn("INI cleanup",deferred);}
            });
        }catch(SecurityException failure){Work.warn("INI access",failure);return false;}
    }
    /** Launcher migration runs before the option editor and LegacyIntro read the INI. */
    public static void recoverPending(Context context) {
        File dir=State.folder(context);
        if(new File(dir,JOURNAL+".properties").exists()) {
            Path ini=new File(Environment.getExternalStorageDirectory(),"Sims2/userdata/TS2Extender.ini").toPath();
            State.locked(dir,State.CHOICES,values->recover(dir,ini,values));
        }
    }
    public static boolean useIntroFallback(Context context) {
        return !State.read(context,State.CHOICES).containsKey("intro.global");
    }
    public static boolean migrate(Context context){
        File dir=State.folder(context);
        return State.locked(dir,State.CHOICES,values->{
            if(importLoose(dir,values))State.write(dir,State.CHOICES,values);
        });
    }
    public static boolean userEdit(Context context,String text){return change(context,text,null);}
    public static boolean userEdit(Context context,String text,String initial){return change(context,text,initial);}
}
