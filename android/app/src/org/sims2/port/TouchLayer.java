package org.sims2.port;

import android.content.Context;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.os.Handler;
import android.os.Looper;
import android.view.MotionEvent;
import android.view.View;
import android.view.VelocityTracker;
import android.view.ViewConfiguration;
import android.widget.OverScroller;
import java.io.File;
import java.util.HashMap;
import java.util.Map;

/** Native UI owns its gestures; selected objects use an explicit preview/placement step. */
final class TouchLayer extends View {
    java.util.function.Consumer<Boolean> hardwareCursor;
    /** Pure time-based touch camera policy. Native admission remains with the owner. */
    static final class CameraMotion {
        private float gain=1,retention;
        private final float[] speed=new float[5];
        private long sampleAt,tickAt,releasedAt;
        private boolean sampled,coasting;
        float anchorX,anchorY;
        void begin(int sensitivity,int inertia){
            cancel();gain=Math.max(25,Math.min(200,sensitivity))/100f;
            retention=Math.max(0,Math.min(90,inertia))/100f;
        }
        void cancel(){java.util.Arrays.fill(speed,0);sampled=coasting=false;}
        private void record(long now,float dx,float dy,float yaw,float zoom,float pitch){
            float[] values={dx,dy,yaw,zoom,pitch};boolean moved=false;
            for(float value:values){if(!Float.isFinite(value)){cancel();return;}moved|=value!=0;}
            if(!moved)return;
            long dt=sampled&&now>sampleAt?Math.min(64,now-sampleAt):16;
            for(int i=0;i<5;i++)speed[i]=values[i]/dt;
            sampleAt=now;sampled=true;coasting=false;
        }
        float[] pan(float x,float y,float nx,float ny,long now){
            float tx=gain==1?nx:Math.max(0,Math.min(1,x+(nx-x)*gain));
            float ty=gain==1?ny:Math.max(0,Math.min(1,y+(ny-y)*gain));
            anchorX=tx;anchorY=ty;record(now,tx-x,ty-y,0,0,0);return new float[]{x,y,tx,ty};
        }
        float[] turn(float yaw,float zoom,float pitch,long now){
            float y=gain==1?yaw:Math.max(-(float)Math.PI,Math.min((float)Math.PI,yaw*gain));
            float z=gain==1?zoom:Math.max(-1,Math.min(1,zoom*gain));
            float p=gain==1?pitch:Math.max(-(float)Math.PI/2,Math.min((float)Math.PI/2,pitch*gain));
            record(now,0,0,y,z,p);return new float[]{y,z,p};
        }
        boolean release(long now){
            coasting=sampled&&retention>0&&now>=sampleAt&&now-sampleAt<=80;
            tickAt=releasedAt=now;return coasting;
        }
        float[] step(long now){
            long dt=now-tickAt;
            if(!coasting||dt<=0||dt>100||now-releasedAt>1000){cancel();return null;}
            double rate=-Math.log(retention)/16,decay=Math.exp(-rate*dt),integral=(1-decay)/rate;
            float[] result=new float[5];float energy=0;
            for(int i=0;i<5;i++){result[i]=(float)(speed[i]*integral);speed[i]*=(float)decay;energy+=Math.abs(speed[i]);}
            tickAt=now;if(energy<.000005f){cancel();return null;}return result;
        }
    }
    // JNI attaches query metadata without changing the shared WorldTarget constructor.
    // Weak keys release it when the query/chooser releases its target objects.
    private static final java.util.Map<GameActivity.WorldTarget, Boolean> untested =
            java.util.Collections.synchronizedMap(new java.util.WeakHashMap<>());

    static void markUntested(GameActivity.WorldTarget target) { untested.put(target, true); }

    static boolean needsWorldTargetChoice(GameActivity.WorldTarget[] targets) {
        if (targets.length > 1) return true;
        for (GameActivity.WorldTarget target : targets) if (untested.containsKey(target)) return true;
        return false;
    }

    static final int MODAL=1,OPTIONS=2,CAS=4,CHOOSER=8,LOADING=16,LOT_INFO=32;
    static final int TOWN=64,LIVE=128,BUY=256,BUILD=512,TEXT_FOCUS=1024;
    private static final int BLOCKERS=MODAL|OPTIONS|CHOOSER|LOADING|LOT_INFO;
    private static final int ESC=0x1B;
    /** VOID_KEY_CANCEL_TOOL in input.h: the tool drops its drag and stays chosen. Not Escape: in Legacy the release that follows overtakes it, in the other games
     *  it also opens the "..." drawer or the hotkey help when a build tool is chosen. */
    private static final int CANCEL=0x21B;
    private static final int ROTATE=1,FILL=2,HEIGHT=3;
    private static final int TOWN_LOT_TOOL=7; // A lot or a decoration that is held over the town.
    private final Handler handler=new Handler(Looper.getMainLooper());
    private final CameraMotion cameraMotion=new CameraMotion();
    private long cameraInputStamp,cameraToolStamp;
    private final Runnable cameraTick=new Runnable(){public void run(){
        if(GameInput.inputSerial()!=cameraInputStamp||!stableOrigin()||stream||pointer>=0||held||pending!=null
                ||GameInput.nativeTouchToolToken()!=cameraToolStamp||(originContext&(BLOCKERS|TEXT_FOCUS|CAS))!=0){stopCameraMotion();return;}
        float[] step=cameraMotion.step(android.os.SystemClock.uptimeMillis());if(step==null){stopCameraMotion();return;}
        boolean accepted;
        if(step[0]!=0||step[1]!=0){
            float x=cameraMotion.anchorX,y=cameraMotion.anchorY;
            float nx=Math.max(0,Math.min(1,x+step[0])),ny=Math.max(0,Math.min(1,y+step[1]));
            accepted=(x!=nx||y!=ny)&&GameInput.nativeTouchPan(x,y,nx,ny);
            cameraMotion.anchorX=nx;cameraMotion.anchorY=ny;
        }else accepted=GameInput.nativeTouchCamera(0,0,step[2],step[3],step[4]);
        cameraInputStamp=GameInput.inputSerial();
        if(accepted)handler.postDelayed(this,16);else stopCameraMotion();
    }};
    private void stopCameraMotion(){cameraMotion.cancel();handler.removeCallbacks(cameraTick);}
    private final Map<Integer,Integer> keys=new HashMap<>();
    private final Map<Integer,float[]> chordPoints=new HashMap<>();
    private final float threshold,density;
    final boolean castaway;
    boolean qaTapTiming;
    File qaPieDelayFile;
    private int csDrag;
    static final int CS_MOVE=3, CS_UP=5, CS_CANCEL=6;
    private final OverScroller fling;
    private final int minFling,maxFling;
    private VelocityTracker velocity;
    private boolean flinging,swipeBaseline;
    private int flingX,flingY;
    private long scrollOwner,seenSwipe,swipeExpires;
    private float gestureX,gestureY;
    private String swipeNotice;
    private final Runnable hideSwipe=()->{swipeNotice=null;invalidate();};
    private final Runnable flingTick=new Runnable(){public void run(){
        if(!flinging||!stableOrigin()||!fling.computeScrollOffset()){stopFling();return;}
        int x=fling.getCurrX(),y=fling.getCurrY();
        scrollBy(x-flingX,y-flingY,true);flingX=x;flingY=y;
        handler.postDelayed(this,32);
    }};
    private boolean blocked,retired,held,heldWorld,dragging,consumed,longPressed,multi;
    private boolean camera,uiPan,chordPossible,stream,fillArmed,cameraContact;
    private boolean cancelTap;
    // Main-thread query completion and chooser construction fence queued physical taps.
    private long liveTargetReadyAt;
    private static TouchLayer creatingLiveTargetChooser;
    private static int staleTargetTapLogs;
    private boolean controllerDispatch,replayingTargetGesture,queuedTargetTap;
    private long queuedTargetDownAt;
    private float queuedTargetX,queuedTargetY;
    private int queuedTargetPointer;

