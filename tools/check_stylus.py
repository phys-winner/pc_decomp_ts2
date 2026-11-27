"""StylusInput (S Pen hover, contact and side button as a mouse) against stub Android classes.

    python -X utf8 -B tools/check_stylus.py

Compiles android/app/src/org/sims2/port/StylusInput.java with a recording TouchLayer and
GameActivity and checks the mouse and camera events it sends: hover moves only, a contact is a
left press (right with the side button), a drag moves the camera where a finger's would (and a
tap there clicks as the pen lifts), finger streams stay TouchLayer's, blocked input sends nothing.
"""
import os
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
JDK = Path(os.environ.get("JAVA_HOME", r"C:\Portable\jdk-24.0.1"))
EXE = ".exe" if os.name == "nt" else ""

STUBS = {
    "android/content/Context.java": """package android.content;
public class Context {public android.content.res.Resources getResources(){return new android.content.res.Resources();}}""",
    "android/content/res/Resources.java": """package android.content.res;
public class Resources {public android.util.DisplayMetrics getDisplayMetrics(){return new android.util.DisplayMetrics();}}""",
    "android/util/DisplayMetrics.java": "package android.util; public class DisplayMetrics {public float density=2;}",
    "android/os/Looper.java": "package android.os; public class Looper {public static Looper getMainLooper(){return new Looper();}}",
    "android/os/SystemClock.java": "package android.os; public class SystemClock {public static long uptimeMillis(){return Handler.now;}}",
    "android/os/Handler.java": """package android.os;
import java.util.*;
public class Handler {
    public static long now=1000;
    static final class Job {final Runnable r;final long at;final long order;Job(Runnable r,long at,long order){this.r=r;this.at=at;this.order=order;}}
    static final List<Job> jobs=new ArrayList<>();static long serial;
    public Handler(Looper l){}
    public boolean postDelayed(Runnable r,long delay){jobs.add(new Job(r,now+Math.max(0,delay),serial++));return true;}
    public void removeCallbacks(Runnable r){jobs.removeIf(j->j.r==r);}
    public static void advance(long ms){
        long end=now+ms;
        while(true){
            Job next=null;for(Job j:jobs)if(j.at<=end&&(next==null||j.at<next.at||j.at==next.at&&j.order<next.order))next=j;
            if(next==null)break;jobs.remove(next);now=Math.max(now,next.at);next.r.run();
        }
        now=end;
    }
}""",
    "android/view/View.java": """package android.view;
public class View {
    public interface OnTouchListener {boolean onTouch(View v,MotionEvent e);}
    public interface OnHoverListener {boolean onHover(View v,MotionEvent e);}
    private final android.content.Context context;public View(android.content.Context c){context=c;}
    public android.content.Context getContext(){return context;}
    public int getWidth(){return 2000;}public int getHeight(){return 1000;}
    public OnTouchListener touchListener;public OnHoverListener hoverListener;
    public void setOnTouchListener(OnTouchListener l){touchListener=l;}
    public void setOnHoverListener(OnHoverListener l){hoverListener=l;}
}""",
    "android/view/MotionEvent.java": """package android.view;
public class MotionEvent {
    public static final int ACTION_DOWN=0,ACTION_UP=1,ACTION_MOVE=2,ACTION_CANCEL=3,ACTION_POINTER_DOWN=5,ACTION_POINTER_UP=6,
        ACTION_HOVER_MOVE=7,ACTION_HOVER_ENTER=9,ACTION_HOVER_EXIT=10;
    public static final int TOOL_TYPE_UNKNOWN=0,TOOL_TYPE_FINGER=1,TOOL_TYPE_STYLUS=2,TOOL_TYPE_MOUSE=3,TOOL_TYPE_ERASER=4;
    public static final int BUTTON_PRIMARY=1,BUTTON_SECONDARY=2,BUTTON_STYLUS_PRIMARY=32,BUTTON_STYLUS_SECONDARY=64;
    final int action,index,buttons;final int[] ids,tools;final float[] xs,ys;
    public MotionEvent(int action,int index,int buttons,int[] ids,int[] tools,float[] xs,float[] ys){
        this.action=action;this.index=index;this.buttons=buttons;this.ids=ids;this.tools=tools;this.xs=xs;this.ys=ys;}
    public int getActionMasked(){return action;}public int getActionIndex(){return index;}public int getButtonState(){return buttons;}
    public int getToolType(int i){return tools[i];}public int getPointerId(int i){return ids[i];}public int getPointerCount(){return ids.length;}
    public float getX(){return xs[0];}public float getY(){return ys[0];}public float getX(int i){return xs[i];}public float getY(int i){return ys[i];}
    public int findPointerIndex(int id){for(int i=0;i<ids.length;i++)if(ids[i]==id)return i;return -1;}
}""",
    "org/sims2/port/TouchLayer.java": """package org.sims2.port;
final class TouchLayer extends android.view.View {
    boolean accepts=true,fingerCursor,pans;int releases;
    TouchLayer(android.content.Context c){super(c);}
    boolean acceptsStylus(){return accepts;}
    boolean fingerOwnsCursor(){return fingerCursor;}
    boolean stylusPans(int kind){return pans&&((kind&3)==2||(kind&8192)!=0);}
    void releaseAll(){releases++;}
}""",
    "org/sims2/port/GameActivity.java": """package org.sims2.port;
import java.util.*;
final class GameActivity {
    static final List<String> events=new ArrayList<>();static int hitKind=2,context=128;static long token=0;
    static int nativeTouchContext(){return context;}
    static long nativeTouchToolToken(){return token;}
    static boolean nativeTouchPan(float fx,float fy,float tx,float ty){events.add(String.format(Locale.ROOT,"pan %.3f %.3f %.3f %.3f",fx,fy,tx,ty));return true;}
    static void nativeTouchCameraContact(boolean active){events.add("camera "+(active?"on":"off"));}
    static void nativeMouseMove(float x,float y,boolean relative){events.add(String.format(Locale.ROOT,"move %.3f %.3f%s",x,y,relative?" rel":""));}
    static void nativeMouseButton(int button,boolean down){events.add((button==0?"left ":button==1?"right ":"button"+button+" ")+(down?"down":"up"));}
    static int nativeTouchHitKind(float x,float y){return hitKind;}
    static void touchTextRequested(float x,float y){events.add(String.format(Locale.ROOT,"text %.3f %.3f",x,y));}
}""",
}

