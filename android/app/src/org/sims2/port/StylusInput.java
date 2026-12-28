package org.sims2.port;

import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.view.MotionEvent;
import android.view.View;
import java.util.ArrayDeque;

/** An S Pen or other active stylus as a plain PC mouse over TouchLayer, apart from the finger gestures.
 *
 *  Hover (the tip near the screen, not touching) moves the cursor only: WM_MOUSEMOVE at the tip,
 *  through the same view-to-game mapping as touch, so tooltips and the held catalog object follow it.
 *  A pen tap is a left click at the tip, without the finger's enlarged targets or target chooser.
 *  Where a finger's drag moves the camera (TouchLayer.stylusPans: the world or the HUD's background
 *  in Live without a tool, the neighborhood, the camera tool) a pen drag moves it the same way, and
 *  the click waits for the pen to lift; everywhere else (the interface, Buy and Build tools, CAS) a
 *  pen contact is a left press at once and a pen drag a left-button mouse drag. Finger pinch and
 *  swipe gestures never see the pen. With the side button (BUTTON_STYLUS_PRIMARY) held the contact
 *  is a right button press instead, and pressing the side button while hovering is a right click at
 *  the cursor.
 *
 *  It is attached through View listeners (attach), so TouchLayer's own gesture code is unchanged:
 *  a touch stream that starts with a finger stays TouchLayer's, a stream that starts with the pen is
 *  this class's, and a pen joining a finger gesture cancels that gesture and takes the stream. */
final class StylusInput implements View.OnTouchListener,View.OnHoverListener {
    private static final int NONE=-1,LEFT=0,RIGHT=1;
    /** The side button. Some pens report it as the secondary mouse button. */
    private static final int SIDE=MotionEvent.BUTTON_STYLUS_PRIMARY|MotionEvent.BUTTON_SECONDARY;
    /** The game picks what lies under the cursor between frames: a press waits until the cursor has rested
     *  this long where it is (no wait after a steady hover), as TouchLayer's taps do. */
    private static final long SETTLE_MS=50;
    /** Shortest press the game sees, as TouchLayer's taps hold theirs: a quick pen tap still spans frames. */
    private static final long MIN_HOLD_MS=90;
    /** HOVER_EXIT also comes just before the pen touches; a right press held from the hover carries into
     *  that contact instead of clicking twice. Without a contact it is released after this. */
    private static final long EXIT_GRACE_MS=120;
    /** TouchLayer's flags from nativeTouchHitKind: an original UI element, and an editable text field. */
    private static final int HIT_UI=1,HIT_TEXT=16;

    private final TouchLayer touch;
    private final Handler handler=new Handler(Looper.getMainLooper());
    private final float slop;
    private boolean owner;                  // this touch stream is the pen's
    private int pen=-1;                     // the pen's pointer id in it
    private int planned=NONE,held=NONE;     // the contact's button: waiting to press, pressed in the game
    private boolean hoverRight,side;        // a right press held from hover; the side button last seen
    private boolean moved,textField,textLabel;
    private boolean tapOrPan,panning,lifted;// a contact where a drag moves the camera: undecided, moving it; its tap lifted before the press
    private Origin origin;
    private final ArrayDeque<Input> inputs=new ArrayDeque<>();
    private boolean draining;
    private long pressedAt,anchorAt;
    private float downX,downY,penX,penY,anchorX=-1,anchorY=-1,panX,panY;

    private final Runnable press=new Runnable(){public void run(){pressPlanned();}};
    private final Runnable release=new Runnable(){public void run(){releaseHeld(true);}};
    private final Runnable exitRelease=new Runnable(){public void run(){releaseHover();}};

