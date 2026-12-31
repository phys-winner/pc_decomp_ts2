"""Check the original CS Save hook and shared durability/lifecycle contracts without a game process."""
import re
import subprocess
import tempfile

import build_android as build
from audio_probe import CLANG, compile_probe
from check_touch import JDK, method

ROOT = build.ROOT


def c_function(text, signature):
    start = text.index(signature + '\n{')
    end = text.index('\n}', start) + 2
    return text[start:end]


def check_hook():
    name = 'castaway_00E78000.c'
    source = (ROOT / 'generated/castaway-x86' / name).read_bytes()
    patched = build.castaway_save_completion_site(source, name)
    assert patched.count(b'void_files_neighborhood_save_result(') == 2
    assert build.castaway_save_completion_site(source, 'another.c') is source
    for variant in (source.replace(b'\r\n', b'\n'), source.replace(b'\r\n', b'\n').replace(b'\n', b'\r\n')):
        assert build.castaway_save_completion_site(variant, name).count(b'void_files_neighborhood_save_result(') == 2
    for bad in (
        source.replace(b'void sub_00E7D85A(void) {', b'void changed(void) {'),
        source.replace(b'0x00E81376:', b'0x00E81377:'),
        source.replace(b'0x00E81385:', b'0x00E81386:'),
        source.replace(b'0x00E8141B:', b'0x00E8141C:'),
        source + source,
        patched,
    ):
        try:
            build.castaway_save_completion_site(bad, name)
        except ValueError:
            pass
        else:
            raise AssertionError('changed or duplicate Save source accepted')
    # These original bytes pin the two result stores and the final notify instruction.
    image = build.module_image('castaway')
    for va, code in ((0xE81376, b'\x88\x45\xd8'), (0xE81385, b'\x88\x45\xe8'), (0xE8141B, b'\xff\x52\x10')):
        assert image.u32(va) & 0xffffff == int.from_bytes(code, 'little'), hex(va)
    found = re.search(rb'    RECOMP_REGS_OUT\(\);\r?\n    void_log\([^\n]+\r?\n    void_files_neighborhood_save_result\([^\n]+\r?\n    RECOMP_REGS_IN\(\);', patched)
    assert found
    print('PASS original Save source hook: LF/CRLF, six refusal controls, original PE instructions')
    return found[0].decode('ascii')


def check_durability(hook):
    source = (ROOT / 'android/host/files.c').read_text(encoding='utf-8')
    bodies = '\n'.join(c_function(source, signature) for signature in (
        'static int neighborhood_path(const char *path)',
        'static int neighborhood_scratch(const char *path)',
        'static int file_can_sync(const file_t *f)',
        'void void_files_neighborhood_save_result(int success)',
    ))
    fixture = (ROOT / 'tools/fixtures/castaway_save.c').read_text(encoding='utf-8')
    harness = fixture.replace('/* PRODUCTION */', bodies).replace('/* HOOK */', hook)
    compile_probe('castaway-save', harness, {}, compiler_override=CLANG,
                  extra_flags=('/clang:--target=x86_64-pc-windows-msvc',))


