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
        case "showXRayCursor": case "showWantHints": case "force12HrTime":
            return value==0||value==1?"native."+key:null;
        case "SoundMasterGroupVoxEnabled": case "SoundMasterGroupFXEnabled":
        case "SoundMasterGroupMusicEnabled": case "SoundMasterGroupAmbienceEnabled":
            return value==0||value==1?"native."+key:null;
        case "MusicVolume": case "VOXVolume": case "AmbienceVolume": case "FXVolume":
            return value>=0&&value<=100?"native."+key:null;
        case "videoCaptureAudioOn": return value==0||value==1?"native."+key:null;
        case "videoCaptureMaxRecordingSeconds": return value>=1&&value<=9999?"native."+key:null;
        case "SoundOutputMode": // 1 mono, 2 stereo, 3 4.0, 4 5.1. XML remains AnyString.
        case "videoCaptureQuality": return value>=1&&value<=4?"native."+key:null;
        case "snapshotPictureSize": case "snapshotPictureQuality": case "videoCaptureSize":
        case "graphics.SoundQuality":
        case "graphics.MaterialDetail": case "graphics.EffectsQuality":
        case "graphics.LightingQuality": case "graphics.Shadows":
            return value>=1&&value<=3?"native."+key:null;
        case "graphics.ObjectDetail": return value>=2&&value<=3?"native."+key:null;
        case "graphics.Reflection": case "graphics.ObjectHiding": return value==0||value==1?"native."+key:null;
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
    /** One original Apply or Restore Defaults. Validate the entire packet before
     * replacing choices. The result mask identifies held keys updated by reset. */
    public static int batch(Context context,String packet,boolean defaults) {
        if(context==null||packet==null)return -1;
        String[] fields=packet.split(",",-1);
        if(fields.length>30)return -1;
        int[] mask={0};
        java.io.File dir=State.folder(context);
        boolean saved=State.locked(dir,State.CHOICES,values->{
            boolean dirty=false;
            for(int i=0;i<fields.length;i++){
                int split=fields[i].indexOf('=');
                if(split<=0)throw new java.io.IOException("Invalid option");
                String key=fields[i].substring(0,split),name;
                int value;
                try {value=Integer.parseInt(fields[i].substring(split+1));}
                catch(NumberFormatException e){throw new java.io.IOException(e);}
                name=storage(key,value);
                if(name==null)throw new java.io.IOException("Invalid option value");
                String prior=values.getProperty(name);
                if(defaults){
                    if(prior==null)continue;
                    try {if(!name.equals(storage(key,Integer.parseInt(prior))))continue;}
                    catch(NumberFormatException ignored){continue;}
                }
                mask[0]|=1<<i;
                String next=Integer.toString(value);
                if(!next.equals(prior)){values.setProperty(name,next);dirty=true;}
            }
            if(dirty)State.write(dir,State.CHOICES,values);
        });
        return saved?mask[0]:-1;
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
    /** These mod choices have a Legacy consumer only; no Stories native property is invented. */
    public static double extenderValue(Context context,String key,double fallback) {
        if(context==null)return fallback;
        boolean sensitivity=key.equals("camera.x")||key.equals("camera.y");
        boolean quality=key.equals("shadow_quality")||key.equals("imposter_quality");
        boolean bool=key.equals("camera.enabled")||key.equals("ocean_reflections");
        if(!sensitivity&&!quality&&!bool)return fallback;
        try {double value=Double.parseDouble(State.get(context,State.CHOICES,"mod.ts2extender."+key,""));
            return Double.isFinite(value)&&value>=(sensitivity?-16:0)&&value<=(sensitivity?16:quality?3:1)
                &&(sensitivity||value==Math.rint(value))?value:fallback;
        }catch(NumberFormatException ignored){return fallback;}
    }
    public static int[] readProfile(Context context,String packet) {
        if(context==null)return null;
        java.util.Properties choices=State.read(context,State.CHOICES);
        String[] keys=packet.split(",");
        int[] values=new int[keys.length];
        for(int i=0;i<keys.length;i++)values[i]=read(choices,keys[i]);
        return values;
    }
    public static int read(Context context,String key) {
        return context==null?-1:read(State.read(context,State.CHOICES),key);
    }
    private static int read(java.util.Properties choices,String key) {
        int probe="s2UIScale".equals(key)?100:"s2RenderScale".equals(key)?25:0;
        if(key.startsWith("graphics.")&&!key.equals("graphics.Reflection")&&!key.equals("graphics.ObjectHiding"))
            probe=key.equals("graphics.ObjectDetail")?2:1;
        if(probe==0&&storage(key,0)==null)probe=1;
        String name=storage(key,probe);if(name==null)return -1;
        try {int value=Integer.parseInt(choices.getProperty(name,""));
            return name.equals(storage(key,value))?value:-1;
        }catch(NumberFormatException ignored){return -1;}
    }
}