CHECK = r"""package org.sims2.port;
import android.os.Handler;import android.view.MotionEvent;import java.util.*;
public class StylusCheck {
    static final int PEN=MotionEvent.TOOL_TYPE_STYLUS,FINGER=MotionEvent.TOOL_TYPE_FINGER,SIDE=MotionEvent.BUTTON_STYLUS_PRIMARY;
    static TouchLayer t;
    static MotionEvent one(int action,int tool,int buttons,float x,float y){return new MotionEvent(action,0,buttons,new int[]{0},new int[]{tool},new float[]{x},new float[]{y});}
    static boolean touch(MotionEvent e){return t.touchListener.onTouch(t,e);}
    static boolean hover(int action,int buttons,float x,float y){return t.hoverListener.onHover(t,one(action,PEN,buttons,x,y));}
    static List<String> buttons(){List<String> r=new ArrayList<>();for(String s:GameActivity.events)if(!s.startsWith("move"))r.add(s);return r;}
    static void expect(List<String> actual,String... wanted){if(!actual.equals(Arrays.asList(wanted)))throw new AssertionError("expected "+Arrays.asList(wanted)+" got "+actual);}
    static void fresh(){
        Handler.advance(10000);
        t=new TouchLayer(new android.content.Context());StylusInput.attach(t);
        GameActivity.events.clear();GameActivity.hitKind=2;GameActivity.context=128;GameActivity.token=0;
    }
    static void hoverOnlyMoves(){
        fresh();
        assert hover(MotionEvent.ACTION_HOVER_ENTER,0,500,250);
        assert hover(MotionEvent.ACTION_HOVER_MOVE,0,1000,500);
        assert hover(MotionEvent.ACTION_HOVER_MOVE,0,1500,750);
        assert hover(MotionEvent.ACTION_HOVER_EXIT,0,1500,750);
        Handler.advance(500);
        expect(GameActivity.events,"move 0.250 0.250","move 0.500 0.500","move 0.750 0.750");
        // A mouse's hover is not the pen's.
        assert !t.hoverListener.onHover(t,one(MotionEvent.ACTION_HOVER_MOVE,MotionEvent.TOOL_TYPE_MOUSE,0,10,10));
    }
    static void steadyHoverTap(){
        fresh();
        hover(MotionEvent.ACTION_HOVER_ENTER,0,800,400);Handler.advance(200);hover(MotionEvent.ACTION_HOVER_EXIT,0,800,400);
        GameActivity.events.clear();
        assert touch(one(MotionEvent.ACTION_DOWN,PEN,0,802,401));
        expect(buttons(),"left down");                          // the cursor rested there: no wait
        Handler.advance(20);assert touch(one(MotionEvent.ACTION_UP,PEN,0,802,401));
        expect(buttons(),"left down");                          // a quick tap is held for the game's frames
        Handler.advance(69);expect(buttons(),"left down");
        Handler.advance(1);expect(buttons(),"left down","left up");
        assert t.releases==1:"a pen contact ends what a finger gesture left";
    }
    static void tapWithoutHoverSettles(){
        fresh();
        assert touch(one(MotionEvent.ACTION_DOWN,PEN,0,1000,500));
        expect(GameActivity.events,"move 0.500 0.500");          // cursor first, press once the game can pick there
        Handler.advance(49);expect(buttons());
        Handler.advance(1);expect(buttons(),"left down");
        Handler.advance(100);touch(one(MotionEvent.ACTION_UP,PEN,0,1000,500));
        expect(buttons(),"left down","left up");
    }
    static void upBeforeSettlePresses(){
        fresh();
        touch(one(MotionEvent.ACTION_DOWN,PEN,0,1000,500));Handler.advance(10);
        touch(one(MotionEvent.ACTION_MOVE,PEN,0,1100,500));      // no cursor motion before the press
        touch(one(MotionEvent.ACTION_UP,PEN,0,1100,500));
        expect(GameActivity.events,"move 0.500 0.500","left down","move 0.550 0.500");
        Handler.advance(89);expect(buttons(),"left down");Handler.advance(1);expect(buttons(),"left down","left up");
    }
    static void penDrag(){
        fresh();
        hover(MotionEvent.ACTION_HOVER_MOVE,0,400,400);Handler.advance(100);GameActivity.events.clear();
        touch(one(MotionEvent.ACTION_DOWN,PEN,0,400,400));
        for(int x=420;x<=600;x+=60)touch(one(MotionEvent.ACTION_MOVE,PEN,0,x,400));
        Handler.advance(200);touch(one(MotionEvent.ACTION_UP,PEN,0,600,400));
        expect(GameActivity.events,"move 0.200 0.400","left down","move 0.210 0.400","move 0.240 0.400","move 0.270 0.400","move 0.300 0.400","move 0.300 0.400","left up");
    }
    static void fingersStayTouchLayers(){
        fresh();
        assert !touch(one(MotionEvent.ACTION_DOWN,FINGER,0,100,100));
        assert !touch(one(MotionEvent.ACTION_MOVE,FINGER,0,300,100));
        assert !touch(one(MotionEvent.ACTION_UP,FINGER,0,300,100));
        Handler.advance(500);expect(GameActivity.events);assert t.releases==0;
        // While a finger gesture or its posted click owns the cursor the hover does not move it.
        t.fingerCursor=true;hover(MotionEvent.ACTION_HOVER_MOVE,0,10,10);expect(GameActivity.events);t.fingerCursor=false;
    }
    static void sideButtonContactIsRight(){
        fresh();
        hover(MotionEvent.ACTION_HOVER_ENTER,0,600,300);Handler.advance(100);GameActivity.events.clear();
        touch(one(MotionEvent.ACTION_DOWN,PEN,SIDE,600,300));Handler.advance(150);touch(one(MotionEvent.ACTION_UP,PEN,SIDE,600,300));
        expect(buttons(),"right down","right up");
        // Lifting with the button still held is not a new press.
        hover(MotionEvent.ACTION_HOVER_ENTER,SIDE,600,300);hover(MotionEvent.ACTION_HOVER_MOVE,SIDE,600,300);
        hover(MotionEvent.ACTION_HOVER_MOVE,0,600,300);Handler.advance(500);
        expect(buttons(),"right down","right up");
        // Some pens report the side button as the secondary button.
        GameActivity.events.clear();touch(one(MotionEvent.ACTION_DOWN,PEN,MotionEvent.BUTTON_SECONDARY,600,300));
        Handler.advance(150);touch(one(MotionEvent.ACTION_UP,PEN,MotionEvent.BUTTON_SECONDARY,600,300));
        expect(buttons(),"right down","right up");
    }
    static void hoverSideButtonClicks(){
        fresh();
        hover(MotionEvent.ACTION_HOVER_ENTER,0,600,300);hover(MotionEvent.ACTION_HOVER_MOVE,SIDE,600,300);
        expect(GameActivity.events,"move 0.300 0.300","move 0.300 0.300","right down");
        hover(MotionEvent.ACTION_HOVER_MOVE,SIDE,610,300);hover(MotionEvent.ACTION_HOVER_MOVE,0,610,300);
        expect(buttons(),"right down","right up");
        // Held side button, then the pen touches: one right press carried into the contact, not two.
        GameActivity.events.clear();
        hover(MotionEvent.ACTION_HOVER_MOVE,SIDE,610,300);hover(MotionEvent.ACTION_HOVER_EXIT,SIDE,610,300);Handler.advance(5);
        touch(one(MotionEvent.ACTION_DOWN,PEN,SIDE,610,300));touch(one(MotionEvent.ACTION_MOVE,PEN,SIDE,700,300));
        Handler.advance(200);touch(one(MotionEvent.ACTION_UP,PEN,SIDE,700,300));Handler.advance(500);
        expect(buttons(),"right down","right up");
        // Held side button and the pen leaving the screen's range: released after the exit grace.
        GameActivity.events.clear();
        hover(MotionEvent.ACTION_HOVER_ENTER,0,610,300);hover(MotionEvent.ACTION_HOVER_MOVE,SIDE,610,300);hover(MotionEvent.ACTION_HOVER_EXIT,SIDE,610,300);
        Handler.advance(119);expect(buttons(),"right down");Handler.advance(1);expect(buttons(),"right down","right up");
    }
    static void blockedSendsNothing(){
        fresh();t.accepts=false;
        assert hover(MotionEvent.ACTION_HOVER_MOVE,0,500,500);
        assert !touch(one(MotionEvent.ACTION_DOWN,PEN,0,500,500)):"a blocked stream goes to TouchLayer, which discards it";
        assert !touch(one(MotionEvent.ACTION_UP,PEN,0,500,500));
        Handler.advance(500);expect(GameActivity.events);
        // Blocked during a contact: the press is released at once and the rest of the stream ignored.
        fresh();hover(MotionEvent.ACTION_HOVER_MOVE,0,500,500);Handler.advance(100);GameActivity.events.clear();
        touch(one(MotionEvent.ACTION_DOWN,PEN,0,500,500));t.accepts=false;
        touch(one(MotionEvent.ACTION_MOVE,PEN,0,700,500));touch(one(MotionEvent.ACTION_UP,PEN,0,700,500));Handler.advance(500);
        expect(GameActivity.events,"move 0.250 0.500","left down","left up");
        // Blocked while the press still waits for the cursor to settle: no press at all.
        fresh();touch(one(MotionEvent.ACTION_DOWN,PEN,0,500,500));t.accepts=false;Handler.advance(100);
        expect(buttons());t.accepts=true;touch(one(MotionEvent.ACTION_UP,PEN,0,500,500));Handler.advance(500);expect(buttons());
        // A cancelled stream releases its press.
        fresh();hover(MotionEvent.ACTION_HOVER_MOVE,0,500,500);Handler.advance(100);GameActivity.events.clear();
        touch(one(MotionEvent.ACTION_DOWN,PEN,0,500,500));touch(one(MotionEvent.ACTION_CANCEL,PEN,0,500,500));
        expect(buttons(),"left down","left up");
    }
    static void penJoinsFingerGesture(){
        fresh();
        assert !touch(one(MotionEvent.ACTION_DOWN,FINGER,0,100,900));
        MotionEvent join=new MotionEvent(MotionEvent.ACTION_POINTER_DOWN,1,0,new int[]{0,1},new int[]{FINGER,PEN},new float[]{100,1000},new float[]{900,500});
        assert touch(join)&&t.releases==1:"the finger gesture is cancelled";
        Handler.advance(50);
        assert touch(new MotionEvent(MotionEvent.ACTION_MOVE,0,0,new int[]{0,1},new int[]{FINGER,PEN},new float[]{300,1100},new float[]{900,500}));
        assert touch(new MotionEvent(MotionEvent.ACTION_POINTER_UP,1,0,new int[]{0,1},new int[]{FINGER,PEN},new float[]{300,1100},new float[]{900,500}));
        Handler.advance(100);
        assert touch(one(MotionEvent.ACTION_UP,FINGER,0,300,900)):"the rest of the stream stays the pen's";
        expect(GameActivity.events,"move 0.500 0.500","left down","move 0.550 0.500","move 0.550 0.500","left up");
    }
    static void textFieldTap(){
        fresh();GameActivity.hitKind=1|16;
        hover(MotionEvent.ACTION_HOVER_MOVE,0,1000,200);Handler.advance(100);GameActivity.events.clear();
        touch(one(MotionEvent.ACTION_DOWN,PEN,0,1000,200));Handler.advance(30);touch(one(MotionEvent.ACTION_UP,PEN,0,1001,200));
        Handler.advance(100);expect(GameActivity.events,"move 0.500 0.200","left down","move 0.501 0.200","left up","text 0.500 0.200");
        // A drag over the field is a selection, not a tap.
        GameActivity.events.clear();touch(one(MotionEvent.ACTION_DOWN,PEN,0,1000,200));touch(one(MotionEvent.ACTION_MOVE,PEN,0,1100,200));
        Handler.advance(100);touch(one(MotionEvent.ACTION_UP,PEN,0,1100,200));Handler.advance(100);
        for(String s:GameActivity.events)assert !s.startsWith("text"):GameActivity.events;
    }
    static void penDragMovesCamera(){
        fresh();t.pans=true;
        hover(MotionEvent.ACTION_HOVER_MOVE,0,400,400);Handler.advance(100);GameActivity.events.clear();
        touch(one(MotionEvent.ACTION_DOWN,PEN,0,400,400));
        Handler.advance(200);expect(GameActivity.events,"move 0.200 0.400");   // nothing pressed while it may still be a drag
        touch(one(MotionEvent.ACTION_MOVE,PEN,0,410,400));                       // within the slop (16 px): still a possible tap
        touch(one(MotionEvent.ACTION_MOVE,PEN,0,500,400));
        touch(one(MotionEvent.ACTION_MOVE,PEN,0,600,500));
        touch(one(MotionEvent.ACTION_UP,PEN,0,600,500));Handler.advance(500);
        expect(GameActivity.events,"move 0.200 0.400","camera on","pan 0.200 0.400 0.250 0.400","pan 0.250 0.400 0.300 0.500","camera off");
        // The hover takes the cursor again once the pen lifts.
        hover(MotionEvent.ACTION_HOVER_ENTER,0,600,500);
        expect(GameActivity.events,"move 0.200 0.400","camera on","pan 0.200 0.400 0.250 0.400","pan 0.250 0.400 0.300 0.500","camera off","move 0.300 0.500");
        // The HUD's transparent background pans like the world.
        fresh();t.pans=true;GameActivity.hitKind=1|8192;
        touch(one(MotionEvent.ACTION_DOWN,PEN,0,400,400));touch(one(MotionEvent.ACTION_MOVE,PEN,0,500,400));touch(one(MotionEvent.ACTION_UP,PEN,0,500,400));
        Handler.advance(500);expect(buttons(),"camera on","pan 0.200 0.400 0.250 0.400","camera off");
    }
    static void cameraTapClicks(){
        fresh();t.pans=true;
        hover(MotionEvent.ACTION_HOVER_MOVE,0,400,400);Handler.advance(100);GameActivity.events.clear();
        touch(one(MotionEvent.ACTION_DOWN,PEN,0,400,400));touch(one(MotionEvent.ACTION_MOVE,PEN,0,406,403));
        Handler.advance(120);touch(one(MotionEvent.ACTION_UP,PEN,0,406,403));
        expect(GameActivity.events,"move 0.200 0.400","left down");          // a still contact clicks where it touched, as it lifts
        Handler.advance(89);expect(buttons(),"left down");Handler.advance(1);expect(buttons(),"left down","left up");
        // Without a hover the click waits for the game to pick under the fresh cursor, even after the lift.
        fresh();t.pans=true;
        touch(one(MotionEvent.ACTION_DOWN,PEN,0,1000,500));Handler.advance(20);touch(one(MotionEvent.ACTION_UP,PEN,0,1000,500));
        expect(GameActivity.events,"move 0.500 0.500");
        Handler.advance(29);expect(buttons());Handler.advance(1);expect(buttons(),"left down");
        // A hover right after the lift leaves the cursor on the click until it is done.
        hover(MotionEvent.ACTION_HOVER_ENTER,0,1200,500);expect(GameActivity.events,"move 0.500 0.500","left down");
        Handler.advance(90);expect(buttons(),"left down","left up");
        // A new contact while that tap still waits completes its click first.
        fresh();t.pans=true;
        touch(one(MotionEvent.ACTION_DOWN,PEN,0,1000,500));Handler.advance(10);touch(one(MotionEvent.ACTION_UP,PEN,0,1000,500));
        touch(one(MotionEvent.ACTION_DOWN,PEN,0,1000,500));expect(buttons(),"left down","left up");
    }
    static void cameraPanEnds(){
        // A context change (a dialog, another tool) during the drag stops the camera and clicks nothing.
        fresh();t.pans=true;
        touch(one(MotionEvent.ACTION_DOWN,PEN,0,400,400));touch(one(MotionEvent.ACTION_MOVE,PEN,0,500,400));
        GameActivity.context=1|128;
        touch(one(MotionEvent.ACTION_MOVE,PEN,0,600,400));touch(one(MotionEvent.ACTION_UP,PEN,0,600,400));Handler.advance(500);
        expect(GameActivity.events,"move 0.200 0.400","camera on","pan 0.200 0.400 0.250 0.400","camera off");
        // A cancelled stream ends the camera contact.
        fresh();t.pans=true;
        touch(one(MotionEvent.ACTION_DOWN,PEN,0,400,400));touch(one(MotionEvent.ACTION_MOVE,PEN,0,500,400));
        touch(one(MotionEvent.ACTION_CANCEL,PEN,0,500,400));Handler.advance(500);
        expect(GameActivity.events,"move 0.200 0.400","camera on","pan 0.200 0.400 0.250 0.400","camera off");
        // The side button keeps its right press where a drag would move the camera.
        fresh();t.pans=true;hover(MotionEvent.ACTION_HOVER_MOVE,0,400,400);Handler.advance(100);GameActivity.events.clear();
        touch(one(MotionEvent.ACTION_DOWN,PEN,SIDE,400,400));touch(one(MotionEvent.ACTION_MOVE,PEN,SIDE,500,400));
        Handler.advance(100);touch(one(MotionEvent.ACTION_UP,PEN,SIDE,500,400));Handler.advance(500);
        expect(GameActivity.events,"move 0.200 0.400","right down","move 0.250 0.400","move 0.250 0.400","right up");
    }
    public static void main(String[] args){
        hoverOnlyMoves();steadyHoverTap();tapWithoutHoverSettles();upBeforeSettlePresses();penDrag();fingersStayTouchLayers();
        sideButtonContactIsRight();hoverSideButtonClicks();blockedSendsNothing();penJoinsFingerGesture();textFieldTap();
        penDragMovesCamera();cameraTapClicks();cameraPanEnds();
        System.out.println("Stylus PASS: hover moves only, steady/settled/quick taps, pen drag, finger streams untouched, side-button right press (contact, hover, carried, exit grace), blocked/cancelled input, pen over finger gesture, text field tap, camera drag (world, HUD background), camera-context taps, camera stop on context change/cancel");
    }
}
"""


def main():
    with tempfile.TemporaryDirectory(prefix="sims2-stylus-") as folder:
        base = Path(folder)
        paths = []
        for name, source in {**STUBS, "org/sims2/port/StylusCheck.java": CHECK}.items():
            path = base / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(source, encoding="utf-8")
            paths.append(str(path))
        paths.append(str(ROOT / "android/app/src/org/sims2/port/StylusInput.java"))
        subprocess.run([str(JDK / "bin" / ("javac" + EXE)), "--release", "8", "-Xlint:-options", "-encoding", "UTF-8",
                        "-d", str(base), *paths], check=True)
        subprocess.run([str(JDK / "bin" / ("java" + EXE)), "-ea", "-cp", str(base), "org.sims2.port.StylusCheck"], check=True)


if __name__ == "__main__":
    main()
