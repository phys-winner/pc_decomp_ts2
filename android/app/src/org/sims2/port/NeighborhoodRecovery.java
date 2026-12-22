package org.sims2.port;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.Context;
import android.content.res.Configuration;
import android.os.Environment;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import org.sims2.port.launcher.Launch;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.RandomAccessFile;
import java.nio.channels.FileLock;
import java.nio.file.Files;
import java.nio.file.Path;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.Properties;
import java.util.UUID;
import java.util.regex.Pattern;

/** Recovery belongs to the failed profile; the launcher never loads the game library. */
final class NeighborhoodRecovery {
    private static final String RECORD="neighborhood-recovery.properties";
    private static final Pattern PROFILE=Pattern.compile("(?:(?:castaway|petstories|lifestories)-)?userdata(?:-qa-[A-Za-z0-9_-]{1,64})?");
    private static final Pattern ID=Pattern.compile("[A-Za-z][0-9]{3,6}");
    private static final Pattern PACKAGE=Pattern.compile("[A-Za-z][0-9]{3,6}_(?:Neighborhood|Suburb[0-9]+|University[0-9]+|Downtown[0-9]+|Vacation[0-9]+)\\.package",Pattern.CASE_INSENSITIVE);

    static final class Entry {
        final File profile,folder,file;
        final String token,hash;
        Entry(File profile,File folder,File file,String token,String hash){
            this.profile=profile;this.folder=folder;this.file=file;this.token=token;this.hash=hash;
        }
    }

    private static File base(){return new File(Environment.getExternalStorageDirectory(),"Sims2");}
    private static File marker(File state){return new File(state,RECORD);}
    private static Context strings(Activity activity){
        Configuration language=new Configuration(activity.getResources().getConfiguration());
        language.setLocale(java.util.Locale.forLanguageTag(Launch.language(activity)));
        return activity.createConfigurationContext(language);
    }

    static synchronized void clear(Context context){
        File state=context.getFilesDir();
        try(RandomAccessFile lock=new RandomAccessFile(new File(state,RECORD+".lock"),"rw");FileLock held=lock.getChannel().lock()){
            Files.deleteIfExists(marker(state).toPath());
        }catch(IOException|RuntimeException e){android.util.Log.w("Sims2","Cannot clear neighborhood recovery",e);}
    }

    static void record(Context context,File profile,String info){
        try{save(context.getFilesDir(),base(),profile,info);}
        catch(IOException|RuntimeException e){android.util.Log.w("Sims2","Neighborhood recovery unavailable",e);}
    }

    private static File profile(File base,File profile)throws IOException{
        File root=base.getCanonicalFile(),resolved=profile.getCanonicalFile();
        if(!PROFILE.matcher(profile.getName()).matches()||!root.equals(resolved.getParentFile())
                ||!resolved.getName().equals(profile.getName())||Files.isSymbolicLink(profile.toPath()))
            throw new IOException("Invalid recovery profile");
        return resolved;
    }

    private static File child(File parent,String name)throws IOException{
        File file=new File(parent,name),resolved=file.getCanonicalFile();
        if(!resolved.equals(file.getAbsoluteFile())||Files.isSymbolicLink(file.toPath()))
            throw new IOException("Recovery path is redirected");
        return file;
    }

    private static File root(File profile)throws IOException{
        boolean castaway=profile.getName().startsWith("castaway-");
        String[] parts=castaway
                ?new String[]{"Documents","Electronic Arts","The Sims Castaway Stories","Neighborhoods"}
                :new String[]{"Documents","EA Games","The Sims 2 Legacy","Neighborhoods"};
        if(profile.getName().startsWith("petstories-"))parts=new String[]{"Documents","Electronic Arts","The Sims Pet Stories","Neighborhoods"};
        if(profile.getName().startsWith("lifestories-"))parts=new String[]{"Documents","Electronic Arts","The Sims Life Stories","Neighborhoods"};
        File root=profile;
        for(String part:parts)root=child(root,part);
        return root;
    }

    private static File existingChild(File parent,String name)throws IOException{
        File found=null;
        File[] files=parent.listFiles();
        if(files!=null)for(File file:files)if(file.getName().equalsIgnoreCase(name)){
            if(found!=null)throw new IOException("Ambiguous recovery path");
            found=child(parent,file.getName());
        }
        return found==null?child(parent,name):found;
    }

