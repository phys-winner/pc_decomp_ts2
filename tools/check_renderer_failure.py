"""Exercise the port's shared launcher renderer records and localized failure dialog.

Uses production RendererFailure, dialog classification and Text enum on the JVM;
Android UI/storage dependencies are small stand-ins. No device required.
"""
from pathlib import Path
import subprocess
import tempfile

from build_game_apk import JAVA_HOME, ROOT


def block(source, marker):
    start = source.index(marker)
    opening = source.index('{', start)
    depth = 1
    at = opening + 1
    # These methods/enums contain no brace literals.
    while depth:
        depth += (source[at] == '{') - (source[at] == '}')
        at += 1
    return source[start:at]


CHECK = r'''
package port.launcher;
import android.content.Context;
import java.io.*;
import java.util.*;
class State {
 static File dir;
 static long getLong(Properties p,String k,long d){try{return Long.parseLong(p.getProperty(k));}catch(Exception e){return d;}}
 static File folder(android.content.Context c){return dir;}
 static String launch(String d){return d;}
 static Properties read(android.content.Context c,String d){return new Properties();}
 static void put(android.content.Context c,String a,String b,String v){}
}
class Spec {
 long rendererFailureWindowMs=30000;
 static class Distribution {String id="game";}
 static class Mode {String title="Vulkan";boolean vk;boolean vulkanKind(){return vk;}}
 Mode mode(String id){if(id.equals("missing"))return null;Mode m=new Mode();m.vk=id.equals("vulkan");return m;}
}
class Launch {
 static String build(android.content.Context c){return "test";}
 static boolean reachedFrame(android.content.Context c,Spec.Distribution d,Properties p){return false;}
}
class Texts {
 static int col;
 static int column(android.content.Context c){return col;}
 static String of(android.content.Context c,String s){return s;}
}
class DialogCheck {
 static class Explanation {
  String title,cause,shortCause,details;String[] advice;RendererFailure renderer;
  Explanation(String t,String c,String s,String[] a,String d,String k,RendererFailure r){title=t;cause=c;shortCause=s;advice=a;details=d;renderer=r;}
 }
 static void ensureLog(StringBuilder b){}
 static void add(StringBuilder b,String k,Object v){b.append(k).append(": ").append(v).append('\n');}
 static void addTime(StringBuilder b,String k,long v){add(b,k,v);}
 static String phase(Context context,boolean presented){return presented?"after":"before";}
 static RendererFailure fallback(Spec spec,Properties launch){return crashOffer(spec,launch,42,123456);}
 static Explanation nativeDialog(RendererFailure offer){return nativeCrash(null,true,11,new StringBuilder(),"test",offer);}
 /* METHODS */
 /* TEXT */
 static Explanation dialog(RendererFailure f){return renderer(null,new Spec(),f,new StringBuilder(),"test");}
}
public class RendererFailureCheck {
 static RendererFailure record(String kind,long since,String reason){
  return RendererFailure.parse(RendererFailure.text(42,kind,"vulkan",123456,since,reason));
 }
 public static void main(String[] args)throws Exception {
  State.dir=new File(args[0]);
  Properties crash=new Properties();crash.setProperty("renderer","vulkan");
  RendererFailure offer=DialogCheck.fallback(new Spec(),crash);
  assert offer!=null&&offer.inRules&&!offer.answered&&offer.renderer.equals("vulkan");
  assert DialogCheck.nativeDialog(offer).renderer==offer;
  crash.setProperty(RendererFailure.ANSWERED,"1");assert DialogCheck.fallback(new Spec(),crash).answered;
  for(String mode:new String[]{"gles","missing",""}){crash.setProperty("renderer",mode);assert DialogCheck.fallback(new Spec(),crash)==null;}
  assert DialogCheck.nativeDialog(null).renderer==null;
  for(String kind:new String[]{"start","lost","runtime"}) for(long since:new long[]{0,1,30001,600000}) {
   RendererFailure f=record(kind,since,"vkQueueSubmit failed (VkResult -2; frame 120 serial 300; system driver)");
   assert f.kind.equals("runtime")&&f.inRules(since,30000):kind+" "+since;
   assert f.outOfMemory();
   assert record(f.kind,f.sincePresent,f.reason).reason.equals(f.reason);
   assert f.withRenderer("gles").kind.equals("runtime");
  }
  for(String reason:new String[]{"VkResult -1", "VkResult=-2", "VK_ERROR_OUT_OF_DEVICE_MEMORY", "GL error 0x0505",
    "GL_OUT_OF_MEMORY", "EGL error 0x3003", "Vulkan allocation failed", "Vulkan allocation has no compatible memory type"})
   assert record("start",0,reason).outOfMemory():reason;
  for(String reason:new String[]{"vkAllocateMemory failed (VkResult -4; frame 2)", "VkResult -10; frame -2", "VkResult -12", "VkResult -4", "GL error 0x0502", "descriptor pool limit"})
   assert !record("start",0,reason).outOfMemory():reason;
  assert record("start",-1,"QA switch debug.s2.renderer_fail=all").kind.equals("start");
  assert record("start",-1,"x").inRules(-1,30000);
  assert record("lost",-1,"x").kind.equals("lost");
  assert RendererFailure.parse("port-renderer-failure 1\nkind=bad\n")==null;
  Properties launch=new Properties();
  launch.setProperty("build","test");launch.setProperty("started","1");launch.setProperty("pid","42");
  launch.setProperty("time","1");launch.setProperty("reachedTime","120000");
  RendererFailure.write(RendererFailure.file(State.dir,"game"),42,"start","vulkan",123456,-1,"VkResult -2");
  RendererFailure f=RendererFailure.last(State.dir,"game",launch,"test",true,30000);
  assert f.kind.equals("runtime")&&f.inRules;
  launch.remove("reachedTime");
  assert RendererFailure.last(State.dir,"game",launch,"test",true,30000).kind.equals("runtime");
  assert RendererFailure.last(State.dir,"game",launch,"test",false,30000).kind.equals("start");
  launch.setProperty("pid","43");
  assert RendererFailure.last(State.dir,"game",launch,"test",true,30000)==null;
  for(int col:new int[]{0,1,20}) {
   Texts.col=col;
   DialogCheck.Explanation oom=DialogCheck.dialog(record("start",600000,"vkQueueSubmit failed (VkResult -2; frame 120 serial 300)"));
   DialogCheck.Explanation lost=DialogCheck.dialog(record("lost",0,"vkQueueSubmit failed (VkResult -4; frame 120 serial 300)"));
   DialogCheck.Explanation other=DialogCheck.dialog(record("start",1,"GL error 0x0502"));
   DialogCheck.Explanation start=DialogCheck.dialog(record("start",-1,"QA switch debug.s2.renderer_fail=all"));
   assert oom.cause.contains(col==1?"видеопамять":"video memory"):oom.cause;
   assert oom.advice[0].contains(col==1?"масштаб рендеринга":"render scale");
   assert oom.advice[0].contains("GLES");
   assert lost.cause.contains(col==1?"ошибки видеодрайвера":"graphics driver error");
   assert other.cause.equals(lost.cause);
   assert lost.advice[0].contains("GLES")&&lost.advice[0].contains("Vulkan");
   assert oom.details.contains("VkResult -2; frame 120 serial 300");
   assert lost.details.contains("VkResult -4")&&other.details.contains("0x0502");
   if(col<2) assert start.title.equals(col==1?"Рендерер не запустился":"The renderer could not start");
   assert !oom.title.equals(start.title)&&!lost.title.equals(start.title);
  }
  System.out.println("PASS runtime/start records, first-present fallback, OOM/error codes, English/Russian dialogs, late failures and raw details");
 }
}
'''


