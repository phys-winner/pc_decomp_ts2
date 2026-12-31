"""Review regression fixtures: ELF contracts, receipts, entry lifecycle and import ownership."""
import copy
import argparse
import io
import json
from pathlib import Path
import subprocess
import tempfile
import zipfile

import build_game_apk as build
from check_touch import JDK, ROOT, method
import stories_editions as stories


def packaging():
    raw = json.loads((ROOT / "android/port.json").read_text(encoding="utf-8"))
    manifest = (ROOT / "android/app/AndroidManifest.xml").read_text(encoding="utf-8")
    import importlib.util
    spec = importlib.util.spec_from_file_location("stories_launcher", ROOT / "android/launcher/tools/launcher.py")
    launcher = importlib.util.module_from_spec(spec); spec.loader.exec_module(launcher)
    for selected in ({}, {"petstories": {}}, {"lifestories": {}}, {key: {} for key in stories.EDITIONS}):
        value, text = stories.filter_configuration(copy.deepcopy(raw), manifest, selected)
        assert {d["id"] for d in value["distributions"]} == {"legacy", "castaway"} | set(selected)
        for edition, (entry, _, _, _) in stories.EDITIONS.items():
            assert (entry in text) == (edition in selected)
            assert (entry.replace("Activity", "NativeActivity") in text) == (edition in selected)
            if edition in selected:
                distribution = next(d for d in value["distributions"] if d["id"] == edition)
                assert distribution["renderers"] == ["gles", "vulkan", "vulkan-turnip", "vulkan-panvk"]
                assert len(distribution["parts"][0]["required"]) == 3
                assert set(distribution["gameFilesHint"]) == set(value["app"]["languages"])
                assert all("TSData" in hint and "ZIP" in hint for hint in distribution["gameFilesHint"].values())
        with tempfile.TemporaryDirectory(prefix="stories-spec-") as temporary:
            launcher.write_assets(value, text, Path(temporary), ROOT / "android")
            packed = json.loads((Path(temporary) / "launcher/port.json").read_text(encoding="utf-8"))
            fps = next(option for option in packed["options"] if option["key"] == "fps_counter")
            if selected:
                assert fps["only"] == ["legacy", "castaway"] + list(selected)
                shared_host = {"adaptive_ui", "screen_resolution", "frame_rate_limit", "render_aa", "render_msaa",
                               "render_upscaler", "ui_fsr", "fps_counter", "audio_cubic", "adpf",
                               "adreno6_sysmem", "mesa_gralloc_linear"}
                assert all(edition not in option.get("only", []) for edition in selected for option in packed["options"]
                           if option["key"] != edition + "_language" and option["key"] not in shared_host)
                assert all(edition in option["only"] for edition in selected for option in packed["options"]
                           if option["key"] in shared_host)
            else:
                assert "only" not in fps
    with tempfile.TemporaryDirectory(prefix="stories-elf-") as temporary:
        out = Path(temporary)
        compiler = build.NDK / "toolchains/llvm/prebuilt/windows-x86_64/bin/clang.exe"
        def fixture(edition="petstories", abi="arm64", visible=True, marked=True, holds=False):
            c = out / "fixture.c"
            marker = (stories.BOOTSTRAP + b":" + edition.encode()).decode() if marked else "old unsupported engine"
            hold = (stories.HOLDS + b":" + edition.encode()).decode() if holds else "no ARMv7 holds contract"
            visibility = "default" if visible else "hidden"
            c.write_text(f'__attribute__((visibility("default"))) const char contract[]="{marker}";\n'
                         f'__attribute__((visibility("default"))) const char holds[]="{hold}";\n'
                         f'__attribute__((visibility("{visibility}"))) void ANativeActivity_onCreate(void*a,void*b,unsigned long c){{(void)a;(void)b;(void)c;}}\n', encoding="ascii")
            target = "armv7a-linux-androideabi26" if abi == "arm32" else "aarch64-linux-android26"
            library = out / "fixture.so"
            subprocess.run([str(compiler), "--target=" + target, "-fPIC", "-shared", "-nostdlib", "-O2", str(c), "-o", str(library)], capture_output=True, check=True)
            stripped = out / "stripped.so"
            build.strip_library(library, stripped)
            return stripped
        for edition in stories.EDITIONS:
            for abi in ("arm64", "arm32"):
                audit = stories.inspect_engine(fixture(edition, abi, holds=True), edition, abi, build.NDK)
                assert audit["bootstrap"] and audit["arm32Ready"]
        assert not stories.inspect_engine(fixture(abi="arm32"), "petstories", "arm32", build.NDK)["arm32Ready"]
        try:
            stories.inspect_engine(fixture(visible=False), "petstories", "arm64", build.NDK)
            raise AssertionError("Hidden NativeActivity export accepted")
        except ValueError:
            pass
        try:
            stories.inspect_engine(fixture("lifestories"), "petstories", "arm64", build.NDK)
            raise AssertionError("Swapped edition contract accepted")
        except ValueError:
            pass
        stripped = fixture(marked=False)
        with stripped.open("ab") as stream:
            stream.write(stories.BOOTSTRAP + b":petstories\0")
        assert not stories.inspect_engine(stripped, "petstories", "arm64", build.NDK)["bootstrap"]
        unsupported = stories.inspect_engine(stripped, "petstories", "arm64", build.NDK)
        assert stories.validate_contract(unsupported, stories.DEV_SNAPSHOTS["petstories"], "petstories", "arm64", True).endswith(":petstories")
        for digest in ("0" * 64, stories.DEV_SNAPSHOTS["lifestories"]):
            try:
                stories.validate_contract(unsupported, digest, "petstories", "arm64", True)
                raise AssertionError("Unknown/swapped unmarked development engine accepted")
            except ValueError:
                pass
        parser = argparse.ArgumentParser()
        stories.arguments(parser)
        args = parser.parse_args(["--petstories-engine-arm64", str(stripped)])
        args.java_only = False
        try:
            stories.select(args, ("arm64", "arm32"), ROOT, parser)
            raise AssertionError("Missing ARMv7 engine accepted")
        except SystemExit as error:
            assert error.code == 2
        args.dev_single_abi_stories = True
        assert stories.select(args, ("arm64", "arm32"), ROOT, parser)["petstories"]["engines"]["arm64"] == stripped
        args.petstories_engine_arm64 = fixture(abi="arm32")
        try:
            stories.select(args, ("arm64",), ROOT, parser)
            raise AssertionError("Wrong ELF ABI accepted")
        except SystemExit as error:
            assert error.code == 2
        fresh = out / "runtime.zip"
        with zipfile.ZipFile(fresh, "w") as archive: archive.writestr("overlay/file", b"valid")
        expected = fresh.read_bytes()
        assert not stories.reuse_runtime(fresh, b"interrupted ZIP") and fresh.read_bytes() == expected
        bad = bytearray(expected); at = bad.index(b"valid"); bad[at] ^= 1
        assert not stories.reuse_runtime(fresh, bytes(bad)) and fresh.read_bytes() == expected
        assert stories.reuse_runtime(fresh, expected)
        import stories_edition_round3_checks
        stories_edition_round3_checks.bridge(fixture)
    import stories_edition_review_checks
    stories_edition_review_checks.run()
    import stories_edition_round3_checks
    stories_edition_round3_checks.run()
    print("PASS stripped dynamic exports, swapped/hidden/unmapped contracts, per-edition ARMv7 readiness, scoped FPS/hints and corrupt runtime cache")


