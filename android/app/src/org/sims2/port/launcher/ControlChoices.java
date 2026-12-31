package org.sims2.port.launcher;

import android.content.Context;
import android.content.SharedPreferences;

/** Controls share the launcher's fresh, locked, atomic global choice store. */
public final class ControlChoices {
    private ControlChoices() {}
    public static void migrate(Context context,SharedPreferences old) {
        java.io.File dir=State.folder(context);
        State.locked(dir,State.CHOICES,values->{
            boolean imported=false;
            try {imported=OriginalTasteCompat.importLoose(dir,values);}
            catch(java.io.IOException|SecurityException failure){Work.warn("INI import",failure);}
            if("1".equals(values.getProperty("controls.global.v1"))){
                if(imported)State.write(dir,State.CHOICES,values);
                return;
            }
            String[] booleans={"ui_swipe_controls","object_height_buttons","show_game_tools"};
            for(String key:booleans)if(values.getProperty("control."+key)==null)
                values.setProperty("control."+key,old.getBoolean(key,!"show_game_tools".equals(key))?"1":"0");
            if(values.getProperty("control.world_target_radius")==null)
                values.setProperty("control.world_target_radius",Integer.toString(Math.max(4,Math.min(48,old.getInt("world_target_radius",16)))));
            values.setProperty("controls.global.v1","1");
            State.write(dir,State.CHOICES,values);
        });
    }
    public static String get(Context context,String key,String fallback) {
        return State.get(context,State.CHOICES,"control."+key,fallback);
    }
    public static boolean put(Context context,String key,String value) {
        boolean saved=State.put(context,State.CHOICES,"control."+key,value);
        if(!saved)android.widget.Toast.makeText(context,context.getString(org.sims2.port.R.string.settings_save_failed),android.widget.Toast.LENGTH_LONG).show();
        return saved;
    }
    public static boolean policy(Context context,String key,boolean on) {
        boolean saved=NativeChoices.commit(context,key,on?1:0,false)>=0;
        if(!saved)android.widget.Toast.makeText(context,context.getString(org.sims2.port.R.string.settings_save_failed),android.widget.Toast.LENGTH_LONG).show();
        return saved;
    }
    /** Acknowledgements use the same cross-process lock; failed commits remain retryable. */
    public static boolean hint(Context context,SharedPreferences old,String key,boolean take) {
        if(!take)return "1".equals(State.get(context,State.CHOICES,"receipt."+key,null))||old.getBoolean(key,false);
        boolean[] first={false};
        boolean saved=State.update(context,State.CHOICES,values->{
            String name="receipt."+key;
            boolean seen="1".equals(values.getProperty(name))||old.getBoolean(key,false);
            first[0]=!seen;
            if(seen||take)values.setProperty(name,"1");
        });
        return saved&&first[0];
    }
}