    /** Capture at arrival, even when an earlier click still owns the cursor. */
    private final class Origin {
        final int context=GameInput.nativeTouchContext(),width=touch.getWidth(),height=touch.getHeight();
        final long token=GameInput.nativeTouchToolToken(),size=GameInput.nativeTouchGameSize(),epoch=GameInput.nativeTouchLayoutEpoch();
        boolean stable(){
            return touch.acceptsStylus()&&width>0&&height>0&&touch.getWidth()==width&&touch.getHeight()==height
                    &&GameInput.nativeTouchContext()==context&&GameInput.nativeTouchToolToken()==token
                    &&GameInput.nativeTouchGameSize()==size&&GameInput.nativeTouchLayoutEpoch()==epoch;
        }
    }
    private final class Input {
        final int action;final float x,y;final boolean right;final Origin atDown;
        Input(int action,float x,float y,boolean right){
            this.action=action;this.x=x;this.y=y;this.right=right;atDown=action==MotionEvent.ACTION_DOWN?new Origin():null;
        }
    }
    private void input(int action,float x,float y,boolean right){inputs.addLast(new Input(action,x,y,right));drain();}
    private void drain(){
        if(draining)return;
        draining=true;
        try{
            while(!inputs.isEmpty()){
                Input next=inputs.peekFirst();
                if(next.atDown!=null&&!flush())return;
                if(inputs.isEmpty())return; // invalidation while finishing the old click cancels queued contacts too
                inputs.removeFirst();
                if(next.atDown!=null)begin(next);
                else if(next.action==MotionEvent.ACTION_MOVE)drag(next.x,next.y);
                else finish(next.x,next.y);
            }
        }finally{draining=false;}
    }

    private StylusInput(TouchLayer touch){
        this.touch=touch;slop=8*touch.getContext().getResources().getDisplayMetrics().density;
    }
    static StylusInput attach(TouchLayer touch){
        StylusInput stylus=new StylusInput(touch);
        touch.cancelStylus=stylus::cancel;
        touch.setOnTouchListener(stylus);touch.setOnHoverListener(stylus);
        return stylus;
    }

    private static boolean stylus(MotionEvent e,int index){
        int tool=e.getToolType(index);
        return tool==MotionEvent.TOOL_TYPE_STYLUS||tool==MotionEvent.TOOL_TYPE_ERASER;
    }
    private static boolean sideButton(MotionEvent e){return (e.getButtonState()&SIDE)!=0;}
    private static float unit(float v){return Math.max(0,Math.min(1,v));}
    private boolean pressing(){return planned!=NONE||held!=NONE;}

    /** The cursor to a point of the view, as TouchLayer's point(): the native side maps it to the game's resolution. */
    private void cursor(float x,float y){
        int w=touch.getWidth(),h=touch.getHeight();if(w<=0||h<=0)return;
        long now=SystemClock.uptimeMillis();
        if(anchorX<0||Math.hypot(x-anchorX,y-anchorY)>slop){anchorX=x;anchorY=y;anchorAt=now;}
        GameInput.nativeMouseMove(unit(x/w),unit(y/h),false);
    }
    private static void button(int button,boolean down){GameInput.nativeMouseButton(button,down);}

    @Override public boolean onHover(View v,MotionEvent e){
        if(!stylus(e,0))return false;   // a mouse keeps its default hover handling
        int a=e.getActionMasked();boolean now=sideButton(e);
        if(!touch.acceptsStylus()){cancel();return true;}
        if(a==MotionEvent.ACTION_HOVER_EXIT){
            if(hoverRight){handler.removeCallbacks(exitRelease);handler.postDelayed(exitRelease,EXIT_GRACE_MS);}
            return true;
        }
        if(a!=MotionEvent.ACTION_HOVER_ENTER&&a!=MotionEvent.ACTION_HOVER_MOVE)return true;
        handler.removeCallbacks(exitRelease);
        if(owner||pressing())return true;   // the pen's own press (or its held release) has the cursor
        // A blocked layer, or a finger gesture or posted finger click owning the cursor: no motion, no hover clicks.
        // The cursor may be moved elsewhere meanwhile, so the next press waits for the game to pick under it again.
        if(!touch.acceptsStylus()||touch.fingerOwnsCursor()){releaseHover();side=now;anchorX=-1;return true;}
        cursor(e.getX(),e.getY());
        // Entering from an Android control (which took the hover there) is not a button edge.
        if(a==MotionEvent.ACTION_HOVER_ENTER&&!hoverRight)side=now;
        if(now&&!side){hoverRight=true;button(RIGHT,true);}
        else if(!now&&hoverRight)releaseHover();
        side=now;return true;
    }