def ownership():
    install = (ROOT / "android/launcher/android/src/port/launcher/Install.java").read_text(encoding="utf-8")
    before_path = ROOT / "build/gen102/int1/before/android/launcher/android/src/port/launcher/Install.java"
    if before_path.is_file():
        before = before_path.read_text(encoding="utf-8")
        for signature in ("    static void commit(File staged, File target)", "    static boolean recover(File target)",
                          "    static File staging(File target)", "    static final class CopyJob ", "    static final class MoveJob "):
            assert method(install, signature) == method(before, signature), signature
    signatures = ("    static void commit(File staged, File target)", "    static boolean recover(File target)",
                  "    static File staging(File target)", "    static void delete(", "    static boolean isLink(",
                  "    static boolean stories(", "    static File storiesScratch(", "    static boolean storiesReplacement(",
                  "    static boolean storiesRecoveryPending(", "    static File child(",
                  "    static File staging(File target, String edition)", "    static void commit(File staged, File target, String edition)",
                  "    static boolean recover(File target, String edition)")
    methods = "\n".join(method(install, signature) for signature in signatures)
    fixture = r'''package port.launcher;
import java.io.*;import java.nio.file.*;
class Work {static void warn(String s,Throwable e){}}
class Failure extends IOException {static final int READ_ONLY=1,UNSAFE=2;Failure(int c,String s){super(s);}}
class Install {static final String PART=".part",OLD=".old";__METHODS__}
public class StoriesScratchCheck {
 static void file(File p,String text)throws Exception{p.getParentFile().mkdirs();Files.write(p.toPath(),text.getBytes("UTF-8"));}
 static String read(File p)throws Exception{return new String(Files.readAllBytes(p.toPath()),"UTF-8");}
 static void identity(File root,String edition)throws Exception{
  file(new File(root,"TSData/Res/Movies/"+(edition.equals("petstories")?"Sims_Pet_Stories_logo_whtie.movie":"LifeStoriesLogo.movie")),"movie");
  file(new File(root,"TSData/Res/Config/globalProps.xml"),"config");file(new File(root,"TSData/Res/Objects/objects.package"),"objects");
 }
 public static void main(String[] args)throws Exception{
  File root=new File(args[0]);root.mkdirs();
  for(String edition:new String[]{"petstories","lifestories"}){
   File target=new File(root,edition),old=new File(root,edition+".old"),part=new File(root,edition+".part");
   identity(target,edition);file(new File(target,"game"),"current");file(new File(old,"save"),"old user save");file(new File(part,"save"),"part user save");
   // Foreign external transaction receipts can agree: neither is read or acted on.
   file(new File(root,edition+".sims2-import"),"foreign receipt");
   assert !Install.recover(target,edition);
   File stage=Install.staging(target,edition);assert stage.getName().startsWith(".sims2-port-"+edition+"-");
   file(new File(stage,"game"),"new");assert Install.recover(target,edition)&&!stage.exists();
   assert read(new File(target,"game")).equals("current");
   stage=Install.staging(target,edition);identity(stage,edition);file(new File(stage,"game"),"new");Install.commit(stage,target,edition);
   assert read(new File(target,"game")).equals("new")&&!Install.storiesScratch(target,edition,Install.OLD).exists();
   File ownedOld=Install.storiesScratch(target,edition,Install.OLD);assert target.renameTo(ownedOld);
   stage=Install.staging(target,edition);file(new File(stage,"game"),"interrupted");
   assert Install.recover(target,edition)&&read(new File(target,"game")).equals("new")&&!stage.exists();
   assert read(new File(old,"save")).equals("old user save")&&read(new File(part,"save")).equals("part user save");
   assert new File(root,edition+".sims2-import").isFile();
   // A: an empty replacement must never destroy the only complete tagged backup.
   assert target.renameTo(ownedOld);target.mkdirs();assert Install.recover(target,edition);
   assert ownedOld.isDirectory()&&target.isDirectory()&&Install.storiesRecoveryPending(target,edition);
   identity(target,edition);new File(target,"TSData/Res/Objects/objects.package").delete();
   assert Install.recover(target,edition)&&ownedOld.isDirectory();
   identity(target,edition);assert Install.recover(target,edition)&&!ownedOld.exists();
   // Force rename failure using a false absent-target report over a nonempty directory.
   assert target.renameTo(ownedOld);file(new File(target,"blocker"),"ambiguous");
   File falseAbsent=new File(target.getPath()){@Override public boolean exists(){return false;}};
   Install.recover(falseAbsent,edition);assert ownedOld.isDirectory()&&Install.storiesRecoveryPending(target,edition);
   assert read(new File(target,"blocker")).equals("ambiguous");
  }
  File target=new File(root,"legacy");File stage=Install.staging(target,"legacy");assert stage.getName().equals("legacy.part");
  assert Install.recover(target,"legacy")&&!stage.exists();
  System.out.println("PASS shipped Legacy/CS import methods, exact Stories owned names, foreign receipts, untouched user siblings, rollback and old-size cleanup");
 }
}'''.replace("__METHODS__", methods)
    with tempfile.TemporaryDirectory(prefix="stories-scratch-") as temporary:
        out=Path(temporary); java=out/"StoriesScratchCheck.java"; java.write_text(fixture,encoding="utf-8")
        subprocess.run([str(JDK/"bin/javac.exe"),"--release","8","-d",str(out),str(java)],check=True)
        subprocess.run([str(JDK/"bin/java.exe"),"-ea","-cp",str(out),"port.launcher.StoriesScratchCheck",str(out/"data")],check=True)


