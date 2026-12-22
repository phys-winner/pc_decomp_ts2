package org.sims2.port;

import android.app.Activity;
import android.graphics.Color;
import android.graphics.Rect;
import android.graphics.drawable.GradientDrawable;
import android.view.Gravity;
import android.view.View;
import android.widget.Button;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.SeekBar;
import android.widget.TextView;

/** GameActivity.createObjectControls/refreshObjectControls for the NativeActivity editions: the selected
 *  object's buttons, the settings button of the original "..." panel and the touch area slider beside it.
 *  Same look, conditions and storage; only the owner differs. */
final class TouchHud {
    interface Owner{boolean allowed();boolean focused();void settings();}
    private final Activity activity;
    private final TouchLayer touch;
    private final Owner owner;
    private final float density;
    private final LinearLayout objects,areaText;
    private final TextView cost,areaHint;
    private final Button rotate,place,cancel,help;
    private final FrameLayout area;
    private final SeekBar radius;
    private int shownCost=Integer.MIN_VALUE;

    TouchHud(Activity activity,FrameLayout root,TouchLayer touch,Owner owner){
        this.activity=activity;this.touch=touch;this.owner=owner;density=activity.getResources().getDisplayMetrics().density;
        objects=new LinearLayout(activity);objects.setOrientation(LinearLayout.VERTICAL);objects.setVisibility(View.GONE);
        cost=new TextView(activity);cost.setTextColor(Color.WHITE);cost.setTextSize(16);cost.setGravity(Gravity.CENTER);objects.addView(cost);
        rotate=button(R.string.rotate,"↻");place=button(R.string.place,"✓");cancel=button(R.string.cancel,"×");
        GradientDrawable dark=background(density);dark.setColor(Color.rgb(35,60,112));
        rotate.setBackground(dark);rotate.setTextColor(Color.WHITE);rotate.setContentDescription(activity.getString(R.string.rotate));
        for(Button button:new Button[]{rotate,place,cancel}){
            LinearLayout.LayoutParams at=new LinearLayout.LayoutParams(px(52),px(48));at.leftMargin=at.rightMargin=px(4);objects.addView(button,at);
        }
        root.addView(objects,new FrameLayout.LayoutParams(-2,-2,Gravity.RIGHT|Gravity.CENTER_VERTICAL));
        rotate.setOnClickListener(v->{if(owner.allowed())touch.rotateObjectPreview();refresh();});
        place.setOnClickListener(v->{if(owner.allowed()){if(touch.townLotControlsVisible())touch.placeTownLot();else touch.placeObjectPreview();}refresh();});
        cancel.setOnClickListener(v->{if(owner.allowed()){if(touch.townLotControlsVisible())touch.cancelTownLot();else touch.cancelObjectPreview();}refresh();});
        help=button(R.string.interface_settings,"⚙");help.setContentDescription(activity.getString(R.string.interface_settings));help.setVisibility(View.GONE);
        int corner=Gravity.RIGHT|Gravity.TOP;
        root.addView(help,new FrameLayout.LayoutParams(px(52),px(48),corner));
        help.setOnClickListener(v->owner.settings());
        area=new FrameLayout(activity);area.setClipChildren(false);area.setBackground(background(density));area.setVisibility(View.GONE);
        areaText=new LinearLayout(activity);areaText.setOrientation(LinearLayout.VERTICAL);areaText.setGravity(Gravity.RIGHT);areaText.setVisibility(View.GONE);
        areaHint=text(R.string.target_area_hint);areaHint.setVisibility(View.GONE);
        radius=new SeekBar(activity);radius.setRotation(-90);radius.setLayoutDirection(View.LAYOUT_DIRECTION_LTR);
        radius.setMax(GamePreferences.MAX_TARGET_RADIUS-GamePreferences.MIN_TARGET_RADIUS);
        showRadius();
        radius.setOnSeekBarChangeListener(new SeekBar.OnSeekBarChangeListener(){
            public void onProgressChanged(SeekBar bar,int progress,boolean user){
                if(!user)return;int selected=progress+GamePreferences.MIN_TARGET_RADIUS;GamePreferences.targetRadius(selected);
                bar.setContentDescription(activity.getString(R.string.target_area_diameter,2*selected));
                areaHint.setVisibility(View.GONE);touch.showTargetArea(selected);
            }
            public void onStartTrackingTouch(SeekBar bar){areaHint.setVisibility(View.GONE);}
            public void onStopTrackingTouch(SeekBar bar){}
        });
        area.addView(radius,new FrameLayout.LayoutParams(px(144),px(52),Gravity.CENTER));
        root.addView(area,new FrameLayout.LayoutParams(px(52),px(144),corner));
        areaText.addView(text(R.string.target_area_label),new LinearLayout.LayoutParams(-2,-2));
        LinearLayout.LayoutParams hintAt=new LinearLayout.LayoutParams(px(248),-2);hintAt.topMargin=px(6);areaText.addView(areaHint,hintAt);
        root.addView(areaText,new FrameLayout.LayoutParams(-2,-2,corner));
        place(new Rect());
    }
    private void showRadius(){
        int saved=GamePreferences.targetRadius();radius.setProgress(saved-GamePreferences.MIN_TARGET_RADIUS);
        radius.setContentDescription(activity.getString(R.string.target_area_diameter,2*saved));
    }
    private int px(int dp){return Math.round(dp*density);}
    private Button button(int label,String icon){
        Button button=new Button(activity);button.setText(icon);button.setAllCaps(false);button.setTextSize(26);
        button.setContentDescription(activity.getString(R.string.selected_object,activity.getString(label)));
        button.setTextColor(Color.rgb(35,60,112));button.setMinWidth(0);button.setMinimumWidth(0);button.setMinHeight(0);button.setMinimumHeight(0);
        button.setPadding(px(12),0,px(12),0);button.setBackground(background(density));return button;
    }
    static GradientDrawable background(float density){
        GradientDrawable background=new GradientDrawable();background.setColor(Color.rgb(200,211,239));background.setCornerRadius(22*density);
        background.setStroke(Math.max(1,Math.round(density)),Color.rgb(101,126,169));return background;
    }
    private TextView text(int resource){
        TextView view=new TextView(activity);view.setText(activity.getString(resource));view.setTextSize(14);view.setTextColor(Color.rgb(35,60,112));
        view.setPadding(px(12),px(8),px(12),px(8));view.setBackground(background(density));return view;
    }
    private static void margins(View view,int left,int top,int right,int bottom){
        FrameLayout.LayoutParams at=(FrameLayout.LayoutParams)view.getLayoutParams();at.setMargins(left,top,right,bottom);view.setLayoutParams(at);
    }
    void place(Rect safe){
        int right=safe.right+px(8);
        margins(objects,safe.left,safe.top,right,safe.bottom);margins(help,safe.left,safe.top+px(8),right,safe.bottom);
        margins(area,0,safe.top+px(64),right,0);margins(areaText,0,safe.top+px(64),right+px(52)+px(8),0);
    }
    private static void show(View view,boolean visible){int next=visible?View.VISIBLE:View.GONE;if(view.getVisibility()!=next)view.setVisibility(next);}
    void refresh(){
        boolean allowed=owner.allowed();int mode=GameInput.nativeTouchContext();
        boolean object=allowed&&touch.objectControlsVisible(),lot=allowed&&touch.townLotControlsVisible();
        show(objects,object||lot);
        boolean options=allowed&&(mode&(TouchLayer.OPTIONS|TouchLayer.MODAL|TouchLayer.LOADING|TouchLayer.TEXT_FOCUS))==TouchLayer.OPTIONS;
        show(help,options);
        boolean target=options&&owner.focused()&&touch.optionsInLot(mode);
        if(target&&area.getVisibility()!=View.VISIBLE&&!GamePreferences.targetRadiusHintShown()){
            areaHint.setVisibility(View.VISIBLE);GamePreferences.markTargetRadiusHintShown();
        }
        if(target&&area.getVisibility()!=View.VISIBLE)showRadius(); // The settings window has a slider for the same value.
        show(area,target);show(areaText,target);if(!target)show(areaHint,false);
        if(allowed)touch.showTargetArea(target?GamePreferences.targetRadius():0); // The settings dialog previews the area itself.
        int price=object?GameInput.nativeTouchObjectCost():-1;
        if(price!=shownCost){shownCost=price;cost.setText(price>=0?"§ "+price:"");show(cost,price>=0);}
        boolean ready=object&&touch.canUseObjectPreview(),lotReady=lot&&touch.canPlaceTownLot();
        enable(rotate,ready||lot);enable(place,ready||lotReady);
        cancel.setEnabled(object&&touch.canCancelObject()||lot&&touch.canCancelTownLot());
    }
    private static void enable(Button button,boolean on){button.setEnabled(on);button.setAlpha(on?1:.45f);}
}
