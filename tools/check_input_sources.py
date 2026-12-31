"""Exercise the actual Android desktop-input router on a host JVM, with recording JNI endpoints."""
import os
from pathlib import Path
import re
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
PORT = ROOT / "android/app/src/org/sims2/port"
JDK = Path(os.environ.get("JAVA_HOME", r"C:\Portable\jdk-24.0.1")) / "bin"
SDK = Path(os.environ.get("ANDROID_SDK") or Path(os.environ.get("LOCALAPPDATA", "")) / "Android/Sdk")
ANDROID = SDK / "platforms/android-37.2/android.jar"

SOURCES = {
    "android/view/InputDevice.java": """package android.view; public class InputDevice {
 public static final int SOURCE_MOUSE=0x2002,SOURCE_STYLUS=0x4002,SOURCE_KEYBOARD=0x101,
 SOURCE_GAMEPAD=0x401,SOURCE_JOYSTICK=0x1000010,SOURCE_TOUCHPAD=0x100008,SOURCE_MOUSE_RELATIVE=0x20004;
}""",
    "android/view/MotionEvent.java": """package android.view; public class MotionEvent {
 public static final int ACTION_DOWN=0,ACTION_UP=1,ACTION_MOVE=2,ACTION_CANCEL=3,ACTION_HOVER_EXIT=10,
 ACTION_SCROLL=8,AXIS_VSCROLL=9,TOOL_TYPE_STYLUS=2,TOOL_TYPE_ERASER=4;
 public int source=InputDevice.SOURCE_MOUSE,action,state,tool; public float x=50,y=20,scroll;
 public boolean isFromSource(int s){return (source&s)==s;} public int getActionMasked(){return action;}
 public int getButtonState(){return state;} public int getToolType(int i){return tool;}
 public float getX(){return x;} public float getY(){return y;} public float getAxisValue(int i){return scroll;}
}""",
    "org/sims2/port/Recorder.java": """package org.sims2.port;
import android.view.*;import java.util.*;
class TouchLayer {
 boolean castaway=true,enabled=true; Runnable cancelStylus; java.util.function.Consumer<Boolean> hardwareCursor; interface Listener{boolean event(TouchLayer v,MotionEvent e);}
 Listener touch,hover,generic;
 void setOnTouchListener(Listener l){touch=l;} void setOnHoverListener(Listener l){hover=l;}
 void setOnGenericMotionListener(Listener l){generic=l;} boolean fingerOwnsCursor(){return false;}
 void releaseFingerInput(){} boolean acceptsStylus(){return enabled;} int getWidth(){return 100;} int getHeight(){return 100;}
}
class StylusInput{
 boolean onTouch(TouchLayer v,MotionEvent e){return true;} boolean onHover(TouchLayer v,MotionEvent e){return true;} void cancel(){}
}
class GameActivity{
 static List<String> events=new ArrayList<>(); static int kind=2;
 static void nativeMouseButton(int i,boolean b){events.add(i+"="+b);}
 static void nativeMouseMove(float x,float y,boolean rel){events.add(rel?"relative "+x+","+y:"move");}
 static void nativeMouseWheel(int i){events.add("wheel"+i);}
 static void nativeKey(int vk,boolean down){events.add("vk"+vk+"="+down);}
 static int nativeTouchHitKind(float x,float y){return kind;} static long nativeTouchLayoutEpoch(){return 7;}
 static long nativeTouchToolToken(){return 0x100000003L;}
 static boolean nativeCsPoint(float x,float y,int d,long epoch,long expected){assert expected==0x100000003L&&x==.5f&&y==.2f&&d==0&&epoch==7;events.add("point");return true;}
}
""",
    "org/sims2/port/InputCheck.java": """package org.sims2.port;
import android.view.*;import java.util.*;
public class InputCheck{
 static void expect(String...events){assert GameActivity.events.equals(Arrays.asList(events)):GameActivity.events; GameActivity.events.clear();}
 public static void main(String[] args){
  TouchLayer t=new TouchLayer(); DesktopInput d=new DesktopInput(t,new StylusInput()); MotionEvent e=new MotionEvent();
  t.touch.event(t,e);e.action=1;t.touch.event(t,e);expect("point");
  e.action=0;e.state=1;t.touch.event(t,e);e.action=11;e.state=3;t.generic.event(t,e);
  e.action=12;e.state=1;t.generic.event(t,e);e.state=0;e.action=1;t.touch.event(t,e);
  expect("move","0=true","move","1=true","move","1=false","move","0=false");
  e.action=0;e.state=4;t.touch.event(t,e);t.cancelStylus.run();expect("move","2=true","2=false");
  // Back or a dialog let the button go while the hand still holds it: it presses again only after it has been up.
  e.action=2;t.touch.event(t,e);expect("move");e.state=0;t.touch.event(t,e);expect("move");e.state=4;t.touch.event(t,e);t.cancelStylus.run();expect("move","2=true","2=false");
  // A second release forgets nothing; once the button has been up, the next press counts.
  t.cancelStylus.run();t.touch.event(t,e);expect("move");e.state=0;t.touch.event(t,e);expect("move");
  e.state=4;t.touch.event(t,e);t.cancelStylus.run();expect("move","2=true","2=false");
  e.action=8;e.state=0;e.scroll=-1.5f;t.generic.event(t,e);expect("move","wheel-180");
  e.source=InputDevice.SOURCE_STYLUS;e.action=0;assert !t.touch.event(t,e);e.action=2;assert !t.touch.event(t,e);
  e.action=1;assert !t.touch.event(t,e);e.action=0;e.state=32;assert t.touch.event(t,e);
  t.castaway=false;e.state=0;assert t.touch.event(t,e);
  e.source=InputDevice.SOURCE_MOUSE;t.touch.event(t,e);e.action=1;t.touch.event(t,e);
  expect("move","0=true","move","0=false");
  // A raw controller touchpad must never enter TouchLayer's screen gesture path.
  e.source=InputDevice.SOURCE_TOUCHPAD;e.x=1800;e.y=900;e.state=1;
  for(int action:new int[]{0,2,1,3}){
   e.action=action;assert t.touch.event(t,e);assert t.generic.event(t,e);assert t.hover.event(t,e);
  }
  expect();
  // Captured mouse coordinates are signed deltas, including button release/cancel.
  e.source=InputDevice.SOURCE_MOUSE_RELATIVE;e.action=2;e.x=-7;e.y=4;
  assert t.generic.event(t,e);expect("relative -7.0,4.0","0=true");
  e.action=1;assert t.generic.event(t,e);expect("relative -7.0,4.0","0=false");
  e.action=2;e.x=Float.NaN;assert t.generic.event(t,e);expect();
  e.x=1;e.state=2;assert t.generic.event(t,e);expect("relative 1.0,4.0","1=true");
  e.action=3;assert t.generic.event(t,e);expect("1=false");
  e.action=8;e.state=0;e.scroll=1.5f;assert t.generic.event(t,e);expect("wheel180");
  e.scroll=Float.NaN;assert t.generic.event(t,e);expect();
  e.action=2;e.state=1;assert t.generic.event(t,e);expect("relative 1.0,4.0","0=true");
  e.action=1;e.x=Float.NaN;assert t.generic.event(t,e);expect("0=false");
  e.source=InputDevice.SOURCE_MOUSE;e.x=50;e.y=20;e.state=0;
  // Hover exit with no held buttons must finish an OEM touchpad's lost-UP stream.
  e.action=0;e.state=2;assert t.touch.event(t,e);expect("move","1=true");
  e.action=10;assert t.hover.event(t,e);expect(); // real held drag preserved
  e.state=0;assert t.hover.event(t,e);expect("1=false");
  e.action=0;assert t.touch.event(t,e);expect("move","0=true");
  e.action=10;assert t.hover.event(t,e);expect("0=false");
  KeyEvent k=new KeyEvent();k.code=KeyEvent.KEYCODE_ESCAPE;assert d.key(k);k.action=1;assert d.key(k);
  k.action=0;k.code=KeyEvent.KEYCODE_SPACE;assert d.key(k);t.cancelStylus.run();
  expect("vk27=true","vk27=false","vk32=true","vk32=false");
  for(boolean cs:new boolean[]{false,true}){
   t.castaway=cs;
   for(int code:new int[]{KeyEvent.KEYCODE_P,KeyEvent.KEYCODE_1}){
    k.code=code;k.action=0;assert d.key(k);k.action=1;assert d.key(k);
   }
   expect("vk80=true","vk80=false","vk49=true","vk49=false");
  }
  t.enabled=false;assert !d.key(k);expect();
  // Original cursor presentation follows the actual source, never a finger/pen hover.
  java.util.List<Boolean> visible=new ArrayList<>();t.hardwareCursor=visible::add;t.enabled=true;
  e.source=InputDevice.SOURCE_MOUSE;e.action=2;e.state=0;e.x=50;e.y=20;t.hover.event(t,e);assert visible.get(visible.size()-1);
  e.action=10;t.hover.event(t,e);assert !visible.get(visible.size()-1);
  e.source=InputDevice.SOURCE_STYLUS;e.action=2;t.hover.event(t,e);assert !visible.get(visible.size()-1);
  e.source=InputDevice.SOURCE_MOUSE;e.action=2;t.hover.event(t,e);assert visible.get(visible.size()-1);
  e.source=0;e.action=0;t.touch.event(t,e);assert !visible.get(visible.size()-1);
  e.source=InputDevice.SOURCE_MOUSE;e.action=3;t.touch.event(t,e);assert !visible.get(visible.size()-1);
 }
}""",
}


