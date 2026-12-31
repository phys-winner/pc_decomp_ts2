"""The interface's image filter (off, FSR 1, SGSR 1) and the interface at the display's resolution.

Runs the production text transform (s2r_uifilter.c) and the production state machine (s2r_ui.c) on the PC,
and checks the option: default, choices, texts, the value "on" takes. GPU output is checked on a device.
"""
from pathlib import Path
import json
import re
import audio_probe

ROOT = Path(__file__).resolve().parents[1]
RENDER = ROOT / 'android/render'


def text(path):
    return (ROOT / path).read_text(encoding='utf-8')


def without_includes(source):
    return re.sub(r'^#include "[^"]+"\n', '', source, flags=re.M)


def atlas_edges():
    """Evaluate the actual GLSL continuation expressions with varying atlas guards."""
    shader = text('android/render/s2r_uifilter.c')
    votes = re.findall(r'if\(!\((.*)\)\)return false;', shader)
    assert len(votes) == 2

    def vote(axis, middle, before, after, offset, length):
        expr = votes[axis].replace('&&', ' and ').replace('||', ' or ')
        values = {'q': offset, 'first': 0, 'last': length - 1}
        for name, bits in zip('zef', (middle, before, after)):
            for component, alpha in zip('xyzw', bits):
                values[name + component] = int(alpha == 0)
        expr = re.sub(r'(q|first|last)\.[xy]', r'\1', expr)
        expr = re.sub(r'([zef])\.([xyzw])', r'\1\2', expr)
        # Compare tokens directly, without running code from shader text.
        def compare(test):
            a, op, b = re.fullmatch(r'(\w+(?:\+1\.0)?)(!=|==|<|>)(\w+)', test).groups()
            lhs, rhs = values[a.split('+')[0]] + int('+' in a), values[b]
            return {'!=': lhs != rhs, '==': lhs == rhs, '<': lhs < rhs, '>': lhs > rhs}[op]
        return any(all(compare(t) for t in side.strip('()').split(' and ')) for side in expr.split(' or '))

    # GL gather order is bottom left, bottom right, top right, top left.
    vertical, horizontal = (1, 0, 0, 1), (1, 1, 0, 0)
    solid, corner = (1, 1, 1, 1), (1, 1, 0, 1)
    for axis, edge in enumerate((vertical, horizontal)):
        for guard in (edge, solid):
            assert not vote(axis, edge, guard, solid, 0, 3)  # alpha remains 0.75
            assert not vote(axis, edge, solid, guard, 1, 3)
            assert vote(axis, edge, guard, edge, 0, 3)
            assert not vote(axis, edge, guard, guard, 0, 2)
    assert not vote(0, corner, vertical, solid, 0, 3)
    assert not vote(1, corner, solid, horizontal, 1, 3)
    assert vote(0, corner, vertical, solid, 1, 3)
    assert vote(1, corner, solid, horizontal, 0, 3)
    print('PASS atlas edge and corner votes ignore adjacent cuts')


def transform():
    source = text('android/host/fsr1.h') + text('android/render/sgsr1.h') + without_includes(text('android/render/s2r_uifilter.c'))
    harness = '#pragma warning(disable:4100 4127 4189 4505 4244)\n' + source + r'''
#define REQUIRE(x) do{if(!(x)){printf("line %d: %s\n",__LINE__,#x);return 1;}}while(0)
static int count(const char*s,const char*w){int n=0;for(;(s=strstr(s,w))!=0;s+=strlen(w))++n;return n;}
int main(void){
 const char *port="#version 310 es\nlayout(std140) uniform S2R_PORT { vec4 port_vpos; };\n";
 char src[4096],*out;
 /* the interface's shader: only sampler 0 is renamed, other samplers and other kinds of reads stay */
 sprintf(src,"%sout vec4 o;void main(){o=texture2D(ps_s0, a)*texture2D(ps_s1, a)+textureLod(ps_s0,a,0.0)+my_texture2D(ps_s0, a);}\n",port);
 out=s2r_ui_filter_source(src);REQUIRE(out);
 REQUIRE(!strncmp(out,port,strlen(port))&&count(out,"vpTexture(ps_s0, a)")==1&&count(out,"texture2D(ps_s1, a)")==1);
 REQUIRE(count(out,"textureLod(ps_s0,a,0.0)")==1&&count(out,"my_texture2D(ps_s0, a)")==1);
 REQUIRE(count(out,"vec4 vpSgsr(")==1&&count(out,"vec4 vpEasu(")==1&&count(out,"void main()")==1);
 REQUIRE(count(out,"layout(constant_id = 22) const int S2R_UI_MODE")==1);
 REQUIRE(count(out,"textureGatherOffset(image,at,ivec2(")==8);
 REQUIRE(count(out,"vpSgsrWeight(")==13);
 REQUIRE(strstr(out,"q.y>first.y&&")&&strstr(out,"q.y+1.0<last.y&&")&&strstr(out,"q.x>first.x&&")&&strstr(out,"q.x+1.0<last.x&&"));
 REQUIRE(strstr(out,"clamp(mix(uv,nearUV")&&strstr(out,"greaterThan(q+1.0,last)"));
 REQUIRE(strstr(out,"premul?plain.a:1.0")&&strstr(out,"sampler2D image,highp vec2 uv,float bias){return texture(image,uv,bias);}"));
 REQUIRE(count(out,"step(vec2(0.5-1.0/1024.0),src-q)")==1);
 const char *edge=strstr(out,"<=8.0/255.0)return plain;"),*alpha=strstr(out,"if(!opaque){");
 REQUIRE(edge && alpha && edge < alpha && alpha < strstr(out,"textureGatherOffset("));
 free(out);
 sprintf(src,"%svoid main(){o=texture(ff_2d0, a);}\n",port);out=s2r_ui_filter_source(src);
 REQUIRE(out&&count(out,"vpTexture(ff_2d0, a)")==1);free(out);
 /* a scene shader (five reads) and one that never reads sampler 0 come back byte for byte */
 sprintf(src,"%svoid main(){o=texture2D(ps_s0,a)+texture2D(ps_s0,b)+texture2D(ps_s0,c)+texture2D(ps_s0,d)+texture2D(ps_s0,e);}\n",port);
 out=s2r_ui_filter_source(src);REQUIRE(out&&!strcmp(out,src));free(out);
 sprintf(src,"%svoid main(){o=texture2D(ps_s2, a);}\n",port);out=s2r_ui_filter_source(src);REQUIRE(out&&!strcmp(out,src));free(out);
 REQUIRE(!s2r_ui_filter_source("void main(){}"));
 puts("PASS filter variant: sampler 0 only, scene shaders unchanged");return 0;}
'''
    audio_probe.compile_probe('ui-image-filter', harness, {}, ['/wd4819'])