    private boolean objectTwist,catalogDrag,singleCamera,tapMoved,floorSwipe,floorDone;
    private int pointer=-1,second=-1,originKind,context,originContext,tool;
    private int optionReturnContext;
    private boolean rewardsShown; // Legacy: the Buy context of the last tick was the rewards panel.
    private int originFillKind,originWidth,originHeight,commandKind;
    private boolean scrollHorizontal,widgetSwipe,chooserPaged;
    static final int MORE_BUTTON=128,SWIPE_HORIZONTAL=256,SWIPE_VERTICAL=512;
    private static final int PAN_BACKGROUND=8192;
    /** An open pie menu would select the item nearest the tap's direction; the native pick moves
     *  this tap outside the menu, where the original closes it. The finger never hovers the menu. */
    private static final int PIE_DISMISS=16384;
    /** The household name on a family card (android/host/family_name.c): opens the text editor without a mouse press. */
    private static final int TEXT_LABEL=1|16|131072;
    static boolean textLabel(int kind){return (kind&TEXT_LABEL)==TEXT_LABEL;}
    private static final int DRAWER_EXIT=131072; // The button that closes the "..." drawer. A Legacy drag source has the bit too, always together with 4
    /** A tap on an open pie menu's item. A right press cancels the menu (A05C818D), so no long
     *  press; the menu selects on button up, so a slow tap still selects. */
    private static final int PIE_ITEM=32768;
    /** An original button (cGZWinBtn). A right press does nothing on it, so a hold keeps it pressed. */
    private static final int HOLD_BUTTON=65536;
    private static final int DRAG_STEP_SHIFT=18;
    private boolean heldButton;
    private long token,originToken,chordTime;
    private long originSize,originEpoch;
    private int commandSerial;
    private long commandStartedAt;
    private final Map<String,Long> lastDropByReason=new HashMap<>();
    private float downX,downY,lastX,lastY,camX,camY,camDistance,camAngle,zoomRest,turnRest,scrollRest;
    Runnable cancelStylus;
    private Click pending,pickupAnchor,backClick;
    /* The original Stories UI may consume a catalog Up on its next update.
     * Only the next stationary world tap can inherit that exact selection.
     * No elapsed-time guess turns a navigation drag or a new key into build input. */
    private CatalogSelection catalogSelection,originCatalog;
    private final class CatalogSelection {
        final long stamp,size,epoch,created=android.os.SystemClock.uptimeMillis();
        final int mode,width,height;
        CatalogSelection(Click click){
            stamp=GameInput.inputSerial();size=click.size;epoch=click.epoch;
            mode=click.mode;width=click.width;height=click.height;
        }
        boolean matches(){
            return !blocked&&!retired&&android.os.SystemClock.uptimeMillis()-created<1000&&GameInput.inputSerial()==stamp&&getWidth()==width&&getHeight()==height
                    &&GameInput.nativeTouchContext()==mode&&GameInput.nativeTouchGameSize()==size
                    &&GameInput.nativeTouchLayoutEpoch()==epoch;
        }
    }
    private Preview preview;
    private final Paint timePaint=new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint targetAreaPaint=new Paint(Paint.ANTI_ALIAS_FLAG);
    private int targetAreaRadius;
    private boolean timeVisible;
    private int timeSpeed;
    private static final String[] TIME_LABELS={"Ⅱ","1×","2×","3×"};
    private static final long HOLD_MS=450;
    private boolean fillGesture(){
        return (originFillKind==1||originFillKind==2)&&(originKind&3)==2&&(int)originToken==3&&originContext==BUILD;
    }
    private final Runnable longPress=()->{
        if(retired||blocked||pointer<0||dragging||multi||consumed||commandSerial!=0)return;
        if(modifiedPress())return; // stays a press of the original tool, however long
        longPressed=true;chordPossible=false;
        if((originKind&MORE_BUTTON)!=0&&stableOrigin()){
            consumed=true;GameInput.touchCheatsRequested();return;
        }
        if((originKind&65)==65&&(originContext&(BUY|BUILD))!=0&&stableOrigin()){
            consumed=true;
            catalogHold();
        }
        if(!consumed&&(originKind&HOLD_BUTTON)!=0&&(originKind&(4|16))==0&&stableOrigin()){
            // An original button held like a mouse button: it acts on release over it (and repeats while held).
            consumed=true;startCapture(downX,downY);heldButton=true;
            GameInput.nativeTouchTooltip(downX/getWidth(),downY/getHeight(),true);
        }
        if(!consumed&&(originKind&3)==1&&(originKind&(4|16))==0&&stableOrigin()){
            consumed=true;pending=new Click(downX,downY,originKind,originContext,originToken);
            pending.button=1;handler.postDelayed(pending.press,0);
            GameInput.nativeTouchTooltip(downX/getWidth(),downY/getHeight(),true);
        }
        if(fillGesture()&&!held&&pending==null&&keys.isEmpty()&&stableOrigin()){
            fillArmed=true;consumed=true;
            GameInput.touchNotice(GameInput.text(R.string.fill_armed));
        }
        performHapticFeedback(android.view.HapticFeedbackConstants.LONG_PRESS);
    };
    /** A latched Ctrl or Shift button already says what the build tool does; the long-press room fill needs both keys up. */
    private boolean modifiedPress(){return BuildButtons.latched()&&originContext==BUILD&&(originKind&3)==2;}
    private void catalogHold(){
        GameInput.nativeTouchCatalogInfo(downX/originWidth,downY/originHeight,originContext,originSize,originEpoch);
    }
    TouchLayer(Context c,boolean castaway){
        super(c);this.castaway=castaway;density=c.getResources().getDisplayMetrics().density;threshold=8*density;fling=new OverScroller(c);
        ViewConfiguration config=ViewConfiguration.get(c);minFling=config.getScaledMinimumFlingVelocity();
        maxFling=Math.min(config.getScaledMaximumFlingVelocity(),(int)(4000*density));
    }
    static String readText(File f){
        try(java.io.FileInputStream in=new java.io.FileInputStream(f)){
            byte[] b=new byte[(int)Math.min(f.length(),4096)];int n=in.read(b);
            return n>0?new String(b,0,n,java.nio.charset.StandardCharsets.UTF_8):"";
        }catch(java.io.IOException e){return "";}
    }
    /** The Stories games report no mode and no tool while the original manager holds the mouse for this layer's own press
     *  on the lot or on a scroll bar or button of the lot's panels. That is not a mode change: without this a wall drag
     *  was cancelled with Escape and a scroll bar was let go at the next tick. */
    private boolean ownPress(long value){
        return castaway&&value==0&&GameInput.mouseHeld()&&(heldWorld||held&&(originKind&3)==1||pending!=null&&pending.down&&pending.capturesWorld());
    }
    void syncContext(int value){
        if(context!=value)drawingSerial=-1;
        if(ownPress(value))return;
        // The rewards tab of the Sim panel reports Buy, and the context is empty while the HUD changes size:
        // the caption of a tab swipe stays while the context is the one its own tab leads to.
        int page=value&~TEXT_FOCUS;boolean tab=((int)(seenSwipe>>>40)&15)==1&&(page==0||page==((int)seenSwipe==0x8B85BA4E?BUY:LIVE));
        if((context&~TEXT_FOCUS)!=page&&!tab){
            swipeNotice=null;handler.removeCallbacks(hideSwipe);invalidate();
        }
        if(context!=value&&flinging)stopFling();
        if((value&OPTIONS)!=0&&(context&OPTIONS)==0&&(context&(TOWN|LIVE|BUY|BUILD))!=0)
            optionReturnContext=rewardsShown?LIVE:context&(TOWN|LIVE|BUY|BUILD); // The rewards panel belongs to Live.
        if((value&OPTIONS)==0)rewardsShown=!castaway&&(value&BUY)!=0&&GameInput.nativeTouchRewards();
        if(preview!=null&&preview.mode!=value)preview=null;
        if(fillArmed&&value!=originContext)releaseAll();
        if(cameraContact&&(value&(BLOCKERS|TEXT_FOCUS|CAS))!=0)releaseAll();
        if((context&~TEXT_FOCUS)!=(value&~TEXT_FOCUS)&&(held||pending!=null||camera||uiPan||singleCamera||cameraContact))releaseAll();
        context=value;if(value!=0||!GameInput.mouseHeld())toolMode=value;
    }
    /** The last mode and tool the game reported: the Stories games report neither while a pen or a mouse holds a button on the lot. */
    private int toolMode,toolUsed;
    void syncToolToken(long value){
        if(token!=value)drawingSerial=-1;
        if(ownPress(value))return;
        if(value!=0||!GameInput.mouseHeld())toolUsed=(int)value;
        // A Hand pickup already has a world anchor. Adopt it without moving the mouse:
        // native keeps an owned object's exact wall/floor location frozen until a new world preview.
        boolean pickup=token!=value&&(int)token==1&&(int)value==2&&originToken==token
                &&(originKind&3)==2&&(originContext==BUY||originContext==BUILD)
                &&pickupAnchor!=null&&pickupAnchor.expected==token
                &&!stream&&!camera&&!singleCamera&&stableOriginForPickup();
        if(preview!=null&&preview.expected!=value)preview=null;
        if(pickup){
            originToken=value;
            preview=new Preview(pickupAnchor.aimX,pickupAnchor.aimY);
        }
        if(token!=value&&(fillArmed||(held&&(originKind&3)==2)||(pending!=null&&(pending.kind&3)==2&&(!pending.down||pending.capturesWorld())&&!pickup&&pending.selection==null)||(cameraContact&&pointer>=0)))releaseAll();
        if(token!=value)pickupAnchor=null;
        token=value;tool=(int)value;
    }
    private boolean stableOriginForPickup(){
        return !retired&&!blocked&&getWidth()==originWidth&&getHeight()==originHeight
                &&GameInput.nativeTouchContext()==originContext&&GameInput.nativeTouchGameSize()==originSize
                &&GameInput.nativeTouchLayoutEpoch()==originEpoch;
    }
    boolean optionsInLot(int mode){
        int world=mode&(TOWN|LIVE|BUY|BUILD);
        return ((world!=0?world:optionReturnContext)&(LIVE|BUY|BUILD))!=0;
    }
    void showTargetArea(int radius){
        if(targetAreaRadius!=radius){targetAreaRadius=radius;invalidate();}
    }
    void setBlocked(boolean value){if(value){swipeNotice=null;releaseAll();}blocked=retired||value;GameInput.touchObjectControlsChanged();}
    /** StylusInput: the pen is a mouse while this layer takes input; its hover waits for a finger gesture or click. */
    boolean acceptsStylus(){return !retired&&!blocked&&commandSerial==0;}
    boolean fingerOwnsCursor(){return stream||pending!=null||held||!drawingInput.isEmpty();}
    private long buildUntil;
    /** Build mode for the Remove and Shift buttons. The Stories games report no mode (0) while the original manager
     *  holds the mouse for a press, on a catalog button or on the lot, and until the game has worked off its release:
     *  building a dragged wall takes a slow phone more than a second. The buttons have to last through all of it. */
    boolean buildMode(int mode){
        long now=android.os.SystemClock.uptimeMillis();
        if(!castaway||mode!=0)buildUntil=mode==BUILD?now+500:0;
        else if(now<buildUntil&&GameInput.mouseHeld())buildUntil=now+3000;
        return now<buildUntil;
    }
    /** StylusInput: whether a drag from a point of this hit kind moves the camera, as a finger's does
     *  (navigation() on the world or the HUD's background, not CAS), for the current context and tool. */
    boolean stylusPans(int kind){
        if(castaway)return false; // DesktopInput sends CS world pen contacts through the finger drag protocol.
        int c=GameInput.nativeTouchContext(),t=(int)GameInput.nativeTouchToolToken();
        boolean navigation=(c&(TOWN|CAS))!=0&&!(c==TOWN&&t==TOWN_LOT_TOOL)||t==1||(c&LIVE)!=0&&t==0;
        return navigation&&(c&(BLOCKERS|TEXT_FOCUS|CAS))==0&&((kind&3)==2||(kind&PAN_BACKGROUND)!=0);
    }
    void pollCommands(){
        if(retired)return;
        pollRemoval();
        if(flinging&&!stableOrigin())stopFling();
        long receipt=GameInput.nativeTouchSwipeFeedback();
        if(!swipeBaseline){seenSwipe=receipt;swipeBaseline=true;}
        if(receipt!=seenSwipe){
            seenSwipe=receipt;
            if(receipt==0){swipeNotice=null;handler.removeCallbacks(hideSwipe);invalidate();}
            String label=swipeLabel(receipt);int position=(int)(receipt>>>32)&15,count=(int)(receipt>>>36)&15;
            if(!blocked&&label!=null&&position>0&&position<=count){
                swipeNotice=label+" · "+position+"/"+count;handler.removeCallbacks(hideSwipe);
                swipeExpires=android.os.SystemClock.uptimeMillis()+1400;
                handler.postDelayed(hideSwipe,1400);invalidate();announceForAccessibility(swipeNotice);
            }
        }
        if(preview!=null&&!preview.matches())preview=null;
        if(fillArmed&&!stableOrigin())releaseAll();
        if(commandSerial!=0)commandReceipt(commandKind==FILL?GameInput.nativeTouchFillRoomStatus(commandSerial)
                :GameInput.nativeTouchRotateObjectStatus(commandSerial),commandKind);
    }
    private boolean stableOrigin(){
        return !retired&&!blocked&&getWidth()==originWidth&&getHeight()==originHeight
                &&GameInput.nativeTouchContext()==originContext&&(castaway||GameInput.nativeTouchToolToken()==originToken)
                &&GameInput.nativeTouchGameSize()==originSize&&GameInput.nativeTouchLayoutEpoch()==originEpoch;
    }
    private void commandReceipt(long receipt,int kind){
        int status=(int)receipt&255,serial=(int)(receipt>>>32);
        if(commandSerial!=0&&serial!=commandSerial)return;
        if(status==1){if(commandSerial==0||commandSerial!=serial)commandStartedAt=android.os.SystemClock.uptimeMillis();commandSerial=serial;commandKind=kind;return;}
        commandSerial=0;
        if((kind==ROTATE||kind==HEIGHT)&&(status==0||status==3||status==7))preview=null;
        if(status==2||retired||blocked)return;
        if(kind==HEIGHT){GameInput.touchNotice(GameInput.text(R.string.object_height_unconfirmed));return;}
        if(kind==FILL){
            GameInput.touchNotice(status==4?GameInput.text(R.string.fill_rejected):
                    status==5?GameInput.text(R.string.fill_cancelled):status==6?GameInput.text(R.string.fill_busy):
                    GameInput.text(R.string.fill_unknown));return;
        }
        GameInput.touchNotice(status==4?GameInput.text(R.string.rotate_rejected):
                status==5?GameInput.text(R.string.rotate_cancelled):status==6?GameInput.text(R.string.rotate_busy):
                GameInput.text(R.string.rotate_unknown));
    }
    void takePendingCommand(TouchLayer previous){
        removalSerial=previous.removalSerial;previous.removalSerial=0;
        commandSerial=previous.commandSerial;commandKind=previous.commandKind;commandStartedAt=previous.commandStartedAt;previous.commandSerial=0;previous.commandStartedAt=0;
        optionReturnContext=previous.optionReturnContext;rewardsShown=previous.rewardsShown;
    }
    void releaseLocal(){if(cancelStylus!=null)cancelStylus.run();swipeNotice=null;clear(false,false);retired=true;blocked=true;}
    void releaseAll(){
        cancelDrawing();
        if(cancelStylus!=null)cancelStylus.run();
        clear(!retired,toolDrags());
    }
    /** Pen takeover clears finger state while retaining a hover-origin right press. */
    void releaseFingerInput(){cancelDrawing();clear(!retired,toolDrags());}
    // Called before releasing other controls, which can advance inputSerial
    // or block behind the stalled frame we are trying to cancel.
    void cancelDrawing(){
        if(retired)return;
        withdrawDrawingPair();
        cancelDrawingPoint();
        dropDrawingInput();
    }
    private static final int RELEASE_MS=150; // longer than a slow frame of the game
    private long worldEnd=-RELEASE_MS;private boolean worldCancelled;
    /** Any button of ours that has just come up, not only one of a drag on the lot. */
    private void worldEnded(boolean cancelled){worldEnd=android.os.SystemClock.uptimeMillis();worldCancelled=cancelled;}
    /** A press that a build tool can take: on the lot, and on a panel under a tool that draws. The panel answers as UI there, but the
     *  original gives such a press to the tool all the same. */
    private static boolean toolPress(int kind,int mode,int tool){return(mode&(BUY|BUILD))!=0&&((kind&3)==2?tool>=2:(kind&5)==5&&tool>=3);}
    private boolean toolDrags(){return heldWorld||pending!=null&&pending.down&&pending.capturesWorld();}
    private static final int DRAW_PAIR=0x21C;
    private long drawingSerial=-1;
    private void withdrawDrawingPair(){
        if(drawingSerial==GameInput.inputSerial())GameInput.nativeKey(DRAW_PAIR,false);
        drawingSerial=-1;
    }
    private void clear(boolean send,boolean escape){
        catalogSelection=originCatalog=null;
        dropDrawingInput();drawingPoint=false;
        stopCameraMotion();
        endShift();
        if(castaway){endCsDrag(CS_CANCEL);if(send)GameInput.nativeCsCancelPoint();}
        stopFling();releaseVelocity();
        handler.removeCallbacksAndMessages(null);
        if(swipeNotice!=null){
            long remaining=swipeExpires-android.os.SystemClock.uptimeMillis();
            if(remaining>0)handler.postDelayed(hideSwipe,remaining);else swipeNotice=null;
        }
        if(send)cameraContact(false);else cameraContact=false;
        if(send){
            if(escape){worldEnded(true);GameInput.nativeKey(CANCEL,true);}
            else if(held||pending!=null&&pending.down)worldEnded(false);
            if(held)GameInput.nativeMouseButton(0,false);
            if(pending!=null&&pending.down)GameInput.nativeMouseButton(pending.button,false);
            for(int vk:keys.keySet())GameInput.nativeKey(vk,false);
            if(escape)GameInput.nativeKey(CANCEL,false);
        }
        drawingSerial=-1;originRemoval=false;
        keys.clear();pending=pickupAnchor=null;preview=null;held=heldWorld=heldButton=dragging=camera=uiPan=false;
        timeVisible=false;invalidate();
        pointer=second=-1;consumed=multi=longPressed=false;
        chordPossible=stream=fillArmed=cancelTap=objectTwist=catalogDrag=singleCamera=widgetSwipe=chooserPaged=floorSwipe=floorDone=false;chordPoints.clear();scrollRest=0;
    }
    void back(){
        if(retired||blocked||pending!=null&&pending==backClick)return; // The click of the last Back is still held.
        cancelDrawing();
        BuildButtons.unlatch();
        if(removeArmed){removeArmed=false;releaseAll();GameInput.touchObjectControlsChanged();return;}
        // Escape opens the town's Options and leaves the decoration in the hand; Back does what the cross does.
        if(decoration()>=DECORATION_NEW&&canCancelTownLot()){cancelTownLot();return;}
        stopCameraMotion();
        stopFling();
        cameraContact(false);
        if(commandSerial!=0){releaseAll();GameInput.touchNotice(GameInput.text(R.string.wait_command));return;}
        if(fillArmed){releaseAll();GameInput.touchNotice(GameInput.text(R.string.fill_disarmed));return;}
        // Back ends whatever holds a mouse button and does nothing more. Its own key in the same frame would act before the game hands out the
        // release: the old tool or widget would keep the mouse, and every later tap would go to it instead of the HUD.
        if(toolDrags()){releaseAll();return;}
        if(GameInput.mouseHeld()){
            // A tap is still down: end it. The key waits, so that no release and no key share a frame.
            if(pending!=null&&pending.down){releaseAll();handler.postDelayed(this::back,RELEASE_MS);return;}
            // A scroll bar, a held button, a Sim that is turned; a pen or a mouse, which may draw with a tool.
            boolean draws=!held&&toolPress(2,toolMode,toolUsed);
            if(draws)GameInput.nativeKey(CANCEL,true);
            releaseAll();worldEnded(draws);
            if(draws)GameInput.nativeKey(CANCEL,false);
            return;
        }
        // The same for a drag that has just ended. The newer games act on the key at once, so it waits until the release is through; after a cancel Back has done its work.
        long wait=worldEnd+RELEASE_MS-android.os.SystemClock.uptimeMillis();
        if(castaway&&wait>0){if(!worldCancelled)handler.postDelayed(this::back,wait);return;}
        handler.removeCallbacksAndMessages(null);
        // An open pie closes on Escape, but then loses the next click: close it as a click outside it does.
        int pieMode=GameInput.nativeTouchContext();
        // The Legacy town and Create-a-Sim do not report their drawer: ask there each time, with no drawer the answer is no button.
        // A game text field behind the drawer can still have the focus (the family's name when the screen opens). The Android editor is a dialog
        // with a Back of its own.
        int drawerMode=pieMode&~TEXT_FOCUS;
        boolean drawer=(drawerMode&(OPTIONS|MODAL|LOADING))==OPTIONS&&(drawerMode&(TOWN|LIVE|BUY|BUILD))!=0||!castaway&&drawerMode==TOWN||(drawerMode&~OPTIONS)==CAS
                ||castaway&&drawerMode==BUY&&GameInput.nativeTouchRewards(); // The Stories leave the rewards panel with its Live button.
        if((drawer||(pieMode&LIVE)!=0&&(pieMode&(OPTIONS|TEXT_FOCUS|LOADING))==0)&&getWidth()>0&&getHeight()>0){
            // A one-pixel target: an enlarged one would snap the corner onto a nearby HUD button.
            float[] p=GameInput.nativeTouchUiPick(.5f/getWidth(),.5f/getHeight(),1.5f/getWidth());
            if(p!=null&&(drawer?(int)p[0]==(1|DRAWER_EXIT):((int)p[0]&PIE_DISMISS)!=0)&&!retired&&!blocked){
                if(held)GameInput.nativeMouseButton(0,false);
                if(pending!=null&&pending.down)GameInput.nativeMouseButton(pending.button,false);
                for(int vk:keys.keySet())GameInput.nativeKey(vk,false);
                clear(false,false);
                originSize=GameInput.nativeTouchGameSize();originEpoch=GameInput.nativeTouchLayoutEpoch();
                pending=backClick=new Click(p[1]*getWidth(),p[2]*getHeight(),1,pieMode,GameInput.nativeTouchToolToken());
                pending.press.run();return;
            }
        }
        if(castaway){
            // Stories Escape cancels a covering and opens Options in the same handler.
            // The original Hand button drops just this selection, like Legacy's Hand shortcut.
            if(pieMode==BUILD&&(int)GameInput.nativeTouchToolToken()==3&&GameInput.nativeTouchFillKind()!=0){
                releaseAll();
                // Clear while the catalogue is still idle: Hand starts an original UI capture.
                GameInput.nativeTouchClearCatalog();
                GameInput.nativeTouchToolMenu(0,pieMode,GameInput.nativeTouchGameSize(),GameInput.nativeTouchLayoutEpoch());
                return;
            }
            boolean choice=canCancelObject();
            releaseAll();GameInput.backEscape();controllerKey(ESC);
            if(choice)GameInput.nativeTouchClearCatalog();
            return;
        }
        // F5 only opens Options; return with the original world-mode shortcut.
        int mode=GameInput.nativeTouchContext();final int backKey;boolean clearCatalog=false;
        if((mode&(OPTIONS|MODAL|TEXT_FOCUS))==OPTIONS){
            int target=mode&(TOWN|LIVE|BUY|BUILD);if(target==0)target=optionReturnContext;
            backKey=target==TOWN?ESC:target==BUY?0x71:target==BUILD?0x72:0x70;
        }else{
            int selected=(int)GameInput.nativeTouchToolToken();
            // Hand leaves the tool; its catalog highlight has a separate owner-thread clear.
            backKey=(mode==BUY||mode==BUILD)&&selected>=2&&selected<=6&&!GameInput.nativeTouchRewards()?0x48:ESC;
            clearCatalog=(mode==BUY||mode==BUILD)&&selected==2&&backKey==0x48;
        }
        GameInput.nativeKey(backKey,true);
        if(held)GameInput.nativeMouseButton(0,false);
        if(pending!=null&&pending.down)GameInput.nativeMouseButton(pending.button,false);
        for(int vk:keys.keySet())if(vk!=backKey)GameInput.nativeKey(vk,false);
        if(clearCatalog)GameInput.nativeTouchClearCatalog();
        clear(false,false);keys.put(backKey,1);handler.postDelayed(()->key(backKey,false),90);
    }
    private void key(int vk,boolean down){
        if(retired)return;
        int before=keys.containsKey(vk)?keys.get(vk):0,after=Math.max(0,before+(down?1:-1));
        if(after==0)keys.remove(vk);else keys.put(vk,after);
        if((before==0)!=(after==0))GameInput.nativeKey(vk,down);
    }
    private void point(float x,float y){GameInput.nativeMouseMove(x/getWidth(),y/getHeight(),false);}
    private void warp(float x,float y){GameInput.nativeMouseWarp(x/getWidth(),y/getHeight());}
    private void cameraContact(boolean active){
        if(cameraContact==active)return;
        cameraContact=active;GameInput.nativeTouchCameraContact(active);
    }
    private int hit(float x,float y){return GameInput.nativeTouchHitKind(x/getWidth(),y/getHeight());}
    private boolean validate(float x,float y,long expected,int mode){
        int h=hit(x,y),c=GameInput.nativeTouchContext();long t=GameInput.nativeTouchToolToken();
        return !retired&&!blocked&&(h&3)==2&&(c&~TEXT_FOCUS)==(mode&~TEXT_FOCUS)
                &&(c&BLOCKERS)==0&&t==expected&&((c&TEXT_FOCUS)==0||(c&CAS)!=0);
    }
    private boolean townLotGesture(){return originContext==TOWN&&(int)originToken==TOWN_LOT_TOOL;}
    private boolean navigation(){
        if(castaway)return (originContext&(TOWN|LIVE|BUY|BUILD|CAS))!=0&&!townLotGesture();
        return (originContext&(TOWN|CAS))!=0&&!townLotGesture()||tool==1||((originContext&LIVE)!=0&&tool==0);
    }
    private boolean cameraAllowed(){return navigation()||townLotGesture()||((originContext&(BUY|BUILD))!=0&&tool>=2&&originToken!=0);}
    boolean townLotControlsVisible(){
        return !retired&&!blocked&&GameInput.nativeTouchContext()==TOWN&&(int)GameInput.nativeTouchToolToken()==TOWN_LOT_TOOL;
    }
    boolean objectControlsVisible(){
        int mode=GameInput.nativeTouchContext();
        return !retired&&!blocked&&(mode==BUY||mode==BUILD)&&(int)GameInput.nativeTouchToolToken()==2;
    }
    boolean canUseObjectPreview(){
        if(preview!=null&&!preview.matches())preview=null;
        return objectControlsVisible()&&preview!=null&&!camera&&!singleCamera&&pending==null&&commandSerial==0&&keys.isEmpty();
    }
    boolean canCancelObject(){return objectControlsVisible()&&commandSerial==0&&!stream&&keys.isEmpty();}
    private boolean townLotReady(){
        return townLotControlsVisible()&&!stream&&pending==null&&commandSerial==0&&keys.isEmpty()&&pointer<0&&!held;
    }
    boolean canPlaceTownLot(){
        int shown=decoration(),now=GameInput.nativeDecorationToken();
        return townLotReady()&&(shown<DECORATION_NEW||now!=0&&!justPlaced(now)&&(shown==DECORATION_NEW?now==decorationAimed:!decorationLeft));
    }
    /** S2_DECO_* in android/host/stories_tools.h: the idle Hand of the town's decorations, a new one and a placed one in the hand. */
    static final int DECORATION_HAND=1,DECORATION_NEW=2,DECORATION_PICKED=3;
    private int decorationShown,originDecoration;
    /** The check mark clicks at the cursor. A new decoration needs a place from a finger first: as on a lot, the next copy, which
     *  the game takes into the hand by itself, stands on the last one until it is moved. And the cursor leaves the decoration in
     *  the hand when a finger uses the panel or moves the camera; the next tap in the town brings it back. */
    private int decorationAimed,decorationPlaced;
    private boolean decorationLeft,aimPending;
    private long placedUntil;
    private boolean originPreview; // This gesture moves a decoration in the hand; only the check mark puts it down.
    /** The game has not taken the check mark's click yet, or it refused the place: both keep the token of that decoration. */
    private boolean justPlaced(int state){return state==decorationPlaced&&android.os.SystemClock.uptimeMillis()<placedUntil;}
    private void aimDecoration(boolean aimed){
        if(decoration()<DECORATION_NEW)return;
        // Flags, not tokens: a new layout gives the same decoration another token, and right after the check mark the next copy
        // has none yet. decoration() takes the token of a new one as soon as it is there.
        decorationLeft=!aimed;aimPending=aimed;decorationAimed=0;
    }
    private long decorationUntil;
    private boolean removeArmed,originRemoval;
    private int removalSerial,removalProbe;
    private void removalRejected(){GameInput.touchNotice(GameInput.text(R.string.decoration_rejected));}
    private void pollRemoval(){
        if(removalSerial==0||retired)return;
        int result=GameInput.nativeDecorationResult(removalSerial);
        if(result==0)return; // Includes a started command, however slow. Never retry.
        removalSerial=0;
        if(result==2&&originRemoval&&stableOrigin()&&GameInput.nativeDecorationToken()==originDecoration){
            // The engine hit the panel at both ends of this tap. Deliver a UI click only.
            originKind=1;click(downX,downY);
        }else if(result!=1)removalRejected();
    }
    private void submitRemoval(int state,float x,float y,long size,long epoch,int probe){
        removalSerial=GameInput.nativeRemoveDecoration(state,x,y,size,epoch,probe);
        if(removalSerial==0)removalRejected();
        else pollRemoval();
    }
    /** What the town's decoration tool does now. The state is empty while the game holds the mouse for a press: as with the
     *  buttons of Build mode, the last one is kept over that. */
    int decoration(){
        long now=android.os.SystemClock.uptimeMillis();boolean own=!retired&&!blocked;
        int state=own&&GameInput.nativeTouchContext()==TOWN?GameInput.nativeDecorationToken():0,live=state&3;
        if(live==DECORATION_HAND){decorationLeft=aimPending=false;decorationPlaced=0;}
        else if(live==DECORATION_NEW&&aimPending&&!justPlaced(state)){decorationAimed=state;aimPending=false;}
        if(live!=0){decorationShown=live;decorationUntil=now+500;}
        else if(own&&now<decorationUntil&&GameInput.mouseHeld())decorationUntil=now+500;
        else if(!own||now>=decorationUntil)decorationShown=0;
        if(decorationShown!=DECORATION_HAND)removeArmed=false;
        return decorationShown;
    }
    boolean removesDecorations(){return removeArmed;}
    /** The Remove button of the town: the decoration in the hand, else a mode in which every tap removes one. */
    void removeDecoration(){
        if(retired||blocked)return;
        pollRemoval();
        if(removalSerial!=0){GameInput.touchNotice(GameInput.text(R.string.wait_command));return;}
        if(removeArmed){removeArmed=false;return;}
        int state=GameInput.nativeDecorationToken();
        if((state&3)==DECORATION_HAND&&GameInput.nativeTouchContext()==TOWN)removeArmed=true;
        else if((state&3)==DECORATION_PICKED&&townLotReady())
            submitRemoval(state,0,0,GameInput.nativeTouchGameSize(),GameInput.nativeTouchLayoutEpoch(),0);
        else removalRejected();
    }
    /** One tap in that mode. The engine picks and removes in one step, so a miss leaves nothing behind for a later tap. */
    private void removeDecorationAt(float x,float y){
        if(removeArmed&&removalProbe!=0&&stableOrigin()&&(originDecoration&3)==DECORATION_HAND&&GameInput.nativeDecorationToken()==originDecoration)
            submitRemoval(originDecoration,x/originWidth,y/originHeight,originSize,originEpoch,removalProbe);
        else removalRejected();
    }
    void rotateDecorationLeft(){if(decoration()>=DECORATION_NEW)rotateObjectPreview(1);}
    boolean canCancelTownLot(){
        return townLotControlsVisible()&&!stream&&commandSerial==0&&keys.isEmpty()&&pointer<0&&!held
                &&(pending==null||pending.mode==TOWN);
    }
    void placeTownLot(){
        if(!canPlaceTownLot())return;
        consumed=true;
        decorationPlaced=GameInput.nativeDecorationToken();placedUntil=android.os.SystemClock.uptimeMillis()+1000;
        // Press at the cursor the lot drag already left. The release is this Click, not a bare timer.
        pending=new Click(0,0,2,TOWN,GameInput.nativeTouchToolToken());
        pending.mouseDown(false);
    }
    void cancelTownLot(){
        if(!canCancelTownLot())return;
        releaseAll();controllerKey(ESC);
    }
    private final class Preview{
        final float x,y;final long expected,size,epoch;final int mode,width,height;
        Preview(float x,float y){
            this.x=x;this.y=y;expected=originToken;size=originSize;epoch=originEpoch;
            mode=originContext;width=originWidth;height=originHeight;
        }
        boolean environmentMatches(){
            return !retired&&!blocked&&(mode==BUY||mode==BUILD)
                    &&getWidth()==width&&getHeight()==height&&GameInput.nativeTouchContext()==mode
                    &&GameInput.nativeTouchGameSize()==size&&GameInput.nativeTouchLayoutEpoch()==epoch;
        }
        boolean matches(){return environmentMatches()&&(int)expected==2&&GameInput.nativeTouchToolToken()==expected;}
    }
    private void previewObject(float x,float y){
        preview=null;
        if(!stableOrigin()||!objectControlsVisible())return;
        if(!GameInput.nativeTouchObjectPreview(originToken))return;
        point(x,y);
        if(validate(x,y,originToken,originContext)&&stableOrigin())preview=new Preview(x,y);
    }
    void placeObjectPreview(){
        if(!canUseObjectPreview())return;
        Preview chosen=preview;preview=null;consumed=true;
        if(!validate(chosen.x,chosen.y,chosen.expected,chosen.mode)||!chosen.matches())return;
        pending=new Click(chosen.x,chosen.y,2,chosen.mode,chosen.expected,chosen);
        handler.postDelayed(pending.press,50);
    }
    void rotateObjectPreview(){rotateObjectPreview(-1);}
    private void rotateObjectPreview(int direction){
        if(townLotControlsVisible()){
            if(!stream&&pending==null&&keys.isEmpty())controllerKey(direction<0?0xBC:0xBE);
            return;
        }
        /* CS has no rotate guest call. ',' and '.' are the game's 45-degree keys. */
        if(castaway){
            if(!objectControlsVisible()||pending!=null||!keys.isEmpty())return;
            controllerKey(direction<0?0xBC:0xBE);
            return;
        }
        if(!canUseObjectPreview())return;
        Preview chosen=preview;
        if(!validate(chosen.x,chosen.y,chosen.expected,chosen.mode)||!chosen.matches()){preview=null;return;}
        commandReceipt(GameInput.nativeTouchRotateObject(chosen.x/chosen.width,chosen.y/chosen.height,
                chosen.expected,chosen.mode,chosen.size,chosen.epoch,direction),ROTATE);
    }
    boolean heightObjectPreview(int direction){
        if(!GamePreferences.objectHeightButtons()||!canUseObjectPreview())return false;
        Preview chosen=preview;
        if(!GameInput.nativeTouchObjectHeightCapable(chosen.expected)||!chosen.matches())return false;
        commandReceipt(GameInput.nativeTouchHeightObject(chosen.x/chosen.width,chosen.y/chosen.height,
                chosen.expected,chosen.mode,chosen.size,chosen.epoch,direction),HEIGHT);
        return true;
    }
    void cancelObjectPreview(){
        if(!canCancelObject())return;
        releaseAll();controllerKey(castaway?CANCEL:ESC);GameInput.nativeTouchClearCatalog();
    }
    private boolean testingCheats;
    void testingCheats(boolean enabled){testingCheats=enabled;}
    /* The pie is built after the click. A shift that ends with the mouse-up is
     * already up when the game samples VK_SHIFT, so the tail outlives the button. */
    private boolean shiftDown;
    private int shiftGeneration;
    private static final int SHIFT_TAIL_MS=800;
    private void beginShift(){
        if(shiftDown)return;
        shiftDown=true;GameInput.nativeKey(0xA0,true);
    }
    private void endShift(){
        shiftGeneration++;
        if(!shiftDown)return;
        shiftDown=false;GameInput.nativeKey(0xA0,false);
    }
    private void scheduleShiftLift(){
        int token=++shiftGeneration;
        handler.postDelayed(()->{if(token==shiftGeneration)endShift();},SHIFT_TAIL_MS);
    }
    private int tapTraceCount;
    private void tapTrace(String message){
        if(tapTraceCount++<160)android.util.Log.i("Sims2","[tap-route] "+message);
    }
    private final class Click{
        final float x,y;final int kind,mode;long expected;boolean down;int button;
        CatalogSelection selection;
        final long selectionDeadline=android.os.SystemClock.uptimeMillis()+1000;
        boolean shifted;
        final boolean controller=controllerDispatch;
        float aimX,aimY;
        final long size=originSize,epoch=originEpoch;
        final int width=getWidth(),height=getHeight();
        final Preview placement;
        final Runnable press,release;
        boolean capturesWorld(){return toolPress(kind,mode,(int)expected);}
        boolean worldMatches(){
            return !retired&&getWidth()==width&&getHeight()==height&&GameInput.nativeTouchContext()==mode
                    &&(castaway&&mode!=BUY&&mode!=BUILD||GameInput.nativeTouchToolToken()==expected)&&GameInput.nativeTouchGameSize()==size
                    &&GameInput.nativeTouchLayoutEpoch()==epoch;
        }
        float worldScale(){return Math.min(width/(float)(int)size,height/(float)(int)(size>>>32));}
        void pointTarget(GameActivity.WorldTarget target){
            float scale=worldScale();
            aimX=target.x*scale+(width-(int)size*scale)*.5f;
            aimY=target.y*scale+(height-(int)(size>>>32)*scale)*.5f;
            tapTrace("target key="+Long.toHexString(target.key)+" point="+target.x+","+target.y+" aim="+aimX+","+aimY);
            GameInput.nativeMouseMove(aimX/width,aimY/height,false);
        }
        void csTarget(GameActivity.WorldTarget target){
            float scale=worldScale();
            float tx=target.x*scale+(width-(int)size*scale)*.5f;
            float ty=target.y*scale+(height-(int)(size>>>32)*scale)*.5f;
            if(worldMatches())GameInput.nativeCsPoint(tx/width,ty/height,0,epoch,expected);
        }
        boolean drawingPair(){return button==0&&capturesWorld()&&((int)expected==3||(int)expected==4);}
        void mouseDown(boolean worldTap){
            shifted=worldTap&&mode==LIVE&&testingCheats&&GameInput.nativeTestingCheats();
            if(shifted)beginShift();
            if(button==0&&(kind&3)==2&&(int)expected==1&&(mode==BUY||mode==BUILD))pickupAnchor=this;
            tapTrace("down world="+worldTap+" kind="+kind+" mode="+mode+" expected="+Long.toHexString(expected)+" aim="+aimX+","+aimY);
            if(drawingPair())GameInput.nativeKey(DRAW_PAIR,true);
            GameInput.nativeMouseButton(button,true);down=true;handler.postDelayed(release,90);
            // Asked for with the press: the engine shows it once the tap is over. The release may not come through here,
            // as the Stories games report another context while they hold the mouse, and that ends this click early.
            if(button==0&&(kind&(3|16|PIE_ITEM|PIE_DISMISS))==1)GameInput.nativeTouchTooltip(x/getWidth(),y/getHeight(),false);
        }
        Click(float x,float y,int kind,int mode,long expected){
            this(x,y,kind,mode,expected,null);
        }
        void retrySelection(){handler.postDelayed(press,16);}
        Click(float x,float y,int kind,int mode,long expectedToken,Preview placement){
            this.x=x;this.y=y;aimX=x;aimY=y;this.kind=kind;this.mode=mode;this.expected=expectedToken;
            this.placement=placement;
            selection=(kind&3)==2&&placement==null?originCatalog:null;
            release=()->{
                if(pending!=this)return;
                if(placement!=null&&!placement.environmentMatches()){releaseAll();return;}
                tapTrace("up button="+button);
                GameInput.nativeMouseButton(button,false);
                if(shifted)scheduleShiftLift();
                down=false;pending=null;worldEnded(false);
                drawingSerial=drawingPair()&&token==expected?GameInput.inputSerial():-1;
                if(castaway&&button==0&&(int)expected==1&&(kind&65)==65&&(mode==BUY||mode==BUILD))
                    catalogSelection=new CatalogSelection(this);
                if(button==0&&(kind&MORE_BUTTON)!=0)GameInput.touchCheatMenuHint();
                if((kind&16)!=0&&!blocked&&!retired)GameInput.touchTextRequested(x/getWidth(),y/getHeight());
            };
            press=()->{
                tapTrace("press point="+x+","+y+" kind="+kind+" mode="+mode+" expected="+Long.toHexString(expected));
                if(pending!=this||blocked||retired){tapTrace("drop pending/blocked/retired");return;}
                if(getWidth()!=width||getHeight()!=height||GameInput.nativeTouchGameSize()!=size
                        ||GameInput.nativeTouchLayoutEpoch()!=epoch){pending=null;return;}
                cameraContact(false);
                if(selection!=null){
                    if(!selection.matches()){pending=null;return;}
                    long current=GameInput.nativeTouchToolToken();
                    if((int)current==1){
                        if(android.os.SystemClock.uptimeMillis()<selectionDeadline)retrySelection();
                        else pending=null;
                        return;
                    }
                    // A catalog object keeps the existing preview/Place confirmation path.
                    // Only a newly selected drawing/terrain tool may consume this tap.
                    if((int)current!=3&&(int)current!=4){pending=null;return;}
                    expected=current;selection=null;
                }
                if(textLabel(kind)){
                    pending=null;GameInput.touchTextRequested(x/width,y/height);return;
                }
                // Both Stories scanners return just the exact pixel for a drawing tool.
                // Submit to the owner's cancellable point queue without a synchronous scan.
                if(castaway&&(kind&3)==2&&(mode==BUY||mode==BUILD)&&((int)expected==3||(int)expected==4)){
                    pending=null;
                    drawingPoint=worldMatches()&&GameInput.nativeCsPoint(x/width,y/height,0,epoch,expected);
                    tapTrace("drawing point queued="+drawingPoint);
                    return;
                }
                /* Hand (1), held object (2) and sledge (5) in Buy/Build: one
                 * original point at the finger. That places or picks up.
                 * The multi-target list is the live pie. Tool 0 keeps it. */
                if(castaway&&(kind&3)==2&&(mode==BUY||mode==BUILD)
                        &&((int)expected==1||(int)expected==2||(int)expected==5)){
                    if((placement!=null&&!placement.matches())||!worldMatches()){pending=null;return;}
                    if((int)expected!=1&&(int)expected!=5&&!validate(x,y,expected,mode)){pending=null;return;}
                    // Share Base's pickup anchor so the owned object's current
                    // position can be confirmed as soon as the Hand becomes held.
                    if((int)expected==1)pickupAnchor=this;
                    pending=null;
                    if(!GameInput.nativeCsPoint(x/width,y/height,0,epoch,expected)&&(int)expected==1)pickupAnchor=null;
                    return;
                }
                if(castaway&&(kind&3)==2&&(mode&CAS)==0&&!(mode==TOWN&&(int)expected==TOWN_LOT_TOOL)){
                    GameActivity.WorldTarget[] targets=GameInput.nativeTouchTargets(x/width,y/height,GamePreferences.targetRadius());
                    if(targets==null||targets.length==0||!worldMatches()){tapTrace("drop targets="+(targets==null?-1:targets.length)+" matches="+worldMatches()+" context="+GameInput.nativeTouchContext()+" tool="+Long.toHexString(GameInput.nativeTouchToolToken()));pending=null;return;}
                    tapTrace("choices="+targets.length);
                    pending=null;
                    if(targets.length>1)GameInput.chooseWorldTarget(targets,size,this::worldMatches,target->{
                        if(worldMatches()&&GameInput.nativeTouchConfirmTarget(target.x,target.y,target.key)&&worldMatches())
                            csTarget(target);
                        else GameInput.touchNotice(GameInput.text(R.string.target_changed));
                    });
                    else csTarget(targets[0]);
                    return;
                }
                boolean worldTap=(kind&3)==2&&((mode==LIVE&&((int)expected==0||(int)expected==1))
                        ||((mode==BUY||mode==BUILD)&&((int)expected==1||(int)expected==5)));
                if((kind&3)==2){
                    if((placement!=null&&!placement.matches())||(!worldTap&&!validate(x,y,expected,mode))
                            ||(placement!=null&&!placement.matches())){pending=null;return;}
                }
                else if((GameInput.nativeTouchContext()&~TEXT_FOCUS)!=(mode&~TEXT_FOCUS)){pending=null;return;}
                if(worldTap){
                    GameActivity.WorldTarget[] targets;
                    try{targets=GameInput.nativeTouchTargets(x/width,y/height,GamePreferences.targetRadius());}
                    finally{if(mode==LIVE&&!controller)liveTargetReadyAt=android.os.SystemClock.uptimeMillis();}
                    if(targets==null||targets.length==0||!worldMatches()){tapTrace("drop targets="+(targets==null?-1:targets.length)+" matches="+worldMatches()+" context="+GameInput.nativeTouchContext()+" tool="+Long.toHexString(GameInput.nativeTouchToolToken()));pending=null;return;}
                    tapTrace("choices="+targets.length);
                    if(needsWorldTargetChoice(targets)){
                        pending=null;
                        TouchLayer previousChooser=creatingLiveTargetChooser;
                        creatingLiveTargetChooser=mode==LIVE&&!controller?TouchLayer.this:null;
                        try{GameInput.chooseWorldTarget(targets,size,this::worldMatches,target->{
                            if(worldMatches()&&GameInput.nativeTouchConfirmTarget(target.x,target.y,target.key)&&worldMatches()){
                                pointTarget(target);
                                pending=this;mouseDown(true);
                                if(!shifted){handler.removeCallbacks(release);release.run();}
                            }else GameInput.touchNotice(GameInput.text(R.string.target_changed));
                        });}finally{creatingLiveTargetChooser=previousChooser;}
                        return;
                    }
                    pointTarget(targets[0]);
                    if(mode==LIVE){
                        // StandardAction needs the queued move to refresh hover before down.
                        // A same-destination click otherwise disappears after Go Here.
                        tapTrace("await hover 50 point="+aimX+","+aimY);
                        handler.postDelayed(()->{
                            if(pending!=this||blocked||retired)return;
                            if(!worldMatches()){tapTrace("drop hover environment");pending=null;return;}
                            mouseDown(true);
                        },50);
                        return;
                    }
                }
                // A second tap on the same pixel is no motion: after a removal the Hand would click where it saw nothing left.
                else if((kind&3)==2&&mode==TOWN&&decoration()==DECORATION_HAND)warp(x,y);
                else point(x,y);
                mouseDown(worldTap);
            };
        }
        /** The next touch comes before a build or placement tap is over, often even before its press: the tap is complete, not cancelled. */
        void finishWorld(){
            handler.removeCallbacks(press);if(!down)press.run();
            handler.removeCallbacks(release);if(pending==this&&down)release.run();
            if(pending==this)releaseAll();
        }
        void finishUi(){
            handler.removeCallbacks(press);handler.removeCallbacks(release);if(!down)press.run();
            handler.removeCallbacks(release);if(pending==this&&down)release.run();
        }
    }
    private void click(float x,float y){
        if(tapMoved||dragging||multi||longPressed)originCatalog=null;
        pending=new Click(x,y,originKind,originContext,originToken);
        boolean liveWorld=originContext==LIVE&&(originKind&3)==2&&(originKind&(4|8|16|64))==0
                &&(castaway||(int)originToken==0||(int)originToken==1);
        int delay=liveWorld?0:50;
        if(liveWorld&&qaPieDelayFile!=null&&"50".equals(readText(qaPieDelayFile).trim()))delay=50;
        if(liveWorld&&qaTapTiming)android.util.Log.i("Sims2","[pie-input] dispatch delay "+delay);
        // Queue after ACTION_UP cleanup; retain every original Click guard.
        handler.postDelayed(pending.press,delay);
    }
    /* A short slide on a plain button is still a click. Drag, scroll, swipe, and text keep their gestures. */
    private boolean sloppyButton(float x,float y){
        return (originKind&HOLD_BUTTON)!=0&&(originKind&(4|8|16|256|512))==0
                &&Math.hypot(x-gestureX,y-gestureY)<=threshold*3;
    }
    void controllerKey(int vk){if(!blocked&&!retired){BuildButtons.unlatch();key(vk,true);handler.postDelayed(()->key(vk,false),90);}}
    void controllerRotate(int direction){rotateObjectPreview(direction);}
    void controllerClick(float x,float y,boolean right){
        if(blocked||retired||pointer>=0||pending!=null||commandSerial!=0)return;
        float px=x*getWidth(),py=y*getHeight();
        if(!right&&canUseObjectPreview()&&Math.hypot(px-preview.x,py-preview.y)<threshold){placeObjectPreview();return;}
        boolean previousController=controllerDispatch,previousRight=controllerRight;controllerDispatch=true;controllerRight=right;
        try{
            long now=android.os.SystemClock.uptimeMillis();
            MotionEvent down=MotionEvent.obtain(now,now,MotionEvent.ACTION_DOWN,px,py,0);onTouchEvent(down);down.recycle();
            MotionEvent up=MotionEvent.obtain(now,now+1,MotionEvent.ACTION_UP,px,py,0);onTouchEvent(up);up.recycle();
        }finally{controllerDispatch=previousController;controllerRight=previousRight;}
    }
    void controllerScroll(float x,float y,int amount){
        if(blocked||retired||pointer>=0)return;
        stopFling();
        int kind=GameInput.nativeTouchHitKind(x,y),mode=GameInput.nativeTouchContext();
        if((kind&(32|64))!=0||castaway&&(kind&8)!=0)GameInput.nativeTouchScroll(x,y,amount,mode,GameInput.nativeTouchGameSize(),GameInput.nativeTouchLayoutEpoch());
        else if((kind&3)==1){GameInput.nativeMouseWarp(x,y);GameInput.nativeMouseWheel(amount*120);}
    }
    private void startCapture(float x,float y){
        cameraContact(false);
        point(x,y);GameInput.nativeMouseButton(0,true);held=true;
        int step=originKind>>>DRAG_STEP_SHIFT;
        if(step!=0){
            float scale=Math.min(originWidth/(float)(int)originSize,originHeight/(float)(originSize>>>32));
            point(x+step*scale,y);
        }
        // CAS model rotation is a native mouse drag, not cancellable build geometry.
        heldWorld=(originKind&3)==2&&(originContext&CAS)==0||toolPress(originKind,originContext,(int)originToken);
    }
    private void cancelWorldCapture(){
        if(castaway)endCsDrag(CS_CANCEL);
        cameraContact(false);
        handler.removeCallbacks(longPress);
        if(heldWorld){worldEnded(true);key(CANCEL,true);GameInput.nativeMouseButton(0,false);held=heldWorld=false;handler.postDelayed(()->key(CANCEL,false),90);}
        consumed=multi=true;camera=uiPan=false;
    }
    private void endCsDrag(int phase){
        if(csDrag!=0)GameInput.nativeCsDragSample(csDrag,phase,0,0,0,0);
        csDrag=0;
    }
    private void pan(float dx,float dy){
        if((GameInput.nativeTouchContext()&(BLOCKERS|TEXT_FOCUS|CAS))!=0||(dx==0&&dy==0))return;
        float[] points=cameraMotion.pan(lastX/getWidth(),lastY/getHeight(),(lastX+dx)/getWidth(),(lastY+dy)/getHeight(),android.os.SystemClock.uptimeMillis());
        if(!GameInput.nativeTouchPan(points[0],points[1],points[2],points[3]))cameraMotion.cancel();
        cameraInputStamp=GameInput.inputSerial();
    }
    private float[] pair(MotionEvent e){
        int a=e.findPointerIndex(pointer),b=e.findPointerIndex(second);if(a<0||b<0)return null;
        float x=e.getX(a),y=e.getY(a),xx=e.getX(b),yy=e.getY(b);
        return new float[]{(x+xx)/2,(y+yy)/2,(float)Math.hypot(xx-x,yy-y),(float)Math.atan2(yy-y,xx-x)};
    }
    /** Both fingers travelling vertically tilt; twist and pinch have separate axes. */
    private float pairPitch(float[] p){
        float dy=p[1]-camY,spread=(p[2]*(float)Math.sin(p[3])-camDistance*(float)Math.sin(camAngle))*.5f;
        return (dy-spread)*(dy+spread)>0&&Math.abs(dy)>Math.abs(p[0]-camX)
                ?Math.max(-(float)Math.PI/2,Math.min((float)Math.PI/2,dy/getHeight()*(float)Math.PI)):0;
    }
    private void movePair(MotionEvent e){
        float[] p=pair(e);if(p==null)return;int c=GameInput.nativeTouchContext();
        if((c&~TEXT_FOCUS)!=(originContext&~TEXT_FOCUS)||(c&BLOCKERS)!=0||((c&TEXT_FOCUS)!=0&&(c&CAS)==0)){cancelWorldCapture();return;}
        if(cancelTap){
            if(e.getEventTime()-chordTime>450||!chordPossible)cancelTap=false;
            else return;
        }
        if(objectTwist){
            float turn=p[3]-camAngle;if(turn>Math.PI)turn-=2*Math.PI;if(turn<-Math.PI)turn+=2*Math.PI;
            turnRest+=turn;
            if(Math.abs(turnRest)>Math.PI/4&&canUseObjectPreview()){
                rotateObjectPreview(turnRest>0?1:-1);turnRest=0;
            }
            camAngle=p[3];return;
        }
        preview=null;
        if(uiPan){if(Math.abs(p[1]-camY)>0)GameInput.nativeTouchPanCas(Math.max(-1,Math.min(1,(p[1]-camY)/getHeight())));}
        else{
            float zoom=camDistance>0&&p[2]>0?(float)Math.log(p[2]/camDistance):0;
            if((c&CAS)!=0&&camDistance>0&&p[2]>0){
                zoomRest+=Math.log(p[2]/camDistance)*((c&CAS)!=0?3:1);float step=(float)Math.log(1.15);
                while(Math.abs(zoomRest)>=step){GameInput.nativeMouseWheel(zoomRest>0?120:-120);zoomRest+=zoomRest>0?-step:step;}
            }
            float turn=p[3]-camAngle;if(turn>Math.PI)turn-=2*Math.PI;if(turn<-Math.PI)turn+=2*Math.PI;
            if(p[2]<threshold*2||camDistance<threshold*2){turn=zoom=0;}
            if(castaway&&!stableOrigin()){releaseAll();return;}
            if((c&(CAS|TEXT_FOCUS))==0){
                float pitch=pairPitch(p);
                float[] motion=cameraMotion.turn(turn,Math.max(-1,Math.min(1,zoom)),pitch,android.os.SystemClock.uptimeMillis());
                if(!GameInput.nativeTouchCamera(0,0,motion[0],motion[1],motion[2]))cameraMotion.cancel();turnRest=0;
                cameraInputStamp=GameInput.inputSerial();
            }
        }
        camX=p[0];camY=p[1];camDistance=p[2];camAngle=p[3];
    }
    private void trackChord(MotionEvent e){
        int a=e.getActionMasked(),i=e.getActionIndex(),id=e.getPointerId(i);
        if(a==MotionEvent.ACTION_DOWN){chordPoints.clear();chordPossible=true;chordTime=e.getEventTime();}
        if(a==MotionEvent.ACTION_DOWN||a==MotionEvent.ACTION_POINTER_DOWN){chordPoints.put(id,new float[]{e.getX(i),e.getY(i)});if(chordPoints.size()>3)chordPossible=false;}
        // DOWN starts a new gesture; drag/hold flags and an unpressed UI click belong to the previous one.
        if(e.getEventTime()-chordTime>750||held||!keys.isEmpty()
                ||(a!=MotionEvent.ACTION_DOWN&&(dragging||longPressed||pending!=null)))chordPossible=false;
        for(int n=0;n<e.getPointerCount()&&chordPossible;n++){
            float[] p=chordPoints.get(e.getPointerId(n));if(p==null)continue;
            if(Math.hypot(e.getX(n)-p[0],e.getY(n)-p[1])>threshold*2)chordPossible=false;
            for(int h=0;h<e.getHistorySize()&&chordPossible;h++)
                if(Math.hypot(e.getHistoricalX(n,h)-p[0],e.getHistoricalY(n,h)-p[1])>threshold*2)chordPossible=false;
        }
    }
    private void stopFling(){
        boolean cancel=flinging;flinging=false;fling.forceFinished(true);handler.removeCallbacks(flingTick);
        if(cancel)GameInput.nativeTouchStopFling();
    }
    private static String swipeLabel(long receipt){
        int family=(int)(receipt>>>40)&15,id=(int)receipt,index=-1;
        int[][] labels={
            {R.string.swipe_paused,R.string.swipe_speed1,R.string.swipe_speed2,R.string.swipe_speed3},
            {R.string.swipe_needs,R.string.swipe_relationships,R.string.swipe_career,R.string.swipe_simology,R.string.swipe_rewards,R.string.swipe_roommates},
            {R.string.swipe_personality,R.string.swipe_interests,R.string.swipe_memories,R.string.swipe_chemistry,R.string.swipe_hobbies},
            {R.string.swipe_personality,R.string.swipe_interests,R.string.swipe_behaviors,R.string.swipe_memories},
            {R.string.swipe_basics,R.string.swipe_head,R.string.swipe_hair,R.string.swipe_cosmetics,R.string.swipe_clothing,R.string.swipe_personality},
            {R.string.swipe_hair,R.string.swipe_brows,R.string.swipe_eyes,R.string.swipe_nose,R.string.swipe_mouth,R.string.swipe_chin,R.string.swipe_full_face},
            {R.string.swipe_brows,R.string.swipe_glasses,R.string.swipe_makeup,R.string.swipe_costume,R.string.swipe_stubble,R.string.swipe_facial_hair,R.string.swipe_jewelry},
            {R.string.swipe_basics,R.string.swipe_breed,R.string.swipe_coat,R.string.swipe_collar,R.string.swipe_coat,R.string.swipe_body,R.string.swipe_personality}
        };
        if(family==0||family==1){
            int[] ids=family==0?new int[]{0x27D7258F,0x57E01CC1,0x37E01CC3,0x47E01CC5}
                    :new int[]{0x0D8AB291,0x17DEFBF5,0x57DEFBF4,0x47DEFBF2,0x8B85BA4E,0x8B85BADD};
            for(int n=0;n<ids.length;n++)if(ids[n]==id)index=n;
        }else if(family==2)index=(id>>>28)-4;
        else if(family==3)index=id-0xB1;
        else if(family==4)index=((int)(receipt>>>32)&15)-1;
        else index=id&0xFFFF;
        return family<labels.length&&index>=0&&index<labels[family].length?GameInput.text(labels[family][index]):null;
    }
    private void releaseVelocity(){if(velocity!=null){velocity.recycle();velocity=null;}}
    private void startFling(){
        if(velocity==null||scrollOwner==0||!stableOrigin())return;
        velocity.computeCurrentVelocity(1000,maxFling);
        float speed=scrollHorizontal?velocity.getXVelocity(pointer):velocity.getYVelocity(pointer);
        if(Math.abs(speed)<minFling)return;
        flingX=flingY=0;flinging=true;
        fling.fling(0,0,scrollHorizontal?(int)speed:0,scrollHorizontal?0:(int)speed,
                -getWidth()*2,getWidth()*2,-getHeight()*2,getHeight()*2);
        handler.postDelayed(flingTick,32);
    }
    private void scrollBy(float dx,float dy,boolean inertia){
        if(!stableOrigin()){stopFling();return;}
        scrollRest+=(scrollHorizontal?dx:dy)*4/density;
        float step=(originKind&32)!=0?256:120;
        scrollRest=Math.max(-8*step,Math.min(8*step,scrollRest));
        int limit=inertia?2:8,lines=Math.max(-limit,Math.min(limit,(int)(scrollRest/step)));
        if(lines==0)return;
        boolean accepted;
        if(inertia)accepted=GameInput.nativeTouchFling(downX/originWidth,downY/originHeight,
                lines,originContext,originSize,originEpoch,scrollOwner);
        else if((originKind&32)!=0||castaway&&(originKind&8)!=0)accepted=GameInput.nativeTouchScroll(downX/originWidth,downY/originHeight,
                lines,originContext,originSize,originEpoch);
        else{
            point(downX,downY);
            for(int n=0;n<Math.abs(lines);n++)GameInput.nativeMouseWheel(lines>0?120:-120);
            accepted=true;
        }
        if(accepted)scrollRest-=lines*step;
    }