def activity():
    preferences = (ROOT / "android/app/src/org/sims2/port/GamePreferences.java").read_text(encoding="utf-8")
    descriptor = ('package org.sims2.port;import java.io.File;import java.util.Locale;import android.content.Context;class GamePreferences {'
                  'static final String LEGACY="legacy",CASTAWAY="castaway",PETSTORIES="petstories",LIFESTORIES="lifestories";'
                  'static final String MINIMAL_GRAPHICS_ONCE="minimal-graphics.once";'
                  + method(preferences, '    static final class Edition {') + method(preferences, '    static Edition edition(')
                  + method(preferences, '    public static String editionName(') + method(preferences, '    static String loadingText(')
                  + method(preferences, '    static File launcherFlag(') + method(preferences, '    static boolean armMinimalGraphics(')
                  + 'static void verifyStartup(Context c,org.sims2.port.launcher.Launch l){}static void prepareControls(Context c){}static String systemLanguage(java.util.Locale l){return "french";}}')
    sources = {
        'org/sims2/port/GamePreferences.java': descriptor,
        'org/sims2/port/System.java': '''package org.sims2.port;class System {
 static int holds;static final java.io.PrintStream out=java.lang.System.out;
 static long currentTimeMillis(){return java.lang.System.currentTimeMillis();}
 static void loadLibrary(String name){assert name.equals("s2xz");holds++;}static void load(String path){assert new java.io.File(path).isFile();}
}''',
        'android/os/Bundle.java': 'package android.os;public class Bundle {private final java.util.Map<String,String> values=new java.util.HashMap<>();public String getString(String k){return values.get(k);}public void putString(String k,String v){values.put(k,v);}}',
        'android/os/Process.java': 'package android.os;public class Process {public static int kills;public static boolean wide=true;public static boolean is64Bit(){return wide;}public static int myPid(){return 42;}public static void killProcess(int pid){assert pid==42;kills++;}}',
        'android/os/Environment.java': 'package android.os;public class Environment {public static java.io.File root;public static java.io.File getExternalStorageDirectory(){return root;}}',
        'android/system/ErrnoException.java': 'package android.system;public class ErrnoException extends Exception {}',
        'android/system/Os.java': 'package android.system;public class Os {public static final java.util.Map<String,String> env=new java.util.HashMap<>();public static void setenv(String k,String v,boolean o)throws ErrnoException{env.put(k,v);}}',
        'android/content/Intent.java': '''package android.content;public class Intent {
 public static final int FLAG_ACTIVITY_NEW_TASK=1,FLAG_ACTIVITY_SINGLE_TOP=2;
 public final java.util.Map<String,String> extras=new java.util.HashMap<>();public String component;public Intent(){}public Intent(Intent old){extras.putAll(old.extras);component=old.component;}public void removeExtra(String k){extras.remove(k);}
 public Intent putExtra(String k,String v){extras.put(k,v);return this;}public String getStringExtra(String k){return extras.get(k);}
 public Intent setClassName(String p,String c){component=c;return this;}public Intent addFlags(int f){return this;}}''',
        'android/content/res/AssetManager.java': '''package android.content.res;public class AssetManager {
 public static final java.util.Map<String,byte[]> files=new java.util.HashMap<>();
 public java.io.InputStream open(String path)throws java.io.IOException{byte[] b=files.get(path);if(b==null)throw new java.io.FileNotFoundException(path);return new java.io.ByteArrayInputStream(b);}}''',
        'android/content/pm/ApplicationInfo.java': 'package android.content.pm;public class ApplicationInfo {public String nativeLibraryDir="platform-libs";}',
        'android/content/pm/PackageManager.java': 'package android.content.pm;public class PackageManager {public static class NameNotFoundException extends Exception {}public static class Info {public long lastUpdateTime=42;}public Info getPackageInfo(String p,int f)throws NameNotFoundException{return new Info();}}',
        'android/content/res/Resources.java': 'package android.content.res;public class Resources {public static class Metrics {public float density=1;}public Metrics getDisplayMetrics(){return new Metrics();}}',
        'android/content/Context.java': '''package android.content;public class Context {
 public android.content.res.AssetManager getAssets(){return new android.content.res.AssetManager();}
 public java.io.File getFilesDir(){java.io.File f=new java.io.File(android.os.Environment.root,"private");f.mkdirs();return f;}
 public android.content.pm.PackageManager getPackageManager(){return new android.content.pm.PackageManager();}
 public String getPackageName(){return "org.sims2.port";}public Context getApplicationContext(){return this;}
 public android.content.pm.ApplicationInfo getApplicationInfo(){return new android.content.pm.ApplicationInfo();}
 public android.content.res.Resources getResources(){return new android.content.res.Resources();}}''',
        'android/content/DialogInterface.java': 'package android.content;public interface DialogInterface {interface OnClickListener {void onClick(DialogInterface d,int w);}interface OnCancelListener {void onCancel(DialogInterface d);}}',
        'android/R.java': 'package android;public class R {public static class id {public static final int content=1;}public static class attr {public static final int progressBarStyleHorizontal=1;}public static class string {public static final int ok=1;}}',
        'org/sims2/port/R.java': 'package org.sims2.port;public class R {public static class style {public static final int PortGame=1;}public static class string {public static final int loading=1,unpacking_engine=2,neighborhood_backup_progress=99,engine_start_failed=3,stories_engine_exit_code=4;}}',
        'android/view/View.java': 'package android.view;public class View {}',
        'android/widget/FrameLayout.java': 'package android.widget;public class FrameLayout extends android.view.View {public FrameLayout(Object c){}}',
        'android/widget/LinearLayout.java': 'package android.widget;public class LinearLayout extends android.view.View {public static final int VERTICAL=1;public LinearLayout(Object c){}public void setOrientation(int i){}public void setGravity(int g){}public void setBackgroundColor(int c){}public void setPadding(int a,int b,int c,int d){}public void addView(android.view.View v){}}',
        'android/widget/TextView.java': 'package android.widget;public class TextView extends android.view.View {public TextView(Object c){}public void setText(int i){}}',
        'android/widget/ProgressBar.java': 'package android.widget;public class ProgressBar extends android.view.View {public static int updates;public ProgressBar(Object c){}public ProgressBar(Object c,Object x,int s){}public void setIndeterminate(boolean b){}public void setMax(int i){}public void setProgress(int i){updates++;}}',
        'android/os/Looper.java': 'package android.os;public class Looper {public static Looper getMainLooper(){return new Looper();}}',
        'android/os/Handler.java': '''package android.os;public class Handler {
 public static final java.util.Queue<Runnable> jobs=new java.util.concurrent.ConcurrentLinkedQueue<>();public Handler(Looper l){}
 public void post(Runnable r){jobs.add(r);}public void postDelayed(Runnable r,long m){jobs.add(r);}
 public void removeCallbacks(Runnable r){jobs.removeIf(j->j==r);}public static void tick(){Runnable r=jobs.poll();if(r!=null)r.run();}}''',
        'android/window/OnBackInvokedDispatcher.java': 'package android.window;public class OnBackInvokedDispatcher {public Runnable back;public void registerOnBackInvokedCallback(int priority,Runnable r){back=r;}}',
        'android/app/Activity.java': '''package android.app;public class Activity extends android.content.Context {
 private final android.window.OnBackInvokedDispatcher backs=new android.window.OnBackInvokedDispatcher();public android.window.OnBackInvokedDispatcher getOnBackInvokedDispatcher(){return backs;}
 public static android.content.Intent started;private android.content.Intent intent=new android.content.Intent();public boolean finished,changing;public int taskId=42;
 public android.content.Intent getIntent(){return intent;}public void startActivity(android.content.Intent i){started=i;}
 public void setIntent(android.content.Intent i){intent=i;}public int getTaskId(){return taskId;}public void recreate(){}public boolean isChangingConfigurations(){return changing;}public void onBackPressed(){finish();}public void finish(){finished=true;}public boolean isFinishing(){return finished;}public boolean isDestroyed(){return false;}
 public android.view.View findViewById(int i){return new android.widget.FrameLayout(this);}public void runOnUiThread(Runnable r){r.run();}
 public ClassLoader getClassLoader(){return getClass().getClassLoader();}public void setContentView(android.view.View v){}
 public void onUserInteraction(){}protected void onStop(){}protected void onResume(){}protected void onPause(){}protected void onSaveInstanceState(android.os.Bundle b){}protected void onCreate(android.os.Bundle b){}protected void onNewIntent(android.content.Intent i){}protected void onDestroy(){}
}''',
        'android/app/AlertDialog.java': '''package android.app;public class AlertDialog {public static String message;
 public static class Builder {public Builder(Object c){}public Builder setTitle(int i){return this;}
 public Builder setMessage(String s){message=s;return this;}public Builder setPositiveButton(int i,android.content.DialogInterface.OnClickListener l){return this;}
 public Builder setOnCancelListener(android.content.DialogInterface.OnCancelListener l){return this;}public AlertDialog show(){return new AlertDialog();}}}''',
        'dalvik/system/PathClassLoader.java': 'package dalvik.system;public class PathClassLoader extends ClassLoader {public PathClassLoader(String d,String p,ClassLoader c){super(c);}public String findLibrary(String n){return "engine";}}',
        'android/app/NativeActivity.java': '''package android.app;public class NativeActivity extends Activity {public void setTheme(int id){}
 public static int starts,restores;@Override protected void onCreate(android.os.Bundle state){
 assert getClassLoader() instanceof dalvik.system.PathClassLoader;
 if(((dalvik.system.PathClassLoader)getClassLoader()).findLibrary("engine").endsWith("libstoriesrestore.so")){restores++;return;}assert android.system.Os.env.get("PORT_OPTION_GAME_LANGUAGE").equals("russian");++starts;}}''',
        'org/sims2/port/launcher/NeighborhoodBackup.java': '''package org.sims2.port.launcher;
public class NeighborhoodBackup {
 public static boolean held; public static int attempts;
 public NeighborhoodBackup(java.io.File profile,String edition){assert held;}
 public static class Progress {public long copied,planned;}public enum Status {COMPLETE}
 public void recoverRestore()throws java.io.IOException{assert held;}
 public boolean hasLoadFailure(java.io.File files){return false;}public String holdReason(boolean failed){return null;}
 public Status mirror(long millis,Progress progress,Runnable checkpoint)throws java.io.IOException{assert held;checkpoint.run();return Status.COMPLETE;}
 public String beginSession()throws java.io.IOException{assert held;return null;}public void abandonSession(String previous)throws java.io.IOException{assert held;}public void finishSession()throws java.io.IOException{assert held;}
 public static class Guard implements AutoCloseable { public void close()throws java.io.IOException{held=false;} }
 public static synchronized Guard tryLock(java.io.File files){attempts++;if(held)return null;held=true;return new Guard();}
}''',
        'org/sims2/port/launcher/SaveImport.java': '''package org.sims2.port.launcher;
public class SaveImport {public static int recoveries;
 public static boolean recover(java.io.File profile){assert NeighborhoodBackup.held;recoveries++;return false;}
}''',
        'org/sims2/port/launcher/Launch.java': '''package org.sims2.port.launcher;public class Launch {
 public static final String EXTRA_DISTRIBUTION="launcher.distribution",EXTRA_RENDERER="renderer";
 public static String failed,problem,epoch="epoch";public static int attaches,starts,frames,exits,lastExit,opened;public static boolean resume;
 public static int releases,descriptors;public static boolean owner,archiveBad;
 public boolean released;
 public static Launch attachStories(android.app.Activity a){assert Thread.currentThread().getName().startsWith("stories-prepare-");attaches++;descriptors++;return new Launch();}
 public static void backupNotice(android.content.Context c,NeighborhoodBackup b){}
 public static boolean rejectRenderer;public static String rendererProblem(android.content.Context c,String edition,String renderer){return rejectRenderer?"Renderer not connected to this edition":null;}
 public static String storiesRequestEpoch(android.content.Context c){return epoch;}public void bindStoriesRequest(String e){}public String storiesHandoffProblem(){return problem;}public void transferStories(android.app.Activity a){}public void claimStoriesOwner()throws java.io.IOException{if(problem!=null)throw new java.io.IOException(problem);owner=true;}
 public static boolean storiesOwnerAlive(android.content.Context c,String id){return owner;}
 public synchronized void releaseStories(){if(!released){released=true;descriptors--;releases++;}owner=false;}
 public static boolean moveGameTaskToFront(android.app.Activity a,String c,int i){return resume;}
 public static void openLauncher(android.app.Activity a,String id){opened++;}
 public java.io.File folder(String p){return new java.io.File(android.os.Environment.root,"picked-install");}
 public String archiveProblem(){return archiveBad?"archive unavailable":null;}public String option(String k){return "russian";}public String renderer(){return "gles";}
 public static int rendererWrites;public String distribution(){return "petstories";}public void rendererFailed(String reason,boolean lost){rendererWrites++;failed=reason;}
 public void failed(String reason){failed=reason;}public void starting(){starts++;}
 public void firstFrame(android.widget.FrameLayout f){frames++;}public void exiting(int code,String next){exits++;lastExit=code;}}''',
        'org/sims2/port/GameAssets.java': '''package org.sims2.port;import java.io.*;class GameAssets {
 static File prepare(android.content.res.AssetManager a,File files)throws IOException{
 assert Thread.currentThread().getName().startsWith("stories-prepare-");
 File runtime=new File(files,"runtime");for(String id:new String[]{"petstories","lifestories"}){
 File f=new File(runtime,id+"/TSBin/"+(id.equals("petstories")?"SimsPS.exe":"SimsLS.exe"));f.getParentFile().mkdirs();java.nio.file.Files.write(f.toPath(),new byte[]{1});}return runtime;}}''',
        'org/sims2/port/NativeLibrary.java': '''package org.sims2.port;import java.io.*;class NativeLibrary {
 static void checkGraphReceipt(android.content.Context c,String edition,String library,String sha,long bytes,String generation)throws IOException{}
 static File graphFile(android.content.Context c,String library)throws IOException{return null;}
 static boolean developmentGraph(String library){return false;}
 static void pinPrepared(android.content.Context c,String library,File engine)throws IOException{}
 static int prepared;static volatile boolean blocked,override,ignoreInterrupts;static final byte[] bytes="packed engine fixture".getBytes(java.nio.charset.StandardCharsets.US_ASCII);
 static long[] progress(){return blocked?new long[]{1,2}:null;}
 static File prepare(android.content.Context a,String library)throws IOException{
 assert Thread.currentThread().getName().startsWith("stories-prepare-");
 assert android.os.Process.is64Bit()||System.holds>0;prepared++;
 while(blocked)try{Thread.sleep(1);}catch(InterruptedException e){if(!ignoreInterrupts)throw new IOException(e);}
 File f=new File(a.getFilesDir(),(override?"":"native/")+"lib"+library+".so");f.getParentFile().mkdirs();
 if(!f.exists())java.nio.file.Files.write(f.toPath(),bytes);return f;}}''',
        'org/sims2/port/SessionLog.java': 'package org.sims2.port;class SessionLog {static final String LOG="sims2.log";static void begin(Object a,java.io.File p){}static void append(java.io.File p,String line){}}',
        'org/sims2/port/Sims2PackInstaller.java': 'package org.sims2.port;class Sims2PackInstaller {static void installPending(java.io.File profile,java.io.File log){assert org.sims2.port.launcher.NeighborhoodBackup.held;}}',
        'org/sims2/port/GalleryHygiene.java': 'package org.sims2.port;class GalleryHygiene {static int profileScans;static void run(Object a,java.io.File p){profileScans++;}}',
        'org/sims2/port/StoriesEntryCheck.java': ENTRY_CHECK,
    }
    # Native owner presentation uses the same Android window boundary as the real activity.
    sources.update({
        'android/os/Build.java': 'package android.os;public class Build {public static class VERSION {public static int SDK_INT=36;}}',
        'android/view/Gravity.java': 'package android.view;public class Gravity {public static final int CENTER=17,FILL=119;}',
        'android/view/WindowManager.java': 'package android.view;public interface WindowManager {class LayoutParams {public static final int LAYOUT_IN_DISPLAY_CUTOUT_MODE_SHORT_EDGES=1,FLAG_KEEP_SCREEN_ON=128;public int layoutInDisplayCutoutMode,flags;}}',
        'android/view/WindowInsets.java': 'package android.view;public class WindowInsets {public static class Type {public static int systemBars(){return 7;}}}',
        'android/view/WindowInsetsController.java': 'package android.view;public class WindowInsetsController {public static final int BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE=2;public void setSystemBarsBehavior(int b){}public void hide(int types){}}',
        'android/view/Window.java': 'package android.view;public class Window {final View decor=new View();final WindowManager.LayoutParams attributes=new WindowManager.LayoutParams();public void addFlags(int flags){attributes.flags|=flags;}public View getDecorView(){return decor;}public WindowManager.LayoutParams getAttributes(){return attributes;}public void setAttributes(WindowManager.LayoutParams a){}public WindowInsetsController getInsetsController(){return new WindowInsetsController();}}',
        'android/view/View.java': '''package android.view;public class View {
 public static final int SYSTEM_UI_FLAG_HIDE_NAVIGATION=2,SYSTEM_UI_FLAG_FULLSCREEN=4,SYSTEM_UI_FLAG_IMMERSIVE_STICKY=4096,SYSTEM_UI_FLAG_LAYOUT_STABLE=256,SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION=512,SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN=1024;
 public interface VisibilityListener {void changed(int v);}public interface InsetsListener {WindowInsets apply(View v,WindowInsets i);}
 public void setSystemUiVisibility(int v){}public void setOnSystemUiVisibilityChangeListener(VisibilityListener l){}public void setOnApplyWindowInsetsListener(InsetsListener l){}
 public boolean post(Runnable r){android.os.Handler.jobs.add(r);return true;}public Object getWindowToken(){return this;}
}''',
        'android/graphics/drawable/ColorDrawable.java': 'package android.graphics.drawable;public class ColorDrawable {public ColorDrawable(int color){}}',
        'android/widget/PopupWindow.java': '''package android.widget;public class PopupWindow {
 boolean showing;public PopupWindow(android.view.View v,int w,int h,boolean f){}public void setBackgroundDrawable(android.graphics.drawable.ColorDrawable d){}public void setClippingEnabled(boolean b){}
 public void dismiss(){showing=false;}public boolean isShowing(){return showing;}public void showAtLocation(android.view.View v,int gravity,int x,int y){showing=true;}
}''',
        'android/widget/TextView.java': 'package android.widget;public class TextView extends android.view.View {public TextView(Object c){}public void setText(int i){}public void setText(String s){}public void setTextColor(int c){}public void setBackgroundColor(int c){}public void setTextSize(int s){}public void setGravity(int g){}}',
    })
    sources['org/sims2/port/GamePreferences.java'] = sources['org/sims2/port/GamePreferences.java'].replace('static String systemLanguage(', 'static final String NEIGHBORHOOD_BACKUPS="neighborhood_backups";static boolean backUpNeighborhoods(String value){return false;}static void initControls(android.content.Context c){}static int uiScaleChoice(){return 0;}static String systemLanguage(')
    sources['org/sims2/port/StoriesInput.java'] = 'package org.sims2.port;class StoriesInput {static boolean nativeNeighborhoodActive(boolean input){return true;}static void nativeNeighborhoodBackground(){}static boolean unavailable;static String nativeCapabilities(){if(unavailable)throw new UnsatisfiedLinkError("older engine");return "fixture";}}'
    sources['android/util/Log.java'] = 'package android.util;public class Log {public static int w(String t,String s,Throwable e){return 0;}}'
    sources['org/sims2/port/GameAlert.java'] = 'package org.sims2.port;class GameAlert {void receive(android.app.Activity a,org.sims2.port.launcher.Launch l,String edition,byte[] text,boolean fatal){}void onExit(org.sims2.port.launcher.Launch l){}}'
    sources['org/sims2/port/StoriesControls.java'] = 'package org.sims2.port;class StoriesControls {static int created;StoriesControls(android.app.Activity a,org.sims2.port.launcher.Launch l){++created;}void show(){}void focus(boolean f){}void pause(){}void close(){}void back(){}void lowMemory(){}boolean key(android.view.KeyEvent e){return false;}boolean motion(android.view.MotionEvent e){return false;}}'
    sources['android/content/ComponentCallbacks2.java'] = 'package android.content;public interface ComponentCallbacks2 {int TRIM_MEMORY_RUNNING_LOW=10;}'
    sources['android/app/Activity.java'] = sources['android/app/Activity.java'].replace('public ClassLoader getClassLoader()', 'public void onLowMemory(){}public void onTrimMemory(int level){}public ClassLoader getClassLoader()')
    sources['android/view/KeyEvent.java'] = 'package android.view;public class KeyEvent {}'
    sources['android/view/MotionEvent.java'] = 'package android.view;public class MotionEvent {}'
    sources['android/app/Activity.java'] = sources['android/app/Activity.java'].replace('public ClassLoader getClassLoader()', 'public boolean dispatchKeyEvent(android.view.KeyEvent e){return false;}public boolean dispatchGenericMotionEvent(android.view.MotionEvent e){return false;}public ClassLoader getClassLoader()')
    sources['android/content/Context.java'] = sources['android/content/Context.java'].replace('public String getPackageName()', 'public java.io.File getCacheDir(){return getFilesDir();}public String getPackageName()')
    sources['android/app/Activity.java'] = sources['android/app/Activity.java'].replace(
        'public ClassLoader getClassLoader()', 'private final android.view.Window window=new android.view.Window();public android.view.Window getWindow(){return window;}public boolean hasWindowFocus(){return true;}public void onWindowFocusChanged(boolean f){}public String getString(int id){return "Loading";}public final String getString(int id,Object...args){return args.length==0?getString(id):java.util.Arrays.toString(args);}public ClassLoader getClassLoader()')
    sources['org/sims2/port/launcher/Launch.java'] = sources['org/sims2/port/launcher/Launch.java'].replace(
        'public String renderer(){return "gles";}', 'public static String selectedRenderer="gles";public String renderer(){return selectedRenderer;}')
    sources['android/app/NativeActivity.java'] = sources['android/app/NativeActivity.java'].replace(
        '++starts;', 'assert android.system.Os.env.get("PORT_RENDERER").equals(org.sims2.port.launcher.Launch.selectedRenderer);assert getIntent().getStringExtra("renderer").equals(org.sims2.port.launcher.Launch.selectedRenderer);++starts;')
    with tempfile.TemporaryDirectory(prefix="stories-entry-") as temporary:
        out = Path(temporary); paths = []
        for name, body in sources.items():
            path = out / name; path.parent.mkdir(parents=True, exist_ok=True); path.write_text(body, encoding="utf-8"); paths.append(str(path))
        paths += [str(ROOT / "android/app/src/org/sims2/port" / name) for name in
                  ("StoriesEngine.java", "StoriesEntryActivity.java", "StoriesActivity.java", "PetStoriesActivity.java",
                   "LifeStoriesActivity.java", "PetStoriesNativeActivity.java", "LifeStoriesNativeActivity.java")]
        subprocess.run([str(JDK / "bin/javac.exe"), "--release", "8", "-d", str(out), *paths], check=True)
        subprocess.run([str(JDK / "bin/java.exe"), "-ea", "-cp", str(out), "org.sims2.port.StoriesEntryCheck", str(out / "external")], check=True)


