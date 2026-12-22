package org.sims2.port.launcher;

import android.content.Context;
import android.os.Environment;
import java.io.File;
import java.io.IOException;

/** Only explicit generic tastes migrate; all mod-specific INI fields retain their owner. */
public final class OriginalTasteCompat {
    private OriginalTasteCompat() {}
    private static boolean save(Context context,String text,boolean migrate) {
        String console=LegacyIntro.booleanChoice(text,"General","Console",null);
        String cpu=LegacyIntro.booleanChoice(text,"Advanced","SingleCore",null);
        if(console==null&&cpu==null)return true;
        return State.update(context,State.CHOICES,values->{
            if(console!=null&&(!migrate||!values.containsKey("option.verbose_logging")))values.setProperty("option.verbose_logging",console);
            if(cpu!=null&&(!migrate||!values.containsKey("option.single_core")))values.setProperty("option.single_core",cpu);
        });
    }
    public static boolean migrate(Context context) {
        try {
            String text=LegacyIntro.contents(new File(Environment.getExternalStorageDirectory(),"Sims2/userdata"));
            return text==null||save(context,text,true);
        }catch(IOException failure){Work.warn("original shared tastes: "+failure,failure);return false;}
    }
    public static boolean userEdit(Context context,String text){return save(context,text,false);}
}
