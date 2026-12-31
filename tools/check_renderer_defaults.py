"""Port renderer priority plus the shared launcher's actual selection code on the JVM.

The port offers its two native renderers (android/render): OpenGL ES 3.2 by default and Vulkan 1.1, the
latter on the system driver or on the app-local Mesa Turnip and PanVK (android/render/s2r_vkdriver.c).
The launcher's selection rules are shared with other ports; the JVM part checks them with
generic mode names, including Vulkan modes this port no longer ships."""
import json
from pathlib import Path
import subprocess
import tempfile

from build_game_apk import ROOT, ANDROID_JAR, JAVA_HOME

CHECK = r'''package port.launcher;
import java.util.*;
import android.app.ActivityManager;
import android.content.Context;
public class RendererDefaultsCheck {
 // Run Launch.option with just the Android storage and device boundaries replaced.
 static class Device {
  static class State {
   static String saved, CHOICES = "choices";
   static String get(Context c,String file,String key,String fallback){
    assert key.equals("option.ui_fsr");
    return saved;
   }
  }
  static class Gpu {
   String renderer;
   static Gpu gpu=new Gpu();
   static Gpu get(Context c){assert State.saved==null;return gpu;}
  }
  static class Probe {
   static Map<String,String> stock;
   static Map<String,String> report(Context c){assert Gpu.gpu.renderer.isEmpty();return stock;}
  }
  // OPTION_LOOKUP
 }
 static void interfaceFilter(){
  Spec.Option o=new Spec.Option();
  o.key="ui_fsr";o.value="2";o.defaultOffGpu.add("Mali-T830");
  for(String renderer : Arrays.asList("Mali-T830","mali-t830 MP2","Mali-T8300","Mali-T880","Mali-G51","Mali-G76 MC4","Adreno (TM) 618","")){
   Device.Gpu.gpu.renderer=renderer;
   Device.Probe.stock=null;
   Device.State.saved=null;
   String expected=renderer.equals("Mali-T830")||renderer.equals("mali-t830 MP2")?"0":"2";
   assert Device.option(null,o).equals(expected):renderer;
   Device.Probe.stock=Probe.parse("stock.device=Mali-T830");
   assert Device.option(null,o).equals(renderer.isEmpty()?"0":expected):renderer;
   for(String saved : Arrays.asList("0","1","2")){
    Device.State.saved=saved;
    assert Device.option(null,o).equals(saved):renderer;
   }
  }
  System.out.println("PASS interface filter defaults, GPU fallback, saved Off/FSR/SGSR before probe");
 }
 static Spec.Mode mode(String id){Spec.Mode m=new Spec.Mode();m.id=id;return m;}
 static List<Renderers.Status> states(boolean stock,boolean turnip){return Arrays.asList(
  new Renderers.Status(mode("gles"),true,true,null),new Renderers.Status(mode("dxvk"),true,stock,null),new Renderers.Status(mode("turnip"),true,turnip,null));}
 public static void main(String[] args){
  interfaceFilter();
  assert Renderers.effective("gles",states(true,true),"gles",false).equals("gles");
  assert Renderers.effective("gles",states(false,false),"gles",false).equals("gles");
  assert Renderers.effective("gles",states(true,true),"dxvk",true).equals("dxvk");
  assert Renderers.effective("gles",states(false,true),"turnip",true).equals("turnip");
  List<Renderers.Status> unavailable=Arrays.asList(new Renderers.Status(mode("gles"),true,true,null),new Renderers.Status(mode("dxvk"),false,false,null),new Renderers.Status(mode("turnip"),true,true,null));
  assert Renderers.effective("gles",unavailable,"dxvk",true).equals("gles");
  for (String model : Arrays.asList("Mali-G76 MC4", "Immortalis-G720", ""))
   assert Probe.mali(null,Probe.parse("stock.vendor=13b5\nstock.device="+model)) : model;
  assert !Probe.mali(null,Probe.parse("stock.vendor=1010\nstock.device=PowerVR"));
  RendererFailure runtime = RendererFailure.parse(RendererFailure.text(42, "start", "vulkan", 123, 60000,
      "vkQueueSubmit failed (VkResult -2; frame 120)"));
  assert RendererFailure.RUNTIME.equals(runtime.kind) && runtime.inRules(60000, 30000) && runtime.outOfMemory();
  assert RendererFailure.START.equals(RendererFailure.parse(RendererFailure.text(42, "start", "vulkan", 123, -1, "QA switch")).kind);
  System.out.println("PASS actual launcher selection: OpenGL ES default and fallback, explicit Vulkan choices preserved");
  System.out.println("PASS PanVK probing uses the ARM Vulkan vendor without a model allowlist");
  System.out.println("PASS Turnip: a Vulkan 1.0 system driver does not decide the app-local driver's check");
 }
}'''