ENTRY_CHECK = r'''package org.sims2.port;
import java.io.*;import java.nio.file.*;import java.util.*;import org.sims2.port.launcher.Launch;
public class StoriesEntryCheck {
 static void receipt(String edition,String abi,boolean ready,boolean holds)throws Exception{
  Properties p=new Properties();p.setProperty("format","2");p.setProperty("edition",edition);p.setProperty("abi",abi);
  String library=edition.equals("petstories")?"libsimsps.so":"libsimsls.so";p.setProperty("library",library);
  File bytes=new File(android.os.Environment.root,"bytes");bytes.getParentFile().mkdirs();Files.write(bytes.toPath(),NativeLibrary.bytes);
  String sha=StoriesEngine.sha256(bytes);p.setProperty("sha256",sha);p.setProperty("bytes",Integer.toString(NativeLibrary.bytes.length));
  p.setProperty("bootstrap",ready?"1":"0");p.setProperty("arm32Ready",holds?"1":"0");ByteArrayOutputStream out=new ByteArrayOutputStream();p.store(out,null);
  android.content.res.AssetManager.files.put("stories/"+edition+"/"+abi+".properties",out.toByteArray());
  android.content.res.AssetManager.files.put((abi.equals("arm64")?"native/":"native/armeabi-v7a/")+"index.txt",
   (library+" "+NativeLibrary.bytes.length+" "+sha+" 1024 12\n").getBytes("US-ASCII"));
 }
 static void start(StoriesEntryActivity entry){entry.onCreate(null);entry.onResume();}
 static void drain()throws Exception{
  long until=System.currentTimeMillis()+5000;
  while(android.app.Activity.started==null&&android.app.AlertDialog.message==null&&System.currentTimeMillis()<until){android.os.Handler.tick();Thread.sleep(1);}
  assert android.app.Activity.started!=null||android.app.AlertDialog.message!=null:"entry did not finish";
 }
 static void reset(){Launch.rejectRenderer=false;Launch.selectedRenderer="gles";android.app.Activity.started=null;android.app.AlertDialog.message=null;Launch.failed=null;Launch.problem=null;Launch.resume=false;NativeLibrary.override=false;}
 public static void main(String[] args)throws Exception{
  android.os.Environment.root=new File(args[0]);receipt("petstories","arm64",false,false);
  start(new PetStoriesActivity());drain();
  assert Launch.failed.contains("bootstrap adapter")&&android.app.NativeActivity.starts==0&&NativeLibrary.prepared==0;
  assert !new File(args[0],"Sims2").exists();
  reset();Launch.rejectRenderer=true;PetStoriesActivity unsupported=new PetStoriesActivity();unsupported.getIntent().putExtra("renderer","vulkan");start(unsupported);drain();
  assert android.app.AlertDialog.message.contains("not connected")&&NativeLibrary.prepared==0;
  reset();android.os.Process.wide=false;start(new PetStoriesActivity());drain();assert Launch.failed.contains("no arm32 engine");
  reset();receipt("petstories","arm32",true,false);start(new PetStoriesActivity());drain();assert Launch.failed.contains("guest image holds");
  reset();android.os.Process.wide=true;receipt("petstories","arm64",true,false);NativeLibrary.override=true;
  start(new PetStoriesActivity());drain();assert Launch.failed.contains("development overrides");
  reset();Launch.selectedRenderer="vulkan";NativeLibrary.blocked=true;PetStoriesActivity entry=new PetStoriesActivity();entry.getIntent().putExtra("renderer","vulkan");entry.getIntent().putExtra("userdata","userdata-qa-fixture");start(entry);
  for(int i=0;i<20;i++){android.os.Handler.tick();Thread.sleep(1);}assert android.widget.ProgressBar.updates>0;NativeLibrary.blocked=false;drain();
  assert android.app.Activity.started.component.equals("org.sims2.port.PetStoriesNativeActivity")&&entry.finished;
  assert android.app.Activity.started.getStringExtra("renderer").equals("vulkan");
  StoriesInput.unavailable=true;int oldControls=StoriesControls.created;
  PetStoriesNativeActivity owner=new PetStoriesNativeActivity();owner.setIntent(android.app.Activity.started);owner.onCreate(null);
  assert StoriesControls.created==oldControls;StoriesInput.unavailable=false;assert (owner.getWindow().getAttributes().flags&android.view.WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)!=0;
  assert android.app.NativeActivity.starts==1&&Launch.starts==1;
  assert org.sims2.port.launcher.SaveImport.recoveries>0&&org.sims2.port.launcher.NeighborhoodBackup.held;
  assert android.system.Os.env.get("PORT_STORIES_PROFILE").endsWith("petstories-userdata-qa-fixture");
  assert android.system.Os.env.get("PORT_STORIES_DATA").endsWith("picked-install");
  assert android.system.Os.env.get("PORT_STORIES_LOG").replace(File.separatorChar,'/').endsWith("petstories-userdata-qa-fixture/sims2.log");
  owner.storiesFirstFrame();
  int attaches=Launch.attaches,prepared=NativeLibrary.prepared;Launch.resume=true;PetStoriesActivity duplicate=new PetStoriesActivity();duplicate.onCreate(null);
  assert duplicate.finished&&Launch.attaches==attaches&&NativeLibrary.prepared==prepared&&android.app.NativeActivity.starts==1;
  owner.storiesExited(68);assert !org.sims2.port.launcher.NeighborhoodBackup.held;assert Launch.frames==1&&Launch.lastExit==68&&Launch.failed.contains("68")&&!Launch.owner&&Launch.descriptors==0;
  reset();File engine=new File(entry.getFilesDir(),"native/libsimsps.so");engine.setWritable(true);byte[] wrong=NativeLibrary.bytes.clone();wrong[0]^=1;Files.write(engine.toPath(),wrong);
  start(new PetStoriesActivity());drain();assert Launch.failed.contains("packed SHA-256");
  reset();Launch.selectedRenderer="vulkan";android.os.Process.wide=false;receipt("lifestories","arm32",true,true);LifeStoriesActivity lifeEntry=new LifeStoriesActivity();lifeEntry.getIntent().putExtra("renderer","vulkan");start(lifeEntry);drain();
  assert android.app.Activity.started.component.equals("org.sims2.port.LifeStoriesNativeActivity")&&System.holds==1;
  assert android.app.Activity.started.getStringExtra("renderer").equals("vulkan");
  File once=GamePreferences.launcherFlag(lifeEntry,GamePreferences.MINIMAL_GRAPHICS_ONCE);Files.write(once.toPath(),new byte[]{49});
  LifeStoriesNativeActivity ls=new LifeStoriesNativeActivity();ls.setIntent(android.app.Activity.started);ls.onCreate(null);assert (ls.getWindow().getAttributes().flags&android.view.WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)!=0;
  assert android.system.Os.env.get("PORT_OPTION_MINIMAL_GRAPHICS").equals("1");
  assert android.system.Os.env.get("PORT_MINIMAL_GRAPHICS_ONCE").equals(once.getAbsolutePath());
  Files.delete(once.toPath());ls.storiesExited(0);
  assert GalleryHygiene.profileScans==0;
  reset();android.os.Process.wide=true;receipt("petstories","arm64",true,false);File ps=new File(entry.getFilesDir(),"native/libsimsps.so");ps.setWritable(true);Files.write(ps.toPath(),NativeLibrary.bytes);
  // Back abandons A; B cannot consume its profile or descriptor.
  NativeLibrary.blocked=true;PetStoriesActivity a=new PetStoriesActivity();a.getIntent().putExtra("userdata","userdata-qa-A");start(a);
  for(int i=0;i<20;i++){android.os.Handler.tick();Thread.sleep(1);}a.onBackPressed();assert Launch.descriptors==0; a.onDestroy();
  PetStoriesActivity b=new PetStoriesActivity();b.getIntent().putExtra("userdata","userdata-qa-B");start(b);NativeLibrary.blocked=false;drain();
  assert android.app.Activity.started.getStringExtra("userdata").equals("userdata-qa-B");
  PetStoriesNativeActivity bOwner=new PetStoriesNativeActivity();bOwner.setIntent(android.app.Activity.started);bOwner.onCreate(null);
  assert android.system.Os.env.get("PORT_STORIES_PROFILE").endsWith("petstories-userdata-qa-B");bOwner.storiesExited(0);assert Launch.descriptors==0;
  // Configuration recreation reattaches to exactly the saved request; stopped entries never hand off.
  reset();NativeLibrary.blocked=true;PetStoriesActivity c=new PetStoriesActivity();start(c);android.os.Bundle saved=new android.os.Bundle();c.onSaveInstanceState(saved);c.onPause();c.changing=true;c.onDestroy();
  int count=Launch.attaches;PetStoriesActivity recreated=new PetStoriesActivity();recreated.onCreate(saved);NativeLibrary.blocked=false;
  for(int i=0;i<50;i++){android.os.Handler.tick();Thread.sleep(1);}assert android.app.Activity.started==null;
  recreated.onResume();drain();assert Launch.attaches<=count+1;
  PetStoriesNativeActivity cOwner=new PetStoriesNativeActivity();cOwner.setIntent(android.app.Activity.started);cOwner.onCreate(null);cOwner.storiesExited(0);assert Launch.descriptors==0;
  // A stale task/private intent has no live handoff: the no-game bridge starts fresh preparation.
  reset();int nativeStarts=android.app.NativeActivity.starts;PetStoriesNativeActivity cold=new PetStoriesNativeActivity();cold.getIntent().putExtra("userdata","userdata-qa-cold");cold.onCreate(null);
  assert android.app.NativeActivity.starts==nativeStarts&&android.app.NativeActivity.restores==1&&cold.finished;
  assert android.app.Activity.started.component.equals("org.sims2.port.PetStoriesActivity")&&Launch.descriptors==0;
  reset();Launch.archiveBad=true;start(new PetStoriesActivity());drain();assert Launch.failed.contains("archive unavailable")&&Launch.descriptors==0;Launch.archiveBad=false;
  reset();NativeLibrary.blocked=true;PetStoriesActivity inflight=new PetStoriesActivity();start(inflight);
  PetStoriesNativeActivity oldRestore=new PetStoriesNativeActivity();oldRestore.getIntent().putExtra("userdata","userdata-qa-oldA");oldRestore.onCreate(null);
  assert oldRestore.finished&&android.app.Activity.started==null;inflight.onBackPressed();inflight.onDestroy();NativeLibrary.blocked=false;
  // C: Android restores dead A before delivering B; verified pending B must win.
  reset();PetStoriesActivity fresh=new PetStoriesActivity();fresh.getIntent().putExtra("userdata","userdata-qa-newB");start(fresh);drain();
  android.content.Intent bIntent=android.app.Activity.started;PetStoriesNativeActivity retained=new PetStoriesNativeActivity();retained.getIntent().putExtra("userdata","userdata-qa-oldA").putExtra(StoriesEntryActivity.REQUEST,"dead-A");retained.onCreate(null);
  assert retained.getIntent().getStringExtra("userdata").equals("userdata-qa-newB");
  assert android.system.Os.env.get("PORT_STORIES_PROFILE").endsWith("petstories-userdata-qa-newB");retained.onNewIntent(bIntent);
  // E: a live owner with an unmovable task consumes entry without another attach or preparation.
  int beforeAttach=Launch.attaches,beforePrepare=NativeLibrary.prepared,beforeOpen=Launch.opened;Launch.resume=false;
  PetStoriesActivity unmovable=new PetStoriesActivity();unmovable.onCreate(null);
  assert unmovable.finished&&Launch.attaches==beforeAttach&&NativeLibrary.prepared==beforePrepare&&Launch.opened==beforeOpen+1;
  retained.storiesExited(0);assert Launch.descriptors==0;
  // E: reject a previously prepared handoff delivered to a live owner and close its descriptor.
  reset();PetStoriesActivity pending=new PetStoriesActivity();start(pending);drain();android.content.Intent rejected=android.app.Activity.started;
  assert Launch.descriptors==1;retained.onNewIntent(rejected);assert Launch.descriptors==0;
  // D: suspension plus launcher switch/import invalidation refuses handoff and releases the FD.
  reset();NativeLibrary.blocked=true;PetStoriesActivity suspended=new PetStoriesActivity();start(suspended);suspended.onPause();NativeLibrary.blocked=false;
  for(int i=0;i<50;i++){android.os.Handler.tick();Thread.sleep(1);}assert android.app.Activity.started==null;
  Launch.problem="Stories request was invalidated";suspended.onResume();drain();assert Launch.failed.contains("invalidated")&&Launch.descriptors==0;
  // Recheck at native claim too, after entry-to-owner scheduling.
  reset();PetStoriesActivity late=new PetStoriesActivity();start(late);drain();android.content.Intent lateIntent=android.app.Activity.started;
  Launch.problem="Mounted Stories data changed";PetStoriesNativeActivity lateOwner=new PetStoriesNativeActivity();lateOwner.setIntent(lateIntent);lateOwner.onCreate(null);
  assert !Launch.owner&&Launch.descriptors==0;
  // D: a job queued behind an uninterruptible unpack keeps its creation epoch.
  reset();NativeLibrary.ignoreInterrupts=true;NativeLibrary.blocked=true;PetStoriesActivity queueA=new PetStoriesActivity();start(queueA);
  int beforeQueued=NativeLibrary.prepared;for(int i=0;i<50&&NativeLibrary.prepared==beforeQueued;i++){android.os.Handler.tick();Thread.sleep(1);}
  PetStoriesActivity queueB=new PetStoriesActivity();start(queueB);int attachedBefore=Launch.attaches;Launch.epoch="new-generation";NativeLibrary.blocked=false;
  drain();assert android.app.AlertDialog.message.contains("invalidated")&&Launch.attaches==attachedBefore&&Launch.descriptors==0;
  NativeLibrary.ignoreInterrupts=false;Launch.epoch="epoch";
  reset();PetStoriesActivity cancelledHandoff=new PetStoriesActivity();start(cancelledHandoff);drain();cancelledHandoff.onBackPressed();
  assert Launch.descriptors==0;android.app.Activity.started=null;PetStoriesNativeActivity staleAfterBack=new PetStoriesNativeActivity();
  staleAfterBack.getIntent().putExtra("userdata","userdata-qa-oldA");staleAfterBack.onCreate(null);
  assert staleAfterBack.finished&&android.app.Activity.started==null&&Launch.descriptors==0;
  // Preserve a native failure record; Java writes only when native could not record it.
  for(boolean recorded:new boolean[]{true,false}){
   reset();PetStoriesActivity failing=new PetStoriesActivity();start(failing);drain();
   PetStoriesNativeActivity failingOwner=new PetStoriesNativeActivity();failingOwner.setIntent(android.app.Activity.started);failingOwner.onCreate(null);
   int writes=Launch.rendererWrites,opens=Launch.opened,kills=android.os.Process.kills;
   failingOwner.storiesRendererFailed("vkCreateDevice: test",false,recorded);
   assert Launch.rendererWrites==writes+(recorded?0:1)&&Launch.opened==opens+1&&android.os.Process.kills==kills+1&&failingOwner.finished;
   failingOwner.onDestroy();assert Launch.descriptors==0&&org.sims2.port.launcher.NeighborhoodBackup.held;
   failingOwner.storiesExited(1);assert !org.sims2.port.launcher.NeighborhoodBackup.held;
  }
  System.out.println("PASS Stories renderer failure preserves native record, uses Java fallback only when missing, opens launcher and ends process");
  System.out.println("PASS retained A/new B handoff, live move failure, rejected FD cleanup and invalidated suspended/late native handoffs");
  System.out.println("PASS Back/request binding, config reattachment, stopped handoff, cold owner restoration, single off-thread archive ownership and refusal cleanup");
  System.out.println("PASS normal-entry refusals, worker/progress, packed hash/path binding, private handoff/env, live-owner resume, exit 68 and edition-driven ARMv7 readiness");
 }
}'''
