"""Execute the actual shared camera gain/inertia policy without guest bindings."""
from pathlib import Path
import subprocess,tempfile
from check_touch import method,JDK,ROOT
motion=method((ROOT/'android/app/src/org/sims2/port/TouchLayer.java').read_text(encoding='utf-8'),'static final class CameraMotion {')
check=r'''
public class CameraMotionCheck {
 MOTION
 static void near(float a,float b){assert Math.abs(a-b)<.000001f:a+" != "+b;}
 public static void main(String[] args){
  for(String edition:new String[]{"legacy","castaway","petstories","lifestories"}){
   CameraMotion m=new CameraMotion();m.begin(100,0);
   float[] p=m.pan(.3f,.4f,.42f,.51f,0);assert p[0]==.3f&&p[2]==.42f&&p[3]==.51f;
   float[] t=m.turn(.123f,-.2f,.34f,16);assert t[0]==.123f&&t[1]==-.2f&&t[2]==.34f;
   assert !m.release(16)&&m.step(32)==null;
   m.begin(200,80);p=m.pan(.3f,.4f,.42f,.51f,0);near(p[2],.54f);near(p[3],.62f);
   p=m.pan(.9f,.1f,1,.0f,16);assert p[2]==1&&p[3]==0;
   t=m.turn(2,.8f,1,32);near(t[0],(float)Math.PI);assert t[1]==1;near(t[2],(float)Math.PI/2);
   assert m.release(32);float[] coast=m.step(48);assert coast!=null&&coast[2]>0&&coast[3]>0;
   m.cancel();assert m.step(64)==null;
   CameraMotion a=new CameraMotion(),b=new CameraMotion();a.begin(100,80);b.begin(100,80);
   a.pan(.4f,.4f,.416f,.408f,100);b.pan(.4f,.4f,.416f,.408f,100);assert a.release(100)&&b.release(100);
   float[] full=a.step(116),half=b.step(108),other=b.step(116);near(full[0],half[0]+other[0]);near(full[1],half[1]+other[1]);
   m.begin(100,90);m.pan(.4f,.4f,.42f,.4f,100);assert !m.release(181);
   m.begin(100,90);m.pan(.4f,.4f,.42f,.4f,100);assert m.release(100)&&m.step(201)==null;
   m.begin(100,90);m.pan(.4f,.4f,.42f,.4f,100);assert m.release(100);
   for(int now=116;now<=1092;now+=16)m.step(now);assert m.step(1101)==null;
   m.begin(100,90);m.turn(Float.NaN,0,0,100);assert !m.release(100);
   m.begin(100,90);m.pan(.4f,.4f,.42f,.4f,100);m.begin(100,90);assert !m.release(100);
   System.out.println("PASS "+edition+" actual camera gain/inertia: unchanged defaults, bounded axes, time-integrated decay, cancellation/stale sample/stall/time limit");
  }
 }
}
'''.replace(' MOTION',motion)
out=ROOT/'build/gen114/parityport/out/host-fixtures';out.mkdir(parents=True,exist_ok=True)
with tempfile.TemporaryDirectory(prefix='camera-motion-',dir=out) as name:
    folder=Path(name);source=folder/'CameraMotionCheck.java';source.write_text(check,encoding='utf-8')
    subprocess.run([str(JDK/'bin/javac.exe'),'--release','8','-d',str(folder),str(source)],check=True)
    subprocess.run([str(JDK/'bin/java.exe'),'-ea','-cp',str(folder),'CameraMotionCheck'],check=True)