    private void trackTap(MotionEvent e){
        int i=e.findPointerIndex(pointer);if(i<0)return;
        if(Math.hypot(e.getX(i)-gestureX,e.getY(i)-gestureY)>threshold)tapMoved=true;
        for(int h=0;h<e.getHistorySize()&&!tapMoved;h++)
            if(Math.hypot(e.getHistoricalX(i,h)-gestureX,e.getHistoricalY(i,h)-gestureY)>threshold)tapMoved=true;
    }
    private void logTouchDrop(String reason){
        long now=android.os.SystemClock.uptimeMillis(),last=lastDropByReason.getOrDefault(reason,0L);
        if(last!=0&&now-last<5000)return;
        lastDropByReason.put(reason,now);
        GameInput.logTouchDrop("[touch-drop] reason="+reason+" blocked="+blocked+" retired="+retired
                +" cmd="+commandSerial+" kind="+originKind+" ctx="+Integer.toHexString(context));
    }
    static long liveTargetChooserCreated(){
        if(creatingLiveTargetChooser==null)return 0;
        return creatingLiveTargetChooser.liveTargetReadyAt=android.os.SystemClock.uptimeMillis();
    }

    static void logStaleTargetTap(){
        if(staleTargetTapLogs<16){
            staleTargetTapLogs++;
            GameInput.logTouchDrop("[touch-target] stale tap ignored");
        }
    }