def main():
    spec=json.loads((ROOT/'android/port.json').read_text(encoding='utf-8'))
    assert spec['renderers']['default']=='gles'
    native=['gles','vulkan','vulkan-turnip','vulkan-panvk']
    modes={m['id']:m for m in spec['renderers']['modes']}
    assert set(modes)==set(native), sorted(modes)
    global_ids=[m['id'] for m in spec['renderers']['modes']]
    assert global_ids==native, global_ids
    for dist in spec['distributions']:
        effective=dist['renderers'] if 'renderers' in dist else global_ids
        assert effective==native, (dist['id'], effective)
    assert modes['gles']['kind']=='gles'
    assert modes['vulkan']['kind']=='vulkan' and modes['vulkan']['vulkan']=='1.0' and modes['vulkan']['probe']=='version'
    # The app-local drivers: the native renderer's own version check (not DXVK's 1.3), their libraries
    # packed by build_game_apk.py from the pins, the driver library adrenotools loads.
    import build_game_apk
    pins=json.loads((ROOT/'dependencies.json').read_text(encoding='utf-8'))
    packed={n for c in build_game_apk.VULKAN_PINS for n in pins[c]['runtime']}
    for mid,kind,driver in (('vulkan-turnip','turnip','libs2turnip.so'),('vulkan-panvk','panvk','libvulkan_panfrost.so')):
        m=modes[mid]
        assert m['aliases']==[kind], m
        assert m['kind']==kind and m['vulkan']=='1.0' and m['probe']=='version' and m['driver']==driver, m
        assert driver in m['libraries'] and set(m['libraries'])<=packed, (mid, sorted(set(m['libraries'])-packed))
    ui=next(o for o in spec['options'] if o['key']=='ui_fsr')
    assert ui.get('defaultOffGpu')==['Mali-T830'] and ui['default']=='2' and 'only' not in ui
    launcher=ROOT/'android/launcher/android/src/port/launcher'
    assert 'strings(o.optJSONArray("defaultOffGpu"), option.defaultOffGpu)' in (launcher/'Spec.java').read_text(encoding='utf-8')
    launch=(launcher/'Launch.java').read_text(encoding='utf-8')
    lookup=launch[launch.index('    static String option(Context context, Spec.Option option)'):launch.index('    public boolean skipIntro()')]
    with tempfile.TemporaryDirectory(prefix='sims2-renderer-default-') as folder:
        out=Path(folder);test=out/'RendererDefaultsCheck.java';test.write_text(CHECK.replace('// OPTION_LOOKUP',lookup),encoding='utf-8')
        sources=sorted((ROOT/'android/launcher/android/src/port/launcher').glob('*.java'))
        subprocess.run([str(JAVA_HOME/'bin/javac.exe'),'--release','8','-encoding','UTF-8','-cp',str(ANDROID_JAR),'-d',str(out),*[str(p)for p in sources],str(test)],check=True)
        subprocess.run([str(JAVA_HOME/'bin/java.exe'),'-ea','-cp',str(out)+';'+str(ANDROID_JAR),'port.launcher.RendererDefaultsCheck'],check=True)


if __name__=='__main__':main()
