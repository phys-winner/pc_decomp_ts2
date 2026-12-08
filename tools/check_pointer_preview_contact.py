"""Run the actual Activity hover-exit observer against pointer/finger ownership cases."""
from pathlib import Path
import os,subprocess,tempfile
root=Path(__file__).resolve().parents[1]
source=(root/'android/app/src/org/sims2/port/GameActivity.java').read_text(encoding='utf-8')
start=source.index('    @Override public boolean dispatchGenericMotionEvent(')
body=source[start:source.index('    @Override public boolean dispatchTouchEvent(',start)]
files={
 'android/view/InputDevice.java':'package android.view; public class InputDevice { public static final int SOURCE_MOUSE=0x2002,SOURCE_STYLUS=0x4002,SOURCE_TOUCHPAD=0x100008;}',
 'android/view/MotionEvent.java':'''package android.view; public class MotionEvent {
 public static final int ACTION_HOVER_EXIT=10; public int source=InputDevice.SOURCE_MOUSE,action=10,buttons;
 public int getActionMasked(){return action;}public int getSource(){return source;}public int getDeviceId(){return 1;}
 public int getButtonState(){return buttons;}public boolean isFromSource(int s){return(source&s)==s;}}
''',
 'org/sims2/port/Check.java':'''package org.sims2.port;
import android.view.*;
class Parent { public boolean dispatchGenericMotionEvent(MotionEvent e){return false;} }
class TouchLayer {boolean finger;boolean fingerOwnsCursor(){return finger;}}
class GamepadLayer {boolean motion(MotionEvent e){return false;}}
class GameActivity extends Parent {
 static GameActivity active;static int clears;boolean started=true,cs;TouchLayer touch=new TouchLayer();GamepadLayer gamepad=new GamepadLayer();String neighborhoodFrameworkEvent="idle";
 boolean isCastaway(){return cs;}boolean hasWindowFocus(){return true;}static void nativePreviewContact(boolean value){assert !value;clears++;}
 BODY
}
public class Check {
 static void expect(GameActivity a,MotionEvent e,boolean clear){int old=GameActivity.clears;a.dispatchGenericMotionEvent(e);assert GameActivity.clears-old==(clear?1:0);assert a.neighborhoodFrameworkEvent.equals("idle");}
 public static void main(String[] args){
  GameActivity a=new GameActivity();GameActivity.active=a;MotionEvent e=new MotionEvent();
  expect(a,e,true); // lost UP, hover exit with zero mask releases the preview gate
  a.touch.finger=true;expect(a,e,false);a.touch.finger=false;
  e.buttons=2;expect(a,e,false);e.buttons=0;
  e.source=InputDevice.SOURCE_STYLUS;expect(a,e,false);
  e.source=InputDevice.SOURCE_MOUSE|InputDevice.SOURCE_STYLUS;expect(a,e,false);
  e.source=InputDevice.SOURCE_TOUCHPAD;expect(a,e,false);
  e.source=InputDevice.SOURCE_MOUSE;e.action=2;expect(a,e,false);e.action=10;
  a.cs=true;expect(a,e,false);a.cs=false;
  a.started=false;expect(a,e,false);a.started=true;
  GameActivity.active=new GameActivity();expect(a,e,false);GameActivity.active=a;
  a.touch=null;expect(a,e,false);
  System.out.println("PASS actual Activity pointer preview gate: lost-UP release, held drag and finger ownership, stylus/raw-pad exclusion, lifecycle and Castaway guards");
 }
}
'''.replace('BODY',body)
}
jdk=Path(os.environ.get('JAVA_HOME',r'C:\Portable\jdk-24.0.1'))/'bin'
with tempfile.TemporaryDirectory() as folder:
 paths=[]
 for name,text in files.items():
  p=Path(folder,name);p.parent.mkdir(parents=True,exist_ok=True);p.write_text(text,encoding='utf-8');paths.append(str(p))
 subprocess.run([str(jdk/'javac.exe'),'--release','8','-Xlint:-options','-d',folder,*paths],check=True)
 subprocess.run([str(jdk/'java.exe'),'-ea','-cp',folder,'org.sims2.port.Check'],check=True)