    private static Entry resolve(File base,File requested,String info)throws IOException{
        File profile=profile(base,requested),root=root(profile),candidate=null;
        int best=0;
        if(info==null||info.length()>1024)throw new IOException("Missing neighborhood identity");
        for(String line:info.replace('\\','/').split("\n")){
            String name=line.trim();while(name.endsWith("/"))name=name.substring(0,name.length()-1);
            name=name.substring(name.lastIndexOf('/')+1);
            int score=3;
            if(ID.matcher(name).matches()){name+="_Neighborhood.package";score=1;}
            else if(PACKAGE.matcher(name+".package").matches()){name+=".package";score=2;}
            if(!PACKAGE.matcher(name).matches())continue;
            String id=name.substring(0,name.indexOf('_'));
            File folder=existingChild(root,id);
            File file=existingChild(folder,name);
            if(score>best){candidate=file;best=score;}
            else if(score==best&&candidate!=null&&!candidate.equals(file))throw new IOException("Ambiguous neighborhood identity");
        }
        if(candidate==null||!candidate.getParentFile().isDirectory()||(candidate.exists()&&!candidate.isFile()))
            throw new IOException("Neighborhood package not identified");
        return new Entry(profile,candidate.getParentFile(),candidate,UUID.randomUUID().toString(),candidate.isFile()?hash(candidate):"missing");
    }

    private static String hash(File file)throws IOException{
        try{
            MessageDigest digest=MessageDigest.getInstance("SHA-256");
            try(FileInputStream in=new FileInputStream(file)){
                byte[] buffer=new byte[65536];for(int n;(n=in.read(buffer))!=-1;)digest.update(buffer,0,n);
            }
            StringBuilder text=new StringBuilder();for(byte b:digest.digest())text.append(String.format(java.util.Locale.ROOT,"%02x",b&255));
            return text.toString();
        }catch(NoSuchAlgorithmException e){throw new IOException(e);}
    }

    static synchronized void save(File state,File base,File profile,String info)throws IOException{
        try(RandomAccessFile lock=new RandomAccessFile(new File(state,RECORD+".lock"),"rw");FileLock held=lock.getChannel().lock()){
            Entry entry=resolve(base,profile,info);
            Properties p=new Properties();p.setProperty("profile",entry.profile.getPath());
            p.setProperty("package",entry.file.getName());p.setProperty("folder",entry.folder.getName());
            p.setProperty("token",entry.token);p.setProperty("sha256",entry.hash);
            File part=new File(state,RECORD+".tmp");
            try(FileOutputStream out=new FileOutputStream(part)){p.store(out,null);out.getFD().sync();}
            Files.move(part.toPath(),marker(state).toPath(),java.nio.file.StandardCopyOption.REPLACE_EXISTING);
        }
    }

    static Entry load(File state,File base)throws IOException{
        if(marker(state).length()>8192)throw new IOException("Invalid recovery record");
        Properties p=new Properties();try(FileInputStream in=new FileInputStream(marker(state))){p.load(in);}
        File profile=profile(base,new File(p.getProperty("profile","")));
        String id=p.getProperty("folder",""),name=p.getProperty("package","");
        if(!ID.matcher(id).matches()||!PACKAGE.matcher(name).matches()||!name.regionMatches(true,0,id+"_",0,id.length()+1))throw new IOException("Invalid recovery target");
        File folder=child(root(profile),id),file=child(folder,name);
        String token=p.getProperty("token",""),hash=p.getProperty("sha256","");
        if(!token.matches("[0-9a-f-]{36}")||!(hash.matches("[0-9a-f]{64}")||hash.equals("missing"))
                ||!folder.isDirectory()||(file.exists()&&!file.isFile()))throw new IOException("Invalid recovery record");
        return new Entry(profile,folder,file,token,hash);
    }

    static File destination(Entry entry,boolean whole)throws IOException{
        File recovery=child(entry.profile,"Recovery");
        File batch=child(recovery,entry.folder.getName()+"-"+System.currentTimeMillis()+"-"+UUID.randomUUID().toString().substring(0,8));
        return new File(batch,whole?entry.folder.getName():entry.file.getName());
    }

    static synchronized void move(File state,File base,Entry entry,boolean whole,File destination)throws IOException{
        try(RandomAccessFile lock=new RandomAccessFile(new File(state,RECORD+".lock"),"rw");FileLock held=lock.getChannel().lock()){
            Entry current=load(state,base);
            String observed=current.file.isFile()?hash(current.file):"missing";
            if(!current.token.equals(entry.token)||!current.file.equals(entry.file)||!current.hash.equals(observed))
                throw new IOException("Neighborhood data changed; start the game again to check it");
            if(!whole&&!current.file.isFile())throw new IOException("The package is already missing");
            File recovery=child(current.profile,"Recovery"),batch=destination.getParentFile();
            if(!recovery.equals(batch.getParentFile())||!destination.getName().equals(whole?current.folder.getName():current.file.getName()))
                throw new IOException("Invalid recovery destination");
            child(recovery,batch.getName());child(batch,destination.getName());
            Files.createDirectories(recovery.toPath());Files.createDirectory(batch.toPath());
            Path source=(whole?current.folder:current.file).toPath();
            try{Files.move(source,destination.toPath());}
            catch(IOException e){Files.deleteIfExists(batch.toPath());throw e;}
            try{Files.deleteIfExists(marker(state).toPath());}
            catch(IOException e){android.util.Log.w("Sims2","Cannot clear completed recovery",e);}
        }
    }