    @Override public boolean onTouch(View v,MotionEvent e){
        int a=e.getActionMasked(),index=e.getActionIndex();
        if(a==MotionEvent.ACTION_CANCEL){boolean consumed=owner||pressing()||!inputs.isEmpty();cancel();owner=false;return consumed;}
        if(a==MotionEvent.ACTION_DOWN){
            owner=false;
            if(!stylus(e,index)){cancel();return false;} // explicit cancellation before a finger takes the cursor
            if(!touch.acceptsStylus()){cancel();return false;}
            owner=true;pen=e.getPointerId(index);input(MotionEvent.ACTION_DOWN,e.getX(index),e.getY(index),sideButton(e));return true;
        }
        if(!owner){
            // The pen joining a finger gesture wins: that gesture is cancelled and the rest of the stream is the pen's.
            if(a!=MotionEvent.ACTION_POINTER_DOWN||!stylus(e,index)||!touch.acceptsStylus())return false;
            owner=true;pen=e.getPointerId(index);input(MotionEvent.ACTION_DOWN,e.getX(index),e.getY(index),sideButton(e));return true;
        }
        // A dialog, a lost focus or a running command took input during the contact.
        if(!touch.acceptsStylus())cancel();
        if(a==MotionEvent.ACTION_POINTER_DOWN){
            // The pen touching again while a finger of its stream remains.
            if(pen<0&&stylus(e,index)&&touch.acceptsStylus()){
                pen=e.getPointerId(index);input(MotionEvent.ACTION_DOWN,e.getX(index),e.getY(index),sideButton(e));
            }
            return true;
        }
        int i=pen<0?-1:e.findPointerIndex(pen);
        if(a==MotionEvent.ACTION_MOVE){if(i>=0)input(a,e.getX(i),e.getY(i),false);return true;}
        if((a==MotionEvent.ACTION_POINTER_UP||a==MotionEvent.ACTION_UP)&&index==i){input(MotionEvent.ACTION_UP,e.getX(i),e.getY(i),false);pen=-1;}
        if(a==MotionEvent.ACTION_UP){owner=false;pen=-1;}
        return true;
    }

