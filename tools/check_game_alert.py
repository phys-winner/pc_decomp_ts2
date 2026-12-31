"""Exercise the actual guest decoders, MessageBox, fatal handler, JNI and Java player path on Windows."""
import os
from pathlib import Path
import subprocess
import tempfile

from check_touch import ROOT, JDK, method
from check_virtual_query import function
import zig_build

HOST = ROOT / 'android/host'
JAVA = ROOT / 'android/app/src/org/sims2/port'
EDITIONS = {'legacy': 'The Sims 2 Legacy', 'castaway': 'The Sims Castaway Stories',
            'petstories': 'The Sims Pet Stories', 'lifestories': 'The Sims Life Stories'}


def native():
    user = (HOST / 'user32.c').read_text(encoding='utf-8')
    core = (HOST / 'core.c').read_text(encoding='utf-8')
    strings = (HOST / 'strings.c').read_text(encoding='utf-8')
    for platform in ('android_main', 'petstories_android', 'lifestories_android'):
        source = (HOST / (platform + '.c')).read_text(encoding='utf-8')
        assert 's2_game_alert_relay(' in function(source, 'void s2_android_game_alert(')
    assert 'return message_box(ARG(1), ARG(2), ARG(3), 0)' in user
    assert 'return message_box(ARG(1), ARG(2), ARG(3), 1)' in user
    return r'''
#include <stdint.h>
#include <stdio.h>
#include <stdarg.h>
#include <stdatomic.h>
#include <assert.h>
#include <setjmp.h>
#include "sims2_edition.h"
#define VOID_ANDROID_APP 1
static char logs[16384];
static void void_log(const char *fmt,...) {
    char line[2048];
    va_list ap; va_start(ap,fmt); int n=vsnprintf(line,sizeof line,fmt,ap); va_end(ap);
    assert(n>=0 && n<2048 && strlen(logs)+n+2<sizeof logs);
    strcat(logs,line); strcat(logs,"\n");
}
static unsigned char mem[16384];
#define GPTR(a) (mem+(a))
#define MEM16(a) (*(uint16_t *)GPTR(a))
#include "game_alert.h"
static int flushed, dumps, log_in_signal;
static unsigned g_cur_func;
static atomic_int dumping;
static JavaVM *jvm;
static jobject activity;
static jmp_buf quit;
static void void_log_flush(void){flushed++;}
static void void_dump_state(const char *label){dumps++;}
#define _exit(code) longjmp(quit,code)
void s2_android_game_alert(const char *caption,const char *text,int fatal){
    assert(flushed && strstr(logs,s2_profile_game_name()));
    s2_game_alert_relay(jvm,activity,caption,text,fatal);
}
''' + strings[strings.index('static const uint16_t cp1252_high'):strings.index('uint32_t void_utf8_to_gw')] + \
        function(user, 'static uint32_t message_box(') + \
        function(core, '_Noreturn void void_fatal(') + r'''
void void_android_game_exited(int code){assert(code==70);}
JNIEXPORT void JNICALL Java_org_sims2_port_Probe_test(JNIEnv *env,jobject self,jint mode) {
    (*env)->GetJavaVM(env,&jvm);activity=self;
    flushed=dumps=0;logs[0]=0;
    if(mode==0){
        strcpy((char *)GPTR(4),"Alert");strcpy((char *)GPTR(32),"Test \x80 %s");
        assert(message_box(32,4,0x14,0)==6);
        assert(dumps==s2_is_castaway() && strstr(logs,"Alert") && strstr(logs,"Test \xe2\x82\xac %s"));
    }else if(mode==1){
        for(int i=0;i<1799;i++)MEM16(32+2*i)='A';
        uint16_t tail[]={0xd800,0xdc00,0x42f,0x4e2d,0};
        memcpy(GPTR(32+2*1799),tail,sizeof tail);
        assert(message_box(32,0,5,1)==2);
        assert(strstr(logs,"\xf0\x90\x80\x80\xd0\xaf\xe4\xb8\xad"));
    }else{
        log_in_signal=mode==3;
        int code=setjmp(quit);
        if(!code && mode==4)void_fatal("%03000d failure %d",0,42);
        if(!code)void_fatal("failure %d",42);
        assert(code==70 && strstr(logs,"failure 42"));
    }
    assert(flushed && !strstr(logs,"delivery failed"));
}
'''


