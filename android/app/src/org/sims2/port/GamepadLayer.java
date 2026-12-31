package org.sims2.port;

import android.content.Context;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.Paint;
import android.hardware.input.InputManager;
import android.os.SystemClock;
import android.view.InputDevice;
import android.view.KeyEvent;
import android.view.MotionEvent;
import android.view.View;
import java.util.HashMap;

/** A controller pointer uses the same validated selection/placement path as touch. */
final class GamepadLayer extends View implements InputManager.InputDeviceListener {
    private final TouchLayer touch;
    private final Paint paint=new Paint(Paint.ANTI_ALIAS_FLAG);
    private final HashMap<Integer,Pad> pads=new HashMap<>();
    private float x=.5f,y=.5f;
    private long lastTick;
    private int cameraDrag,cameraButton;
    private float dragX,dragY,zoomRest;
    private boolean ticking,enabled=true,mousePointer;
    private int cursorSerial;
    private android.graphics.Bitmap cursorBitmap;
    private boolean hiddenOsPointer;
    private void mousePointer(boolean active){
        mousePointer=active;
        if(active&&enabled){setVisibility(VISIBLE);invalidate();}
        else hidePointer();
    }
    private void osPointer(boolean hidden){
        if(hiddenOsPointer==hidden)return;hiddenOsPointer=hidden;
        android.view.PointerIcon icon=android.view.PointerIcon.getSystemIcon(getContext(),hidden?android.view.PointerIcon.TYPE_NULL:android.view.PointerIcon.TYPE_DEFAULT);
        touch.setPointerIcon(icon);setPointerIcon(icon);
    }
    private boolean drawOriginalCursor(Canvas canvas){
        if(!enabled||!touch.acceptsStylus())return false;
        int[] sample;
        try{sample=GameInput.cursorFrame(cursorSerial);}catch(UnsatisfiedLinkError unavailable){sample=null;}
        if(sample!=null&&sample.length>=9&&sample[1]==-1){
            cursorBitmap=null;cursorSerial=0;osPointer(mousePointer);return true;
        }
        if(sample==null||sample.length<9||sample[1]<=0||sample[2]<=0||sample[7]<=0||sample[8]<=0){
            cursorBitmap=null;cursorSerial=0;osPointer(false);return false;
        }
        if(sample.length==9+sample[1]*sample[2]){
            cursorBitmap=android.graphics.Bitmap.createBitmap(sample,9,sample[1],sample[1],sample[2],android.graphics.Bitmap.Config.ARGB_8888);
            cursorSerial=sample[0];
        }
        if(cursorBitmap==null)return false;
        float scale=Math.min(getWidth()/(float)sample[7],getHeight()/(float)sample[8]);
        float left=mousePointer?(getWidth()-sample[7]*scale)*.5f+(sample[5]-sample[3])*scale:x*getWidth()-sample[3]*scale;
        float top=mousePointer?(getHeight()-sample[8]*scale)*.5f+(sample[6]-sample[4])*scale:y*getHeight()-sample[4]*scale;
        paint.setStyle(Paint.Style.FILL);paint.setColor(Color.WHITE);
        canvas.drawBitmap(cursorBitmap,null,new android.graphics.RectF(left,top,left+sample[1]*scale,top+sample[2]*scale),paint);
        osPointer(mousePointer);return true;
    }
    private final CafController cafController=new CafController(new CafController.Owner(){
        public int context(){return GameInput.nativeTouchContext();}
        public long epoch(){return GameInput.nativeTouchLayoutEpoch();}
        public long size(){return GameInput.nativeTouchGameSize();}
        public int hit(float x,float y){return GameInput.nativeTouchHitKind(x,y);}
        public void move(float x,float y){GameInput.nativeMouseMove(x,y,false);}
        public void button(boolean down){GameInput.nativeMouseButton(0,down);}
        public void wheel(int delta){GameInput.nativeMouseWheel(delta);}
    });
    private static final class Pad {float x,y,rx,ry,lt,rt;boolean left,right,tilt,slow,leftTrigger,rightTrigger;int hx,hy;long scrolled;}
    GamepadLayer(Context context,TouchLayer touch){super(context);this.touch=touch;touch.hardwareCursor=this::mousePointer;setVisibility(GONE);setImportantForAccessibility(IMPORTANT_FOR_ACCESSIBILITY_NO);}
    static float normalize(float value,float flat){
        if(!Float.isFinite(value)||!Float.isFinite(flat))return 0;
        flat=Math.min(.95f,Math.max(.16f,flat));
        float magnitude=Math.min(1,Math.max(0,(Math.abs(value)-flat)/(1-flat)));
        return Math.copySign(magnitude*magnitude,value);
    }
    private float axis(MotionEvent event,int axis){
        InputDevice device=event.getDevice();InputDevice.MotionRange range=device==null?null:device.getMotionRange(axis,event.getSource());
        return normalize(event.getAxisValue(axis),range==null?0:range.getFlat());
    }
    private Pad pad(int id){Pad result=pads.get(id);if(result==null){result=new Pad();pads.put(id,result);}return result;}
    private void start(){if(!enabled)return;mousePointer=false;osPointer(false);setVisibility(VISIBLE);if(!ticking){ticking=true;lastTick=SystemClock.uptimeMillis();postDelayed(tick,16);}}
    void setEnabledInput(boolean value){enabled=value;if(!value)release();}
    void hidePointer(){mousePointer=false;osPointer(false);setVisibility(GONE);}
    void release(){cafController.cancel();endCamera(TouchLayer.CS_CANCEL);zoomRest=0;pads.clear();removeCallbacks(tick);ticking=false;hidePointer();}
    @Override public void onInputDeviceAdded(int id){}
    @Override public void onInputDeviceChanged(int id){onInputDeviceRemoved(id);}
    @Override public void onInputDeviceRemoved(int id){pads.remove(id);cafController.cancel();endCamera(TouchLayer.CS_CANCEL);if(pads.isEmpty())release();}
    boolean key(KeyEvent event){
        if(!enabled||(!event.isFromSource(InputDevice.SOURCE_GAMEPAD)&&!event.isFromSource(InputDevice.SOURCE_JOYSTICK)&&!event.isFromSource(InputDevice.SOURCE_DPAD)))return false;
        if(event.getAction()!=KeyEvent.ACTION_DOWN&&event.getAction()!=KeyEvent.ACTION_UP)return false;
        boolean down=event.getAction()==KeyEvent.ACTION_DOWN;if(down&&event.getRepeatCount()!=0&&(event.getKeyCode()<KeyEvent.KEYCODE_DPAD_UP||event.getKeyCode()>KeyEvent.KEYCODE_DPAD_RIGHT))return true;
        Pad p=pad(event.getDeviceId());start();
        switch(event.getKeyCode()){
        case KeyEvent.KEYCODE_BUTTON_A:if(down)touch.controllerClick(x,y,false);break;
        case KeyEvent.KEYCODE_BUTTON_X:if(down)touch.controllerClick(x,y,true);break;
        case KeyEvent.KEYCODE_BUTTON_B:if(down)touch.back();break;
        case KeyEvent.KEYCODE_BUTTON_Y:if(down)touch.controllerKey(0x50);break;
        case KeyEvent.KEYCODE_BUTTON_START:if(down)GameInput.touchSettingsRequested();break;
        case KeyEvent.KEYCODE_BUTTON_SELECT:if(down)GameInput.touchNotice(GameInput.text(R.string.gamepad_help));break;
        case KeyEvent.KEYCODE_BUTTON_L1:case KeyEvent.KEYCODE_BUTTON_R1:
            if(down&&touch.canUseObjectPreview())touch.controllerRotate(event.getKeyCode()==KeyEvent.KEYCODE_BUTTON_L1?-1:1);
            else if(event.getKeyCode()==KeyEvent.KEYCODE_BUTTON_L1)p.left=down;else p.right=down;
            break;
        case KeyEvent.KEYCODE_BUTTON_L2:p.leftTrigger=down;break;
        case KeyEvent.KEYCODE_BUTTON_R2:p.rightTrigger=down;break;
        case KeyEvent.KEYCODE_BUTTON_THUMBR:p.tilt=down;break;
        case KeyEvent.KEYCODE_BUTTON_THUMBL:p.slow=down;break;
        case KeyEvent.KEYCODE_DPAD_UP:if(down)direction(p,0,-1);break;
        case KeyEvent.KEYCODE_DPAD_DOWN:if(down)direction(p,0,1);break;
        case KeyEvent.KEYCODE_DPAD_LEFT:if(down)direction(p,-1,0);break;
        case KeyEvent.KEYCODE_DPAD_RIGHT:if(down)direction(p,1,0);break;
        default:return false;
        }
        return true;
    }
    private void direction(Pad p,int dx,int dy){
        int kind=GameInput.nativeTouchHitKind(x,y);
        if((kind&(32|64))!=0){scroll(p,-(dx+dy));return;}
        endCamera(TouchLayer.CS_UP);
        x=bound(x+.025f*dx);y=bound(y+.025f*dy);
        GameInput.nativeMouseMove(x,y,false);invalidate();
    }
    private static float bound(float v){return Math.max(.002f,Math.min(.998f,v));}
    private void endCamera(int phase){
        if(cameraDrag!=0)GameInput.nativeCsDragSample(cameraDrag,phase,0,0,0,0);
        cameraButton=cameraDrag=0;
    }
    private void csCamera(float dx,float dy,float yaw,float pitch,float zoom){
        int button=dx!=0||dy!=0?2:yaw!=0||pitch!=0?4:0;
        if(button!=cameraButton)endCamera(TouchLayer.CS_UP);
        if(button==0){
            zoomRest=Math.max(-8,Math.min(8,zoomRest+zoom*7));
            int steps=(int)zoomRest;
            if(steps!=0&&(GameInput.nativeTouchHitKind(x,y)&3)==2
                    &&GameInput.nativeCsPoint(x,y,steps,GameInput.nativeTouchLayoutEpoch(),GameInput.nativeTouchToolToken()))zoomRest-=steps;
            if(zoom==0)zoomRest=0;
            return;
        }
        if(cameraDrag==0){
            if((GameInput.nativeTouchHitKind(x,y)&3)!=2)return;
            cameraDrag=GameInput.nativeCsDragBegin(button,x,y,GameInput.nativeTouchLayoutEpoch());
            if(cameraDrag==0)return;
            cameraButton=button;dragX=x;dragY=y;
        }
        if(button==2){
            dragX+=dx;dragY+=dy;
            GameInput.nativeCsDragSample(cameraDrag,TouchLayer.CS_MOVE,bound(dragX),bound(dragY),0,0);
            if(bound(dragX)!=dragX||bound(dragY)!=dragY)endCamera(TouchLayer.CS_UP);
        }else GameInput.nativeCsDragSample(cameraDrag,TouchLayer.CS_MOVE,x,y,yaw,pitch);
    }
    private void scroll(Pad p,int amount){long now=SystemClock.uptimeMillis();if(now-p.scrolled<150)return;p.scrolled=now;touch.controllerScroll(x,y,amount);}
    boolean motion(MotionEvent event){
        if(!enabled||!event.isFromSource(InputDevice.SOURCE_JOYSTICK))return false;
        if(event.getActionMasked()==MotionEvent.ACTION_CANCEL){onInputDeviceRemoved(event.getDeviceId());return true;}
        if(event.getActionMasked()!=MotionEvent.ACTION_MOVE)return false;
        Pad p=pad(event.getDeviceId());p.x=axis(event,MotionEvent.AXIS_X);p.y=axis(event,MotionEvent.AXIS_Y);
        InputDevice device=event.getDevice();boolean z=device!=null&&device.getMotionRange(MotionEvent.AXIS_Z,event.getSource())!=null;
        p.rx=axis(event,z?MotionEvent.AXIS_Z:MotionEvent.AXIS_RX);p.ry=axis(event,z?MotionEvent.AXIS_RZ:MotionEvent.AXIS_RY);
        p.lt=Math.max(0,Math.max(axis(event,MotionEvent.AXIS_LTRIGGER),axis(event,MotionEvent.AXIS_BRAKE)));
        p.rt=Math.max(0,Math.max(axis(event,MotionEvent.AXIS_RTRIGGER),axis(event,MotionEvent.AXIS_GAS)));
        int hx=(int)Math.signum(event.getAxisValue(MotionEvent.AXIS_HAT_X)),hy=(int)Math.signum(event.getAxisValue(MotionEvent.AXIS_HAT_Y));
        if(hx!=p.hx&&hx!=0)direction(p,hx,0);if(hy!=p.hy&&hy!=0)direction(p,0,hy);p.hx=hx;p.hy=hy;
        start();return true;
    }
    private final Runnable tick=new Runnable(){public void run(){
        if(!enabled){release();return;}long now=SystemClock.uptimeMillis();float dt=Math.min(.05f,Math.max(0,(now-lastTick)/1000f));lastTick=now;
        boolean moving=false,pointerMoved=false;boolean caf=(GameInput.nativeTouchContext()&TouchLayer.CAS)!=0;
        float dx=0,dy=0,yaw=0,pitch=0,wheel=0;
        for(Pad p:pads.values()){
            float speed=p.slow?.12f:.55f;
            x=Math.max(.002f,Math.min(.998f,x+p.x*speed*dt));y=Math.max(.002f,Math.min(.998f,y+p.y*speed*dt));
            float turn=((p.right?1:0)-(p.left?1:0))*.9f*dt,zoom=(Math.max(p.rt,p.rightTrigger?1:0)-Math.max(p.lt,p.leftTrigger?1:0))*1.2f*dt;
            if(caf||touch.castaway){
                if(p.tilt)pitch+=p.ry*dt;
                else{dx-=p.rx*.45f*dt;dy-=p.ry*.45f*dt;}
                yaw+=turn;wheel+=zoom;
            }else if(p.rx!=0||p.ry!=0||turn!=0||zoom!=0)GameInput.nativeTouchCamera(p.tilt?0:-p.rx*.45f*dt,p.tilt?0:-p.ry*.45f*dt,turn,zoom,p.tilt?p.ry*dt:0);
            pointerMoved|=p.x!=0||p.y!=0;
            moving|=p.x!=0||p.y!=0||p.rx!=0||p.ry!=0||p.left||p.right||p.lt!=0||p.rt!=0||p.leftTrigger||p.rightTrigger;
        }
        if(caf){
            endCamera(TouchLayer.CS_CANCEL);cafController.step(dx+yaw*.3f,wheel,x,y);
        }else if(touch.castaway){
            cafController.cancel();csCamera(dx,dy,yaw,pitch,wheel);
            if(pointerMoved&&cameraDrag==0&&wheel==0)GameInput.nativeMouseMove(x,y,false);
        }else{cafController.cancel();if(moving)GameInput.nativeMouseWarp(x,y);}
        invalidate();ticking=moving;if(moving)postDelayed(this,16);
    }};
    @Override protected void onDraw(Canvas canvas){
        // Refresh ANI frames while the hardware pointer is visible; no finger cost.
        postInvalidateDelayed(16);
        if(drawOriginalCursor(canvas)||mousePointer)return;
        float xx=x*getWidth(),yy=y*getHeight(),radius=9*getResources().getDisplayMetrics().density;
        paint.setStyle(Paint.Style.STROKE);paint.setStrokeWidth(5);paint.setColor(Color.BLACK);canvas.drawCircle(xx,yy,radius,paint);
        paint.setStrokeWidth(2);paint.setColor(Color.WHITE);canvas.drawCircle(xx,yy,radius,paint);
        canvas.drawLine(xx-radius*.5f,yy,xx+radius*.5f,yy,paint);canvas.drawLine(xx,yy-radius*.5f,xx,yy+radius*.5f,paint);
    }
}