def main():
    root = ROOT / 'android/launcher/android/src/port/launcher'
    source = (root / 'Failure.java').read_text(encoding='utf-8')
    methods = '\n'.join(block(source, marker) for marker in (
        'private static RendererFailure crashOffer(', 'private static Explanation nativeCrash(',
        'private static Explanation renderer(', 'private static Text rendererReason(',
        'private static boolean has(', 'private static Explanation explain(', 'private static String[] advice('))
    harness = CHECK.replace('/* METHODS */', methods).replace('/* TEXT */', block(source, 'private enum Text'))
    # The fallback algorithm is independent of runtime/start classification.
    activity = (root / 'LauncherActivity.java').read_text(encoding='utf-8')
    assert 'Renderers.next(rendererStatuses(d), failure.renderer.renderer)' in activity
    with tempfile.TemporaryDirectory(prefix='sims2-renderer-failure-') as name:
        out = Path(name)
        context = out / 'android/content/Context.java'
        context.parent.mkdir(parents=True)
        context.write_text('package android.content; public class Context {}', encoding='utf-8')
        constants = out / 'android/system/OsConstants.java'
        constants.parent.mkdir(parents=True)
        constants.write_text('package android.system;public class OsConstants {public static final int SIGSEGV=11,SIGBUS=7,SIGABRT=6,SIGILL=4,SIGFPE=8;}',encoding='utf-8')
        harness = harness.replace('import android.content.Context;', 'import android.content.Context;import android.system.OsConstants;')
        check = out / 'RendererFailureCheck.java'
        check.write_text(harness, encoding='utf-8')
        subprocess.run([str(JAVA_HOME / 'bin/javac.exe'), '-encoding', 'UTF-8', '-d', str(out),
                        str(context), str(constants), str(root / 'RendererFailure.java'), str(check)], check=True)
        subprocess.run([str(JAVA_HOME / 'bin/java.exe'), '-ea', '-cp', str(out),
                        'port.launcher.RendererFailureCheck', str(out)], check=True)


if __name__ == '__main__':
    main()