def main():
    callback = '    public final void nativeGameAlert('
    activities = [(JAVA / (name + 'Activity.java')).read_text(encoding='utf-8') for name in ('Game', 'Stories')]
    body = method(activities[0], callback)
    assert body == method(activities[1], callback)
    for source in activities:
        assert source.index('gameAlert.onExit(launch)') < source.index('launch.exiting(code')
    sources = {
        'android/view/WindowManager.java': '''package android.view;public class WindowManager {
            public static class BadTokenException extends RuntimeException {}}''',
        'android/R.java': 'package android;public class R {public static class string {public static int ok=1;}}',
        'android/app/Activity.java': '''package android.app;public class Activity {
            public boolean isDestroyed(){return false;}public boolean isFinishing(){return false;}
            public Runnable queued;public void runOnUiThread(Runnable r){queued=r;}}''',
        'android/app/AlertDialog.java': '''package android.app;public class AlertDialog {
            public interface Listener {void dismiss(Object dialog);}
            public static String title,text;public static Listener listener;
            public static class Builder {
                public Builder(Activity a){} public Builder setTitle(String s){title=s;return this;}
                public Builder setMessage(String s){text=s;return this;}
                public Builder setPositiveButton(int id,Object listener){return this;}
                public Builder setOnDismissListener(Listener l){listener=l;return this;}public void show(){}
            }}''',
        'org/sims2/port/launcher/Launch.java': '''package org.sims2.port.launcher;
            public class Launch {public String reason;public void failed(String s){reason=s;}}''',
        'org/sims2/port/Probe.java': '''package org.sims2.port;
import android.app.AlertDialog;
import org.sims2.port.launcher.Launch;
class Probe extends android.app.Activity {
    final Launch launch = new Launch();
    final GameAlert gameAlert = new GameAlert();
    native void test(int mode);
''' + body + r'''
    public static void main(String[] args) {
        System.load(args[0]);
        Probe p=new Probe();
        p.test(0);p.queued.run();
        assert AlertDialog.title.equals(args[1]) && AlertDialog.text.equals("Alert\nTest \u20ac %s");
        AlertDialog.listener.dismiss(null);p.gameAlert.onExit(p.launch);assert p.launch.reason==null;
        p.test(1);p.gameAlert.onExit(p.launch);
        String longText=new String(new char[1799]).replace('\0','A')+"\ud800\udc00\u042f\u4e2d";
        assert p.launch.reason.equals(args[1]+"\n"+longText);
        p.queued.run();assert AlertDialog.text.equals(longText);
        AlertDialog.listener.dismiss(null);
        p.queued=null;p.test(2);String fatal=args[1]+"\nfailure 42";
        assert p.launch.reason.equals(fatal);
        p.launch.reason="generic exit";p.gameAlert.onExit(p.launch);assert p.launch.reason.equals(fatal);
        p.launch.reason=null;p.test(3);assert p.queued==null && p.launch.reason==null;
        p=new Probe();p.test(4);
        assert p.launch.reason.equals(args[1]+"\n"+new String(new char[3000]).replace('\0','0')+" failure 42");
        p=new Probe();p.test(0);p.test(2);
        assert p.launch.reason.equals(args[1]+"\nAlert\nTest \u20ac %s\nfailure 42");
        System.out.println("PASS "+args[1]+" ANSI, wide, long, immediate exit, fatal and signal guard");
    }
}'''}
    with tempfile.TemporaryDirectory(prefix='game-alert-') as name:
        out = Path(name)
        for file, text in sources.items():
            dest = out / file
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(text, encoding='utf-8')
        (out / 'probe.c').write_text(native(), encoding='utf-8')
        zig_build.run(['zig', 'cc', '-shared', '-I'+str(HOST), '-I'+str(JDK/'include'),
                       '-I'+str(JDK/'include/win32'), 'probe.c', '-o', 'probe.dll'], cwd=out, check=True)
        subprocess.run([JDK/'bin/javac.exe', '--release', '8', '-d', out, *sources, JAVA/'GameAlert.java'],
                       cwd=out, check=True)
        for edition, title in EDITIONS.items():
            subprocess.run([JDK/'bin/java.exe', '-ea', '--enable-native-access=ALL-UNNAMED', '-Xcheck:jni',
                            '-cp', out, 'org.sims2.port.Probe',
                            out/'probe.dll', title], cwd=out, check=True, env=dict(os.environ, PORT_DISTRIBUTION=edition))


if __name__ == '__main__':
    main()
