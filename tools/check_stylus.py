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
    public int width=2000,height=1000;
    public int getWidth(){return width;}public int getHeight(){return height;}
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
    boolean accepts=true,fingerCursor,pans,castaway;int releases;Runnable cancelStylus;
    static final int MODAL=1,OPTIONS=2,CAS=4,CHOOSER=8,LOADING=16,LOT_INFO=32;
    static final int TOWN=64,LIVE=128,TEXT_FOCUS=1024,TOWN_LOT_TOOL=7,PAN_BACKGROUND=8192;
    static final int BLOCKERS=MODAL|OPTIONS|CHOOSER|LOADING|LOT_INFO;
    TouchLayer(android.content.Context c){super(c);}
    boolean acceptsStylus(){return accepts;}
    boolean fingerOwnsCursor(){return fingerCursor;}
    boolean stylusPans(int kind){return pans&&productionStylusPans(kind);}
    boolean productionStylusPans(int kind){throw new AssertionError("production method not installed");}
    void releaseAll(){if(cancelStylus!=null)cancelStylus.run();releaseFingerInput();}
    void releaseFingerInput(){releases++;}
    // Drawing cancellation and finger clearing are covered by check_touch.
    // Record their current releaseAll boundary while executing the real pen hook.
    boolean retired,clearSend;int drawingCancels;
    void cancelDrawing(){drawingCancels++;}
    boolean toolDrags(){return false;}
    void clear(boolean send,boolean escape){assert drawingCancels>0;clearSend=send;releaseFingerInput();}
    // production TEXT_LABEL
}""",
    "org/sims2/port/GameActivity.java": """package org.sims2.port;