def state_machine():
    from check_virtual_query import function
    device = text('android/host/d3d9_device.c')
    core = text('android/render/s2r_core.c')
    blit = function(core, 'static int surface_rect_valid(') + function(core, 'void s2r_blit(')
    clear = function(core, 'void s2r_clear(')
    chain = function(text('android/render/s2r_filter.c'), 'int s2r_filter_chain(')
    draw = function(text('android/render/s2r_draw.c'), 'void s2r_draw_primitive(')
    submit = draw[draw.index('    if (s2r_trace_frame) trace_draw'):draw.index('    if (linear) { ss[5]')]
    scaled = next(line for line in text('android/render/s2r_internal.h').splitlines()
                  if line.startswith('static inline int32_t s2r_scaled('))
    reset = function(device, 'static void release_loading(')
    assert 'd3d_rt_call(release_loading,' in function(device, 'static void scene_present_reset(')
    harness = r'''
#include <stdint.h>
#include <string.h>
#include <stdio.h>
#pragma warning(disable:4100 4127 4189 4505 4244 4210)
enum{S2R_TEX_2D,D3DUSAGE_RENDERTARGET=1,D3DUSAGE_DEPTHSTENCIL=2};
typedef struct {void*backend;uint32_t width,height,d3dfmt,d3d_width,d3d_height;float scale;int is_backbuffer,has_stencil;}s2r_image;
typedef struct {s2r_image*img;int level,face;}s2r_target;
typedef struct {void*s2r;uint32_t width,height,format,level;}d3d_surface;
typedef struct {uint32_t rs[210],viewport[4],scissor[4];}d3d_state;
typedef struct {d3d_surface*backbuffer,*rt[4],*ds;d3d_state st;float ui_scale;int ui_draw;uint32_t frame;}d3d_device;
typedef struct {int ui;}s2r_draw;
typedef struct s2r_device s2r_device;
typedef struct {void(*image_destroy)(s2r_device*,s2r_image*);int(*image_create)(s2r_device*,s2r_image*);void(*backbuffer)(s2r_device*);
 int(*blit)(s2r_device*,const s2r_target*,const uint32_t*,const s2r_target*,const uint32_t*,int);int(*upscale)(s2r_device*,s2r_image*,s2r_image*);
 void(*clear)(s2r_device*,uint32_t,const int32_t*,uint32_t,uint32_t,float,uint32_t);
 void(*draw)(s2r_device*,const s2r_draw*);}s2r_backend;
struct s2r_device{d3d_device*dev;const s2r_backend*be;uint32_t frame;};
#include <setjmp.h>
static jmp_buf error;
static void s2r_renderer_failed(const char *s,int lost){longjmp(error,1);}
static int s2r_trace_frame,fail_blit,fail_up;
static void s2r_trace_poll(s2r_device*d){}
static void trace_draw(s2r_device*d,const s2r_draw*draw){}
/* SCALED */
static s2r_image *last_dst;
static int percent=50,creates,fail_create,upscales,returns,logs,live;
static int fsr,mock_aa;
static int s2_render_scale(void){return percent;}static int s2_render_upscaler(void){return fsr;}static int s2_render_aa(void){return mock_aa;}
#define S2R_LOG(...) (++logs)
static float d3d_screen_scale_at(uint32_t w,int p){return 2340.0f/(float)w*(float)p/100.0f;}
static uint32_t d3d_scaled_size(uint32_t v,float k){return (uint32_t)(v*k+0.5f);}
static int s2r_image_describe(s2r_image*i,int kind,uint32_t w,uint32_t h,uint32_t d,uint32_t l,uint32_t f,uint32_t u,uint32_t p){i->width=w;i->height=h;i->d3dfmt=f;return 1;}
static int s2r_surface_target(const d3d_surface*s,s2r_target*t){t->img=(s2r_image*)s->s2r;return t->img!=NULL;}
''' + without_includes(text('android/render/s2r_ui.c')).replace('#include "../host/sims2_settings.h"\n', '') + r'''
static s2r_device *s2r_dev;
static int s2r_on(void){return 1;}
static int s2r_keep_loading(int loading){return loading;}
/* RESET */
/* BLIT */
/* CLEAR */
enum{S2R_FILTER_EASU,S2R_FILTER_RCAS,S2R_FILTER_FXAA,S2R_FILTER_LINEAR};
/* CHAIN */
static void submit_mesh(s2r_device*d){
 s2r_draw draw={1};const uint32_t*rs=d->dev->st.rs;s2r_ui_before_draw(d,draw.ui);
 /* SUBMIT */
}
static float depth_value[2];
static uint32_t stencil_value[2],colors[2];
static void b_clear(s2r_device*d,uint32_t n,const int32_t*r,uint32_t flags,uint32_t c,float z,uint32_t s){
 int i=s2r_ui_split();if(flags&2)depth_value[i]=z;if(flags&4)stencil_value[i]=s;if(flags&1)++colors[i];
}
static void b_draw(s2r_device*d,const s2r_draw*draw){
 int i=s2r_ui_split();if(d->dev->st.rs[168])++colors[i];
 if(d->dev->st.rs[14]&&depth_value[i]>.5f)depth_value[i]=.5f;
 if(d->dev->st.rs[59])++stencil_value[i];
}
static void b_destroy(s2r_device*d,s2r_image*i){--live;i->backend=0;}
static int b_create(s2r_device*d,s2r_image*i){if(fail_create)return 0;++creates;++live;i->backend=i;return 1;}
static void b_bb(s2r_device*d){}
static int b_blit(s2r_device*d,const s2r_target*s,const uint32_t*a,const s2r_target*t,const uint32_t*b,int l){++returns;last_dst=t->img;return !fail_blit||(fail_blit==2&&!l);}
static int b_up(s2r_device*d,s2r_image*a,s2r_image*b){++upscales;return !fail_up;}
#define REQUIRE(x) do{if(!(x)){printf("line %d: %s\n",__LINE__,#x);return 1;}}while(0)
int main(void){
 static s2r_image bi,zi;static d3d_surface bb,z;static d3d_device dev;static s2r_device d;
 static const s2r_backend be={b_destroy,b_create,b_bb,b_blit,b_up,b_clear,b_draw};
 bi.backend=&bi;bi.scale=.9f;bi.width=1170;bi.height=540;bi.d3d_width=1300;bi.d3d_height=600;bi.d3dfmt=21;zi=bi;zi.d3dfmt=75;
 bb.s2r=&bi;bb.width=1300;bb.height=600;z.s2r=&zi;z.width=1300;z.height=600;dev.backbuffer=dev.rt[0]=&bb;dev.ds=&z;d.dev=&dev;d.be=&be;
 uint32_t full[4]={0,0,1300,600};zi.has_stencil=1;memcpy(dev.st.viewport,full,sizeof full);
 /* ordinary frames: one resize each, no reallocation, one log line, the depth of the scene untouched */
 for(int f=0;f<100;++f){++d.frame;s2r_ui_before_clear(&d,0,7,0,NULL);REQUIRE(!s2r_ui_split());
  dev.st.rs[7]=1;dev.st.rs[14]=1;s2r_ui_before_draw(&d,0);REQUIRE(!s2r_ui_split());dev.st.rs[7]=0;
  s2r_ui_before_draw(&d,1);REQUIRE(s2r_ui_split()&&s2r_ui_target()->width==2340&&s2r_ui_target()->height==1080&&!s2r_ui_depth(&d));
  s2r_ui_before_draw(&d,1);}
 REQUIRE(upscales==100&&creates==1&&logs==1&&returns==0);
 /* a 3D picture inside the interface: its clear gives it a depth image of its own */
 s2r_ui_before_clear(&d,1,6,0,NULL);REQUIRE(s2r_ui_split()&&s2r_ui_depth(&d));dev.st.rs[7]=1;s2r_ui_before_draw(&d,1);REQUIRE(s2r_ui_split()&&returns==0);
 /* Reset at constant scale, even when the mirror never tagged the initial backbuffer. */
 s2r_dev=&d;release_loading(NULL);REQUIRE(!live&&!s2r_ui_split()&&!s2r_ui_depth(&d)&&!returns);
 /* Requested 100%, still applied 50%. Then the opposite across a frame boundary. */
 percent=100;dev.st.rs[7]=0;s2r_ui_before_draw(&d,1);REQUIRE(s2r_ui_split()&&!s2r_ui_depth(&d));
 s2r_ui_before_clear(&d,0,7,0,NULL);bi.width=2340;bi.height=1080;percent=50;
 s2r_ui_before_draw(&d,1);REQUIRE(!s2r_ui_split());bi.width=1170;bi.height=540;
 /* A late world draw blocks further resizes, including in the same frame. Even after
    the old retry timeout expires, bad order must not flicker between paths. */
 ++d.frame;s2r_ui_before_draw(&d,1);REQUIRE(s2r_ui_split()&&!s2r_ui_depth(&d));s2r_ui_before_draw(&d,0);
 s2r_ui_before_draw(&d,1);REQUIRE(!s2r_ui_split());s2r_ui_presented();
 for(int f=0;f<1200;++f){++d.frame;s2r_ui_before_clear(&d,0,7,0,NULL);s2r_ui_before_draw(&d,1);
  REQUIRE(!s2r_ui_split());s2r_ui_before_draw(&d,0);s2r_ui_presented();}
 REQUIRE(returns==1);
 for(int f=0;f<4;++f){++d.frame;s2r_ui_before_clear(&d,0,7,0,NULL);s2r_ui_before_draw(&d,1);
  REQUIRE(!s2r_ui_split());s2r_ui_presented();}
 ++d.frame;s2r_ui_before_draw(&d,1);REQUIRE(s2r_ui_split());
 /* a whole copy into the back buffer replaces the picture */
 d3d_surface missing=bb;missing.s2r=NULL;
 s2r_blit(&missing,full,&bb,full,2);REQUIRE(s2r_ui_split()&&returns==1);
 fail_blit=1;s2r_blit(&z,full,&bb,full,2);REQUIRE(s2r_ui_split()&&last_dst==&bi);
 if(!setjmp(error)){s2r_ui_return(&d,"late scene");REQUIRE(0);}
 REQUIRE(s2r_ui_split());fail_blit=0;s2r_blit(&z,full,&bb,full,2);REQUIRE(!s2r_ui_split()&&last_dst==&bi);
 s2r_ui_before_draw(&d,1);returns=0;fail_blit=2;s2r_ui_return(&d,NULL);
 REQUIRE(!s2r_ui_split()&&returns==2&&last_dst==&bi);fail_blit=0;
 /* Start with depth alone, then head, world, text. No five-frame retry. */
 returns=0;
 for(int f=0;f<16;f++){
  ++d.frame;s2r_ui_before_clear(&d,0,7,0,NULL);s2r_ui_before_clear(&d,1,6,0,NULL);
  dev.st.rs[7]=1;s2r_ui_before_draw(&d,1);REQUIRE(s2r_ui_split()==(f==0));
  s2r_ui_before_draw(&d,0);dev.st.rs[7]=0;s2r_ui_before_draw(&d,1);REQUIRE(!s2r_ui_split());s2r_ui_presented();
 }
 REQUIRE(returns==1);
 d3d_surface other=z;
 int32_t clipped[]={10,20,110,120},empty[]={-10,-20,-1,-1};
 for(int k=0;k<9;++k){
  s2r_ui_release(&d);dev.ds=&z;dev.st.rs[7]=dev.st.rs[52]=0;dev.st.rs[174]=0;
  memcpy(dev.st.viewport,full,sizeof full);s2r_ui_before_draw(&d,1);
  if(k==5||k==6){dev.st.rs[174]=1;dev.st.scissor[2]=dev.st.scissor[3]=90;}
  s2r_ui_before_clear(&d,1,k==0?4:k==1?2:6,k==2||k==3,k==2?empty:clipped);
  if(k==4)dev.ds=&other;
  if(k==5)dev.st.rs[174]=0;
  if(k==7)dev.ds=NULL;
  if(k==8){dev.rt[0]=&missing;s2r_ui_before_clear(&d,0,6,0,NULL);dev.rt[0]=&bb;}
  dev.st.rs[7]=1;dev.st.rs[52]=k==1;
  for(int n=0;n<4;++n)s2r_ui_before_draw(&d,1);
  REQUIRE(s2r_ui_split()==(k==6||k==7));
  if(k==7){REQUIRE(!s2r_ui_depth(&d));dev.ds=&z;s2r_ui_before_draw(&d,1);REQUIRE(!s2r_ui_split());}
 }
 dev.st.rs[7]=0;
 s2r_ui_release(&d);REQUIRE(live==0);
 /* A combined clear scoped to the portrait viewport permits all four meshes.
    Replacing the DS then clearing just stencil must not validate the old Z. */
 dev.st.viewport[0]=300;dev.st.viewport[1]=100;dev.st.viewport[2]=250;dev.st.viewport[3]=370;
 s2r_ui_before_clear(&d,1,6,0,NULL);dev.st.rs[7]=dev.st.rs[52]=1;
 for(int n=0;n<4;++n){s2r_ui_before_draw(&d,1);REQUIRE(s2r_ui_split()&&s2r_ui_depth(&d));}
 dev.ds=&other;REQUIRE(!s2r_ui_depth(&d));s2r_ui_before_clear(&d,1,4,0,NULL);
 s2r_ui_before_draw(&d,1);REQUIRE(!s2r_ui_split());s2r_ui_release(&d);
 dev.ds=&z;dev.st.rs[7]=dev.st.rs[52]=0;memcpy(dev.st.viewport,full,sizeof full);
 /* run_clear has scaled the explicit rectangle, draw still has logical edges.
    Check a matching offset, an overrun and a double-rounding gap at 1.8x. */
 dev.ui_draw=1;dev.ui_scale=1.5f;dev.st.rs[7]=dev.st.rs[14]=dev.st.rs[52]=1;
 dev.st.rs[59]=255;dev.st.rs[168]=15;
 for(int k=0;k<3;++k){
  uint32_t rect[]={k==0?300:k==1?0:2,0,k==1?150:450,150};
  memcpy(dev.st.viewport,full,sizeof full);dev.st.rs[174]=0;
  s2r_clear(&dev,1,rect,6,0,1.0f,9);REQUIRE(s2r_ui_split());
  if(k==2)REQUIRE(U.cleared[0].x==4&&U.cleared[1].x==4);
  dev.st.rs[174]=k!=1;dev.st.scissor[0]=k==0?200:1;
  dev.st.scissor[2]=dev.st.scissor[3]=100;
  if(k==1){dev.st.viewport[2]=120;dev.st.viewport[3]=100;}
  s2r_ui_before_draw(&d,1);
  REQUIRE(s2r_ui_split()==(k==0));
  s2r_ui_release(&d);
 }
 /* A later offscreen pass invalidates private depth. The actual DS must
    already contain the clear and mesh writes, without another color draw. */
 dev.st.rs[174]=0;dev.ui_scale=1;depth_value[0]=.1f;stencil_value[0]=0;
 s2r_clear(&dev,0,NULL,6,0,1.0f,9);
 REQUIRE(s2r_ui_split()&&depth_value[0]==1.0f&&stencil_value[0]==9);
 submit_mesh(&d);
 REQUIRE(s2r_ui_split()&&colors[0]==0&&colors[1]==1&&dev.st.rs[168]==15);
 dev.rt[0]=&missing;s2r_ui_before_draw(&d,0);dev.rt[0]=&bb;s2r_ui_before_draw(&d,1);
 REQUIRE(!s2r_ui_split()&&depth_value[0]==.5f&&stencil_value[0]==10);
 s2r_ui_release(&d);dev.st.rs[7]=dev.st.rs[52]=0;
 /* Mixed-order return: a partial clear, Present and failed replacement
    must keep the original filter result. A full replacement retires it. */
 int passes[3];
 #define CHAIN() s2r_filter_chain(1170,540,2340,1080,passes)
 for(int k=0;k<2;++k){
  fsr=!k;mock_aa=k;REQUIRE(CHAIN()==2);
  s2r_ui_before_draw(&d,1);REQUIRE(s2r_ui_split()&&!CHAIN());
  s2r_ui_before_draw(&d,0);REQUIRE(!s2r_ui_split()&&!CHAIN());
  s2r_ui_presented();s2r_ui_before_clear(&d,0,1,1,clipped);REQUIRE(!CHAIN());
  fail_blit=1;s2r_blit(&z,full,&bb,full,2);REQUIRE(!CHAIN());fail_blit=0;
  if(k)s2r_blit(&z,full,&bb,full,2);else s2r_ui_before_clear(&d,0,1,0,NULL);
  REQUIRE(CHAIN()==2);s2r_ui_release(&d);
 }
 fsr=mock_aa=0;
 /* Once a second render target is bound even a UI depth clear must stay combined. */
 dev.rt[1]=&bb;s2r_ui_before_clear(&d,1,6,0,NULL);s2r_ui_before_draw(&d,1);REQUIRE(!s2r_ui_split());
 dev.rt[1]=0;
 fail_up=1;s2r_ui_before_draw(&d,1);REQUIRE(!s2r_ui_split()&&!live);
 int attempts=upscales;fail_up=0;
 for(int f=0;f<120;++f){
  for(int n=0;n<50;++n)s2r_ui_before_draw(&d,1);
  REQUIRE(!s2r_ui_split()&&upscales==attempts);s2r_ui_presented();
 }
 s2r_ui_before_draw(&d,1);REQUIRE(s2r_ui_split()&&upscales==attempts+1);s2r_ui_release(&d);
 /* no memory: the combined picture for the session, asked once */
 fail_create=1;++d.frame;s2r_ui_before_draw(&d,1);REQUIRE(!s2r_ui_split());fail_create=0;s2r_ui_before_draw(&d,1);REQUIRE(!s2r_ui_split()&&live==0);
 for(int f=0;f<250;++f)s2r_ui_presented();
 s2r_ui_before_draw(&d,1);REQUIRE(!s2r_ui_split()&&!live);
 puts("PASS interface at the display's resolution: one resize a frame, own depth, return, stable fallback until clean frames, failed allocation, no leak");return 0;}
'''
    harness = harness.replace('/* CHAIN */', chain)
    harness = harness.replace('/* SCALED */', scaled).replace('/* CLEAR */', clear).replace('/* SUBMIT */', submit)
    audio_probe.compile_probe('ui-native-resolution', harness.replace('/* RESET */', reset).replace('/* BLIT */', blit), {}, ['/wd4819'])


