"""Execute launcher task resumption, switch dialogs and the duplicate onCreate guard on the JVM."""
import json
from pathlib import Path
import re
import subprocess
import tempfile

from check_touch import JDK, ROOT, method

LAUNCHER = ROOT / 'android/launcher/android/src/port/launcher'
APP = ROOT / 'android/app/src/org/sims2/port'
PKG = 'org/sims2/port/launcher/'


def main():
    launch = (LAUNCHER / 'Launch.java').read_text(encoding='utf-8')
    launcher = (LAUNCHER / 'LauncherActivity.java').read_text(encoding='utf-8')
    game = (APP / 'GameActivity.java').read_text(encoding='utf-8')
    signatures = ('    static synchronized boolean engineOwnerAlive(', '    static boolean processRunning(', '    private static boolean gameTask(',
                  '    private static boolean gameComponent(', '    static boolean running(',
                  '    public static boolean moveGameTaskToFront(', '    static String taskActivity(', '    static String process(',
                  '    static boolean alive(', '    static boolean resume(')
    launch_methods = '\n'.join(method(launch, sig) for sig in signatures)
    dialog_methods = '\n'.join(method(launcher, sig) for sig in (
        '    private android.app.ActivityManager.RunningAppProcessInfo otherGameProcess(',
        '    private boolean offerGameSwitch(', '    private boolean showGameSwitch(',
        '    private void waitForGameExit(', '    private void waitForOtherGame('))
    create = method(game, '    @Override protected void onCreate(')
    # Execute the actual entry prefix, replacing the large UI/engine setup with a counted boundary.
    prefix = create[:create.index('        GamePreferences.initControls(this);')]
    assert 'if(returnToEngineOwner())return;' in prefix
    assert create.index('returnToEngineOwner()') < create.index('Launch.attach(this)')
    assert game.index('engineOwner = this;') < game.index('engineStarted = nativeStart(')
    release = method(game, '    private void releaseStartup(')
    cleanup = method(game, '    private void cleanupStartup(')
    assert cleanup.index('abandonSession(') < cleanup.index('closeBackupLock(lock)') < cleanup.index('runOnUiThread(this::releaseStartup)')
    assert 'keepCurrentTask' not in launch and 'finishAndRemoveTask' not in launch
    assert 'FLAG_ACTIVITY_NEW_TASK' in method(launch, '    static void start(')
    assert 'FLAG_ACTIVITY_CLEAR_TASK' in method(launch, '    public static void openLauncher(Activity activity, String distribution, boolean play)')
    assert 'rendererFailed' in launch and 'android.os.Process.killProcess(android.os.Process.myPid())' in launch
    assert 'recreate();' in method(game, '    private void showUnpacking(')

    stubs = {
        'android/os/Bundle.java': 'package android.os; public class Bundle {}',
        'android/os/Process.java': '''package android.os; public class Process {
            public static int killed; public static int myUid(){return 1000;}public static int myPid(){return 42;}
            public static void killProcess(int pid){killed=pid;}}''',
        'android/os/SystemClock.java': 'package android.os;public class SystemClock {public static long now; public static long elapsedRealtime(){return now;}}',
        'android/util/Log.java': 'package android.util;public class Log {public static int w(String t,String s){return 0;}}',
        'android/content/ComponentName.java': '''package android.content; public class ComponentName {
            final String pkg,cls;public ComponentName(String p,String c){pkg=p;cls=c;}
            public String getPackageName(){return pkg;}public String getClassName(){return cls;}}''',
        'android/content/pm/PackageManager.java': '''package android.content.pm;public class PackageManager {
            public static class NameNotFoundException extends Exception {}
            public static class Info {public String processName;}
            public Info getActivityInfo(android.content.ComponentName c,int f)throws NameNotFoundException {
                Info i=new Info();i.processName="org.sims2.port"+(c.getClassName().endsWith("CastawayActivity")?":castaway":c.getClassName().endsWith("PetStoriesActivity")?":petstories":c.getClassName().endsWith("LifeStoriesActivity")?":lifestories":"");return i;}}''',
        'android/content/Context.java': '''package android.content;public class Context {
            public static final String ACTIVITY_SERVICE="activity";
            public Object getSystemService(String key){return android.app.ActivityManager.instance;}
            public String getPackageName(){return "org.sims2.port";}
            public android.content.pm.PackageManager getPackageManager(){return new android.content.pm.PackageManager();}}''',
        'android/content/DialogInterface.java': '''package android.content;public interface DialogInterface {
            interface OnClickListener {void onClick(DialogInterface d,int w);}
            interface OnCancelListener {void onCancel(DialogInterface d);}}''',
        'android/app/Activity.java': '''package android.app;public class Activity extends android.content.Context {
            public int taskId=99,finishes,starts;public boolean destroyed;
            public int getTaskId(){return taskId;} public boolean isDestroyed(){return destroyed;}
            public boolean isFinishing(){return finishes>0;}public void finish(){finishes++;}
            public void setTheme(int id){} protected void onCreate(android.os.Bundle b){} }''',
        'android/app/ActivityManager.java': '''package android.app;import java.util.*;public class ActivityManager {
            public static final ActivityManager instance=new ActivityManager();public boolean throwTasks;
            public static class RecentTaskInfo {public int id,persistentId,numActivities=1;public android.content.ComponentName baseActivity,topActivity;}
            public static class AppTask {public final RecentTaskInfo info=new RecentTaskInfo();public int moves;public boolean fail;
                public RecentTaskInfo getTaskInfo(){return info;}public void moveToFront(){if(fail)throw new IllegalArgumentException();moves++;}}
            public static class RunningAppProcessInfo {public int uid=1000,pid=100;public String processName;
                public RunningAppProcessInfo(String n){processName=n;}}
            public final List<AppTask> tasks=new ArrayList<>();public final List<RunningAppProcessInfo> processes=new ArrayList<>();
            public List<AppTask> getAppTasks(){if(throwTasks)throw new SecurityException();return tasks;}
            public List<RunningAppProcessInfo> getRunningAppProcesses(){return processes;}}''',
        'android/app/AlertDialog.java': '''package android.app;import android.content.DialogInterface.*;public class AlertDialog {
            public static class Builder {public String message;public OnClickListener positive,neutral,negative;
                public Builder setTitle(String s){return this;}public Builder setMessage(String s){message=s;return this;}
                public Builder setPositiveButton(String s,OnClickListener l){positive=l;return this;}
                public Builder setNeutralButton(String s,OnClickListener l){neutral=l;return this;}
                public Builder setNegativeButton(String s,OnClickListener l){negative=l;return this;}
                public Builder setOnCancelListener(OnCancelListener l){return this;}}}''',
        PKG + 'Install.java': 'package org.sims2.port.launcher;class Install {static boolean stories(String id){return id.equals("petstories")||id.equals("lifestories");}}',
        PKG + 'Spec.java': '''package org.sims2.port.launcher;import java.util.*;public class Spec {
            final List<Distribution> distributions=new ArrayList<>();public static class Distribution {
                String activity,id,title,nativeActivity;Distribution(String i,String c){id=i;title=i;activity=c;}}}''',
        PKG + 'Texts.java': '''package org.sims2.port.launcher;class Texts {
            static final int SWITCH_TITLE=0,SWITCH_NO_TASK=1,SWITCH_WARNING=2,SWITCH_START=3,PLAY=4,
                SWITCH_WAIT=5,CANCEL=6,SWITCH_RETURN=7,SWITCH_TIMEOUT=8;
            static String of(android.content.Context c,String s){return s;}
            static String t(android.content.Context c,int id){return "text:"+id;}
            static String fmt(android.content.Context c,int id,Object...args){return t(c,id);}}''',
        PKG + 'State.java': '''package org.sims2.port.launcher;class State {static final java.io.File dir=new java.io.File(System.getenv("TEMP"),"engine-owner-"+System.nanoTime());static {dir.mkdirs();}static java.io.File folder(android.content.Context c){return dir;}}''',
        PKG + 'Launch.java': '''package org.sims2.port.launcher;import android.app.*;import android.content.*;import android.content.pm.*;import java.util.*;import java.io.*;
            public class Launch {public static int opened;
            public static final Set<String> owners=new HashSet<>();
            public static boolean storiesOwnerAlive(Context c,String id){return owners.contains(id);}

            public static void openLauncher(Activity a,String id){opened++;}
            ''' + launch_methods + '\n}',
        PKG + 'SwitchCheck.java': '''package org.sims2.port.launcher;import java.util.*;import android.app.*;import android.content.*;
            public class SwitchCheck extends Activity {
            final Spec spec=new Spec();boolean switchShowing;int starts,timeouts;String busy;
            static class Ui {AlertDialog.Builder shown;AlertDialog.Builder dialog(){return new AlertDialog.Builder();}
                void show(AlertDialog.Builder b){shown=b;}}
            final Ui ui=new Ui();static class Handler {final List<Runnable> jobs=new ArrayList<>();
                void postDelayed(Runnable job,long ms){jobs.add(job);}}final Handler handler=new Handler();
            void setBusy(int section,String s){busy=s;}void setBusy(String s){busy=s;}
            boolean startEdition(Spec.Distribution d){starts++;return true;}
            void note(int section,String s,boolean error){timeouts++;}
            ''' + dialog_methods + '''
            public static void main(String[] args) throws Exception {
                ActivityManager m=ActivityManager.instance;
                Spec.Distribution base=new Spec.Distribution("legacy","org.sims2.port.GameActivity");
                Spec.Distribution cs=new Spec.Distribution("castaway","org.sims2.port.CastawayActivity");
                SwitchCheck c=new SwitchCheck();c.spec.distributions.add(base);c.spec.distributions.add(cs);
                ActivityManager.RunningAppProcessInfo live=new ActivityManager.RunningAppProcessInfo("org.sims2.port");m.processes.add(live);
                ActivityManager.AppTask task=new ActivityManager.AppTask();task.info.persistentId=7;
                task.info.baseActivity=new ComponentName(c.getPackageName(),base.activity);m.tasks.add(task);
                assert Launch.running(c,base)&&c.offerGameSwitch(cs);assert c.ui.shown.positive!=null;
                c.ui.shown.positive.onClick(null,0);assert task.moves==1&&c.starts==0;
                assert Launch.resume(c,base)&&task.moves==2;
                task.info.baseActivity=null;task.info.topActivity=new ComponentName(c.getPackageName(),base.activity);
                assert Launch.resume(c,base)&&task.moves==3;
                task.info.topActivity=new ComponentName("other.package",base.activity);
                assert !Launch.resume(c,base);task.info.topActivity=new ComponentName(c.getPackageName(),base.activity);
                task.info.numActivities=0;assert !Launch.running(c,base)&&!Launch.resume(c,base);
                task.info.numActivities=1;live.uid=999;assert !Launch.running(c,base)&&!Launch.resume(c,base);live.uid=1000;
                m.processes.clear();assert !Launch.resume(c,base);m.processes.add(live);
                task.info.id=-1;assert !Launch.processRunning(c,base)&&!Launch.running(c,base)&&!Launch.resume(c,base):"stale recent task must not turn a cached process into a game";task.info.id=7;
                m.tasks.clear();assert !c.offerGameSwitch(cs):"cached Legacy process is not a game";java.io.RandomAccessFile ownerFile=new java.io.RandomAccessFile(new java.io.File(State.folder(c),"engine-legacy.owner"),"rw");
                java.nio.channels.FileLock engineLease=ownerFile.getChannel().lock();
                assert Launch.engineOwnerAlive(c,"legacy")&&c.offerGameSwitch(cs);assert c.ui.shown.positive==null;
                assert c.ui.shown.message.contains("text:1")&&c.starts==0;
                c.ui.shown.negative.onClick(null,0);
                m.tasks.add(task);assert c.offerGameSwitch(cs);AlertDialog.Builder first=c.ui.shown;m.tasks.clear();
                first.positive.onClick(null,0);assert c.ui.shown!=first&&c.ui.shown.positive==null&&c.starts==0;
                c.ui.shown.neutral.onClick(null,0);assert android.os.Process.killed==live.pid&&c.starts==0;
                m.processes.clear();c.handler.jobs.remove(0).run();assert c.starts==1;
                // Same-edition orphan: only close/start, with an actual wait for that process too.
                m.processes.add(live);assert c.offerGameSwitch(base)&&c.ui.shown.positive==null;
                c.ui.shown.neutral.onClick(null,0);assert c.starts==1;
                m.processes.clear();c.handler.jobs.remove(0).run();assert c.starts==2;
                m.processes.add(live);m.tasks.add(task);task.fail=true;
                assert c.offerGameSwitch(cs);c.ui.shown.positive.onClick(null,0);
                assert c.ui.shown.positive==null&&c.starts==2;task.fail=false;
                m.throwTasks=true;assert !Launch.running(c,base)&&!Launch.resume(c,base);m.throwTasks=false;
                c.ui.shown.negative.onClick(null,0);c.offerGameSwitch(cs);c.ui.shown.neutral.onClick(null,0);
                android.os.SystemClock.now=10001;c.handler.jobs.remove(0).run();assert c.timeouts==1&&c.starts==2;
                engineLease.close();ownerFile.close();assert !Launch.engineOwnerAlive(c,"legacy");
                m.tasks.clear();m.processes.clear();
                for(String edition:new String[]{"PetStories","LifeStories"}){
                    Spec.Distribution story=new Spec.Distribution(edition.toLowerCase(),"org.sims2.port."+edition+"Activity");
                    story.nativeActivity="org.sims2.port."+edition+"NativeActivity";
                    ActivityManager.RunningAppProcessInfo process=new ActivityManager.RunningAppProcessInfo("org.sims2.port:"+edition.toLowerCase());m.processes.add(process);
                    ActivityManager.AppTask nativeTask=new ActivityManager.AppTask();nativeTask.info.persistentId=40;
                    nativeTask.info.baseActivity=new ComponentName(c.getPackageName(),story.nativeActivity);m.tasks.add(nativeTask);
                    assert !Launch.processRunning(c,story)&&!Launch.running(c,story)&&!Launch.resume(c,story);
                    Launch.owners.add(story.id);
                    assert Launch.running(c,story)&&Launch.resume(c,story)&&nativeTask.moves==1;
                    nativeTask.info.baseActivity=new ComponentName(c.getPackageName(),story.activity);
                    assert !Launch.running(c,story)&&!Launch.resume(c,story);m.tasks.clear();m.processes.clear();
                }
                System.out.println("PASS base/top task move, package/UID/dead-process/empty-task rejection, absent/removed/unmovable task never creates an activity, close/start waits and timeout");
            }}''',
        'org/sims2/port/GameActivity.java': '''package org.sims2.port;import org.sims2.port.launcher.Launch;import android.os.Bundle;
            public class GameActivity extends android.app.Activity {
            static GameActivity engineOwner;GameActivity retryAfterCleanup;boolean started,startupCancelled;
            void recreate(){onCreate(null);}void complete(){releaseStartup();}
            int engineStarts;String distributionId(){return "legacy";}
            ''' + release + method(game, '    private boolean returnToEngineOwner(') + '\n' + prefix + 'engineStarts++;\n}\n}',
        'org/sims2/port/GamePreferences.java': 'package org.sims2.port;class GamePreferences {static final String CASTAWAY="castaway";}',
        'org/sims2/port/R.java': 'package org.sims2.port;class R {static class style {static final int PortGame=1;}}',
        'org/sims2/port/CastawayActivity.java': (APP / 'CastawayActivity.java').read_text(encoding='utf-8'),
        'org/sims2/port/DuplicateCheck.java': '''package org.sims2.port;import android.app.*;import android.content.*;import org.sims2.port.launcher.Launch;
            public class DuplicateCheck {public static void main(String[] args){
                ActivityManager m=ActivityManager.instance;
                for(boolean cs:new boolean[]{false,true}) {
                    GameActivity owner=cs?new CastawayActivity():new GameActivity();owner.taskId=11;
                    ActivityManager.AppTask task=new ActivityManager.AppTask();task.info.persistentId=11;
                    task.info.baseActivity=new ComponentName(owner.getPackageName(),owner.getClass().getName());
                    m.tasks.clear();m.tasks.add(task);GameActivity.engineOwner=owner;
                    GameActivity duplicate=cs?new CastawayActivity():new GameActivity();duplicate.taskId=12;
                    duplicate.onCreate(null);assert duplicate.engineStarts==0&&duplicate.finishes==1&&task.moves==1;
                    assert GameActivity.engineOwner==owner&&Launch.opened==0;
                    owner.destroyed=true;duplicate=cs?new CastawayActivity():new GameActivity();duplicate.onCreate(null);
                    assert duplicate.engineStarts==0&&duplicate.finishes==1&&Launch.opened==1;
                    // Clearing the destroyed UI must not clear the engine owner or permit a second start.
                    m.tasks.clear();duplicate=cs?new CastawayActivity():new GameActivity();duplicate.onCreate(null);
                    assert duplicate.engineStarts==0&&duplicate.finishes==1&&Launch.opened==2;
                    owner.startupCancelled=true;
                    GameActivity retry=cs?new CastawayActivity():new GameActivity();
                    retry.onCreate(null);
                    assert retry.finishes==0&&retry.engineStarts==0&&Launch.opened==2&&GameActivity.engineOwner==owner;
                    owner.complete();owner.complete();
                    assert GameActivity.engineOwner==null&&retry.engineStarts==1;
                    GameActivity.engineOwner=owner;retry=cs?new CastawayActivity():new GameActivity();
                    retry.onCreate(null);retry.startupCancelled=true;owner.complete();
                    assert retry.engineStarts==0&&Launch.opened==2&&GameActivity.engineOwner==null;
                    GameActivity unpackRecreate=cs?new CastawayActivity():new GameActivity();
                    unpackRecreate.onCreate(null);assert unpackRecreate.engineStarts==1&&unpackRecreate.finishes==0;
                    Launch.opened=0;
                }
                System.out.println("PASS both editions duplicate onCreate finishes before attach/engine start, live owner restored, destroyed owner opens launcher without failure; pre-engine recreation allowed");
            }}''',
    }
    with tempfile.TemporaryDirectory(prefix='s2-game-switch-') as tmp:
        out = Path(tmp)
        sources = []
        for name, text in stubs.items():
            path = out / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding='utf-8')
            sources.append(str(path))
        subprocess.run([str(JDK / 'bin/javac.exe'), '--release', '8', '-encoding', 'UTF-8', '-d', str(out), *sources], check=True)
        for cls in ('org.sims2.port.launcher.SwitchCheck', 'org.sims2.port.DuplicateCheck'):
            subprocess.run([str(JDK / 'bin/java.exe'), '-ea', '-cp', str(out), cls], check=True)
    texts = (LAUNCHER / 'Texts.java').read_text(encoding='utf-8')
    translations = re.findall(r'/\* SWITCH_NO_TASK \*/ ("(?:[^"\\]|\\.)*")', texts)
    assert len(translations) == 17 and all(json.loads(value) for value in translations)
    assert 'SWITCH_NO_TASK = 274' in texts
    last = re.search(r'\bLAST\s*=\s*(\w+)\s*;', texts)
    assert last, 'text table must declare its last key'
    last_value = re.search(r'\b' + re.escape(last.group(1)) + r'\s*=\s*(\d+)', texts)
    assert last_value and int(last_value.group(1)) >= 299, 'new text keys must append after existing switch/save keys'
    assert 'SAVE_EXPORT = 289' in texts and 'MISPLACED_NEVER = 298' in texts and 'MISPLACED_ZIP_ADVICE = 299' in texts
    assert 'SAVE_IMPORT = 283' in texts and 'SAVE_NOT_FOUND = 286' in texts and 'SAVE_DONE = 288' in texts
    assert 'ARCHIVE_SIZE_REASON = 282' in texts
    import importlib.util
    module_spec = importlib.util.spec_from_file_location('switch_launcher', ROOT / 'android/launcher/tools/launcher.py')
    module = importlib.util.module_from_spec(module_spec)
    module_spec.loader.exec_module(module)
    spec = json.loads((ROOT / 'android/port.json').read_text(encoding='utf-8'))
    manifest = (ROOT / 'android/app/AndroidManifest.xml').read_text(encoding='utf-8')
    import xml.etree.ElementTree as ET
    package = module.java_package(spec, manifest)
    expanded = ET.fromstring(module.expand_manifest(manifest, spec, package))
    ns = '{http://schemas.android.com/apk/res/android}'
    activities = {a.get(ns+'name'): a for a in expanded.findall('application/activity')}
    assert activities[package+'.LauncherActivity'].get(ns+'taskAffinity') == package
    assert activities['.CastawayActivity'].get(ns+'taskAffinity') == 'org.sims2.port.castaway'
    assert activities['.GameActivity'].get(ns+'taskAffinity', 'org.sims2.port') == 'org.sims2.port'
    expected_top = {'.GameActivity', '.CastawayActivity'}
    assert {name for name, node in activities.items() if node.get(ns+'launchMode') == 'singleTop'} == expected_top
    for name in ('PetStoriesActivity', 'LifeStoriesActivity'):
        entry = activities['.'+name]
        native = activities['.'+name.replace('Activity', 'NativeActivity')]
        assert entry.get(ns+'exported') == 'true' and entry.get(ns+'launchMode') == 'singleTask'
        assert entry.get(ns+'hardwareAccelerated') == 'false'
        assert native.get(ns+'exported') == 'false' and native.get(ns+'launchMode') == 'singleTask'
        assert entry.get(ns+'process') == native.get(ns+'process')
    print('PASS localized orphan message, separate launcher/Castaway task affinities, singleTop/recreate/renderer-exit contracts retained')


if __name__ == '__main__':
    main()