def main():
    # Keep Android key-code numbering, including contiguous ranges, identical to the SDK.
    listing = subprocess.check_output([JDK / "javap", "-constants", "-classpath", ANDROID,
                                       "android.view.KeyEvent"], text=True)
    constants = re.findall(r"public static final int ((?:ACTION_|KEYCODE_)\w+ = -?\d+);", listing)
    assert constants
    sources = dict(SOURCES)
    from input_test_bridge import recording_bridge
    sources['org/sims2/port/GameInput.java']=recording_bridge((PORT/'DesktopInput.java').read_text(encoding='utf-8'))
    sources["android/view/KeyEvent.java"] = ("package android.view; public class KeyEvent {"
        + "".join("public static final int "+field+";" for field in constants)
        + """public int code,action; public int getKeyCode(){return code;} public int getAction(){return action;}
        public boolean isFromSource(int s){return s==InputDevice.SOURCE_KEYBOARD;} public int getDeviceId(){return 1;}}""")
    with tempfile.TemporaryDirectory() as dest:
        paths = []
        for name, contents in sources.items():
            path = Path(dest, name)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(contents, encoding="utf-8")
            paths.append(path)
        subprocess.run([JDK / "javac", "--release", "8", "-Xlint:-options", "-d", dest,
                        *paths, PORT / "DesktopInput.java"], check=True)
        subprocess.run([JDK / "java", "-ea", "-cp", dest, "org.sims2.port.InputCheck"], check=True)
    pad = (PORT / "GamepadLayer.java").read_text(encoding="utf-8")
    for route in ["direction(p,1,0)", "direction(p,0,-1)", "direction(p,hx,0)",
                  "csCamera(dx,dy,yaw,pitch,wheel)", "nativeCsDragBegin(button", "nativeCsPoint(x,y,steps"]:
        assert route in pad, route
    print("PASS mouse edges and chords, synthetic click, scroll, CS pen ownership, keyboard dispatch and release, raw-touchpad isolation, captured mouse deltas/scroll/cancel; controller routing present")


if __name__ == "__main__":
    main()
