package org.sims2.port;

import android.content.Context;

/** Called synchronously on the native owner thread; no UI or guest calls under the file lock. */
public final class NativeSettings {
    private static volatile Context context;
    private NativeSettings() {}
    static void initialize(Context value) { context=value; }
    public static int commit(String key,int value,int mode) {
        if(mode==2)return org.sims2.port.launcher.NativeChoices.read(context,key);
        if(mode!=0&&mode!=1)return -1;
        return org.sims2.port.launcher.NativeChoices.commit(context,key,value,mode==1);
    }
}
