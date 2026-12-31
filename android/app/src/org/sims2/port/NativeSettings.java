package org.sims2.port;

import android.content.Context;

/** Called synchronously on the native owner thread; no UI or guest calls under the file lock. */
public final class NativeSettings {
    private static volatile Context context;
    private NativeSettings() {}
    static void initialize(Context value) { context=value; }
    public static int[] readProfile(String packet) {
        return org.sims2.port.launcher.NativeChoices.readProfile(context,packet);
    }
    public static double extenderValue(String key,double fallback) {
        return org.sims2.port.launcher.NativeChoices.extenderValue(context,key,fallback);
    }
    public static int commit(String key,int value,int mode) {
        if(mode==3){
            int result=org.sims2.port.launcher.NativeChoices.batch(context,key,value!=0);
            if(result<0&&context!=null)new android.os.Handler(android.os.Looper.getMainLooper()).post(()->
                android.widget.Toast.makeText(context,R.string.settings_save_failed,android.widget.Toast.LENGTH_LONG).show());
            return result;
        }
        if(mode==2)return org.sims2.port.launcher.NativeChoices.read(context,key);
        if(mode!=0&&mode!=1)return -1;
        return org.sims2.port.launcher.NativeChoices.commit(context,key,value,mode==1);
    }
}