    private void begin(Input input){
        handler.removeCallbacks(exitRelease);
        origin=input.atDown;
        if(!origin.stable()){cancel();return;}
        touch.releaseFingerInput();        // ends finger input without cancelling the hover press carried into this contact
        moved=false;tapOrPan=false;
        float x=input.x,y=input.y;downX=penX=x;downY=penY=y;
        int w=touch.getWidth(),h=touch.getHeight();
        int kind=w>0&&h>0?GameInput.nativeTouchHitKind(unit(x/w),unit(y/h)):0;
        textField=(kind&3)==HIT_UI&&(kind&HIT_TEXT)!=0;
        textLabel=!input.right&&TouchLayer.textLabel(kind);
        boolean right=input.right;side=right;
        if(!textLabel)cursor(x,y);
        if(right&&hoverRight){hoverRight=false;held=RIGHT;pressedAt=SystemClock.uptimeMillis();return;}
        releaseHover();
        if(textLabel){planned=NONE;return;}
        planned=right?RIGHT:LEFT;
        // Where a finger's drag moves the camera the pen's does too: nothing is pressed until it is a tap.
        tapOrPan=!right&&touch.stylusPans(kind);
        if(tapOrPan)return;
        long wait=SETTLE_MS-(SystemClock.uptimeMillis()-anchorAt);
        if(wait>0)handler.postDelayed(press,wait);else pressPlanned();
    }
    private void pressPlanned(){
        handler.removeCallbacks(press);
        boolean tap=lifted;lifted=false;
        if(planned==NONE)return;
        if(!stablePanOrigin()){cancel();return;}
        // The press goes where the pen touched; a drag started meanwhile follows once it is down.
        held=planned;planned=NONE;pressedAt=SystemClock.uptimeMillis();
        button(held,true);
        if(penX!=downX||penY!=downY)cursor(penX,penY);
        if(tap)handler.postDelayed(release,MIN_HOLD_MS);   // the pen has lifted already: the click completes itself
    }
    /** Keep the previous click's settle and hold deadlines before admitting the next contact. */
    private boolean flush(){
        endPan();
        if(planned!=NONE){
            tapOrPan=false;lifted=true;handler.removeCallbacks(press);
            long wait=SETTLE_MS-(SystemClock.uptimeMillis()-anchorAt);
            if(wait>0)handler.postDelayed(press,wait);else pressPlanned();
            return planned==NONE&&held==NONE;
        }
        if(held!=NONE){
            long wait=MIN_HOLD_MS-(SystemClock.uptimeMillis()-pressedAt);
            if(wait>0){handler.removeCallbacks(release);handler.postDelayed(release,wait);return false;}
            releaseHeld(true);
        }
        return true;
    }
    private void drag(float x,float y){
        penX=x;penY=y;
        if(!moved&&Math.hypot(x-downX,y-downY)>slop){moved=true;if(tapOrPan)startPan();}
        if(panning)panTo(x,y);
        else if(held!=NONE)cursor(x,y);
    }
    private void startPan(){
        tapOrPan=false;planned=NONE;panning=true;panX=downX;panY=downY;
        GameInput.nativeTouchCameraContact(true);
    }
    /** A deferred tap and camera motion must stay in the context and geometry captured at contact. */
    private boolean stablePanOrigin(){
        return origin!=null&&origin.stable();
    }
    /** The camera follows the pen as TouchLayer.pan has it follow a finger. */
    private void panTo(float x,float y){
        int w=touch.getWidth(),h=touch.getHeight();
        if(!stablePanOrigin()){cancel();return;}
        if(x!=panX||y!=panY)GameInput.nativeTouchPan(unit(panX/w),unit(panY/h),unit(x/w),unit(y/h));
        panX=x;panY=y;
    }
    private void endPan(){
        if(!panning)return;
        panning=false;GameInput.nativeTouchCameraContact(false);
    }
    private void finish(float x,float y){
        if((planned!=NONE||panning)&&!stablePanOrigin()){cancel();return;}
        drag(x,y);
        if(textLabel){
            textLabel=false;
            int w=touch.getWidth(),h=touch.getHeight();
            if(!moved&&w>0&&h>0&&touch.acceptsStylus())GameInput.touchTextRequested(unit(downX/w),unit(downY/h));
            return;
        }
        if(panning){endPan();return;}
        if(tapOrPan){
            // A tap where a drag would have moved the camera: the click goes where the pen touched,
            // once the game can pick there (TouchLayer's taps click at their down point too).
            tapOrPan=false;penX=downX;penY=downY;
        }
        if(planned!=NONE){
            lifted=true;handler.removeCallbacks(press);
            long wait=SETTLE_MS-(SystemClock.uptimeMillis()-anchorAt);
            if(wait>0)handler.postDelayed(press,wait);else pressPlanned();
            return;
        }
        if(held==NONE)return;
        long remaining=MIN_HOLD_MS-(SystemClock.uptimeMillis()-pressedAt);
        if(remaining>0)handler.postDelayed(release,remaining);else releaseHeld(true);
    }
    private void releaseHeld(boolean completed){
        handler.removeCallbacks(release);
        if(held==NONE)return;
        int button=held;held=NONE;
        button(button,false);
        // A pen tap on a text field opens the Android editor, as a finger tap does (TouchLayer.Click).
        if(completed&&button==LEFT&&textField&&!moved&&touch.acceptsStylus()){
            int w=touch.getWidth(),h=touch.getHeight();
            if(w>0&&h>0)GameInput.touchTextRequested(unit(downX/w),unit(downY/h));
        }
        textField=false;
        drain();
    }
    private void releaseHover(){
        handler.removeCallbacks(exitRelease);
        if(hoverRight){hoverRight=false;button(RIGHT,false);}
    }
    void cancel(){
        inputs.clear();handler.removeCallbacks(press);planned=NONE;pen=-1;tapOrPan=lifted=false;
        endPan();releaseHeld(false);releaseHover();
        textField=textLabel=false;side=false;anchorX=-1;
    }
}