    private boolean deferQueuedTargetTap(MotionEvent e){
        if(controllerDispatch||replayingTargetGesture)return false;
        int action=e.getActionMasked();
        if(action==MotionEvent.ACTION_DOWN){
            if(queuedTargetTap)logStaleTargetTap();
            queuedTargetTap=false;
        }
        if(queuedTargetTap){
            boolean cameraGesture=action==MotionEvent.ACTION_POINTER_DOWN;
            if(action==MotionEvent.ACTION_MOVE){
                int i=e.findPointerIndex(queuedTargetPointer);
                if(i>=0){
                    cameraGesture=Math.hypot(e.getX(i)-queuedTargetX,e.getY(i)-queuedTargetY)>threshold;
                    for(int h=0;h<e.getHistorySize()&&!cameraGesture;h++)
                        cameraGesture=Math.hypot(e.getHistoricalX(i,h)-queuedTargetX,
                                e.getHistoricalY(i,h)-queuedTargetY)>threshold;
                }
            }
            if(cameraGesture&&!blocked&&!retired&&GameInput.nativeTouchContext()==LIVE){
                // Replay just the original DOWN into the normal camera route. These are
                // all DOWN properties that this handler uses; keep its original pointer ID.
                queuedTargetTap=false;
                MotionEvent down=MotionEvent.obtain(queuedTargetDownAt,queuedTargetDownAt,
                        MotionEvent.ACTION_DOWN,queuedTargetX,queuedTargetY,0);
                replayingTargetGesture=true;
                try{
                    onTouchEvent(down);
                    if(pointer==0){
                        pointer=queuedTargetPointer;
                        float[] point=chordPoints.remove(0);
                        if(point!=null)chordPoints.put(pointer,point);
                    }
                }finally{replayingTargetGesture=false;down.recycle();}
                return false;
            }
            if(action==MotionEvent.ACTION_UP||action==MotionEvent.ACTION_CANCEL){
                queuedTargetTap=false;logStaleTargetTap();
            }
            return true;
        }
        if(action!=MotionEvent.ACTION_DOWN||castaway||blocked||retired
                ||e.getEventTime()>=liveTargetReadyAt||GameInput.nativeTouchContext()!=LIVE)return false;
        long currentTool=GameInput.nativeTouchToolToken();
        if((int)currentTool!=0&&(int)currentTool!=1)return false;
        int kind=hit(e.getX(),e.getY());
        if((kind&3)!=2||(kind&(PIE_ITEM|PIE_DISMISS))!=0)return false;
        queuedTargetTap=true;queuedTargetDownAt=e.getEventTime();
        queuedTargetX=e.getX();queuedTargetY=e.getY();queuedTargetPointer=e.getPointerId(0);
        return true;
    }
    private boolean drawingPoint;
    private Runnable drawingSave;
    boolean drawingBusy(){return !blocked&&!retired&&(drawingPoint||!drawingInput.isEmpty());}
    boolean deferDrawingSave(Runnable mark){
        if(!drawingBusy())return false;
        drawingSave=mark;
        return true;
    }
    // Belongs only to the current Activity dispatch until the surface takes it.
    private Runnable takeDrawingSave(){
        Runnable mark=drawingSave;
        drawingSave=null;
        return mark;
    }
    void finishDrawingSave(){
        Runnable mark=takeDrawingSave();
        if(mark!=null)mark.run();
    }
    private void cancelDrawingPoint(){
        if(drawingPoint){
            drawingPoint=false;
            GameInput.nativeCsCancelPoint();
            tapTrace("drawing point cancel");
        }
    }
    // A rapid second gesture starts with DOWN. Its synchronous pick would
    // prevent the UI from receiving POINTER_DOWN or Back during a long frame.
    // Keep the original timestamps and pointer ids until the prior tap settles.
    private static final long DRAW_WAIT_MS=15000;
    private boolean controllerRight;
    private final class DrawingDown {
        final long tool=GameInput.nativeTouchToolToken(),size=GameInput.nativeTouchGameSize(),
                epoch=GameInput.nativeTouchLayoutEpoch();
        final int mode=GameInput.nativeTouchContext(),width=getWidth(),height=getHeight();
        final CatalogSelection selection=catalogSelection;
        long owner=GameInput.inputSerial();
        boolean deferred;
        boolean matches(long current){
            return !blocked&&!retired&&owner==GameInput.inputSerial()&&mode==GameInput.nativeTouchContext()
                    &&width==getWidth()&&height==getHeight()&&size==GameInput.nativeTouchGameSize()
                    &&epoch==GameInput.nativeTouchLayoutEpoch()&&(tool==current||
                    ((int)tool==1&&((int)current==3||(int)current==4)&&selection!=null
                        &&selection==catalogSelection&&selection.matches()));
        }
    }
    private final class DrawingEvent {
        final MotionEvent event;
        final DrawingDown down;
        final boolean controller=controllerDispatch,right=controllerRight;
        final Runnable save;
        DrawingEvent(MotionEvent source,DrawingDown stamp,Runnable mark){
            event=MotionEvent.obtain(source);down=stamp;save=mark;
            if(stamp!=null)stamp.deferred=true;
        }
    }
    private final java.util.ArrayDeque<DrawingEvent> drawingInput=new java.util.ArrayDeque<>();
    private final Runnable retryDrawingInput=this::drainDrawingInput;
    private void dropDrawingInput(){
        handler.removeCallbacks(retryDrawingInput);
        while(!drawingInput.isEmpty())drawingInput.remove().event.recycle();
    }
    // A previous queued tap may itself move the cursor or submit a point.
    // Only advance stamps that still belonged to us before that dispatch.
    private void advanceDrawingOwner(long before){
        long after=GameInput.inputSerial();
        if(before!=after)for(DrawingEvent item:drawingInput)
            if(item.down!=null&&item.down.owner==before)item.down.owner=after;
    }
    private void drainDrawingInput(){
        long fillDeadline=0;
        while(!drawingInput.isEmpty()){
            DrawingEvent item=drawingInput.remove();
            boolean previous=controllerDispatch,keep=false;
            long before=GameInput.inputSerial();
            try{
                controllerDispatch=item.controller;
                if(android.os.SystemClock.uptimeMillis()-item.event.getEventTime()>DRAW_WAIT_MS){
                    GameInput.logTouchDrop("[touch-drop] drawing input expired after "+DRAW_WAIT_MS+" ms");
                    releaseAll();return;
                }
                if(item.down!=null&&!item.down.matches(GameInput.nativeTouchToolToken())){
                    GameInput.logTouchDrop("[touch-drop] deferred drawing origin changed");
                    while(!drawingInput.isEmpty()&&drawingInput.peek().down==null)drawingInput.remove().event.recycle();
                    continue;
                }
                // The looper cannot run a scheduled hold between two replayed events.
                // Earlier moves and second fingers must get their turn before the deadline.
                if(fillDeadline!=0&&item.event.getEventTime()>=fillDeadline){
                    fillDeadline=0;
                    handler.removeCallbacks(longPress);
                    if(!tapMoved)longPress.run();
                }
                if(!dispatchDrawing(item.event,item.down,item.save,item.right)){
                    drawingInput.addFirst(item);keep=true;
                    handler.postDelayed(retryDrawingInput,16);
                    return;
                }
                if(item.down!=null&&stream&&fillGesture()&&!longPressed)fillDeadline=chordTime+HOLD_MS;
                else if(item.event.getActionMasked()!=MotionEvent.ACTION_MOVE||tapMoved)fillDeadline=0;
            }finally{
                advanceDrawingOwner(before);controllerDispatch=previous;
                if(!keep)item.event.recycle();
            }
        }
    }
    @Override public boolean onTouchEvent(MotionEvent e){
        int action=e.getActionMasked();
        if(action==MotionEvent.ACTION_CANCEL){releaseAll();return true;}
        if(action==MotionEvent.ACTION_POINTER_DOWN){
            long before=GameInput.inputSerial();withdrawDrawingPair();cancelDrawingPoint();advanceDrawingOwner(before);
        }
        boolean down=action==MotionEvent.ACTION_DOWN;
        Runnable save=down&&!controllerDispatch?takeDrawingSave():null;
        DrawingDown stamp=down&&castaway?new DrawingDown():null;
        if(!drawingInput.isEmpty()){
            if(drawingInput.size()>=1024){
                GameInput.logTouchDrop("[touch-drop] drawing queue full");releaseAll();return true;
            }
            drawingInput.add(new DrawingEvent(e,stamp,save));
        }else if(!dispatchDrawing(e,stamp,save,controllerRight)){
            drawingInput.add(new DrawingEvent(e,stamp,save));
            handler.postDelayed(retryDrawingInput,16);
        }
        return true;
    }
    private boolean dispatchDrawing(MotionEvent e,DrawingDown stamp,Runnable save,boolean right){
        if(!dispatchTouch(e,stamp,save))return false;
        if(right&&e.getActionMasked()==MotionEvent.ACTION_DOWN){
            handler.removeCallbacks(longPress);longPress.run();consumed=true;
        }
        return true;
    }
    private boolean dispatchTouch(MotionEvent e,DrawingDown stamp,Runnable save){
        if(e.getActionMasked()==MotionEvent.ACTION_DOWN)stopCameraMotion();
        // Before pending-click cancellation, camera contact, or any native input.
        if(deferQueuedTargetTap(e))return true;
        if(qaTapTiming&&e.getActionMasked()==MotionEvent.ACTION_UP)
            android.util.Log.i("Sims2","[pie-input] up mono "+e.getEventTime()*1000000L);
        int a=e.getActionMasked(),idx=e.getActionIndex(),id=e.getPointerId(idx);
        if(a==MotionEvent.ACTION_CANCEL){releaseAll();return true;}
        if(retired){if(a==MotionEvent.ACTION_DOWN)logTouchDrop("retired");return true;}
        if(blocked){
            if(a==MotionEvent.ACTION_DOWN&&getContext() instanceof GameActivity
                    &&!((GameActivity)getContext()).touchBlockJustified()){
                GameInput.logTouchDrop("[touch-drop] stale block cleared");setBlocked(false);
            }else{if(a==MotionEvent.ACTION_DOWN)logTouchDrop("blocked");return true;}
        }
        if(a==MotionEvent.ACTION_DOWN&&removalSerial!=0){
            pollRemoval();
            if(removalSerial!=0){GameInput.touchNotice(GameInput.text(R.string.wait_command));return true;}
        }
        // A STARTED owner command finishes once. Discard whole streams received while awaiting it.
        if(commandSerial!=0){
            if(a==MotionEvent.ACTION_DOWN&&android.os.SystemClock.uptimeMillis()-commandStartedAt>15000){
                GameInput.logTouchDrop("[touch-drop] command "+commandSerial+" timed out");commandSerial=0;commandStartedAt=0;
            }else{if(a==MotionEvent.ACTION_DOWN)logTouchDrop("command");releaseAll();return true;}
        }
        if(a!=MotionEvent.ACTION_DOWN&&!stream)return true;
        if(a!=MotionEvent.ACTION_DOWN&&velocity!=null)velocity.addMovement(e);
        if(a!=MotionEvent.ACTION_DOWN){trackChord(e);trackTap(e);}
        if(a==MotionEvent.ACTION_DOWN){
            if(pending!=null){
                if((pending.kind&3)==1)pending.finishUi();else if(pending.capturesWorld())pending.finishWorld();else releaseAll();
                if(stamp!=null)stamp.owner=GameInput.inputSerial();
            }
            // Finishing a text-field UI click may have opened the Android editor synchronously.
            if(retired||blocked)return true;
            if(pointer>=0||held)releaseAll();
            boolean stopOnly=flinging;stopFling();releaseVelocity();velocity=VelocityTracker.obtain();velocity.addMovement(e);
            preview=null;pickupAnchor=null;
            // Snapshots must follow the owner-thread FIFO fence.
            cameraContact((GameInput.nativeTouchContext()&(BLOCKERS|CAS|TEXT_FOCUS))==0);
            // The display grace is not a license to consume a town tap. Pin the
            // live Hand at DOWN. Its ordered probe replaces the blocking UI pick.
            originDecoration=GameInput.nativeDecorationToken();
            originRemoval=removeArmed&&(originDecoration&3)==DECORATION_HAND&&GameInput.nativeTouchContext()==TOWN;
            if(!originRemoval)removeArmed=false;
            float[] picked=originRemoval?null:GameInput.nativeTouchUiPick(e.getX()/getWidth(),e.getY()/getHeight(),48*density/getWidth());
            if(castaway&&picked!=null&&picked[0]==-1){
                cameraContact(false);releaseVelocity();return false;
            }
            long acceptedTool=castaway?GameInput.nativeTouchToolToken():0;
            if(stamp!=null&&stamp.deferred&&!stamp.matches(acceptedTool)){
                cameraContact(false);releaseVelocity();return true;
            }
            if(save!=null){
                save.run();
                if(stamp!=null&&stamp.deferred&&!stamp.matches(GameInput.nativeTouchToolToken())){
                    cameraContact(false);releaseVelocity();return true;
                }
            }
            drawingPoint=false;
            boolean deferred=stamp!=null&&stamp.deferred;
            originKind=originRemoval?2:picked==null?0:(int)picked[0];
            context=deferred?stamp.mode:GameInput.nativeTouchContext();
            if(!castaway)syncToolToken(GameInput.nativeTouchToolToken());
            else {
                long next=acceptedTool;
                if((int)next==2&&next!=token||(context&(BUY|BUILD|CAS))!=0||next!=token&&((int)next==TOWN_LOT_TOOL||tool==TOWN_LOT_TOOL))syncToolToken(next);
            }
            if(retired||blocked){cameraContact(false);return true;}
            if(tapTraceCount<160)tapTrace("gesture down="+e.getX()+","+e.getY()+" kind="+originKind+" context="+context+" token="+Long.toHexString(token));
            originContext=context;originToken=deferred?acceptedTool:token;pointer=id;second=-1;
            originSize=deferred?stamp.size:GameInput.nativeTouchGameSize();
            originEpoch=deferred?stamp.epoch:GameInput.nativeTouchLayoutEpoch();
            originWidth=deferred?stamp.width:getWidth();originHeight=deferred?stamp.height:getHeight();
            originFillKind=GameInput.nativeTouchFillKind();
            originCatalog=castaway&&(originKind&3)==2&&catalogSelection!=null&&catalogSelection.matches()
                    &&(int)originToken==1?catalogSelection:null;
            catalogSelection=null;
            cameraMotion.begin(GamePreferences.cameraSensitivity(),GamePreferences.cameraInertia());
            cameraToolStamp=GameInput.nativeTouchToolToken();
            gestureX=lastX=e.getX();gestureY=lastY=e.getY();
            downX=picked==null?gestureX:picked[1]*getWidth();downY=picked==null?gestureY:picked[2]*getHeight();
            removalProbe=originRemoval?GameInput.nativeRemoveDecoration(originDecoration,downX/originWidth,downY/originHeight,originSize,originEpoch,0):0;
            scrollOwner=originRemoval?0:GameInput.nativeTouchScrollOwner();
            if(!castaway){
                seenSwipe=GameInput.nativeTouchSwipeFeedback();swipeBaseline=true;
            }
            tapMoved=chooserPaged=floorSwipe=floorDone=false;dragging=consumed=multi=longPressed=camera=uiPan=fillArmed=cancelTap=objectTwist=catalogDrag=singleCamera=false;scrollRest=0;
            stream=true;trackChord(e);
            cameraContact(originCatalog==null&&(originKind&3)==2&&navigation()&&(originContext&(BLOCKERS|CAS|TEXT_FOCUS))==0);
            widgetSwipe=GamePreferences.uiSwipeControls()&&(originKind&(SWIPE_HORIZONTAL|SWIPE_VERTICAL))!=0;
            timeSpeed=(originKind>>>11)&3;timeVisible=false;invalidate();
            if(stopOnly){cameraContact(false);consumed=true;return true;}
            if((originKind&3)==0){logTouchDrop("kind0");consumed=true;return true;}
            // No warp or long press: cursor motion alone would highlight a pie item by direction.
            // A text label likewise: the family card closes when the cursor leaves its picture.
            if((originKind&PIE_DISMISS)!=0||textLabel(originKind))return true;
            if((originKind&3)==2&&!navigation()&&(tool<2||token==0)){consumed=true;GameInput.touchNotice(GameInput.text(R.string.choose_tool));return true;}
            // Navigation has explicit finger coordinates; mouse motion would run object-interaction tests.
            // The HUD's transparent container (wants strip) pans like the lot; hovering it would leave a tooltip open.
            boolean hudBackground=(originKind&PAN_BACKGROUND)!=0&&navigation()&&(originContext&CAS)==0;
            if(((originKind&3)!=2||!navigation()||(originContext&CAS)!=0)&&!hudBackground)warp(downX,downY);
            originPreview=(originKind&3)==2&&townLotGesture()&&decoration()>=DECORATION_NEW;
            if(originPreview||(originKind&3)==1)aimDecoration(originPreview);
            if((originKind&3)==2&&tool==2&&(originContext==BUY||originContext==BUILD))previewObject(downX,downY);
            if((originKind&PIE_ITEM)==0&&(!castaway||(originKind&3)!=2||originFillKind!=0)){
                long delay=deferred&&fillGesture()?Math.max(0,chordTime+HOLD_MS-android.os.SystemClock.uptimeMillis()):HOLD_MS;
                handler.postDelayed(longPress,delay);
            }
            GameInput.touchObjectControlsChanged();return true;
        }
        if(a==MotionEvent.ACTION_POINTER_DOWN){
            timeVisible=false;invalidate();
            handler.removeCallbacks(longPress);multi=true;
            if(castaway)endCsDrag(CS_CANCEL);
            singleCamera=false;
            if(floorSwipe){floorSwipe=false;consumed=true;return true;}
            if(fillArmed){fillArmed=false;consumed=true;GameInput.touchNotice(GameInput.text(R.string.fill_disarmed));return true;}
            if(pointer<0||e.findPointerIndex(pointer)<0){consumed=true;return true;}
            if(e.getPointerCount()==3&&chordPossible&&e.getEventTime()-chordTime<=250&&!held&&pending==null
                    &&(originKind&3)==2&&(originContext==LIVE||originContext==BUY||originContext==BUILD)&&stableOrigin()){
                boolean world=true;
                for(int n=0;n<3;n++)if((hit(e.getX(n),e.getY(n))&3)!=2)world=false;
                if(world&&stableOrigin()){
                    cameraContact(false);preview=null;camera=uiPan=objectTwist=cancelTap=false;floorSwipe=consumed=true;
                    for(int n=0;n<3;n++)chordPoints.put(e.getPointerId(n),new float[]{e.getX(n),e.getY(n)});
                    return true;
                }
            }
            if(e.getPointerCount()!=2){if(castaway)GameInput.nativeCsCancelPoint();cancelWorldCapture();return true;}
            if(preview!=null&&(originKind&3)==2&&tool==2&&(longPressed||dragging)&&stableOrigin()){
                second=id;objectTwist=true;cancelTap=false;consumed=true;
                float[] p=pair(e);if(p!=null){camAngle=p[3];turnRest=0;}return true;
            }
            if(held){
                if(heldWorld)cancelWorldCapture();
                else if((originKind&3)==2){GameInput.nativeMouseButton(0,false);held=false;consumed=true;}
                return true;
            }
            if(consumed||dragging||longPressed){consumed=true;return true;}
            if((originKind&3)==2&&cameraAllowed()&&(originContext&CAS)==0)cameraContact(true);
            int h=hit(e.getX(idx),e.getY(idx)),c=GameInput.nativeTouchContext();
            if((c&~TEXT_FOCUS)!=(originContext&~TEXT_FOCUS)||(c&BLOCKERS)!=0){cameraContact(false);consumed=true;return true;}
            second=id;
            cancelTap=(originContext&(BUY|BUILD))!=0&&(originKind&3)==2&&(h&3)==2
                    &&tool>=2&&originToken!=0&&chordPossible&&e.getEventTime()-chordTime<=220;
            // One finger on the world is enough: a pinch often starts over the HUD (wants, tabs).
            // The HUD finger has sent nothing yet: no press, capture, drag or long press.
            // The Live HUD's transparent container covers part of the lot (around the wants panel).
            boolean originWorld=(originKind&3)==2||(originKind&PAN_BACKGROUND)!=0&&navigation();
            boolean secondWorld=(h&3)==2||(h&3)==1&&(h&PAN_BACKGROUND)!=0&&navigation();
            boolean uiFirst=(originKind&3)==1&&secondWorld&&(originKind&PIE_DISMISS)==0;
            boolean mixed=(c&(CAS|TEXT_FOCUS))==0&&(originContext&CAS)==0&&pending==null&&!held
                    &&(uiFirst||originWorld&&(h&3)==1);
            if(((originKind&3)==2&&(h&3)==2||mixed)&&cameraAllowed()&&((c&TEXT_FOCUS)==0||(c&CAS)!=0)){
                camera=true;if(originPreview)aimDecoration(false);
                // The first finger hovered a HUD element; leave it as a mouse would, or its tooltip stays.
                // A held catalog object would follow the cursor, so only navigation tools move it.
                if(!castaway||(originContext&CAS)!=0){
                    if(uiFirst){if(navigation()&&(h&3)==2)point(e.getX(idx),e.getY(idx));}
                    else if(!navigation()||(originContext&CAS)!=0)warp(downX,downY);
                }
            }
            else if((c&CAS)!=0&&(originKind&3)==1&&(h&3)==1)uiPan=true;
            else{cameraContact(false);consumed=true;if(!cancelTap)return true;}
            cameraContact(camera&&(c&CAS)==0);
            float[] p=pair(e);if(p==null){cameraContact(false);consumed=true;camera=uiPan=false;return true;}
            camX=p[0];camY=p[1];camDistance=p[2];camAngle=p[3];zoomRest=turnRest=0;

            return true;
        }
        if(a==MotionEvent.ACTION_MOVE){
            if(floorSwipe){
                if(!stableOrigin()||e.getPointerCount()!=3){floorSwipe=false;return true;}
                if(floorDone)return true;
                int direction=0;
                for(int n=0;n<3;n++){
                    float[] p=chordPoints.get(e.getPointerId(n));if(p==null)return true;
                    float dx=e.getX(n)-p[0],dy=e.getY(n)-p[1];
                    if(Math.abs(dy)<48*density||Math.abs(dx)>Math.abs(dy)*.5f)return true;
                    int next=dy<0?-1:1;if(direction!=0&&direction!=next)return true;direction=next;
                }
                controllerKey(direction<0?0x21:0x22);floorDone=true;return true;
            }
            if(singleCamera){
                int i=e.findPointerIndex(pointer);if(i<0)return true;
                float x=e.getX(i),y=e.getY(i);if(stableOrigin())pan(x-lastX,y-lastY);else releaseAll();
                lastX=x;lastY=y;return true;
            }
            if(camera||uiPan||objectTwist){movePair(e);return true;}if(consumed)return true;
            int i=e.findPointerIndex(pointer);if(i<0)return true;float x=e.getX(i),y=e.getY(i);
            if(!dragging&&Math.hypot(x-gestureX,y-gestureY)>threshold){
                dragging=true;chordPossible=false;handler.removeCallbacks(longPress);
                scrollHorizontal=Math.abs(x-gestureX)>Math.abs(y-gestureY);
                if((originKind&PAN_BACKGROUND)!=0&&navigation()){
                    if(!stableOrigin()){releaseAll();return true;}
                    originKind=2;cameraContact(true);
                }
                if(widgetSwipe||((originKind&3)==2&&navigation()&&(originContext&CAS)==0)){lastX=gestureX;lastY=gestureY;}
                if((originKind&3)==1){
                    if(!widgetSwipe&&(originKind&4)!=0){
                        if(!stableOrigin()){releaseAll();return true;}
                        startCapture(downX,downY);
                    }
                }
                else if(tool==6){consumed=true;return true;}
                else if((originContext&CAS)!=0||tool>=3&&!townLotGesture()){if(!validate(downX,downY,originToken,originContext)){consumed=true;return true;}startCapture(downX,downY);}
            }
            if(dragging){
                if(widgetSwipe){
                    boolean horizontal=(originKind&SWIPE_HORIZONTAL)!=0;
                    if(!stableOrigin()){releaseAll();return true;}
                    scrollRest+=(horizontal?x-lastX:y-lastY)/density;
                    float step=horizontal?64:40;
                    int steps=Math.max(-8,Math.min(8,(int)Math.copySign((int)(Math.abs(scrollRest)/step+.5f),scrollRest)));
                    if(steps!=0&&!chooserPaged&&GameInput.nativeTouchScroll(gestureX/originWidth,gestureY/originHeight,
                            steps,originContext,originSize,originEpoch)){
                        chooserPaged=originContext==CHOOSER||castaway&&(originKind&1024)==0;
                        scrollRest-=steps*step;timeSpeed=Math.max(0,Math.min(3,timeSpeed+steps));
                    }
                    timeVisible=horizontal&&(originKind&1024)!=0;invalidate();
                    lastX=x;lastY=y;return true;
                }
                if((originKind&65)==65&&(originContext==BUY||originContext==BUILD)
                        &&(catalogDrag||y<downY-threshold||(hit(x,y)&3)==2)){
                    if(!catalogDrag){
                        if(pending==null){click(downX,downY);pending.finishUi();}
                        catalogDrag=true;hit(x,y);
                    }
                    syncToolToken(GameInput.nativeTouchToolToken());
                    if(tool==2&&(hit(x,y)&3)==2){originToken=token;originKind=2;originContext=GameInput.nativeTouchContext();previewObject(x,y);}
                    lastX=x;lastY=y;return true;
                }
                if(held)point(x,(originContext&CAS)!=0&&(originKind&3)==2?downY:y);
                else if((originKind&3)==1&&(originKind&8)!=0){
                    scrollBy(x-lastX,y-lastY,false);
                }
                else if((originKind&3)==2&&townLotGesture()){
                    if(stableOrigin())point(x,y);else releaseAll();
                }
                else if(tool==2)previewObject(x,y);else if((originKind&3)==2)pan(x-lastX,y-lastY);
            }
            lastX=x;lastY=y;return true;
        }
        if(a==MotionEvent.ACTION_POINTER_UP||a==MotionEvent.ACTION_UP){
            if(floorSwipe){floorSwipe=false;consumed=true;}
            timeVisible=false;invalidate();
            if(a==MotionEvent.ACTION_UP)cameraContact(false);
            handler.removeCallbacks(longPress);
            if(cancelTap&&(!chordPossible||e.getEventTime()-chordTime>450))cancelTap=false;
            if(cancelTap&&(a==MotionEvent.ACTION_POINTER_UP||a==MotionEvent.ACTION_UP)){
                boolean valid=stableOrigin();releaseAll();if(valid)back();return true;
            }
            if(a==MotionEvent.ACTION_POINTER_UP&&camera&&!cancelTap&&e.getPointerCount()==2&&(originContext&CAS)==0){
                if(castaway)endCsDrag(CS_UP);
                int remaining=idx==0?1:0;pointer=e.getPointerId(remaining);second=-1;
                gestureX=downX=lastX=e.getX(remaining);gestureY=downY=lastY=e.getY(remaining);
                camera=multi=consumed=dragging=longPressed=cancelTap=chordPossible=false;singleCamera=true;
                chordPoints.clear();chordPoints.put(pointer,new float[]{downX,downY});
                return true;
            }
            if(a==MotionEvent.ACTION_UP&&id==pointer&&
                    (singleCamera||dragging&&!held&&!consumed&&!multi&&(originKind&3)==2&&navigation()
                            &&!(tool==2&&(originContext==BUY||originContext==BUILD))&&(originContext&CAS)==0)
                    &&stableOrigin())pan(e.getX(idx)-lastX,e.getY(idx)-lastY);
            if(a==MotionEvent.ACTION_UP&&id==pointer&&dragging&&!consumed&&!multi&&(originKind&3)==2&&townLotGesture()&&stableOrigin())
                point(e.getX(idx),e.getY(idx));
            if(castaway&&a==MotionEvent.ACTION_UP)endCsDrag(stableOrigin()?CS_UP:CS_CANCEL);
            if(singleCamera){singleCamera=false;consumed=true;}
            if(objectTwist){objectTwist=false;consumed=true;}
            if(camera||uiPan){camera=uiPan=false;consumed=true;}
            if(id==pointer){
                if(tapTraceCount<160)tapTrace("gesture up ms="+e.getEventTime()+" duration="+(e.getEventTime()-chordTime)+" point="+e.getX(idx)+","+e.getY(idx)+" movement="+Math.hypot(e.getX(idx)-gestureX,e.getY(idx)-gestureY)+" consumed="+consumed+" long="+longPressed+" multi="+multi+" moved="+tapMoved+" drag="+dragging+" held="+held);
                if(a==MotionEvent.ACTION_UP&&dragging&&!held&&!multi&&!consumed&&!widgetSwipe
                        &&(originKind&9)==9&&(originKind&(4|64))==0)startFling();
                if(fillArmed){
                    fillArmed=false;consumed=true;
                    if(a==MotionEvent.ACTION_UP&&!multi&&stableOrigin())
                        commandReceipt(GameInput.nativeTouchFillRoom(downX/originWidth,downY/originHeight,
                                originToken,originContext,originSize,originEpoch),FILL);
                    else GameInput.touchNotice(GameInput.text(R.string.fill_changed));
                }
                else if(held){
                    // A still finger releases a held button over it (an enlarged target may lie outside it).
                    if(heldButton&&!tapMoved)point(downX,downY);
                    else point(e.getX(idx),(originContext&CAS)!=0&&(originKind&3)==2?downY:e.getY(idx));
                    worldEnded(false);
                    GameInput.nativeMouseButton(0,false);held=heldWorld=heldButton=false;
                }
                else if(!consumed&&!longPressed&&!multi&&(!tapMoved&&(e.getEventTime()-chordTime<HOLD_MS||(originKind&(PIE_ITEM|PIE_DISMISS))!=0||textLabel(originKind)||modifiedPress())
                        ||tool==2&&(originKind&3)==2
                        ||sloppyButton(e.getX(idx),e.getY(idx)))
                        &&(!dragging||(tool==2&&(originKind&3)==2)||sloppyButton(e.getX(idx),e.getY(idx)))){
                    if((originKind&3)==1)click(downX,downY);
                    else if(originRemoval)removeDecorationAt(downX,downY);
                    else if(tool==2&&(originContext==BUY||originContext==BUILD))previewObject(e.getX(idx),e.getY(idx));
                    // A click would put the decoration down at once, and the check mark then a second one at the same place.
                    else if(!originPreview||controllerDispatch)click(downX,downY);
                    else{
                        // On the item's description the first move only closes it; the decoration comes with the next one.
                        float x=downX,y=downY;
                        handler.postDelayed(()->{
                            int now=GameInput.nativeDecorationToken();
                            if(pointer<0&&decoration()==DECORATION_NEW&&now!=0&&now==decorationAimed&&canPlaceTownLot())warp(x,y);
                        },150);
                    }
                }
                pointer=-1;consumed=true;
            }
            if(a==MotionEvent.ACTION_UP){
                releaseVelocity();pointer=second=-1;camera=uiPan=false;chordPossible=stream=false;GameInput.touchObjectControlsChanged();
                if(stableOrigin()&&cameraToolStamp==GameInput.nativeTouchToolToken()&&cameraInputStamp==GameInput.inputSerial()&&(originContext&(BLOCKERS|TEXT_FOCUS|CAS))==0&&cameraMotion.release(android.os.SystemClock.uptimeMillis())){
                    cameraInputStamp=GameInput.inputSerial();handler.postDelayed(cameraTick,16);
                }
            }
            return true;
        }
        return true;
    }
    @Override protected void onDraw(Canvas canvas){
        if(targetAreaRadius>0){
            long size=GameInput.nativeTouchGameSize();
            int w=(int)size,h=(int)(size>>>32);
            if(w>0&&h>0){
                float x=getWidth()*.5f,y=getHeight()*.5f;
                float radius=targetAreaRadius*Math.min(getWidth()/(float)w,getHeight()/(float)h);
                float stroke=Math.min(4*density,radius*.85f);
                targetAreaPaint.setStyle(Paint.Style.STROKE);
                targetAreaPaint.setStrokeWidth(stroke);targetAreaPaint.setColor(0xff10151f);
                canvas.drawCircle(x,y,radius,targetAreaPaint);
                targetAreaPaint.setStrokeWidth(stroke*.5f);targetAreaPaint.setColor(0xffeff8ff);
                canvas.drawCircle(x,y,radius,targetAreaPaint);
            }
        }
        if(swipeNotice!=null){
            float cx=getWidth()*.5f,top=24*density,half=Math.min(180*density,getWidth()*.5f-16*density);
            timePaint.setColor(0xee14232d);canvas.drawRoundRect(cx-half,top,cx+half,top+48*density,10*density,10*density,timePaint);
            timePaint.setColor(0xffd7edf6);timePaint.setTextSize(16*density);timePaint.setTextAlign(Paint.Align.CENTER);
            canvas.drawText(swipeNotice,cx,top+30*density,timePaint);
        }
        if(!timeVisible)return;
        float cx=getWidth()*.5f,cy=getHeight()*.5f,half=126*density,y=cy-10*density;
        timePaint.setColor(0xee14232d);
        canvas.drawRoundRect(cx-half-18*density,cy-38*density,cx+half+18*density,cy+42*density,10*density,10*density,timePaint);
        timePaint.setStrokeWidth(2*density);timePaint.setColor(0xff82909a);
        canvas.drawLine(cx-half,y,cx+half,y,timePaint);
        float progress=Math.max(0,Math.min(3,timeSpeed+scrollRest/64));
        timePaint.setColor(0xff70d7ff);canvas.drawLine(cx-half,y,cx-half+84*density*progress,y,timePaint);
        timePaint.setTextSize(16*density);timePaint.setTextAlign(Paint.Align.CENTER);
        for(int i=0;i<4;i++){
            float x=cx-half+84*density*i;
            timePaint.setColor(i==timeSpeed?0xffffd36b:0xffd7edf6);
            canvas.drawCircle(x,y,(i==timeSpeed?7:4)*density,timePaint);
            canvas.drawText(TIME_LABELS[i],x,cy+24*density,timePaint);
        }
    }
    @Override protected void onSizeChanged(int w,int h,int oldw,int oldh){
        super.onSizeChanged(w,h,oldw,oldh);swipeNotice=null;releaseAll();
        if(android.os.Build.VERSION.SDK_INT>=29)setSystemGestureExclusionRects(java.util.Collections.singletonList(new android.graphics.Rect(0,0,w,h)));
    }
    @Override protected void onDetachedFromWindow(){swipeNotice=null;releaseAll();super.onDetachedFromWindow();}
}