    static java.util.function.Consumer<AlertDialog> addAction(Activity activity,AlertDialog.Builder dialog){
        final Entry entry;
        try{
            entry=load(activity.getFilesDir(),base());
        }catch(IOException|RuntimeException ignored){return null;}
        Context strings=strings(activity);
        Context theme=dialog.getContext();
        ScrollView scroll=new ScrollView(theme);
        LinearLayout body=new LinearLayout(theme);body.setOrientation(LinearLayout.VERTICAL);
        int pad=Math.round(20*activity.getResources().getDisplayMetrics().density);
        body.setPadding(pad,pad/2,pad,pad/2);scroll.addView(body);
        TextView cause=new TextView(theme);cause.setTextSize(16);
        cause.setText(strings.getString(R.string.neighborhood_recovery_cause,entry.folder.getName()));body.addView(cause);
        Button file=new Button(theme);file.setAllCaps(false);
        file.setText(strings.getString(R.string.neighborhood_recovery_file));
        if(!entry.hash.equals("missing"))body.addView(file);
        Button town=new Button(theme);town.setAllCaps(false);
        town.setText(strings.getString(R.string.neighborhood_recovery_town));body.addView(town);
        TextView paths=new TextView(theme);paths.setTextSize(12);paths.setTextIsSelectable(true);
        paths.setText(strings.getString(R.string.neighborhood_recovery_paths,entry.file.getPath(),new File(entry.profile,"Recovery").getPath()));
        body.addView(paths);
        dialog.setTitle(strings.getString(R.string.neighborhood_recovery_title)).setView(scroll)
            .setNeutralButton((CharSequence)null,null).setNegativeButton((CharSequence)null,null)
            .setPositiveButton(strings.getString(R.string.close),null);
        return shown->{
            file.setOnClickListener(v->confirm(activity,entry,false,shown::dismiss));
            town.setOnClickListener(v->confirm(activity,entry,true,shown::dismiss));
        };
    }

    private static void confirm(Activity activity,Entry entry,boolean whole,Runnable completed){
        final File destination;
        try{destination=destination(entry,whole);}
        catch(IOException e){result(activity,false,e.toString());return;}
        File source=whole?entry.folder:entry.file;
        Context strings=strings(activity);
        String body=strings.getString(whole?R.string.neighborhood_recovery_town_warning:R.string.neighborhood_recovery_file_warning)
            +"\n\n"+strings.getString(R.string.neighborhood_recovery_paths,source.getPath(),destination.getPath());
        new AlertDialog.Builder(activity,R.style.PortDialog)
            .setTitle(strings.getString(R.string.neighborhood_recovery_confirm)).setMessage(body)
            .setNegativeButton(strings.getString(R.string.cancel),null)
            .setPositiveButton(strings.getString(R.string.neighborhood_recovery_remove),(d,w)->{
                AlertDialog progress=new AlertDialog.Builder(activity,R.style.PortDialog)
                    .setMessage(strings.getString(R.string.neighborhood_recovery_working)).setCancelable(false).show();
                new Thread(()->{
                    String error=null;
                    try{move(activity.getFilesDir(),base(),entry,whole,destination);}
                    catch(IOException|RuntimeException e){error=e.getMessage();}
                    String failure=error;
                    activity.runOnUiThread(()->{
                        progress.dismiss();
                        if(failure==null)completed.run();
                        if(!activity.isFinishing()&&!activity.isDestroyed())result(activity,failure==null,
                            failure==null?strings.getString(R.string.neighborhood_recovery_paths,source.getPath(),destination.getPath()):failure);
                    });
                },"Neighborhood recovery").start();
            }).show();
    }

    private static void result(Activity activity,boolean success,String detail){
        Context strings=strings(activity);
        new AlertDialog.Builder(activity,R.style.PortDialog)
            .setTitle(strings.getString(success?R.string.neighborhood_recovery_done:R.string.neighborhood_recovery_error))
            .setMessage(success?strings.getString(R.string.neighborhood_recovery_saved,detail):detail)
            .setPositiveButton(android.R.string.ok,null).show();
    }
}
