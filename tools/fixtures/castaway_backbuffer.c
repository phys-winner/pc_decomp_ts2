/* Host fixture: real presentation allocation, CreateDevice/Reset and guest pp
 * writeback; GPU/COM transport is replaced by reference-counted host objects. */
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdarg.h>
#include <math.h>

typedef struct { int refs; void (*destroy)(void *); } void_com_object;
typedef struct { uint32_t viewport[4], scissor[4]; float viewport_z[2]; } d3d_state;
typedef struct d3d_surface {
    void_com_object com;
    uint32_t width, height;
} d3d_surface;
typedef struct {
    void_com_object com;
    uint32_t pp[14], window, d3d9, behavior, swapchain;
    int software_vp, fbo_dirty;
    d3d_surface *backbuffer, *auto_depth, *rt[4], *ds;
    d3d_state st;
    uint32_t bound[40];
} d3d_device;
static d3d_device *g_d3d_device;
static uint32_t memory[128];
static int phys_w=2400, phys_h=1080, render_scale=100, ui_scale=300, adaptive_ui=1;
static int castaway=1, fixture_input_w, fixture_input_h, device_class, resets, ui_resets;
static struct { uint32_t max_texture; } d3d_gl_limits;
static void_com_object parent={1, NULL};
static char diagnostic[512];
#define MEM32(p) memory[(p)/4]
#define COM_METHOD(a,b,c) static uint32_t a##_##b(void)
#define ARG(n) 64u
#define DEV g_d3d_device
#define THIS_ 100u
#define D3D_OK 0u
#define D3DERR_NOTAVAILABLE 1u
#define D3DUSAGE_RENDERTARGET 1u
#define D3DUSAGE_DEPTHSTENCIL 2u
#define D3DPOOL_DEFAULT 0u
#define d3d_dirty_field(d,f) ((void)(d))
static int s2_is_castaway(void) { return castaway; }
static int s2_is_isolated_stories(void) { return 0; }
static void (*s2_stories_input_backbuffer)(uint32_t,uint32_t);
static uint32_t void_window_main(void) { return 7; }
static void void_log(const char *fmt, ...) {
    if (!strstr(fmt, "requested=")) return;
    va_list ap; va_start(ap,fmt); vsnprintf(diagnostic,sizeof diagnostic,fmt,ap); va_end(ap);
}
static void void_window_client_size(uint32_t window, int *w, int *h) {
    assert(window==7); *w=1024; *h=768;
}
static void void_input_screen_size(int *w,int *h) { *w=fixture_input_w; *h=fixture_input_h; }
static uint32_t void_com_addref(void_com_object *obj) { return ++obj->refs; }
static uint32_t void_com_release(void_com_object *obj) {
    assert(obj->refs>0); int refs=--obj->refs; if(!refs) free(obj); return refs;
}
static void_com_object *void_com_host(uint32_t guest) { assert(guest==9); return &parent; }
static uint32_t void_com_wrap(void_com_object *obj, void *cls, int flags) {
    assert(cls==&device_class&&!flags); obj->refs=1; return 100;
}
static void_com_object *d3d_surface_owner(d3d_surface *s) { return &s->com; }
static d3d_surface *d3d_surface_new(d3d_device *dev,uint32_t w,uint32_t h,
        uint32_t fmt,uint32_t usage,uint32_t pool,int ms) {
    assert(dev&&w&&h&&fmt&&(usage==1||usage==2)&&!pool&&!ms);
    d3d_surface *s=calloc(1,sizeof *s); assert(s); s->com.refs=1; s->width=w; s->height=h; return s;
}
static void default_state(d3d_device *d,d3d_state *s) { assert(d); memset(s,0,sizeof *s); }
static void d3d_rt_start(void) {}
static void run_gl_init(void *arg) { *(int *)arg=1; }
static void d3d_rt_sync(void (*fn)(void *),void *arg) { fn(arg); }
static void d3d_rt_device_reset(d3d_device *d) { assert(d==g_d3d_device); ++resets; }
static void s2_ui_device_reset(int dimensions_only) { assert(dimensions_only==0||dimensions_only==1); ++ui_resets; }
static uint32_t d3d_swapchain_create(d3d_device *d) { assert(d==g_d3d_device); return 101; }
static void device_destroy(void *obj) { (void)obj; }

/* Presentation retention is outside the allocation/Reset fixture. */
static struct { d3d_device *device; uint64_t deadline; unsigned skipped,candidate,content; } scene_start;
static void scene_present_reset(void){}
/* INSERT PRODUCTION FUNCTIONS */