def filter_selection():
    # Keep the actual draw eligibility and retarget rules executable in a small host fixture.
    from check_virtual_query import function
    draw = text('android/render/s2r_draw.c')
    core = text('android/render/s2r_core.c')
    header = text('android/render/s2r_internal.h')
    variants = header[header.index('enum { S2R_UI_EASU'):header.index("/* The launcher's MSAA")]
    harness = r"""
#include <stdint.h>
#include <stdio.h>
#include <math.h>
#pragma warning(disable:4100 4127 4189 4505 4244 4210)
enum { S2R_TEX_2D, S2R_SW_ONE=5 };
""" + variants + r"""
typedef struct { int kind,render_target,depth_stencil,has_stencil,compressed_dxt,screen_sized,levels,width,height,swizzle[4];void *backend; } s2r_image;
typedef struct { uint32_t upload_run,upload_frame; } d3d_texture;
typedef struct { d3d_texture *textures[2]; uint32_t ss[2][14],rs[256];void *ps; } d3d_state;
typedef struct { d3d_state st;int ui_font;float ui_scale,ui_factor,ui_rect[4]; } device;
typedef struct { device *dev;uint32_t frame; } s2r_device;
typedef struct { int ui,instances,fog,ui_filter;float ui_clamp[4]; } s2r_draw;
typedef struct { s2r_image *img; } s2r_target;
static int selected, preserve_scaled_contents, samples, reads;
static s2r_image picture;
static float scale=1;
static int s2r_msaa_samples(void){return samples;}
static int s2_ui_filter(void){return selected;}
static s2r_image *s2r_stage_image(s2r_device *d,int i){++reads;return &picture;}
static int s2r_stage_first_level(s2r_device *d,int i,int count){return 0;}
static void s2r_targets(s2r_device *d,s2r_target *c,s2r_target *z){c->img=&picture;}
static float s2r_scale_of(s2r_image *i){return scale;}
""" + function(draw, 'static int ui_clamp_of(') + '\nstatic const char *quality_option;\n#define getenv(k) quality_option\n' + function(draw, 'static int ui_filter_of(') + function(draw, 'static int ui_linear(') + function(core, 'static s2r_image *scaled_contents(') + r"""
#define REQUIRE(x) do{if(!(x)){printf("line %d: %s\n",__LINE__,#x);return 1;}}while(0)
int main(void){
 static device dev;static s2r_draw draw;static d3d_texture t;static s2r_device d;
 d.dev=&dev;dev.st.textures[0]=&t;dev.st.ss[0][5]=dev.st.ss[0][6]=2;dev.st.rs[27]=1;
 dev.ui_rect[2]=dev.ui_rect[3]=1; dev.ui_factor=2;
 picture.width=picture.height=256;picture.levels=1;
 draw.ui=1;
 #define FILTER() ui_filter_of(&d,&draw,1)
 REQUIRE(!FILTER()&&!reads);
 int modes[]={0,S2R_UI_EASU,S2R_UI_SGSR,S2R_UI_SGSR|S2R_UI_OPAQUE,
              S2R_UI_EASU|S2R_UI_PREMUL,S2R_UI_SGSR|S2R_UI_PREMUL};
 for(int i=0;i<6;i++){
  uint64_t key=s2r_ui_variant(modes[i]);
  REQUIRE((key & S2R_VARIANT_UI)==key && (key!=0)==(i!=0));
  for(int j=0;j<i;j++)REQUIRE(key!=s2r_ui_variant(modes[j]));
 }
 selected=1;REQUIRE(FILTER()==S2R_UI_EASU);
 selected=2;REQUIRE(FILTER()==S2R_UI_SGSR);
 dev.st.rs[19]=2;dev.st.rs[20]=6;REQUIRE(FILTER()==(S2R_UI_SGSR|S2R_UI_PREMUL));
 dev.st.rs[19]=0;dev.st.rs[27]=0;REQUIRE(FILTER()==S2R_UI_SGSR);
 dev.st.rs[15]=1;REQUIRE(FILTER()==S2R_UI_SGSR);
 picture.swizzle[3]=S2R_SW_ONE;REQUIRE(FILTER()==(S2R_UI_SGSR|S2R_UI_OPAQUE));
 dev.st.rs[27]=1;dev.st.rs[15]=0;picture.swizzle[3]=0;
 REQUIRE(draw.ui_clamp[0]==0.5f/256&&draw.ui_clamp[2]==255.5f/256);
 draw.ui=0;REQUIRE(!FILTER());draw.ui=1;
 dev.ui_font=1;REQUIRE(!FILTER());dev.ui_font=0;
 dev.st.rs[7]=1;REQUIRE(!FILTER());dev.st.rs[7]=0;
 dev.ui_rect[0]=2;REQUIRE(!FILTER());dev.ui_rect[0]=0;
 t.upload_run=10;REQUIRE(!FILTER());t.upload_run=0;
 picture.render_target=1;REQUIRE(!FILTER());picture.render_target=0;
 dev.st.ss[0][5]=dev.st.ss[0][6]=1;dev.ui_scale=2;
 #define PROMOTE() (draw.ui_filter=FILTER(),ui_linear(&d,&draw,3))
 REQUIRE(PROMOTE());dev.st.ps=&dev;REQUIRE(!PROMOTE());dev.st.ps=NULL;
 dev.st.rs[19]=2;dev.st.rs[20]=6;REQUIRE(!PROMOTE());dev.st.rs[19]=0;
 quality_option="0";REQUIRE(!PROMOTE());quality_option=NULL;
 dev.ui_font=1;selected=0;REQUIRE(PROMOTE());dev.ui_font=0;REQUIRE(!PROMOTE());selected=2;
 picture.render_target=1;REQUIRE(!PROMOTE());picture.render_target=0;
 dev.st.rs[7]=1;REQUIRE(!PROMOTE());dev.st.rs[7]=0;
 t.upload_run=8;REQUIRE(!PROMOTE());t.upload_run=0;
 dev.ui_rect[3]=1.01f;REQUIRE(!PROMOTE());dev.ui_rect[3]=1.0f/256;REQUIRE(!PROMOTE());dev.ui_rect[3]=1;
 dev.st.ss[0][8]=0x40000000;REQUIRE(!PROMOTE());dev.st.ss[0][8]=0;
 picture.levels=4;dev.st.ss[0][7]=2;REQUIRE(!PROMOTE());picture.levels=1;REQUIRE(!PROMOTE());dev.st.ss[0][7]=0;
 dev.ui_factor=1;REQUIRE(!FILTER());scale=1.8f;REQUIRE(FILTER()==S2R_UI_SGSR);
 picture.backend=&picture;picture.screen_sized=1;picture.depth_stencil=picture.has_stencil=1;
 REQUIRE(!scaled_contents(&picture));preserve_scaled_contents=1;
 REQUIRE(scaled_contents(&picture)==&picture);
 samples=4;REQUIRE(!scaled_contents(&picture));
 puts("PASS UI filter eligibility, off fast path, 1:1, retained depth");return 0;}
"""
    audio_probe.compile_probe('ui-filter-selection', harness, {}, ['/wd4819'])


