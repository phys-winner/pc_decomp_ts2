package org.sims2.port;

import android.view.InputDevice;
import android.view.KeyEvent;
import android.view.MotionEvent;
import java.util.HashMap;

import static android.view.KeyEvent.*;

/** Physical input on the game surface. Android controls above the surface own their events. */
final class DesktopInput {
    private final TouchLayer touch;
    private final StylusInput stylus;
    private final HashMap<Long,Integer> keys=new HashMap<>();
    private boolean penGesture, implicitLeft;
    private int buttons;
    private long clickEpoch,clickTool;
    private float clickX,clickY;
    private boolean worldTap;
    private float wheelRest;

    DesktopInput(TouchLayer touch,StylusInput stylus){
        this.touch=touch;
        this.stylus=stylus;
        touch.cancelStylus=()->{stylus.cancel();release();};
        touch.setOnHoverListener((view,e)->{
            if(touch.hardwareCursor!=null&&!mouse(e))touch.hardwareCursor.accept(false);
            return rawTouchpad(e)||(mouse(e)?pointer(e):stylus.onHover(view,e));
        });
        touch.setOnGenericMotionListener((view,e)->rawTouchpad(e)||mouse(e)&&pointer(e));
        touch.setOnTouchListener((view,e)->{
            if(touch.hardwareCursor!=null&&!mouse(e))touch.hardwareCursor.accept(false);
            if(rawTouchpad(e))return true;
            if(mouse(e))return pointer(e);
            int action=e.getActionMasked();
            if(action==MotionEvent.ACTION_DOWN){
                penGesture=false;
                // The CS finger path already owns validated taps and RMB pan.
                int tool=e.getToolType(0);
                boolean pen=e.isFromSource(InputDevice.SOURCE_STYLUS)||tool==MotionEvent.TOOL_TYPE_STYLUS||tool==MotionEvent.TOOL_TYPE_ERASER;
                if(touch.castaway&&touch.acceptsStylus()&&pen
                        &&e.getButtonState()==0&&touch.getWidth()>0&&touch.getHeight()>0){
                    float x=e.getX()/touch.getWidth(),y=e.getY()/touch.getHeight();
                    penGesture=(GameInput.nativeTouchHitKind(x,y)&3)==2;
                    if(penGesture)stylus.cancel();
                }
            }
            if(!penGesture)return stylus.onTouch(view,e);
            if(action==MotionEvent.ACTION_UP||action==MotionEvent.ACTION_CANCEL)penGesture=false;
            return false; // View dispatch continues to TouchLayer.onTouchEvent.
        });
    }
    // A controller's raw pad uses its own coordinate range, not view pixels. Android also
    // emits translated SOURCE_MOUSE events for it; only those may own the game cursor.
    private static boolean rawTouchpad(MotionEvent e){
        return e.isFromSource(InputDevice.SOURCE_TOUCHPAD)&&!mouse(e);
    }
    private static boolean mouse(MotionEvent e){
        return (e.isFromSource(InputDevice.SOURCE_MOUSE)||e.isFromSource(InputDevice.SOURCE_MOUSE_RELATIVE))
                &&!e.isFromSource(InputDevice.SOURCE_STYLUS);
    }
    /** Buttons that release() let go while the hand still holds them: they press again only after they have been up. */
    private int spent;
    private void updateButtons(int state){
        spent&=state;state&=~spent;
        for(int i=0;i<3;i++){
            int bit=1<<i;
            if(((state^buttons)&bit)!=0)GameInput.nativeMouseButton(i,(state&bit)!=0);
        }
        buttons=state;
    }
    private boolean pointer(MotionEvent e){
        int action=e.getActionMasked();
        if(touch.hardwareCursor!=null)touch.hardwareCursor.accept(action!=MotionEvent.ACTION_HOVER_EXIT&&action!=MotionEvent.ACTION_CANCEL);
        if(action==MotionEvent.ACTION_CANCEL){worldTap=implicitLeft=false;updateButtons(0);return true;}
        if(action==MotionEvent.ACTION_HOVER_EXIT){
            // Some touchpads end a contact with hover-exit instead of an UP delivered
            // to this view. A zero mask is authoritative; a real held drag keeps it.
            if((e.getButtonState()&7)==0){worldTap=implicitLeft=false;updateButtons(0);}
            return true;
        }
        if(!touch.acceptsStylus()||touch.getWidth()==0||touch.getHeight()==0)return true;
        if(e.isFromSource(InputDevice.SOURCE_MOUSE_RELATIVE)){
            // Captured mouse X/Y are deltas. Treating them as absolute positions would
            // teleport the cursor to a screen edge and can leave camera drags active.
            float dx=e.getX(),dy=e.getY();
            if(!Float.isFinite(dx)||!Float.isFinite(dy)){worldTap=implicitLeft=false;updateButtons(0);return true;}
            if(touch.fingerOwnsCursor())touch.releaseFingerInput();
            stylus.cancel();worldTap=implicitLeft=false;
            if(action!=MotionEvent.ACTION_SCROLL)GameInput.nativeMouseMove(dx,dy,true);
            updateButtons(action==MotionEvent.ACTION_UP?0:e.getButtonState()&7);
            scroll(e);
            return true;
        }
        float x=e.getX()/touch.getWidth(),y=e.getY()/touch.getHeight();
        int state=e.getButtonState()&7;
        if(action==MotionEvent.ACTION_DOWN){
            if(touch.fingerOwnsCursor())touch.releaseFingerInput();
            stylus.cancel();
            implicitLeft=state==0; // adb input mouse tap can omit BUTTON_PRIMARY
            if(implicitLeft&&touch.castaway)clickTool=GameInput.nativeTouchToolToken();
            worldTap=implicitLeft&&touch.castaway&&(GameInput.nativeTouchHitKind(x,y)&3)==2;
            if(worldTap){
                clickEpoch=GameInput.nativeTouchLayoutEpoch();clickX=x;clickY=y;
                return true;
            }
        }
        // Some devices provide the actual button mask on a subsequent generic edge.
        if(implicitLeft&&state!=0){implicitLeft=false;worldTap=false;}
        if(worldTap){
            if(action==MotionEvent.ACTION_UP){
                worldTap=implicitLeft=false;
                GameInput.nativeCsPoint(clickX,clickY,0,clickEpoch,clickTool);
                return true;
            }
            if(action!=MotionEvent.ACTION_MOVE||(x==clickX&&y==clickY))return true;
            worldTap=false;
            GameInput.nativeMouseMove(clickX,clickY,false);updateButtons(1);
        }
        GameInput.nativeMouseMove(x,y,false);
        if(action==MotionEvent.ACTION_UP){state=0;implicitLeft=false;}
        if(implicitLeft)state|=1;
        updateButtons(state);
        scroll(e);
        return true;
    }
    private void scroll(MotionEvent e){
        if(e.getActionMasked()==MotionEvent.ACTION_SCROLL){
            float amount=e.getAxisValue(MotionEvent.AXIS_VSCROLL)*120;
            if(!Float.isFinite(amount))return;
            wheelRest+=amount;
            int units=(int)Math.max(-32767,Math.min(32767,wheelRest));
            if(units!=0){GameInput.nativeMouseWheel(units);wheelRest-=units;}
        }
    }
    void release(){
        for(int vk:new java.util.HashSet<>(keys.values()))GameInput.nativeKey(vk,false);
        keys.clear();worldTap=implicitLeft=false;wheelRest=0;int down=buttons|spent;updateButtons(0);spent=down;
    }
    boolean key(KeyEvent event){
        if(!touch.acceptsStylus()||!event.isFromSource(InputDevice.SOURCE_KEYBOARD)
                ||event.isFromSource(InputDevice.SOURCE_GAMEPAD)||event.isFromSource(InputDevice.SOURCE_JOYSTICK))return false;
        int code=event.getKeyCode(),vk=virtualKey(code);
        if(vk==0)return false;
        long id=((long)event.getDeviceId()<<32)|(code&0xffffffffL);
        if(event.getAction()==ACTION_UP){
            if(keys.remove(id)==null)return false;
            if(!keys.containsValue(vk))GameInput.nativeKey(vk,false);
        }else if(event.getAction()==ACTION_DOWN){
            keys.put(id,vk);GameInput.nativeKey(vk,true);
        }else return false;
        return true;
    }
    private static int virtualKey(int code){
        if(code>=KEYCODE_A&&code<=KEYCODE_Z)return 'A'+code-KEYCODE_A;
        if(code>=KEYCODE_0&&code<=KEYCODE_9)return '0'+code-KEYCODE_0;
        if(code>=KEYCODE_F1&&code<=KEYCODE_F12)return 0x70+code-KEYCODE_F1;
        switch(code){
        case KEYCODE_ESCAPE:return 27;
        case KEYCODE_SPACE:return 32;
        case KEYCODE_ENTER:case KEYCODE_NUMPAD_ENTER:return 13;
        case KEYCODE_TAB:return 9;
        case KEYCODE_DEL:return 8;
        case KEYCODE_FORWARD_DEL:return 0x2e;
        case KEYCODE_INSERT:return 0x2d;
        case KEYCODE_PAGE_UP:return 0x21;
        case KEYCODE_PAGE_DOWN:return 0x22;
        case KEYCODE_MOVE_HOME:return 0x24;
        case KEYCODE_MOVE_END:return 0x23;
        case KEYCODE_DPAD_LEFT:return 0x25;
        case KEYCODE_DPAD_UP:return 0x26;
        case KEYCODE_DPAD_RIGHT:return 0x27;
        case KEYCODE_DPAD_DOWN:return 0x28;
        case KEYCODE_SHIFT_LEFT:return 0xa0;
        case KEYCODE_SHIFT_RIGHT:return 0xa1;
        case KEYCODE_CTRL_LEFT:return 0xa2;
        case KEYCODE_CTRL_RIGHT:return 0xa3;
        case KEYCODE_ALT_LEFT:return 0xa4;
        case KEYCODE_ALT_RIGHT:return 0xa5;
        case KEYCODE_MINUS:return 0xbd;
        case KEYCODE_EQUALS:return 0xbb;
        case KEYCODE_PERIOD:return 0xbe;
        case KEYCODE_COMMA:return 0xbc;
        case KEYCODE_SLASH:return 0xbf;
        case KEYCODE_BACKSLASH:return 0xdc;
        case KEYCODE_LEFT_BRACKET:return 0xdb;
        case KEYCODE_RIGHT_BRACKET:return 0xdd;
        case KEYCODE_SEMICOLON:return 0xba;
        case KEYCODE_APOSTROPHE:return 0xde;
        case KEYCODE_GRAVE:return 0xc0;
        default:return 0;
        }
    }
}