import java.util.*;
final class GameActivity {
    static final List<String> events=new ArrayList<>();static int hitKind=2,context=128;static long token=0,size=1000,epoch=1;
    static long nativeTouchGameSize(){return size;}
    static long nativeTouchLayoutEpoch(){return epoch;}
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
        GameActivity.events.clear();GameActivity.hitKind=2;GameActivity.context=128;GameActivity.token=0;GameActivity.size=1000;GameActivity.epoch=1;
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
        expect(GameActivity.events,"move 0.500 0.500");
        Handler.advance(39);expect(buttons());                 // lift at t+10 does not bypass the t+50 settle
        Handler.advance(1);
        // Press at the down point, then replay the drag to the lift point with the button held.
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
    static void textLabelTap(){
        // A name the original shows as plain text: its card closes under a moved cursor, so no move and no press.
        fresh();GameActivity.hitKind=1|16|131072;
        touch(one(MotionEvent.ACTION_DOWN,PEN,0,1000,200));Handler.advance(30);touch(one(MotionEvent.ACTION_UP,PEN,0,1001,200));
        Handler.advance(100);expect(GameActivity.events,"text 0.500 0.200");
        GameActivity.events.clear();touch(one(MotionEvent.ACTION_DOWN,PEN,0,1000,200));touch(one(MotionEvent.ACTION_MOVE,PEN,0,1100,200));
        Handler.advance(100);touch(one(MotionEvent.ACTION_UP,PEN,0,1100,200));Handler.advance(100);
        for(String s:GameActivity.events)assert !s.startsWith("text")&&!s.endsWith("down"):GameActivity.events;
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
        // A new contact while that tap still waits preserves its settle and hold deadlines.
        fresh();t.pans=true;
        touch(one(MotionEvent.ACTION_DOWN,PEN,0,1000,500));Handler.advance(10);touch(one(MotionEvent.ACTION_UP,PEN,0,1000,500));
        touch(one(MotionEvent.ACTION_DOWN,PEN,0,1000,500));expect(buttons());
        Handler.advance(39);expect(buttons());Handler.advance(1);expect(buttons(),"left down");
        Handler.advance(89);expect(buttons(),"left down");Handler.advance(1);expect(buttons(),"left down","left up");
        touch(one(MotionEvent.ACTION_UP,PEN,0,1000,500));expect(buttons(),"left down","left up","left down");
        Handler.advance(90);expect(buttons(),"left down","left up","left down","left up");
    }
    static void rapidContactsRespectHold(){
        for(boolean camera:new boolean[]{false,true}){
            fresh();t.pans=camera;
            hover(MotionEvent.ACTION_HOVER_MOVE,0,400,400);Handler.advance(100);GameActivity.events.clear();
            touch(one(MotionEvent.ACTION_DOWN,PEN,0,400,400));
            long pressedAt=Handler.now+(camera?10:0);
            Handler.advance(10);touch(one(MotionEvent.ACTION_UP,PEN,0,400,400));
            Handler.advance(10);touch(one(MotionEvent.ACTION_DOWN,PEN,0,1000,500));
            Handler.advance(10);touch(one(MotionEvent.ACTION_UP,PEN,0,1000,500));
            // Plain drags repeat their final cursor position on UP; camera taps press on UP.
            if(camera)expect(GameActivity.events,"move 0.200 0.400","left down");
            else expect(GameActivity.events,"move 0.200 0.400","left down","move 0.200 0.400");
            Handler.advance(pressedAt+89-Handler.now);expect(buttons(),"left down");
            Handler.advance(1);
            if(camera)expect(GameActivity.events,"move 0.200 0.400","left down","left up","move 0.500 0.500");
            else expect(GameActivity.events,"move 0.200 0.400","left down","move 0.200 0.400","left up","move 0.500 0.500");
            Handler.advance(49);expect(buttons(),"left down","left up");
            Handler.advance(1);expect(buttons(),"left down","left up","left down");
            Handler.advance(89);expect(buttons(),"left down","left up","left down");
            Handler.advance(1);expect(buttons(),"left down","left up","left down","left up");
        }
    }
    static void rapidContactsPreserveSettle(){
        for(boolean camera:new boolean[]{false,true}){
            fresh();t.pans=camera;
            touch(one(MotionEvent.ACTION_DOWN,PEN,0,1000,500));Handler.advance(10);
            touch(one(MotionEvent.ACTION_UP,PEN,0,1000,500));
            touch(one(MotionEvent.ACTION_DOWN,PEN,0,1000,500));
            touch(one(MotionEvent.ACTION_UP,PEN,0,1000,500));
            expect(GameActivity.events,"move 0.500 0.500");
            Handler.advance(39);expect(buttons());Handler.advance(1);expect(buttons(),"left down");
            Handler.advance(89);expect(buttons(),"left down");
            Handler.advance(1);expect(buttons(),"left down","left up","left down");
            Handler.advance(89);expect(buttons(),"left down","left up","left down");
            Handler.advance(1);expect(buttons(),"left down","left up","left down","left up");
        }
    }
    static void nonCameraDeferredInvalidation(){
        for(boolean afterLift:new boolean[]{false,true})for(int change=0;change<6;change++){
            fresh(); // plain left press is still waiting for its initial cursor settle
            touch(one(MotionEvent.ACTION_DOWN,PEN,0,400,400));Handler.advance(10);
            if(afterLift)touch(one(MotionEvent.ACTION_UP,PEN,0,400,400));
            if(change==0)GameActivity.context=1|128;
            if(change==1)GameActivity.token=2;
            if(change==2)GameActivity.size++;
            if(change==3)GameActivity.epoch++;
            if(change==4)t.width++;
            if(change==5)t.height++;
            Handler.advance(40);expect(buttons());
            if(!afterLift)touch(one(MotionEvent.ACTION_UP,PEN,0,400,400));
            Handler.advance(1000);expect(buttons());
        }
    }
    static void castawayPlainLeftDrag(){
        for(int kind:new int[]{2,1|8192}){
            fresh();t.pans=true;t.castaway=true;GameActivity.hitKind=kind;
            assert !t.stylusPans(kind):"Castaway must use its plain mouse path";
            hover(MotionEvent.ACTION_HOVER_MOVE,0,400,400);Handler.advance(100);GameActivity.events.clear();
            touch(one(MotionEvent.ACTION_DOWN,PEN,0,400,400));
            touch(one(MotionEvent.ACTION_MOVE,PEN,0,500,400));
            Handler.advance(100);touch(one(MotionEvent.ACTION_UP,PEN,0,600,500));Handler.advance(500);
            // Exact events also exclude nativeTouchPan and camera-contact calls.
            expect(GameActivity.events,"move 0.200 0.400","left down","move 0.250 0.400","move 0.300 0.500","left up");
        }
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

    static void lifecycleCancellation(){
        fresh();
        touch(one(MotionEvent.ACTION_DOWN,PEN,0,400,400));Handler.advance(100);
        t.accepts=false;t.releaseAll();Handler.advance(1000);
        expect(buttons(),"left down","left up");
        // A stationary camera drag must end without another pen event.
        fresh();t.pans=true;
        touch(one(MotionEvent.ACTION_DOWN,PEN,0,400,400));touch(one(MotionEvent.ACTION_MOVE,PEN,0,500,400));
        t.accepts=false;t.releaseAll();Handler.advance(1000);
        expect(buttons(),"camera on","pan 0.200 0.400 0.250 0.400","camera off");
        // Cancellation removes both an unpressed tap and its future callback, even after unblocking.
        fresh();touch(one(MotionEvent.ACTION_DOWN,PEN,0,400,400));
        t.accepts=false;t.releaseAll();t.accepts=true;Handler.advance(1000);expect(buttons());
        fresh();t.pans=true;touch(one(MotionEvent.ACTION_DOWN,PEN,0,400,400));
        touch(one(MotionEvent.ACTION_UP,PEN,0,400,400));t.releaseAll();Handler.advance(1000);expect(buttons());
        // Hover blocking must run before owner/pressed/exit early returns.
        fresh();hover(MotionEvent.ACTION_HOVER_ENTER,0,400,400);hover(MotionEvent.ACTION_HOVER_MOVE,SIDE,400,400);
        t.accepts=false;hover(MotionEvent.ACTION_HOVER_EXIT,SIDE,400,400);
        expect(buttons(),"right down","right up");Handler.advance(1000);expect(buttons(),"right down","right up");
        fresh();touch(one(MotionEvent.ACTION_DOWN,PEN,0,400,400));Handler.advance(100);
        t.accepts=false;hover(MotionEvent.ACTION_HOVER_MOVE,SIDE,400,400);Handler.advance(1000);
        expect(buttons(),"left down","left up");
    }
    static void retiredRelease(){
        fresh();t.retired=true;t.releaseAll();
        assert t.drawingCancels==1&&!t.clearSend&&t.releases==1;
    }
    static void cameraTapInvalidation(){
        // Each captured part of the environment is checked both at lift and at delayed press.
        for(int afterLift=0;afterLift<2;afterLift++)for(int change=0;change<6;change++){
            fresh();t.pans=true;
            touch(one(MotionEvent.ACTION_DOWN,PEN,0,400,400));
            if(afterLift==0)Handler.advance(100);
            else {Handler.advance(10);touch(one(MotionEvent.ACTION_UP,PEN,0,400,400));}
            if(change==0){GameActivity.context=1|128;GameActivity.token=2;} // review trace
            if(change==1)GameActivity.token=2;
            if(change==2)GameActivity.size++;
            if(change==3)GameActivity.epoch++;
            if(change==4)t.width++;
            if(change==5)t.height++;
            if(afterLift==0)touch(one(MotionEvent.ACTION_UP,PEN,0,400,400));
            Handler.advance(1000);expect(buttons());
        }
    }
    static void fingerTakesHoverPress(){
        fresh();hover(MotionEvent.ACTION_HOVER_ENTER,0,400,400);
        hover(MotionEvent.ACTION_HOVER_MOVE,SIDE,400,400);hover(MotionEvent.ACTION_HOVER_EXIT,SIDE,400,400);
        assert !touch(one(MotionEvent.ACTION_DOWN,FINGER,0,800,600));
        expect(buttons(),"right down","right up");
        assert t.releases==0:"finger dispatch is unchanged";
        Handler.advance(120);expect(buttons(),"right down","right up");
    }
    public static void main(String[] args){
        lifecycleCancellation();retiredRelease();cameraTapInvalidation();fingerTakesHoverPress();
        hoverOnlyMoves();steadyHoverTap();tapWithoutHoverSettles();upBeforeSettlePresses();penDrag();fingersStayTouchLayers();
        sideButtonContactIsRight();hoverSideButtonClicks();blockedSendsNothing();penJoinsFingerGesture();textFieldTap();textLabelTap();
        penDragMovesCamera();cameraTapClicks();cameraPanEnds();
        rapidContactsRespectHold();rapidContactsPreserveSettle();nonCameraDeferredInvalidation();castawayPlainLeftDrag();
        System.out.println("Stylus PASS: hover moves only, steady/settled/quick taps, pen drag, finger streams untouched, side-button right press (contact, hover, carried, exit grace), blocked/cancelled input, pen over finger gesture, text field tap, camera drag (world, HUD background), camera-context taps, camera stop on context change/cancel, lifecycle cancellation, camera tap context/tool/size/layout invalidation, immediate finger takeover, a: early lift and queued contacts preserve 50 ms settle, b: new DOWN preserves old 90 ms hold before next press, d: non-camera deferred context/tool/size/layout invalidation, f: Castaway plain left drag without nativeTouchPan");
    }
}
"""


def main():
    # Exercise the production release hook rather than a handwritten copy in the recording layer.
    layer = (ROOT / "android/app/src/org/sims2/port/TouchLayer.java").read_text(encoding="utf-8")
    start = layer.index("void releaseAll(){")
    end = layer.index("\n    }", start) + len("\n    }")
    sources = dict(STUBS)
    from input_test_bridge import recording_bridge
    sources['org/sims2/port/GameInput.java']=recording_bridge((ROOT/'android/app/src/org/sims2/port/StylusInput.java').read_text(encoding='utf-8'))
    sources["org/sims2/port/TouchLayer.java"] = sources["org/sims2/port/TouchLayer.java"].replace(
        "void releaseAll(){if(cancelStylus!=null)cancelStylus.run();releaseFingerInput();}", layer[start:end])
    label = layer[layer.index("private static final int TEXT_LABEL="):]
    label = label[:label.index("{return") + label[label.index("{return"):].index("}") + 1]
    sources["org/sims2/port/TouchLayer.java"] = sources["org/sims2/port/TouchLayer.java"].replace("// production TEXT_LABEL", label)
    # Exercise the actual edition guard, so the Castaway regression cannot pass on a stub-only policy.
    start = layer.index("boolean stylusPans(int kind){")
    end = layer.index("\n    }", start) + len("\n    }")
    sources["org/sims2/port/TouchLayer.java"] = sources["org/sims2/port/TouchLayer.java"].replace(
        'boolean productionStylusPans(int kind){throw new AssertionError("production method not installed");}',
        layer[start:end].replace("boolean stylusPans(", "boolean productionStylusPans("))
    with tempfile.TemporaryDirectory(prefix="sims2-stylus-") as folder:
        base = Path(folder)
        paths = []
        for name, source in {**sources, "org/sims2/port/StylusCheck.java": CHECK}.items():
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