static void release_device(void) {
    d3d_device *d=g_d3d_device;
    for(int i=0;i<4;++i) bind_surface(&d->rt[i],NULL);
    bind_surface(&d->ds,NULL);
    void_com_release(&d->backbuffer->com);
    if(d->auto_depth) void_com_release(&d->auto_depth->com);
    free(d); g_d3d_device=NULL;
    assert(--parent.refs==1);
}
static void check_surfaces(int expected_w,int expected_h) {
    d3d_device *d=g_d3d_device;
    assert(d->pp[0]==(uint32_t)expected_w&&d->pp[1]==(uint32_t)expected_h);
    assert(MEM32(64)==d->pp[0]&&MEM32(68)==d->pp[1]);
    assert(d->backbuffer->width==d->pp[0]&&d->backbuffer->height==d->pp[1]);
    assert(d->auto_depth->width==d->pp[0]&&d->auto_depth->height==d->pp[1]);
    assert(d->rt[0]==d->backbuffer&&d->ds==d->auto_depth);
    assert(d->st.viewport[2]==d->pp[0]&&d->st.viewport[3]==d->pp[1]);
    assert(d->st.scissor[2]==d->pp[0]&&d->st.scissor[3]==d->pp[1]);
    assert(d->st.viewport_z[0]==0&&d->st.viewport_z[1]==1);
}
static void exercise(uint32_t requested_w,uint32_t requested_h,int expected_w,int expected_h) {
    memset(memory,0,sizeof memory);
    MEM32(64)=requested_w; MEM32(68)=requested_h; MEM32(64+9*4)=1; MEM32(64+10*4)=75;
    uint32_t guest=0;
    assert(d3d_device_create(9,7,0,64,&guest)==D3D_OK&&guest==100);
    check_surfaces(expected_w,expected_h);
    assert(strstr(diagnostic,"CreateDevice requested="));
    if(expected_w==2400) {
        assert(strstr(diagnostic,"effective=2400x1080 root-target=2400x1080 input=2400x1080"));
        assert(strstr(diagnostic,"screen=2400x1080 present=(0,0,2400,1080)"));
        if(render_scale==100) assert(strstr(diagnostic,"stored=2400x1080"));
        if(render_scale==33) assert(strstr(diagnostic,"stored=792x356"));
    }
    /* A later Reset can request the stock size again; correct it and its guest copy. */
    MEM32(64)=800; MEM32(68)=600;
    int normalize=0;
#ifdef VOID_HAS_CASTAWAY
    normalize=castaway;
#endif
    assert(dev_Reset()==D3D_OK);
    check_surfaces(normalize?fixture_input_w:800,normalize?fixture_input_h:600);
    assert(strstr(diagnostic,"Reset requested=800x600"));
    release_device();
}
int main(void) {
    (void)s2_is_castaway;
    s2_game_resolution(&fixture_input_w,&fixture_input_h);
#ifdef VOID_HAS_CASTAWAY
    assert(fixture_input_w==2400&&fixture_input_h==1080);
    /* No userProps.xml: guest defaults to 800x600 (observed boot trace). */
    char *text=read_text(FRESH_PROPS,NULL); assert(!text);
    exercise(800,600,2400,1080);
    /* Existing properties: execute the same production override as settings_init. */
    text=read_text(EXISTING_PROPS,NULL); assert(text);
    text=xml_set(text,"AnyString","activeDeviceDisplayMode","0x0b8bea18","2400x1080x32x60");
    int w,h;
    assert(sscanf(xml_property_value(text,"activeDeviceDisplayMode"),"%dx%d",&w,&h)==2);
    assert(strstr(text,"keepMe")&&w==fixture_input_w&&h==fixture_input_h); free(text);
    exercise((uint32_t)w,(uint32_t)h,2400,1080);
    /* Missing display entry is inserted by the existing override too. */
    text=_strdup("<cGZPropertySetString></cGZPropertySetString>"); assert(text);
    text=xml_set(text,"AnyString","activeDeviceDisplayMode","0x0b8bea18","2400x1080x32x60");
    assert(strstr(text,">2400x1080x32x60</AnyString>")); free(text);
    /* Render scale affects storage only; explicit UI scale applies in both adaptive modes. */
    render_scale=33; exercise(800,600,2400,1080); render_scale=100;
    adaptive_ui=0; s2_game_resolution(&fixture_input_w,&fixture_input_h); exercise(800,600,2400,1080);
#else
    (void)read_text; (void)xml_property_value; (void)xml_set; (void)ui_bounded_factor;
#endif
    castaway=0; s2_game_resolution(&fixture_input_w,&fixture_input_h);
    exercise(800,600,800,600); exercise(1280,720,1280,720); exercise(0,0,1024,768);
    assert(resets>0&&ui_resets>0);
#ifdef VOID_HAS_CASTAWAY
    puts("PASS production CreateDevice/Reset: CS fresh/existing/missing-mode profiles, guest pp, color/depth, viewport/scissor, fit diagnostics and Legacy dimensions");
#else
    puts("PASS production CreateDevice/Reset: Legacy-only build preserves requested dimensions and zero-size client fallback");
#endif
    return 0;
}
