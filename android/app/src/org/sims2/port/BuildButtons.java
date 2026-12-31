package org.sims2.port;

import android.content.Context;
import android.graphics.Color;
import android.graphics.drawable.GradientDrawable;
import android.view.View;
import android.widget.Button;
import android.widget.LinearLayout;

/**
 * The original's Ctrl and Shift for the build tools as two latched buttons, shared by both game activities. A player with
 * a phone does not know what the keys do, so each button is named by its effect on the active tool: Ctrl removes, Shift
 * covers the whole room with floor or wallpaper, draws walls as a rectangle, puts a deck on the upper level and turns the
 * terrain brush round. Both together clear the floor or wallpaper of the whole room. A key that does nothing with the
 * active tool has no button.
 *
 * With the Hand of the town's decorations the same Remove button is latched in this class's name only, no key is held:
 * TouchLayer removes what is tapped. With a picked-up decoration in the hand it removes that one.
 */
final class BuildButtons extends LinearLayout {
    private static final int CTRL=0x11,SHIFT=0x10;
    /** S2_BUILD_* in android/host/stories_tools.h. */
    private static final int FLOOR=1,WALLPAPER=2,WALL=3,DECK=4,SCULPT=5,PLAIN=6;
    private static boolean ctrlDown,shiftDown;
    private final Button remove,area;
    private final java.util.function.BooleanSupplier usable;
    private final Runnable decoration;
    private int mode=-1,tool=-1;
    private boolean town;

    BuildButtons(Context context,java.util.function.BooleanSupplier usable){this(context,usable,null);}
    /** decoration: the Remove button was pressed in the town. */
    BuildButtons(Context context,java.util.function.BooleanSupplier usable,Runnable decoration){
        super(context);this.usable=usable;this.decoration=decoration;
        remove=button(CTRL);area=button(SHIFT);
        ((LayoutParams)area.getLayoutParams()).leftMargin=dp(8);
        setVisibility(GONE);
    }
    /** The player has latched a key: a press then belongs to the original tool alone (TouchLayer). */
    static boolean latched(){return ctrlDown||shiftDown;}
    /** The games' own shortcuts do not work with Ctrl or Shift held. Back and every key that the port sends for a gesture
     *  let the buttons go first; refresh() repaints them. */
    static void unlatch(){
        if(ctrlDown)GameInput.nativeKey(CTRL,false);
        if(shiftDown)GameInput.nativeKey(SHIFT,false);
        ctrlDown=shiftDown=false;
    }
    /** The town: visible with the decorations' idle Hand and with a picked-up decoration; armed = a tap removes. */
    void refreshDecoration(boolean armed){
        release();tool=mode=-1;town=true; // Build mode names both buttons anew
        remove.setText(GameInput.text(R.string.build_remove));remove.setVisibility(VISIBLE);area.setVisibility(GONE);
        paint(remove,armed);setVisibility(VISIBLE);
        // Below the game's own bar with the neighborhoods, which is half as high as the Lot Information button is wide.
        setTranslationX(0);setTranslationY(Math.max(0,((GameInput.nativeBuildToolMode()>>>8)&0x1FF)*.5f*gameScale()+dp(4)-getTop()));
    }
    /** Every control tick: build = Build mode with nothing of the port's own open. */
    void refresh(boolean build){
        town=false;setTranslationY(0);
        setVisibility(build?VISIBLE:GONE);
        if(!build){release();tool=-1;return;}
        int state=GameInput.nativeBuildToolMode(),next=state&0xFF,identity=state>>>17;
        // This identity survives the original manager's temporary mouse capture (touch token 0).
        if(identity!=tool||next!=mode)release();
        tool=identity;paint(remove,ctrlDown);paint(area,shiftDown);
        // To the right of the game's own Lot Information button.
        setTranslationX(Math.max(0,((state>>>8)&0x1FF)*gameScale()+dp(4)-getLeft()));
        if(next==mode)return;
        mode=next;
        boolean removes=mode!=SCULPT&&mode!=PLAIN;
        if(!removes)latch(CTRL,false);
        latch(SHIFT,false); // the key means something else with the next tool
        remove.setText(GameInput.text(R.string.build_remove));remove.setVisibility(removes?VISIBLE:GONE);
        int label=mode==FLOOR||mode==WALLPAPER?R.string.build_whole_room:mode==WALL?R.string.build_rectangle:
                mode==DECK?R.string.build_upper_level:mode==SCULPT?R.string.build_opposite:0;
        if(label!=0)area.setText(GameInput.text(label));
        area.setVisibility(label!=0?VISIBLE:GONE);
    }
    private float gameScale(){return ((View)getParent()).getWidth()/(float)Math.max(1,(int)GameInput.nativeTouchGameSize());}
    void release(){latch(CTRL,false);latch(SHIFT,false);}
    private void latch(int key,boolean down){
        if((key==CTRL?ctrlDown:shiftDown)!=down){
            if(key==CTRL)ctrlDown=down;else shiftDown=down;
            GameInput.nativeKey(key,down);
        }
        paint(key==CTRL?remove:area,down);
    }
    private Button button(int key){
        Button button=new Button(getContext());
        button.setAllCaps(false);button.setTextSize(16);button.setSingleLine(true);
        button.setMinWidth(0);button.setMinimumWidth(0);button.setMinHeight(0);button.setMinimumHeight(0);
        button.setPadding(dp(14),0,dp(14),0);button.setStateListAnimator(null);
        paint(button,false);
        button.setOnClickListener(v->{if(!usable.getAsBoolean())return;if(town)decoration.run();else latch(key,!(key==CTRL?ctrlDown:shiftDown));});
        addView(button,new LayoutParams(LayoutParams.WRAP_CONTENT,dp(48)));
        return button;
    }
    private void paint(Button button,boolean down){
        if(button.getBackground() instanceof GradientDrawable&&button.isSelected()==down)return;
        GradientDrawable background=new GradientDrawable();
        background.setColor(down?Color.rgb(35,60,112):Color.rgb(200,211,239));background.setCornerRadius(dp(22));
        background.setStroke(Math.max(1,dp(1)),Color.rgb(101,126,169));
        button.setBackground(background);button.setTextColor(down?Color.WHITE:Color.rgb(35,60,112));button.setSelected(down);
    }
    private int dp(int value){return Math.round(value*getResources().getDisplayMetrics().density);}
}
