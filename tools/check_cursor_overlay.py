"""Execute the actual original-cursor overlay method with recorded Canvas/JNI boundaries."""
from pathlib import Path
import os,subprocess,tempfile
def function(text,signature):
    start=text.index(signature);brace=text.index('{',start);depth=1;end=brace+1
    while depth:
        depth+=(text[end]=='{')-(text[end]=='}');end+=1
    return text[start:end]
root=Path(__file__).resolve().parents[1]
text=(root/'android/app/src/org/sims2/port/GamepadLayer.java').read_text(encoding='utf-8')
method=function(text,'private boolean drawOriginalCursor(').replace('android.graphics.','')
source=r'''
class GameInput {static int[] frame;static int previous;static int[] cursorFrame(int p){previous=p;return frame;}}
class PointerIcon {static final int TYPE_NULL=0,TYPE_DEFAULT=1;int kind;PointerIcon(int k){kind=k;}static PointerIcon getSystemIcon(Object c,int kind){return new PointerIcon(kind);}}
class Touch {boolean enabled=true;int icon=1;boolean acceptsStylus(){return enabled;}void setPointerIcon(PointerIcon p){icon=p.kind;}}
class Bitmap {
 enum Config {ARGB_8888}static int made;
 static Bitmap createBitmap(int[] pixels,int offset,int stride,int w,int h,Config config){assert pixels.length==offset+w*h;++made;return new Bitmap();}
}
class RectF {float left,top,right,bottom;RectF(float l,float t,float r,float b){left=l;top=t;right=r;bottom=b;}}
class Paint {enum Style{FILL}void setStyle(Style s){}void setColor(int n){}}
class Color {static int WHITE=-1;}
class Canvas {int draws;RectF rect;void drawBitmap(Bitmap b,Object src,RectF dst,Paint p){++draws;rect=dst;}}
public class CursorOverlayCheck {
 boolean enabled=true,mousePointer,hiddenOsPointer;float x=.525f,y=.5f;int cursorSerial;Bitmap cursorBitmap;Touch touch=new Touch();Paint paint=new Paint();
 int icon=1;void setPointerIcon(PointerIcon p){icon=p.kind;}
 int getWidth(){return 1000;}int getHeight(){return 600;}Object getContext(){return this;}
 /* METHODS */
 static int[] image(int serial,boolean pixels){int[] a=new int[pixels?13:9];a[0]=serial;a[1]=2;a[2]=2;a[3]=1;a[4]=1;a[5]=20;a[6]=10;a[7]=200;a[8]=100;return a;}
 public static void main(String[] args){
  CursorOverlayCheck c=new CursorOverlayCheck();Canvas canvas=new Canvas();
  assert !c.drawOriginalCursor(canvas)&&canvas.draws==0&&c.touch.icon==1;
  c.mousePointer=true;GameInput.frame=image(42,true);assert c.drawOriginalCursor(canvas)&&canvas.draws==1&&c.touch.icon==0&&c.icon==0&&Bitmap.made==1;
  assert canvas.rect.left==95&&canvas.rect.top==95&&canvas.rect.right==105&&canvas.rect.bottom==105:"fit and hotspot";
  GameInput.frame=image(42,false);assert c.drawOriginalCursor(canvas)&&GameInput.previous==42&&Bitmap.made==1;
  GameInput.frame=image(43,true);assert c.drawOriginalCursor(canvas)&&Bitmap.made==2;
  GameInput.frame=new int[]{0,-1,-1,0,0,0,0,200,100};int draws=canvas.draws;
  assert c.drawOriginalCursor(canvas)&&canvas.draws==draws&&c.cursorBitmap==null&&c.cursorSerial==0&&c.touch.icon==0&&c.icon==0:"native hide also hides Android and fallback ring";
  GameInput.frame=image(43,true);assert c.drawOriginalCursor(canvas)&&GameInput.previous==0&&Bitmap.made==3:"visible after hidden reloads bitmap";
  GameInput.frame=null;assert !c.drawOriginalCursor(canvas)&&c.touch.icon==1&&c.icon==1&&c.cursorBitmap==null;
  c.mousePointer=false;GameInput.frame=image(44,true);assert c.drawOriginalCursor(canvas)&&c.touch.icon==1:"controller never overrides OS icon";
  assert canvas.rect.left==520&&canvas.rect.top==295:"controller follows its own validated click position, independent of original guest recenter";
  c.enabled=false;draws=canvas.draws;assert !c.drawOriginalCursor(canvas)&&canvas.draws==draws;
  c.enabled=true;c.touch.enabled=false;assert !c.drawOriginalCursor(canvas);
  System.out.println("original cursor overlay: fit/hotspot/frame reuse, animation frame replacement, native hide, fallback, controller/mouse and blocked input PASS");
 }
}
'''
source=source.replace('/* METHODS */',function(text,'private void osPointer(').replace('android.view.PointerIcon','PointerIcon')+'\n'+method)
jdk=Path(os.environ.get('JAVA_HOME',r'C:\Portable\jdk-24.0.1'))/'bin'
with tempfile.TemporaryDirectory(prefix='cursor-overlay-') as d:
 p=Path(d)/'CursorOverlayCheck.java';p.write_text(source,encoding='utf-8')
 subprocess.run([jdk/'javac','--release','8','-d',d,p],check=True)
 subprocess.run([jdk/'java','-ea','-cp',d,'CursorOverlayCheck'],check=True)