def check_lifecycle():
    source = (ROOT / 'android/app/src/org/sims2/port/GameActivity.java').read_text(encoding='utf-8')
    methods = '\n'.join(method(source, signature) for signature in (
        '    @Override public void onUserInteraction(', '    private void neighborhoodPlayerInput(',
        '    private boolean surfaceDown(', '    @Override public boolean dispatchTouchEvent(',
        '    @Override protected void onStop(', '    @Override protected void onResume(',
    ))
    methods = methods.replace('android.view.', '').replace('android.graphics.', '')
    fixture = r'''
class Parent {
    public void onUserInteraction(){} protected void onStop(){} protected void onResume(){}
    Runnable dispatch;
    public boolean dispatchTouchEvent(MotionEvent e){dispatch.run();return true;}
}
class InputDevice { static final int SOURCE_TOUCHSCREEN=1,SOURCE_STYLUS=2,SOURCE_MOUSE=4; }
class MotionEvent {
    static final int ACTION_DOWN=0,ACTION_UP=1,ACTION_POINTER_DOWN=5,ACTION_CANCEL=3,TOOL_TYPE_FINGER=1;
    int source=1,tool=1;
    int getActionMasked(){return ACTION_DOWN;} int getDeviceId(){return 1;} int getSource(){return source;}
    boolean isFromSource(int s){return (source&s)==s;} int getToolType(int i){return tool;}
    float getRawX(){return 120;}float getRawY(){return 90;}
}
class Rect {boolean contains(int x,int y){return x==120&&y==90;}}
class View {
    static final int VISIBLE=0;
    int getVisibility(){return VISIBLE;} boolean getGlobalVisibleRect(Rect r){return true;}
}
class Touch extends View {
    Runnable save;
    boolean drawingBusy(){return true;}
    boolean deferDrawingSave(Runnable mark){save=mark;return true;}
    void finishDrawingSave(){if(save!=null)save.run();save=null;}
}
class GameActivity extends Parent {
    boolean resumed,started=true,firstFrame=true,owner=true,focus=true,cs,result=true;
    Touch touch=new Touch();boolean overlay;
    void nativePreviewContact(boolean active){}
    class Root {
        int getChildCount(){return overlay?3:2;}
        View getChildAt(int i){return i==0?touch:i==1?gamepad:new View();}
    }
    Root root=new Root();
    Object neighborhoodSession=new Object(); static GameActivity active;
    int inputs,backgrounds,foregrounds,resumes;
    String neighborhoodFrameworkEvent="HOME",neighborhoodLastIgnoredEvent="";
    boolean ownsInput(){return owner;} boolean hasWindowFocus(){return focus;} boolean isCastaway(){return cs;}
    boolean nativeNeighborhoodInput(String s){inputs++;return result;}
    boolean nativeNeighborhoodBackground(){backgrounds++;return result;}
    boolean nativeNeighborhoodActive(boolean interaction){assert !interaction;foregrounds++;return result;}
    void hideSystemUi(){} void updateFpsOverlay(){} void nativeTouchCameraContact(boolean on){}
    void nativePause(boolean on){if(!on)resumes++;} boolean inputOverlayOpen(){return false;}
    static class Gamepad extends View {void setEnabledInput(boolean b){} void hidePointer(){}} Gamepad gamepad=new Gamepad();
    static class Handler {void removeCallbacks(Runnable r){} void post(Runnable r){}}
    Handler controlHandler=new Handler(); Runnable updateControls=()->{};
    /* METHODS */
    public static void main(String[] args){
        for(int i=0;i<5;i++){
            GameActivity a=new GameActivity();a.cs=true;active=a;
            MotionEvent event=new MotionEvent();
            if(i==1)event.source=InputDevice.SOURCE_STYLUS;
            if(i==2)event.source=InputDevice.SOURCE_MOUSE;
            if(i==3)event.tool=2; // touchscreen pen
            a.overlay=i==4;
            boolean surface=i==0;
            a.dispatch=()->{
                assert a.inputs==(surface?0:1);
                assert (a.touch.save!=null)==surface;
            };
            assert a.dispatchTouchEvent(event)&&a.inputs==1&&a.touch.save==null;
        }
        for(boolean cs:new boolean[]{false,true}){
            GameActivity a=new GameActivity();a.cs=cs;active=a;
            a.neighborhoodPlayerInput("touch");assert a.inputs==1;
            a.onUserInteraction();assert a.inputs==1;
            a.onStop();assert a.backgrounds==1;
            a.onResume();assert a.foregrounds==1&&a.resumes==1;
            a.result=false;
            try{a.neighborhoodPlayerInput("key");throw new AssertionError();}catch(IllegalStateException expected){}
            try{a.onResume();throw new AssertionError();}catch(IllegalStateException expected){}
            assert a.resumes==1;
            a.owner=false;a.neighborhoodPlayerInput("touch");a.onStop();assert a.inputs==2&&a.backgrounds==1;
            a.owner=true;a.firstFrame=false;a.onStop();assert a.backgrounds==1;
            a.firstFrame=true;a.neighborhoodSession=null;a.onStop();assert a.backgrounds==1;
        }
        System.out.println("PASS actual Java lifecycle: both editions, HOME, player input, background, foreground refusal before unpause");
    }
}
'''.replace('/* METHODS */', methods)
    with tempfile.TemporaryDirectory(prefix='s2-cs-save-') as directory:
        from pathlib import Path
        out = Path(directory)
        (out / 'android/util').mkdir(parents=True)
        (out / 'android/util/Log.java').write_text('package android.util; public class Log {public static int i(String t,String m){return 0;} public static int i(String t,String m,Throwable e){return 0;}}', encoding='utf-8')
        (out / 'GameActivity.java').write_text(fixture, encoding='utf-8')
        subprocess.run([str(JDK / 'bin/javac'), '-J-Xmx128m', '-d', str(out), str(out / 'android/util/Log.java'), str(out / 'GameActivity.java')], check=True)
        subprocess.run([str(JDK / 'bin/java'), '-Xmx32m', '-ea', '-cp', str(out), 'GameActivity'], check=True, timeout=10)


if __name__ == '__main__':
    check_durability(check_hook())
    check_lifecycle()
