package org.sims2.port;

import android.content.Context;
import android.widget.CheckBox;
import android.widget.LinearLayout;
import android.widget.SeekBar;
import android.widget.TextView;

/** Same controls, location and global storage in every edition's port dialog. */
final class TouchControlSettings {
    private static void camera(Context context,LinearLayout content,TouchLayer touch,int title,int low,int high,
            java.util.function.IntSupplier value,java.util.function.IntPredicate save){
        TextView label=new TextView(context);label.setTextColor(android.graphics.Color.BLACK);label.setText(GameInput.text(title,value.getAsInt()));content.addView(label);
        SeekBar slider=new SeekBar(context);slider.setMax(high-low);slider.setProgress(value.getAsInt()-low);content.addView(slider);
        slider.setOnSeekBarChangeListener(new SeekBar.OnSeekBarChangeListener(){
            public void onProgressChanged(SeekBar bar,int progress,boolean user){
                if(!user)return;touch.releaseAll();save.test(progress+low);int saved=value.getAsInt();
                if(saved!=progress+low)bar.setProgress(saved-low);label.setText(GameInput.text(title,saved));
            }
            public void onStartTrackingTouch(SeekBar bar){touch.releaseAll();}
            public void onStopTrackingTouch(SeekBar bar){}
        });
    }
    private static void option(Context context,LinearLayout content,TouchLayer touch,int title,java.util.function.BooleanSupplier value,
            java.util.function.Function<Boolean,Boolean> change,Runnable refresh){
        CheckBox box=new CheckBox(context);box.setText(GameInput.text(title));box.setTextColor(android.graphics.Color.BLACK);box.setChecked(value.getAsBoolean());content.addView(box);
        box.setOnClickListener(v->{touch.releaseAll();change.apply(box.isChecked());box.setChecked(value.getAsBoolean());refresh.run();});
    }
    static void append(Context context,LinearLayout content,TouchLayer touch,Runnable refresh){
        option(context,content,touch,R.string.ui_swipe_controls,GamePreferences::uiSwipeControls,GamePreferences::uiSwipeControls,refresh);
        if(!touch.castaway){ // Castaway, Pet and Life Stories cannot raise objects.
            option(context,content,touch,R.string.object_height_buttons,GamePreferences::objectHeightButtons,GamePreferences::objectHeightButtons,refresh);
            TextView height=new TextView(context);height.setTextColor(android.graphics.Color.BLACK);height.setText(GameInput.text(R.string.object_height_buttons_summary));content.addView(height);
        }
        if(!touch.castaway||!(touch.getContext() instanceof GameActivity)) // Castaway has no tools menu.
            option(context,content,touch,R.string.show_game_tools,GamePreferences::showGameTools,GamePreferences::showGameTools,refresh);
        option(context,content,touch,R.string.verbose_logging,GamePreferences::verboseLogging,GamePreferences::verboseLogging,refresh);
        option(context,content,touch,R.string.single_core,GamePreferences::singleCore,GamePreferences::singleCore,refresh);
        TextView label=new TextView(context);label.setTextColor(android.graphics.Color.BLACK);label.setText(GameInput.text(R.string.target_area_diameter,GamePreferences.targetRadius()*2));content.addView(label);
        SeekBar radius=new SeekBar(context);radius.setMax(GamePreferences.MAX_TARGET_RADIUS-GamePreferences.MIN_TARGET_RADIUS);
        radius.setProgress(GamePreferences.targetRadius()-GamePreferences.MIN_TARGET_RADIUS);content.addView(radius);
        radius.setOnSeekBarChangeListener(new SeekBar.OnSeekBarChangeListener(){
            public void onProgressChanged(SeekBar bar,int progress,boolean user){
                if(!user)return;int value=progress+GamePreferences.MIN_TARGET_RADIUS;
                GamePreferences.targetRadius(value);int saved=GamePreferences.targetRadius();
                if(saved!=value)bar.setProgress(saved-GamePreferences.MIN_TARGET_RADIUS);
                label.setText(GameInput.text(R.string.target_area_diameter,saved*2));touch.showTargetArea(saved);
            }
            public void onStartTrackingTouch(SeekBar bar){}
            public void onStopTrackingTouch(SeekBar bar){touch.showTargetArea(0);}
        });
        camera(context,content,touch,R.string.camera_sensitivity,25,200,GamePreferences::cameraSensitivity,GamePreferences::cameraSensitivity);
        camera(context,content,touch,R.string.camera_inertia,0,90,GamePreferences::cameraInertia,GamePreferences::cameraInertia);
        TextView motion=new TextView(context);motion.setTextColor(android.graphics.Color.BLACK);motion.setText(GameInput.text(R.string.camera_inertia_summary));content.addView(motion);
    }
}