def guest_tiles():
    from check_virtual_query import function
    device = text('android/host/d3d9_device.c')
    harness = r"""
#include <stdint.h>
#include <assert.h>
#include <stdio.h>
#include <string.h>
typedef struct {uint16_t stream,offset;uint8_t type,method,usage,usage_index;} d3d_vertex_element;
typedef struct {int count;d3d_vertex_element elements[3];} d3d_decl;
typedef struct {uint32_t rs[210],ss[16][16];void *vs,*ps,*decl;} d3d_state;
typedef struct {const void *bytecode;uint32_t size;} d3d_shader;
static uint64_t hash;
static uint64_t s2r_fnv64(const void *p,uint32_t size){(void)p;(void)size;return hash;}
static int stories,scene,movie,observed;
static uint32_t pie_paint_window,touch_modal_window,g_ecx;
static void (*pie_paint_original)(void);
static uint32_t word(uint32_t p){return p==1?0xA0DDA24Cu:p==2?0xA0DD9274u:0;}
#define void_vm_readable(p,n) ((p)!=0)
#define MEM32(p) word(p)
#define VOID_PETSTORIES
int s2_stories_movie_visible(void){return movie;}
#define s2_is_stories() stories
#define s2_scene_painting() scene
typedef struct {d3d_state st;int rt[4],backbuffer;} d3d_device;
static d3d_device dev;
static int selected=2,reads,draws;
#define DEV (&dev)
#define COM_METHOD(a,b,c) static int draw(void)
#define D3D_OK 0
#define ARG(i) ((i)==1?4u:(i)==6?64u:0u)
#define s2_ui_filter() selected
static int cs_scene_drawing,ui_sampling_depth=1,ui_pie_depth,paint_known;
#define s2_font_drawing() 0
#define s2_scene_paint_known() paint_known
""" + function(text('android/host/sims2_settings.c'), 'int s2_ui_drawing(') + r"""
static void observe_paint(void){observed=s2_ui_drawing();}
""" + function(text('android/host/sims2_settings.c'), 'static void pie_paint(') + r"""
#define s2_font_batch() 0
static float screen_scale=1.0f;static int ui_scaled;
#define s2_ui_scaled_draw() ui_scaled
#define s2_ui_factor() 1.5
#define d3d_screen_scale_at(w,p) screen_scale
#define record_draw(d,p,s,v,c,indexed,b,start,min,...) ((void)(d),(void)(p),(void)(b),(void)(start),(void)(min),++draws)
#define ui_indexed_rect(d,b,s,l,r) ((void)(d),(void)(b),(void)(s),*(l)=0,(void)(r),++reads,1)
""" + function(text('android/host/sims2_ui_quality.c'), 'static unsigned font_ink_border(') + function(text('android/host/sims2_ui_quality.c'), 'static void font_pad_rows(') + function(device, 'static int legacy_canvas_batch(') + function(device, 'static int ui_filter_candidate(') + function(device, 'COM_METHOD(dev, DrawIndexedPrimitive, 7)') + r"""
int main(void){
 for(int i=0;i<9;i++){
  /* 3: point at 1:1 stays one draw; 6, 7: point magnified by the desktop or the UI scale is split; 8: anisotropic is not. */
  dev.st.rs[7]=i==1;dev.st.rs[52]=i==2;dev.st.ss[0][5]=i==8?3:i==3||i>5?1:2;
  screen_scale=i==6?1.8f:1.0f;ui_scaled=i==7;
  int split=!i||i==6||i==7;
  selected=i==4?0:2;dev.rt[0]=i==5;draws=reads=0;
  assert(!draw()&&draws==(split?32:1)&&reads==(split?32:0));
 }
 screen_scale=1.0f;ui_scaled=0;
 d3d_decl canvas={3,{{0,0,4,0,10,0},{0,4,1,0,5,0},{0,12,1,0,0,0}}};
 d3d_shader shader={0};hash=UINT64_C(0xfc97a04157907979);paint_known=1;
 dev.st.vs=&shader;dev.st.decl=&canvas;dev.st.rs[27]=1;dev.st.rs[19]=5;dev.st.rs[20]=6;
 for(int i=0;i<8;i++){
  dev.rt[0]=i==1;dev.st.rs[7]=i==2;dev.st.rs[52]=i==3;stories=i==4;scene=i==5;
  canvas.elements[2].type=i==6?2:1;dev.st.ps=i==7?&dev:NULL;
  assert(legacy_canvas_batch(&dev)==(i==0));
 }
 dev.st.ps=NULL;dev.st.rs[19]=2;assert(legacy_canvas_batch(&dev));
 dev.st.rs[20]=1;assert(!legacy_canvas_batch(&dev));
 dev.st.rs[27]=0;assert(legacy_canvas_batch(&dev));
 ui_sampling_depth=0;dev.st.ss[0][5]=2;draws=reads=0;
 assert(!draw()&&draws==32&&reads==32);movie=1;assert(!ui_filter_candidate(&dev));movie=0;
 hash++;assert(!legacy_canvas_batch(&dev));hash--;paint_known=0;assert(!legacy_canvas_batch(&dev));
 ui_pie_depth=1;assert(!s2_ui_drawing());paint_known=1;assert(!s2_ui_drawing());
 pie_paint_original=observe_paint;touch_modal_window=1;g_ecx=1;
 pie_paint();assert(!observed&&!s2_ui_drawing()); /* parent */
 g_ecx=2;pie_paint();assert(observed&&!s2_ui_drawing()); /* portrait child only */
 scene=1;pie_paint();assert(!observed);scene=0;
 touch_modal_window=3;pie_paint();assert(!observed);touch_modal_window=1;
 ui_pie_depth=0;pie_paint();assert(!observed&&!s2_ui_drawing());
 assert(!font_ink_border(3,5,0) && font_ink_border(3,5,3)==2);
 assert(!font_ink_border(10,40,4) && !font_ink_border(10,43,4));
 assert(font_ink_border(4,9,3)==1 && !font_ink_border(2000,12,4));
 uint8_t src[]={1,2,3,255,255,4,5,6},dst[15],expected[]={0,0,1,2,3,0,0,0,0,4,5,6,0,0,255};
 memset(dst,255,sizeof dst);
 font_pad_rows(dst,src,5,3,2,2);
 assert(!memcmp(dst,expected,sizeof dst));
 puts("PASS Legacy ink: transparent symmetric borders, source pitch and destination bounds");
 puts("PASS Legacy pie portrait scoped to child paint under the pie modal");
 puts("PASS Legacy canvas: screen fills and tiles, excludes scene, depth, stencil, other streams and editions");
 puts("PASS guest tiles: eligible 32 draws, excluded batches one draw and no rectangle reads");return 0;
}
"""
    audio_probe.compile_probe('ui-guest-tiles', harness, {})
    assert '0xA05C26CFu' in function(text('android/host/sims2_settings.c'), 'static void install_pie_paint(')
    assert 'legacy_canvas_batch(d)' in function(device, 'static void record_draw(')
    assert 'if (!a.font && ui_filter_candidate(d))' in function(device, 'static void record_draw(')
    assert 'static _Atomic int render_scale' in text('android/host/sims2_settings.c')


