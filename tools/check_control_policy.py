"""Run shared host option/frame policy and controller ownership without Android."""
from pathlib import Path
import subprocess,tempfile
import audio_probe
from check_touch import JDK
from check_touch import method
root=Path(__file__).resolve().parents[1]
parts=[(root/'android/host/frame_stats.h').read_text(encoding='utf-8')]
xml=(root/'android/host/settings_xml.c').read_text(encoding='utf-8')
parts.append('#include <errno.h>\n#include <limits.h>\n#include <stddef.h>\n#define XML_LIMIT (4u*1024u*1024u)\n'+
    '\n'.join(method(xml,name) for name in ('static int namestart(', 'static int namechar(',
        'static int xmlspace(', 'static int xmlchar(', 'static int utf8(', 'static const char *sequence(',
        'static int entity(', 'static int declaration(', 'int s2_xml_valid(', 'char *s2_xml_read(',
        'static const char *tag_end(', 'static int attribute(', 'static const char *markup(',
        'static int property(', 'int s2_xml_uint(')))
for name in ('frame_stats.c','settings_policy.c'):
    text=(root/'android/host'/name).read_text(encoding='utf-8')
    parts.append('\n'.join(line for line in text.splitlines() if not line.startswith('#include "')))
source=(root/'tools/fixtures/control_policy.c').read_text(encoding='utf-8').replace('/* INSERT PRODUCTION */','\n'.join(parts))
audio_probe.ROOT=root/'build/gen114/parityport/out/host-fixtures'
audio_probe.compile_probe('control-policy',source,{})
check='''package org.sims2.port;
final class CameraDragCheck {
 static final class Owner implements CameraDrag.Owner {
  long epoch=3;int kind=2,pans,orbits;float start,end;boolean accepted=true;
  public long epoch(){return epoch;}public int hit(float x,float y){return kind;}
  public boolean pan(float x,float y,float nx,float ny){pans++;start=x;end=nx;return accepted;}
  public boolean orbit(float yaw,float pitch){orbits++;return accepted;}
 }
 public static void main(String[] args){
  for(String edition:new String[]{"petstories","lifestories"}){
   Owner o=new Owner();CameraDrag drag=new CameraDrag(o);
   assert drag.begin(1,.4f,.5f,3)==0;assert drag.begin(2,.4f,.5f,2)==0;
   o.kind=1;assert drag.begin(2,.4f,.5f,3)==0;o.kind=2;
   int id=drag.begin(2,.4f,.5f,3);assert id>0;
   drag.sample(id,3,.6f,.5f,0,0);assert o.pans==1&&o.start==.4f&&o.end==.6f;
   drag.sample(id,5,0,0,0,0);drag.sample(id,3,.7f,.5f,0,0);assert o.pans==1;
   id=drag.begin(4,.4f,.5f,3);drag.sample(id,3,.4f,.5f,.2f,.1f);assert o.orbits==1;
   o.epoch++;drag.sample(id,3,.4f,.5f,.2f,.1f);assert o.orbits==1;
   id=drag.begin(2,.4f,.5f,4);o.accepted=false;drag.sample(id,3,.6f,.5f,0,0);
   int before=o.pans;o.accepted=true;drag.sample(id,3,.7f,.5f,0,0);assert o.pans==before;
   id=drag.begin(4,.4f,.5f,4);drag.sample(id,3,Float.NaN,0,0,0);
   drag.sample(id,3,.4f,.5f,.2f,.1f);assert o.orbits==1;
   System.out.println("PASS "+edition+" controller camera: pan/orbit, ownership, stale epoch, release and rejection");
  }
 }
}'''
with tempfile.TemporaryDirectory(prefix='s2-camera-drag-') as name:
    out=Path(name);test=out/'CameraDragCheck.java';test.write_text(check,encoding='utf-8')
    subprocess.run([str(JDK/'bin/javac.exe'),'--release','8','-d',str(out),str(root/'android/app/src/org/sims2/port/CameraDrag.java'),str(test)],check=True)
    subprocess.run([str(JDK/'bin/java.exe'),'-ea','-cp',str(out),'org.sims2.port.CameraDragCheck'],check=True)
