"""Run the production startup wait against a real lock held by another JVM."""
from pathlib import Path
import subprocess
import tempfile

from check_touch import JDK, ROOT, method


def main():
    app = ROOT / 'android/app/src/org/sims2/port'
    game = (app / 'GameActivity.java').read_text(encoding='utf-8')
    start = method(game, '    private void startGame(')
    assert 'lock = waitForBackupLock();' in start
    assert 'NeighborhoodBackup.tryLock(' not in start
    assert start.index('setContentView(root)') < start.index('new Thread(()->{')
    assert start.index('lock = waitForBackupLock();') < start.index('neighborhoodBackup.recoverRestore();')
    assert start.index('lock = waitForBackupLock();') < start.index('GameAssets.prepare(')
    assert '},"Port resources").start();' in start
    assert 'if(active!=this||isFinishing()||isDestroyed())return;' in method(game,'    private void reportStartupFailure(')
    assert 'if (!posted) cleanupStartup(' in start and 'engineOwner=null' not in start
    assert 'class CastawayActivity extends GameActivity' in (app / 'CastawayActivity.java').read_text(encoding='utf-8')
    helper = method(game, '    private NeighborhoodBackup.Guard waitForBackupLock(')
    helper += method(game, '    private void backUpNeighborhoods(')
    assert start.index('engineStarted = nativeStart(') < start.index('started = true;') < start.index('attachGameControls();')
    assert start.index('if(startupCancelled||active!=this||isFinishing()||isDestroyed())return;') < start.index('launch.engineStarting();')
    helper += method(game, '    private void checkPreparation(')
    stages = ['GamePreferences.verifyStartup(', 'GamePreferences.prepareControls(', 'lock = waitForBackupLock();',
              'neighborhoodBackup.recoverRestore();', 'backUpNeighborhoods(neighborhoodBackup, loadingText)',
              'neighborhoodBackup.generations()', 'neighborhoodBackup.beginSession()', 'Sims2PackInstaller.installPending(',
              'scanMods(data)', 'GameAssets.prepare(', 'ExtenderAssets.prepare(', 'final NeighborhoodBackup.Guard startupLock']
    for a,b in zip(stages,stages[1:]):
        assert 'checkPreparation();' in start[start.index(a):start.index(b)], (a,b)
    assert start.index('started = true;') < start.index('GalleryHygiene.run(')
    assert 'root.addView(touch,' not in start and 'root.addView(touch,' in method(game,'    private void attachGameControls(')
    assert '30_000' in helper and 'Thread.sleep(Math.min(100, remaining))' in helper
    backup = (ROOT / 'android/launcher/android/src/port/launcher/NeighborhoodBackup.java').read_text(encoding='utf-8')
    sources = {
        'port/launcher/NeighborhoodBackup.java': backup,
        'android/os/SystemClock.java': '''package android.os; public class SystemClock {
            public static volatile long step; private static long extra;
            public static synchronized long elapsedRealtime(){extra+=step;return System.nanoTime()/1000000+extra;}}
        ''',
        'android/util/Log.java': '''package android.util; public class Log {
            public static int i(String t,String m){return 0;} public static int w(String t,String m){return 0;}}
        ''',
        'LockCheck.java': '''import java.io.*; import java.nio.file.*; import java.util.concurrent.*;
            import port.launcher.NeighborhoodBackup;
            public class LockCheck {
                static volatile LockCheck active; volatile boolean finishing,destroyed;
                final File dir; LockCheck(File d){dir=d;active=this;}
                File getFilesDir(){return dir;} boolean isFinishing(){return finishing;}
                boolean isDestroyed(){return destroyed;} String text(int id){return "engine failed";}
                volatile boolean startupCancelled;Thread backupWorker;
                static class R {static class string {static int engine_start_failed,neighborhood_backup_progress,loading;}}
                static class TextView {void setText(String s){}}
                void runOnUiThread(Runnable r){r.run();}
                String text(int id,int percent){return ""+percent;}
            ''' + helper + '''
                static Process holder(File dir) throws Exception {
                    Process p=new ProcessBuilder(System.getProperty("java.home")+"/bin/java",
                        "-ea","-cp",System.getProperty("java.class.path"),"LockCheck","hold",dir.toString()).start();
                    assert "READY".equals(new BufferedReader(new InputStreamReader(p.getInputStream())).readLine());
                    return p;
                }
                static void released(File dir) throws Exception {
                    try(NeighborhoodBackup.Guard g=NeighborhoodBackup.tryLock(dir)){assert g!=null;}
                }
                public static void main(String[] args) throws Exception {
                    File dir=new File(args[1]);
                    if(args[0].equals("hold")) {
                        assert NeighborhoodBackup.tryLock(dir)!=null;
                        System.out.println("READY");System.out.flush();System.in.read();
                        // Deliberately do not close the guard: OS process exit must release it.
                        return;
                    }
                    LockCheck c=new LockCheck(dir);
                    for(boolean castaway:new boolean[]{false,true}){
                        c.startupCancelled=false;
                        NeighborhoodBackup backup=new NeighborhoodBackup(dir,castaway){
                            @Override public Status mirror(long timeout,Progress progress,Runnable update)throws IOException{
                                progress.planned=100;progress.copied=2;update.run();
                                assert !Thread.currentThread().isInterrupted();
                                assert c.backupWorker==Thread.currentThread();
                                c.startupCancelled=true;c.backupWorker.interrupt();
                                assert Thread.currentThread().isInterrupted();
                                throw new InterruptedIOException();
                            }
                        };
                        try(NeighborhoodBackup.Guard g=c.waitForBackupLock()){
                            assert g!=null;
                            c.backUpNeighborhoods(backup,new TextView());assert c.backupWorker==null;
                            assert !Thread.currentThread().isInterrupted();
                            try{c.checkPreparation();throw new AssertionError("advanced after Back");}
                            catch(InterruptedIOException expected){}
                            assert NeighborhoodBackup.tryLock(dir)==null;
                        }
                        released(dir);
                    }
                    c.startupCancelled=false;
                    System.out.println("PASS Legacy and Castaway copy cancellation, clean rollback thread, guard reacquired");
                    try(NeighborhoodBackup.Guard g=c.waitForBackupLock()){assert g!=null;}
                    ExecutorService worker=Executors.newSingleThreadExecutor();
                    try {
                        // Shared superclass path, real cross-process contention in both directions.
                        for(String direction:new String[]{"Legacy -> CS","CS -> Legacy"}) {
                            Process p=holder(dir);
                            try {
                                Future<NeighborhoodBackup.Guard> f=worker.submit(()->c.waitForBackupLock());
                                try {f.get(250,TimeUnit.MILLISECONDS);throw new AssertionError("did not wait");}
                                catch(TimeoutException expected) {}
                                p.getOutputStream().write(1);p.getOutputStream().flush();
                                assert p.waitFor(5,TimeUnit.SECONDS)&&p.exitValue()==0;
                                try(NeighborhoodBackup.Guard g=f.get(5,TimeUnit.SECONDS)){assert g!=null;}
                                released(dir);System.out.println("PASS "+direction+" waits for holder exit");
                            } finally {p.destroyForcibly();}
                        }
                        Process p=holder(dir);
                        try {
                            android.os.SystemClock.step=30001;
                            try {c.waitForBackupLock();throw new AssertionError("no timeout");}
                            catch(IOException expected){assert expected.getMessage().equals("engine failed");}
                            finally {android.os.SystemClock.step=0;}
                            assert p.isAlive(); // Never kill a running game to acquire its lock.
                            for(int reason=0;reason<4;reason++) {
                                c.finishing=reason==0;c.destroyed=reason==1;active=reason==2?null:c;
                                if(reason==3)Thread.currentThread().interrupt();
                                try {c.waitForBackupLock();throw new AssertionError("no cancellation");}
                                catch(InterruptedIOException expected) {}
                                finally {Thread.interrupted();}
                            }
                            c.finishing=false;c.destroyed=false;active=c;
                            // A worker already interrupted must preserve the interrupt flag.
                            Future<Boolean> interrupted=worker.submit(()->{
                                Thread.currentThread().interrupt();
                                try{c.waitForBackupLock();return false;}
                                catch(InterruptedIOException expected){return Thread.currentThread().isInterrupted();}
                            });
                            assert interrupted.get(5,TimeUnit.SECONDS);
                            java.util.concurrent.atomic.AtomicBoolean kept=new java.util.concurrent.atomic.AtomicBoolean();
                            Thread sleeper=new Thread(()->{
                                try{c.waitForBackupLock();}
                                catch(InterruptedIOException expected){kept.set(Thread.currentThread().isInterrupted());}
                                catch(IOException failure){throw new AssertionError(failure);}
                            });
                            sleeper.start();
                            long until=System.nanoTime()+TimeUnit.SECONDS.toNanos(5);
                            while(sleeper.getState()!=Thread.State.TIMED_WAITING&&System.nanoTime()<until)Thread.sleep(1);
                            assert sleeper.getState()==Thread.State.TIMED_WAITING;
                            sleeper.interrupt();sleeper.join(5000);assert !sleeper.isAlive()&&kept.get();
                        } finally {p.destroyForcibly();assert p.waitFor(5,TimeUnit.SECONDS);}
                        released(dir);
                        System.out.println("PASS bounded timeout, live holder preserved, cancellation, interrupt, lock cleanup");
                    } finally {worker.shutdownNow();}
                }
            }''',
    }
    with tempfile.TemporaryDirectory(prefix='s2-lock-wait-') as tmp:
        out = Path(tmp)
        paths = []
        for name, source in sources.items():
            path = out / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(source, encoding='utf-8')
            paths.append(str(path))
        subprocess.run([str(JDK / 'bin/javac.exe'), '--release', '8', '-encoding', 'UTF-8', '-d', str(out), *paths], check=True)
        subprocess.run([str(JDK / 'bin/java.exe'), '-ea', '-cp', str(out), 'LockCheck', 'check', str(out)], check=True, timeout=30)
    print('PASS startup worker/loading/order contracts; both activities share the tested wait')


if __name__ == '__main__':
    main()