def option():
    spec = json.loads(text('android/port.json'))
    entry = next(o for o in spec['options'] if o['key'] == 'ui_fsr')
    assert entry['default'] == '2' and [c['value'] for c in entry['choices']] == ['0', '1', '2']
    assert entry['choices'][1]['title'] == 'FSR 1' and entry['choices'][2]['title'] == 'SGSR 1'
    for field in ('title', 'hint'):
        assert set(entry[field]) == set(spec['app']['languages']) and all(entry[field].values()), field
    policy = text('android/host/settings_policy.c')
    assert 'integer("PORT_OPTION_UI_FSR",2,0,2)' in policy, 'the game and the launcher have one default'
    for edition in ('petstories', 'lifestories'):
        assert 'return s2_policy_test_filter(s2_policy_ui_filter()); }' in text(f'android/host/{edition}_platform.c')
    assert 'ui_filter = s2_policy_ui_filter();' in text('android/host/sims2_settings.c')
    # Both launch paths export the same option used by the two settings screens.
    assert entry['defaultOffGpu'] == ['Mali-T830'] and 'only' not in entry
    assert '"ui_fsr"' in text('tools/stories_editions.py').split('shared_host_options =', 1)[1].split('}', 1)[0]
    launch = text('android/launcher/android/src/port/launcher/Launch.java')
    assert launch.count('set("PORT_OPTION_" + o.key.toUpperCase(Locale.ROOT), option(o.key));') == 2
    assert 'Launch.option(context, option)' in text('android/app/src/org/sims2/port/launcher/PortOptions.java')
    launcher = text('android/launcher/android/src/port/launcher/LauncherActivity.java')
    assert 'button.setChecked(value.equals(Launch.option(this, option)))' in launcher
    assert 'String value = Launch.option(this, option);' in launcher
    assert launcher.count('onValue(option)') == 2 and 'indexOf(option.value) > 0 ? option.value : option.choices.get(1)' in launcher
    for path in (ROOT / 'android/app/res').glob('values*/strings.xml'):
        line = next((x for x in path.read_text(encoding='utf-8').splitlines() if 'settings_edition_limits' in x), '')
        assert 'FSR' not in line, path
    header = text('android/render/sgsr1.h')
    assert 'SPDX-License-Identifier: BSD-3-Clause' in header and 'Redistributions in binary form' in header
    assert 'assets/licenses/sgsr1.txt' in text('THIRD_PARTY_NOTICES.md') and 'licenses/sgsr1.txt' in text('tools/build_game_apk.py')
    gl = text('android/render/s2r_gles.c')
    vk = text('android/render/s2r_vulkan.c')
    assert all('s2r_ui_variant(draw->ui_filter)' in backend for backend in (gl, vk))
    assert '#define S2R_UI_MODE %d' in gl and 'spec_add(m, 22, draw->ui_filter)' in vk
    print('PASS option ui_fsr: Off / FSR 1 / SGSR 1 (default except Mali-T830), all languages, explicit choices kept, licence packaged')


if __name__ == '__main__':
    atlas_edges()
    transform()
    state_machine()
    guest_tiles()
    filter_selection()
    option()
