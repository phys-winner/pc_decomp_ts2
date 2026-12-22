"""Execute the actual CAF gamepad adapter, including owner changes during callbacks."""
import subprocess,tempfile
from pathlib import Path
from check_touch import ROOT,JDK
source=(ROOT/'android/app/src/org/sims2/port/CafController.java').read_text(encoding='utf-8')
check='''package org.sims2.port;
final class TouchLayer {static final int CAS=4;}
public class CafControllerCheck {
 static final class Recorder implements CafController.Owner {
  int context=4,hit=2,down,up,moves,wheels;long epoch=1,size=1280L|(720L<<32);boolean change;
  public int context(){return context;}public long epoch(){return epoch;}public long size(){return size;}
  public int hit(float x,float y){return hit;}public void move(float x,float y){moves++;if(change)epoch++;}
  public void button(boolean value){if(value)down++;else up++;}public void wheel(int delta){wheels+=delta;}
 }
 public static void main(String[] args){
  for(String edition:new String[]{"B","CS","PS","LS"}){
   Recorder r=new Recorder();CafController c=new CafController(r);
   c.step(.02f,0,.5f,.5f);assert r.down==1&&r.moves==2&&r.up==0;
   c.step(.02f,0,.5f,.5f);assert r.down==1&&r.up==0;
   c.step(0,0,.5f,.5f);assert r.up==1;
   c.step(0,.3f,.5f,.5f);assert r.wheels==240;
   c.step(.02f,0,.5f,.5f);r.epoch++;c.step(.02f,0,.5f,.5f);assert r.up==2&&r.down==2;
   r.hit=1;c.step(.02f,0,.5f,.5f);assert r.down==2;
   r.hit=2;r.change=true;c.step(.02f,0,.5f,.5f);assert r.down==2;r.change=false;
   c.step(.02f,0,.5f,.5f);r.context=128;c.step(.02f,0,.5f,.5f);assert r.up==3;
   r.context=4;c.step(.02f,0,.5f,.5f);r.size++;c.step(.02f,0,.5f,.5f);assert r.up==4;
   c.step(.02f,0,.5f,.5f);c.cancel();c.cancel();assert r.down==r.up;
   int before=r.down;c.step(Float.NaN,0,.5f,.5f);c.step(.1f,Float.POSITIVE_INFINITY,.5f,.5f);assert r.down==before;
   System.out.println("PASS "+edition+" CAF controller: original balanced model drag/wheel, HUD, epoch/size/mode/callback guards and cancel");
  }
 }
}'''
with tempfile.TemporaryDirectory(prefix='s2-caf-controller-') as name:
    folder=Path(name);a=folder/'CafController.java';b=folder/'CafControllerCheck.java';a.write_text(source);b.write_text(check)
    subprocess.run([str(JDK/'bin/javac.exe'),'--release','8','-d',str(folder),str(a),str(b)],check=True)
    subprocess.run([str(JDK/'bin/java.exe'),'-ea','-cp',str(folder),'org.sims2.port.CafControllerCheck'],check=True)
