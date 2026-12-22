package org.sims2.port.launcher;

import android.content.Context;

/** Native user edits and explicit old values join the existing choices transaction. */
public final class NativeChoices {
    private NativeChoices() {}
    private static String storage(String key,int value) {
        switch(key) {
        case "s2FrameRateLimit": return value==0||value>=5&&value<=240?"option.frame_rate_limit":null;
        case "s2RenderScale": return value>=25&&value<=200?"option.screen_resolution":null;
        case "s2RenderMSAA": return value==0||value==2||value==4?"option.render_msaa":null;
        case "s2UIScale": return value>=100&&value<=300?"control.requested_ui_scale":null;
        case "s2MinimalGraphics": return value==0||value==1?"option.minimal_graphics":null;
        case "verboseLogging": return value==0||value==1?"option.verbose_logging":null;
        case "singleCore": return value==0||value==1?"option.single_core":null;
        case "edgeScrolling": case "displayCustomObjectInfo": case "simInBackground":
        case "rotateCameraSims1Mode": case "clickableLotImposters": case "quickTips":
            return value==0||value==1?"native."+key:null;
        case "SoundMasterGroupVoxEnabled": case "SoundMasterGroupFXEnabled":
        case "SoundMasterGroupMusicEnabled": case "SoundMasterGroupAmbienceEnabled":
            return value==0||value==1?"native."+key:null;
        case "MusicVolume": case "VOXVolume": case "AmbienceVolume": case "FXVolume":
            return value>=0&&value<=100?"native."+key:null;
        case "neighborhoodPropFadeDistance": return value==0||value==25||value==50||value==100||value==500?"native."+key:null;
        default: return null;
        }
    }
    public static int commit(Context context,String key,int value,boolean migrate) {
        String name=storage(key,value);if(context==null||name==null)return -1;
        int[] result={-1};
        boolean saved=State.update(context,State.CHOICES,values->{
            if(!migrate||!values.containsKey(name))values.setProperty(name,Integer.toString(value));
            try { int current=Integer.parseInt(values.getProperty(name));
                if(name.equals(storage(key,current)))result[0]=current;
            } catch(NumberFormatException ignored) {}
        });
        return saved?result[0]:-1;
    }
    /** Offer receipt and an absent desired preset join one durable transaction. */
    public static boolean minimalOffer(Context context,boolean accept) {
        return context!=null&&State.update(context,State.CHOICES,values->{
            if(accept&&!values.containsKey("option.minimal_graphics"))values.setProperty("option.minimal_graphics","1");
            values.setProperty("receipt.minimal_graphics_offer","1");
        });
    }
    public static boolean minimalOfferAnswered(Context context) {
        if(context==null)return false;
        java.util.Properties values=State.read(context,State.CHOICES);
        return values.containsKey("option.minimal_graphics")||"1".equals(values.getProperty("receipt.minimal_graphics_offer"));
    }
    public static int read(Context context,String key) {
        int probe="s2UIScale".equals(key)?100:"s2RenderScale".equals(key)?25:0;
        String name=storage(key,probe);if(context==null||name==null)return -1;
        try {int value=Integer.parseInt(State.get(context,State.CHOICES,name,""));
            return name.equals(storage(key,value))?value:-1;
        }catch(NumberFormatException ignored){return -1;}
    }
}
