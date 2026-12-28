package org.sims2.port;

import android.content.Context;
import android.view.Gravity;
import android.widget.Button;
import android.widget.FrameLayout;

/** The Buy and Build tools around the middle of the screen. GameActivity and StoriesControls own it, its scope and the
 *  action (an index of ACTIONS); a tool that the game does not have is left out. */
final class ToolWheel {
    static final int SLEDGEHAMMER=3,ANGLE_45=5;
    private static final int[][] ACTIONS={{R.string.tool_hand,R.drawable.tool_hand},{R.string.tool_eyedropper,R.drawable.tool_eyedropper},
        {R.string.tool_design,R.drawable.tool_design},{R.string.tool_sledgehammer,R.drawable.tool_sledgehammer},
        {R.string.tool_day_night,R.drawable.tool_day_night},{R.string.tool_45_degree,R.drawable.tool_45_degree},
        {R.string.tool_top_down,R.drawable.tool_top_down},{R.string.tool_undo,R.drawable.tool_undo},{R.string.tool_redo,R.drawable.tool_redo}};
    private ToolWheel(){}
    static FrameLayout create(Context context,int height,java.util.function.IntPredicate offered,
            java.util.function.BiFunction<String,String,Button> style,java.util.function.IntConsumer choose,Runnable cancel){
        FrameLayout wheel=new FrameLayout(context);wheel.setBackgroundColor(0x9907172E);
        wheel.setOnClickListener(v->cancel.run());
        float density=context.getResources().getDisplayMetrics().density,radius=Math.min(height*.36f,180*density);
        int count=0,place=0;for(int action=0;action<ACTIONS.length;action++)if(offered.test(action))count++;
        for(int action=0;action<ACTIONS.length;action++){
            if(!offered.test(action))continue;
            final int selected=action;String name=GameInput.text(ACTIONS[action][0]);
            Button button=style.apply(name,name);button.setTextSize(13);
            button.setPadding(Math.round(4*density),0,Math.round(4*density),0);
            button.setContentDescription(name);
            button.setCompoundDrawablesWithIntrinsicBounds(0,ACTIONS[action][1],0,0);
            FrameLayout.LayoutParams layout=new FrameLayout.LayoutParams(Math.round(Math.min(100*density,radius*.60f)),Math.round(72*density),Gravity.CENTER);
            button.setTranslationX((float)Math.sin(place*2*Math.PI/count)*radius);
            button.setTranslationY(-(float)Math.cos(place*2*Math.PI/count)*radius);
            place++;wheel.addView(button,layout);
            button.setOnClickListener(v->choose.accept(selected));
        }
        String title=GameInput.text(R.string.close);Button close=style.apply(title,"×");close.setContentDescription(title);
        wheel.addView(close,new FrameLayout.LayoutParams(Math.round(56*density),Math.round(56*density),Gravity.CENTER));
        close.setOnClickListener(v->cancel.run());
        return wheel;
    }
}
