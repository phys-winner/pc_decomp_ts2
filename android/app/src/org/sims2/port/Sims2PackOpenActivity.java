package org.sims2.port;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.Intent;
import android.database.Cursor;
import android.net.Uri;
import android.os.Bundle;
import android.os.Environment;
import android.provider.DocumentsContract;
import android.provider.MediaStore;
import android.provider.OpenableColumns;
import java.io.*;
import java.util.*;

/** Small import-only entry point; never starts the game. */
public final class Sims2PackOpenActivity extends Activity {
    private static final int TREE_REQUEST = 47;
    private Uri source;
    private String displayName;
    private File profile;
    private String requestedProfile;
    private final ArrayList<PackItem> siblings = new ArrayList<>();

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        Intent intent = getIntent(); source = intent.getData();
        if (Intent.ACTION_SEND.equals(intent.getAction())) {
            Object stream = intent.getParcelableExtra(Intent.EXTRA_STREAM);
            if (stream instanceof Uri) source = (Uri) stream;
        }
        displayName = getName(source);
        String requested = intent.getStringExtra("userdata");
        if (requested != null && !requested.matches("userdata-qa-[A-Za-z0-9_-]{1,64}")) requested = null;
        requestedProfile=requested;
        if (source == null || displayName == null || !displayName.toLowerCase(Locale.ROOT).endsWith(".sims2pack") || !hasMagic(source)) {
            error(getString(R.string.s2pack_invalid)); return;
        }
        String distribution=intent.getStringExtra(org.sims2.port.launcher.Launch.EXTRA_DISTRIBUTION);
        if(distribution!=null){try{selectEdition(distribution);return;}catch(IllegalArgumentException unknown){}}
        String[] editions={"legacy","castaway","petstories","lifestories"};String[] names=new String[editions.length];
        for(int i=0;i<names.length;i++)names[i]=GamePreferences.editionName(editions[i]);
        new AlertDialog.Builder(this).setTitle(R.string.s2pack_title).setItems(names,(d,which)->selectEdition(editions[which]))
            .setNegativeButton(R.string.cancel,(d,which)->finish()).show();
    }
    private void selectEdition(String distribution){
        profile=GamePreferences.edition(distribution).profile(new File(Environment.getExternalStorageDirectory(),"Sims2"),requestedProfile);
        showPackDialog();
    }

    private String getName(Uri uri) {
        if (uri == null) return null;
        try (Cursor c = getContentResolver().query(uri, new String[]{OpenableColumns.DISPLAY_NAME}, null, null, null)) {
            if (c != null && c.moveToFirst()) { String n = c.getString(0); if (n != null) return n; }
        } catch (Exception ignored) { }
        String part = uri.getLastPathSegment();
        if (part == null) return null;
        try { return Uri.decode(part); } catch (Exception e) { return part; }
    }
    private boolean hasMagic(Uri uri) {
        byte[] magic = "Sims2 Packager".getBytes(java.nio.charset.StandardCharsets.US_ASCII);
        try (InputStream in = getContentResolver().openInputStream(uri)) {
            if (in == null) return false;
            for (byte b : magic) if (in.read() != (b & 255)) return false;
            return true;
        } catch (Exception e) { return false; }
    }
    private String summary() {
        try (InputStream in = getContentResolver().openInputStream(source)) {
            return Sims2PackInstaller.summary(in);
        } catch (Exception e) { return getString(R.string.s2pack_summary_error, e.getMessage()); }
    }
    private void showPackDialog() {
        String body = getString(R.string.s2pack_details, displayName, summary(), profile.getAbsolutePath());
        new AlertDialog.Builder(this).setTitle(R.string.s2pack_title).setMessage(body)
            .setPositiveButton(R.string.s2pack_install, (d,w) -> installOne(source, displayName))
            .setNegativeButton(R.string.cancel, (d,w) -> finish())
            .setNeutralButton(R.string.s2pack_siblings, (d,w) -> findSiblings()).show();
    }
    private File copyToCache(Uri uri, String name) throws IOException {
        File target = File.createTempFile("sims2pack-", ".Sims2Pack", getCacheDir());
        try (InputStream in = getContentResolver().openInputStream(uri); OutputStream out = new FileOutputStream(target)) {
            if (in == null) throw new IOException("Cannot read source");
            byte[] b = new byte[65536]; int n; while ((n=in.read(b))!=-1) out.write(b,0,n);
        } catch (Exception e) { target.delete(); if (e instanceof IOException) throw (IOException)e; throw new IOException(e); }
        return target;
    }
    private void installOne(Uri uri, String name) {
        String result;
        try {
            File pack = copyToCache(uri, name);
            try { List<String> dirs = Sims2PackInstaller.installFile(pack, profile, new File(profile, "sims2pack.log"));
                result = getString(R.string.s2pack_success, name, dirs.toString(), getString(R.string.s2pack_restart));
            } finally { pack.delete(); }
        } catch (Exception e) { result = getString(R.string.s2pack_failure, name, String.valueOf(e.getMessage())); }
        showResult(result);
    }
    private void showResult(String text) {
        new AlertDialog.Builder(this).setTitle(R.string.s2pack_result).setMessage(text)
            .setPositiveButton(android.R.string.ok, (d,w) -> finish())
            .setNeutralButton(R.string.s2pack_siblings, (d,w) -> findSiblings()).show();
    }
    private void error(String message) { new AlertDialog.Builder(this).setTitle(R.string.s2pack_result).setMessage(message).setPositiveButton(android.R.string.ok,(d,w)->finish()).show(); }

    private void findSiblings() {
        siblings.clear();
        File parent = realFile(source);
        if (parent != null && parent.getParentFile() != null && ((android.os.Build.VERSION.SDK_INT >= 30 && Environment.isExternalStorageManager()) || parent.getParentFile().canRead())) {
            File[] files = parent.getParentFile().listFiles();
            if (files != null) for (File f : files) if (f.isFile() && f.getName().toLowerCase(Locale.ROOT).endsWith(".sims2pack") && !f.getName().equals(displayName)) siblings.add(new PackItem(Uri.fromFile(f),f.getName()));
            chooseSiblings(); return;
        }
        Intent pick = new Intent("android.intent.action.OPEN_DOCUMENT_TREE");
        pick.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION | Intent.FLAG_GRANT_PERSISTABLE_URI_PERMISSION);
        Uri parentDoc = parentDocument(source);
        if (parentDoc != null && android.os.Build.VERSION.SDK_INT >= 26) pick.putExtra(DocumentsContract.EXTRA_INITIAL_URI, parentDoc);
        startActivityForResult(pick, TREE_REQUEST);
    }
    private File realFile(Uri uri) {
        if (uri == null) return null;
        if ("file".equals(uri.getScheme())) return new File(uri.getPath());
        try (Cursor c=getContentResolver().query(uri,new String[]{MediaStore.MediaColumns.DATA},null,null,null)) {
            if (c!=null&&c.moveToFirst()) { String p=c.getString(0); if(p!=null)return new File(p); }
        } catch(Exception ignored){}
        if ("com.android.externalstorage.documents".equals(uri.getAuthority())) try {
            String id=DocumentsContract.getDocumentId(uri); if(id.startsWith("primary:")) return new File("/storage/emulated/0/"+id.substring(8));
        } catch(Exception ignored){}
        return null;
    }
    private Uri parentDocument(Uri uri) {
        try { if (DocumentsContract.isDocumentUri(this,uri)) {
            String id=DocumentsContract.getDocumentId(uri); int slash=id.lastIndexOf('/');
            if(slash>0)return DocumentsContract.buildDocumentUriUsingTree(uri, id.substring(0,slash));
            if("com.android.externalstorage.documents".equals(uri.getAuthority())) return DocumentsContract.buildDocumentUriUsingTree(uri,id.substring(0,id.indexOf(':')+1));
        }}catch(Exception ignored){} return null;
    }
    @Override protected void onActivityResult(int req,int result,Intent data) {
        super.onActivityResult(req,result,data);
        if(req!=TREE_REQUEST||result!=RESULT_OK||data==null)return;
        Uri tree=data.getData(); try { getContentResolver().takePersistableUriPermission(tree,data.getFlags()&(Intent.FLAG_GRANT_READ_URI_PERMISSION|Intent.FLAG_GRANT_WRITE_URI_PERMISSION)); }catch(Exception ignored){}
        try {
            Uri children=DocumentsContract.buildChildDocumentsUriUsingTree(tree,DocumentsContract.getTreeDocumentId(tree));
            try(Cursor c=getContentResolver().query(children,new String[]{DocumentsContract.Document.COLUMN_DOCUMENT_ID,DocumentsContract.Document.COLUMN_DISPLAY_NAME},null,null,null)) {
                while(c!=null&&c.moveToNext()){String n=c.getString(1);if(n!=null&&n.toLowerCase(Locale.ROOT).endsWith(".sims2pack")&&!n.equals(displayName)) siblings.add(new PackItem(DocumentsContract.buildDocumentUriUsingTree(tree,c.getString(0)),n));}
            }
        }catch(Exception e){error(getString(R.string.s2pack_failure,"",e.getMessage()));return;}
        chooseSiblings();
    }
    private void chooseSiblings() {
        ArrayList<PackItem> pending=new ArrayList<>(); for(PackItem p:siblings) if(!p.name.toLowerCase(Locale.ROOT).endsWith(".installed")) pending.add(p);
        if(pending.isEmpty()){error(getString(R.string.s2pack_no_siblings));return;}
        String[] names=new String[pending.size()]; boolean[] checked=new boolean[names.length];
        for(int i=0;i<names.length;i++){names[i]=pending.get(i).name;checked[i]=true;}
        new AlertDialog.Builder(this).setTitle(R.string.s2pack_siblings).setMultiChoiceItems(names,checked,(d,w,on)->checked[w]=on)
            .setPositiveButton(R.string.s2pack_install,(d,w)->{ArrayList<PackItem> selected=new ArrayList<>();for(int i=0;i<checked.length;i++)if(checked[i])selected.add(pending.get(i));installMany(selected,0,new StringBuilder());})
            .setNegativeButton(R.string.cancel,(d,w)->finish()).show();
    }
    private void installMany(List<PackItem> list,int i,StringBuilder out) {
        if(i>=list.size()){showResult(out.length()==0?getString(R.string.s2pack_no_selected):out.toString());return;}
        PackItem p=list.get(i);
        try { File f=copyToCache(p.uri,p.name); try { List<String> dest=Sims2PackInstaller.installFile(f,profile,new File(profile,"sims2pack.log")); out.append(getString(R.string.s2pack_success,p.name,dest.toString(),getString(R.string.s2pack_restart))).append("\n"); } finally {f.delete();} }
        catch(Exception e){out.append(getString(R.string.s2pack_failure,p.name,String.valueOf(e.getMessage()))).append("\n");}
        installMany(list,i+1,out);
    }
    private static final class PackItem { final Uri uri; final String name; PackItem(Uri u,String n){uri=u;name=n;} }
}
