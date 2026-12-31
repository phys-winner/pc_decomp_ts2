/* Rasterize larger font sources while the original font retains all logical
 * metrics, ink rectangles and clipping. Hardware font draws use private copies
 * and a separate native atlas key; software and unsupported paths stay original.
 * The original font destructor invalidates weak cache keys before pointer reuse.
 * Only active Begin/End leases retain fonts: no permanent renderer reference cycle.
 */
#include "host.h"
#include "input.h"
#include "sims2_settings.h"
#if defined(VOID_PETSTORIES) || defined(VOID_LIFESTORIES)
/* Pet Stories and Life Stories run the same original font code as Castaway.
 * stories_features.h gives the hooks below their addresses in the linked edition. */
#include "stories_features.h"
#define FONT_STORIES 1
#endif

/* One clone implementation. All editions share the method slots; the object
 * fields and the map helpers differ and are selected here. */
typedef struct {
    uint32_t font_vt, renderer_vt, canvas_vt, font_bytes;
    uint32_t f_size, f_style, f_mode, f_cp, f_gamma, f_contrast, f_xs, f_ys, f_rend, f_info, f_dim;
    uint32_t r_soft, r_canvas, r_ox, r_oy, r_node, r_empty, r_aux;
    uint32_t node_key;
    uint32_t op_new, ctor;
    uint32_t map_find, map_insert;
    uint32_t draw_site, draw_fn;
    int record_esi;
    uint32_t atlas_init;
    unsigned atlas_density_floor;
    int enhance_atlas;
} font_abi;
#ifndef FONT_STORIES
static const font_abi font_base = {
    0xA0E507ECu, 0xA0E4F09Cu, 0xA0E4ED70u, 0x190,
    0x50, 0x58, 0x64, 0x94, 0x6C, 0x70, 0x80, 0x84, 0xA4, 0x104, 0xFC,
    0x44C, 0x448, 0x450, 0x454, 0x40, 0x24, 0,
    8, 0xA0824632u, 0xA090A7DBu, 0, 0, 0xA08C2BCFu, 0xA08C2840u, 0, 0xA08C2D10u, 3, 1
};
static const font_abi font_cs = {
    0x01261D98u, 0x011F1F4Cu, 0x011F2130u, 0x15C,
    0x38, 0x40, 0x4C, 0x7C, 0x54, 0x58, 0x68, 0x6C, 0x8C, 0xEC, 0xE4,
    0x444, 0x440, 0x448, 0x44C, 0x34, 0, 0x38,
    4, 0x00CFEE2Bu, 0x00E27E14u, 0x00785090u, 0x00933C50u, 0x00933795u, 0x00933420u, 1, 0x00932D00u, 3, 1
};
#else
/* Field offsets are Castaway's: the constructor, every font, renderer and map
 * method used here are the same instructions apart from image addresses.
 * draw_site 0: the only slot-0x78 call of Draw needs no return-address tag. */
static const font_abi font_stories = {
#ifdef VOID_PETSTORIES
    0x011E7E30u, 0x01179FB4u, 0x0117A1C0u, 0x15C,
#else
    0x011331C0u, 0x010C8C2Cu, 0x010C8E10u, 0x15C,
#endif
    0x38, 0x40, 0x4C, 0x7C, 0x54, 0x58, 0x68, 0x6C, 0x8C, 0xEC, 0xE4,
    0x444, 0x440, 0x448, 0x44C, 0x34, 0, 0x38,
#ifdef VOID_PETSTORIES
    4, 0x00C8DF9Bu, 0x00DBB756u, 0x00901A80u, 0x00901FB0u, 0, 0x00901650u, 1, 0x00900F30u, 3, 1
#else
    4, 0x00C21EFBu, 0x00D4A7D5u, 0x00F86B80u, 0x008BA810u, 0, 0x008B9FE0u, 1, 0x008B98C0u, 3, 1
#endif
};
#endif
static const font_abi *font_use(void)
{
#ifdef FONT_STORIES
    return &font_stories;
#else
#ifdef VOID_HAS_CASTAWAY
    if (s2_is_castaway()) return &font_cs;
#endif
    return &font_base;
#endif
}
#ifdef FONT_STORIES
/* A new logical canvas or panel size already ends a scope (font_scope_current). */
static unsigned font_layout_epoch(void) { return 0; }
#else
static unsigned font_layout_epoch(void) { return s2_touch_layout_epoch(); }
#endif

#define FONT_CLONE_CAPACITY 16
typedef struct {
    uint32_t size,style,mode,codepage,gamma,contrast,xscale,yscale;
    char filename[512];
} font_clone_config;
typedef struct {
    uint32_t original,renderer,clone,density,pins,dead;
    font_clone_config config;
} font_clone_entry;
static font_clone_entry font_clones[FONT_CLONE_CAPACITY];
static unsigned font_clone_next;

static uint32_t font_method(uint32_t font,unsigned slot,int count,const uint32_t *args)
{
    return void_call_guest_this(MEM32(MEM32(font)+slot),font,count,args);
}

static int font_clone_configure(uint32_t original,uint32_t renderer,unsigned density,font_clone_config *out)
{
    const font_abi *abi=font_use();
    if(density<2||density>4||!original||!renderer||
        !void_vm_readable(original,abi->font_bytes)||!void_vm_writable(original,abi->font_bytes)||
        MEM32(original)!=abi->font_vt||!MEM32(original+8)||!MEM8(original+4)||
        !void_vm_readable(renderer,abi->r_oy+4)||MEM32(renderer)!=abi->renderer_vt||
        !MEM32(renderer+4)||MEM32(original+abi->f_rend)!=renderer||MEM32(original+abi->f_dim)!=32)return 0;
    memset(out,0,sizeof *out);
    out->size=MEM32(original+abi->f_size);out->style=MEM32(original+abi->f_style)&0x3C;
    out->mode=MEM32(original+abi->f_mode);out->codepage=MEM32(original+abi->f_cp);
    out->gamma=MEM32(original+abi->f_gamma);out->contrast=MEM32(original+abi->f_contrast);
    out->xscale=MEM32(original+abi->f_xs);out->yscale=MEM32(original+abi->f_ys);
    if(!out->size||out->size>2048/density||!out->mode)return 0;
    float gamma,contrast,xscale,yscale;
    memcpy(&gamma,&out->gamma,4);memcpy(&contrast,&out->contrast,4);
    memcpy(&xscale,&out->xscale,4);memcpy(&yscale,&out->yscale,4);
    if(!isfinite(gamma)||gamma<0||gamma>10||!isfinite(contrast)||contrast<-1||contrast>1||
        !isfinite(xscale)||xscale<0.01f||xscale>1000||!isfinite(yscale)||yscale<0.01f||yscale>1000)return 0;
    uint32_t string=original+12,table=MEM32(string);
    if(!table||!void_vm_readable(table,24))return 0;
    uint32_t text=void_call_guest_this(MEM32(table+20),string,0,NULL);
    for(unsigned n=0;n<sizeof out->filename;++n){
        if(!void_vm_readable(text+n,1))return 0;
        out->filename[n]=(char)MEM8(text+n);
        if(!out->filename[n])return n!=0;
    }
    return 0;
}

static void font_clone_dispose(font_clone_entry *entry)
{
    uint32_t clone=entry->clone;
    /* Forget the weak key BEFORE original destruction invokes this hook again. */
    memset(entry,0,sizeof *entry);
    if(clone){uint32_t none=0;font_method(clone,0xDC,1,&none);font_method(clone,8,0,NULL);}
}

static uint32_t font_clone_create(uint32_t original,uint32_t renderer,unsigned density,const font_clone_config *config)
{
    const font_abi *abi=font_use();
    uint32_t size=abi->font_bytes;
    uint32_t clone=void_call_guest(abi->op_new,1,&size,0); /* original cdecl operator new */
    if(!clone)return 0;
    void_call_guest_this(abi->ctor,clone,0,NULL); /* normal ctor returns only */
    font_method(clone,4,0,NULL);
    uint32_t info=MEM32(clone+abi->f_info);
    if(!info||!void_vm_readable(info,0x30)){font_method(clone,8,0,NULL);return 0;}
    uint32_t filename=original+12,scaled=config->size*density,style[2]={config->style,1};
    font_method(clone,0x58,1,&filename);
    font_method(clone,0x2C,1,&scaled);
    font_method(clone,0x20,2,style);
    font_method(clone,0x40,1,&config->mode);
    font_method(clone,0x60,1,&config->codepage);
    font_method(clone,0xDC,1,&renderer);
    int ready=font_method(clone,0xC,0,NULL)&255;
    if(ready){
        uint32_t scale[2]={config->xscale,config->yscale};
        /* This method dereferences the loaded face, so it MUST follow Init. */
        font_method(clone,0x78,2,scale);
        font_method(clone,0x48,1,&config->gamma);
        font_method(clone,0x50,1,&config->contrast);
        font_clone_config after;
        if(font_clone_configure(original,renderer,density,&after)&&!memcmp(&after,config,sizeof after))return clone;
    }
    /* Failed Init leaves initialized=false: do not rely on its UnInit to detach. */
    uint32_t none=0;font_method(clone,0xDC,1,&none);font_method(clone,8,0,NULL);return 0;
}

static uint32_t font_clone_acquire(uint32_t original,uint32_t renderer,unsigned density,unsigned *lease)
{
    void_regs saved;void_regs_save(&saved);uint32_t result=0;*lease=0;
    const font_abi *abi=font_use();
    if(!original||!void_vm_readable(original,abi->font_bytes)||MEM32(original)!=abi->font_vt||!MEM32(original+8))goto done;
    font_method(original,4,0,NULL); /* scoped lifetime, never a persistent cache ref */
    font_clone_config config;
    if(!font_clone_configure(original,renderer,density,&config))goto release;
    for(unsigned n=0;n<FONT_CLONE_CAPACITY;++n){
        font_clone_entry *entry=font_clones+n;
        if(!entry->dead&&entry->original==original&&entry->renderer==renderer&&entry->density==density&&
            !memcmp(&entry->config,&config,sizeof config)){
            ++entry->pins;*lease=n+1;result=entry->clone;goto done;
        }
    }
    for(unsigned i=0;i<FONT_CLONE_CAPACITY;++i){
        unsigned n=(font_clone_next+i)%FONT_CLONE_CAPACITY;font_clone_entry *entry=font_clones+n;
        if(entry->pins)continue;
        font_clone_dispose(entry);
        uint32_t clone=font_clone_create(original,renderer,density,&config);
        if(!clone)goto release;
        entry->original=original;entry->renderer=renderer;entry->clone=clone;entry->density=density;
        entry->pins=1;entry->config=config;font_clone_next=(n+1)%FONT_CLONE_CAPACITY;
        *lease=n+1;result=clone;goto done;
    }
release:
    font_method(original,8,0,NULL);
done:
    void_regs_load(&saved);return result;
}

static void font_clone_release(unsigned lease)
{
    if(!lease||lease>FONT_CLONE_CAPACITY)return;
    void_regs saved;void_regs_save(&saved);font_clone_entry *entry=font_clones+lease-1;
    if(entry->pins){
        uint32_t original=entry->original;
        if(!--entry->pins&&entry->dead)font_clone_dispose(entry);
        /* A last ref may run the original-font destructor hook: no entry access after. */
        font_method(original,8,0,NULL);
    }
    void_regs_load(&saved);
}

static void font_clone_drop_original(uint32_t original)
{
    void_regs saved;void_regs_save(&saved);
    for(unsigned n=0;n<FONT_CLONE_CAPACITY;++n){
        font_clone_entry *entry=font_clones+n;
        if(entry->original==original){entry->dead=1;if(!entry->pins)font_clone_dispose(entry);}
    }
    void_regs_load(&saved);
}



#define FONT_SCOPE_MAX 8
#define FONT_DRAW_MAX 4
#define FONT_GLYPHS_MAX 256
typedef struct {
    uint32_t renderer,font,canvas,software,offset_x,offset_y;
    int retained,font_retained;
} font_renderer_state;
typedef struct {
    uint32_t renderer,original,target,canvas,clone,clone_node,epoch;
    unsigned lease;
    int width,height,physical_width,physical_height;
    font_renderer_state parent;
} font_scope;
typedef struct {uint32_t renderer,canvas,font,records,count;} font_draw_scope;
static _Thread_local font_scope font_scopes[FONT_SCOPE_MAX];
static _Thread_local unsigned font_scope_count,font_overflow,font_draw_count;
static _Thread_local font_renderer_state font_overflow_state[FONT_SCOPE_MAX];
static _Thread_local unsigned font_overflow_states;
static _Thread_local unsigned font_batch_depth; /* any glyph draw, at the original density too */
static _Thread_local font_draw_scope font_draw_scopes[FONT_DRAW_MAX];
static uint32_t font_logged_clones[8];
static unsigned font_clone_log_count,font_draw_log_count;
static int font_trace_enabled(void)
{
    const char *value=getenv("PORT_OPTION_FONT_TRACE");
    return value&&*value=='1';
}

static int font_quality_enabled(void)
{
    const char *value=getenv("PORT_OPTION_FONT_QUALITY");
    return !value||*value!='0';
}
void sub_A08C2670_lifted(void);
void sub_A08C2840_lifted(void);
void sub_A08C27E0_lifted(void);
void sub_A08BB970_lifted(void);
void sub_A090A94E_lifted(void);
#ifdef VOID_HAS_CASTAWAY
void sub_00932F60_lifted(void);
void sub_00932B30_lifted(void);
void sub_00933420_lifted(void);
void sub_009367D0_lifted(void);
void sub_00E26408_lifted(void);
#endif
static void font_begin_lifted(void)
{
#ifdef VOID_HAS_CASTAWAY
    if(s2_is_castaway()){sub_00932F60_lifted();return;}
#endif
    sub_A08C2670_lifted();
}
static void font_end_lifted(void)
{
#ifdef VOID_HAS_CASTAWAY
    if(s2_is_castaway()){sub_00932B30_lifted();return;}
#endif
    sub_A08C27E0_lifted();
}
static void font_draw_lifted(void)
{
#ifdef VOID_HAS_CASTAWAY
    if(s2_is_castaway()){sub_00933420_lifted();return;}
#endif
    sub_A08C2840_lifted();
}
static void font_atlas_lifted(void)
{
#ifdef VOID_HAS_CASTAWAY
    if(s2_is_castaway()){sub_009367D0_lifted();return;}
#endif
    sub_A08BB970_lifted();
}
static void font_dtor_lifted(void)
{
#ifdef VOID_HAS_CASTAWAY
    if(s2_is_castaway()){sub_00E26408_lifted();return;}
#endif
    sub_A090A94E_lifted();
}
static uint32_t font_existing_cache(uint32_t renderer,uint32_t font);
static uint32_t font_select_cache(uint32_t renderer,uint32_t font);

static int font_renderer_valid(uint32_t renderer)
{
    const font_abi *abi=font_use();
    return renderer&&void_vm_readable(renderer,abi->r_oy+4)&&void_vm_writable(renderer,abi->r_oy+4)&&MEM32(renderer)==abi->renderer_vt;
}
static int font_canvas_ref(uint32_t canvas,unsigned slot)
{
    if(!canvas||!void_vm_readable(canvas,4)||!void_vm_readable(MEM32(canvas),12))return 0;
    void_call_guest_this(MEM32(MEM32(canvas)+slot),canvas,0,NULL);return 1;
}
static void font_renderer_save(font_renderer_state *state,uint32_t renderer)
{
    memset(state,0,sizeof *state);if(!font_renderer_valid(renderer))return;
    const font_abi *abi=font_use();
    state->renderer=renderer;uint32_t node=MEM32(renderer+abi->r_node);state->canvas=MEM32(renderer+abi->r_canvas);
    uint32_t empty=abi->r_empty?MEM32(renderer+abi->r_empty):0;
    if(node!=empty&&void_vm_readable(node,12)){
        uint32_t font=MEM32(node+abi->node_key);
        if(font&&void_vm_readable(font,abi->font_bytes)&&MEM32(font)==abi->font_vt&&MEM32(font+8)){
            state->font=font;font_method(font,4,0,NULL);state->font_retained=1;
        }
    }
    state->software=MEM8(renderer+abi->r_soft);state->offset_x=MEM32(renderer+abi->r_ox);state->offset_y=MEM32(renderer+abi->r_oy);
    state->retained=font_canvas_ref(state->canvas,4);
}
static void font_renderer_restore(font_renderer_state *state)
{
    const font_abi *abi=font_use();
    uint32_t renderer=state->renderer;
    if(font_renderer_valid(renderer)){
        uint32_t current=MEM32(renderer+abi->r_canvas);
        if(current!=state->canvas&&(!state->canvas||state->retained)){
            if(current)font_canvas_ref(current,8);
            if(!font_renderer_valid(renderer)||MEM32(renderer+abi->r_canvas)!=current)goto release;
            MEM32(renderer+abi->r_canvas)=state->canvas;state->retained=0; /* transfer held reference */
        }
        const font_abi *abi=font_use();
        uint32_t empty=abi->r_empty?MEM32(renderer+abi->r_empty):0;
        uint32_t node=state->font?font_select_cache(renderer,state->font):empty;
        if(!font_renderer_valid(renderer))goto release;
        MEM32(renderer+abi->r_node)=node?node:empty;
        if(abi->r_aux)MEM32(renderer+abi->r_aux)=renderer+0x20;
        MEM8(renderer+abi->r_soft)=state->software;
        MEM32(renderer+abi->r_ox)=state->offset_x;MEM32(renderer+abi->r_oy)=state->offset_y;
    }
release:
    if(state->retained)font_canvas_ref(state->canvas,8);
    uint32_t font=state->font;int release_font=state->font_retained;memset(state,0,sizeof *state);
    if(release_font)font_method(font,8,0,NULL);
}
static int font_scope_current(font_scope *scope)
{
    int w,h,pw,ph;void_input_screen_size(&w,&h);s2_physical_size(&pw,&ph);
    if(!scope->lease||scope->lease>FONT_CLONE_CAPACITY)return 0;
    font_clone_entry *entry=font_clones+scope->lease-1;font_clone_config config;
    return entry->pins&&!entry->dead&&entry->original==scope->original&&entry->clone==scope->clone&&
        font_renderer_valid(scope->renderer)&&scope->epoch==font_layout_epoch()&&
        w==scope->width&&h==scope->height&&pw==scope->physical_width&&ph==scope->physical_height&&
        font_clone_configure(scope->original,scope->renderer,entry->density,&config)&&!memcmp(&config,&entry->config,sizeof config);
}
static int font_scope_hardware(font_scope *scope)
{
    const font_abi *abi=font_use();
    return font_renderer_valid(scope->renderer)&&!MEM8(scope->renderer+abi->r_soft)&&
        MEM32(scope->renderer+abi->r_canvas)==scope->canvas&&scope->canvas&&
        void_vm_readable(scope->canvas,4)&&MEM32(scope->canvas)==abi->canvas_vt;
}
static int font_scale_representable(uint32_t original,unsigned density)
{
    const font_abi *abi=font_use();
    if(!original||!void_vm_readable(original,abi->font_bytes)||MEM32(original)!=abi->font_vt)return 0;
    float x,y;uint32_t xb=MEM32(original+abi->f_xs),yb=MEM32(original+abi->f_ys);
    memcpy(&x,&xb,4);memcpy(&y,&yb,4);float size=(float)MEM32(original+abi->f_size)*density;
    float mx=(x*65536.0f)*size,my=(y*65536.0f)*size;
    return isfinite(mx)&&isfinite(my)&&mx>=0&&my>=0&&mx<2147483648.0f&&my<2147483648.0f;
}
static unsigned font_density(int width,int height,int pw,int ph)
{
    if(width<=0||height<=0||pw<=0||ph<=0)return 1;
    unsigned n=(int64_t)pw*height<=(int64_t)ph*width?
        (unsigned)(((int64_t)pw+width-1)/width):(unsigned)(((int64_t)ph+height-1)/height);
    return n>4?4:n;
}
/* A glyph is magnified by the panel-to-canvas ratio (Pet and Life Stories draw a smaller desktop) and
 * by the interface factor (Legacy scales its quads in the guest, the others in the renderer). */
static double font_magnification(int width,int height,int pw,int ph)
{
    double x=width>0&&pw>0?(double)pw/width:1,y=height>0&&ph>0?(double)ph/height:1;
    double ratio=x<y?x:y,factor=s2_ui_factor();
    return (ratio>1?ratio:1)*(factor>1?factor:1);
}
static unsigned font_density_for(int width,int height,int pw,int ph)
{
    unsigned n=font_density(width,height,pw,ph);
    double scale=font_magnification(width,height,pw,ph);
    if(scale>1.001){
        /* Bilinear filtering covers at most two source texels per pixel.
         * Stay within that footprint instead of rounding above it. */
        unsigned scaled=(unsigned)(font_quality_enabled()?floor(scale*2.0+1e-6):ceil(scale-1e-3));
        if(scaled>n)n=scaled;
    }
    n=n>4?4:n;
    static double logged_scale;static unsigned logged_density; /* one line per change */
    if(n!=logged_density||fabs(scale-logged_scale)>.005){
        logged_scale=scale;logged_density=n;
        void_log("[ui-quality] glyph density %u for UI magnification %.3f (canvas %dx%d, panel %dx%d)",n,scale,width,height,pw,ph);
    }
    return n;
}
static void font_cs_installed(unsigned density,const char *reason)
{
#if defined(VOID_HAS_CASTAWAY) || defined(FONT_STORIES)
    static int once;
    if(s2_edition()->id==S2_EDITION_BASE||once)return;
    /* A software or not-yet-scaled Begin is not the attempt that clones. */
    if(density<2)return;
    once=1;
    void_log("[ui-font] %s binding installed density=%u reason=%s",s2_is_castaway()?"cs":"stories",density,reason);
#else
    (void)density;(void)reason;
#endif
}
static uint32_t font_existing_cache(uint32_t renderer,uint32_t font)
{
    const font_abi *abi=font_use();
    if(abi->map_find){
        uint32_t stack=g_esp;if(stack<0x1000Cu||!void_vm_writable(stack-12,12))return 0;
        uint32_t scratch=stack-12,previous[3];memcpy(previous,GPTR(scratch),12);g_esp=scratch;
        MEM32(scratch)=0;MEM32(scratch+4)=0;MEM32(scratch+8)=font;
        uint32_t args[2]={scratch,scratch+8};
        uint32_t result=void_call_guest_this(abi->map_find,renderer+32,2,args);
        uint32_t node=MEM32(scratch);
        int valid=result==scratch&&node&&void_vm_readable(node,12)&&MEM32(node+abi->node_key)==font&&font_renderer_valid(renderer);
        memcpy(GPTR(scratch),previous,12);g_esp=stack;return valid?node:0;
    }
#ifdef FONT_STORIES
    return 0;
#else
    uint32_t stack=g_esp;if(stack<0x1000Cu||!void_vm_writable(stack-12,12))return 0;
    uint32_t scratch=stack-12,previous[3];memcpy(previous,GPTR(scratch),12);g_esp=scratch;
    MEM32(scratch+8)=font;uint32_t args[3]={scratch,scratch+8,font};
    uint32_t result=void_call_guest_this(0xA015AC20u,renderer+32,3,args);
    uint32_t node=MEM32(scratch+4);
    int valid=result==scratch&&node&&void_vm_readable(node,0x2C)&&MEM32(node+8)==font&&font_renderer_valid(renderer);
    memcpy(GPTR(scratch),previous,12);g_esp=stack;return valid?node:0;
#endif
}
static uint32_t font_select_cache(uint32_t renderer,uint32_t font)
{
    const font_abi *abi=font_use();
    if(abi->map_find){
        uint32_t node=font_existing_cache(renderer,font);
        if(!node){
            uint32_t stack=g_esp;if(stack<0x1000Cu||!void_vm_writable(stack-12,12))return 0;
            uint32_t scratch=stack-12,previous[3];memcpy(previous,GPTR(scratch),12);g_esp=scratch;
            MEM32(scratch+8)=font;uint32_t key=scratch+8;
            void_call_guest_this(abi->map_insert,renderer+32,1,&key);
            memcpy(GPTR(scratch),previous,12);g_esp=stack;
            node=font_existing_cache(renderer,font);
        }
        if(!node||!font_renderer_valid(renderer))return 0;
        MEM32(renderer+abi->r_node)=node;
        if(abi->r_aux)MEM32(renderer+abi->r_aux)=renderer+0x20;
        return node;
    }
#ifdef FONT_STORIES
    return 0;
#else
    uint32_t stack=g_esp;if(stack<0x1000Cu||!void_vm_writable(stack-12,12))return 0;
    uint32_t scratch=stack-12,previous[3];memcpy(previous,GPTR(scratch),12);g_esp=scratch;
    MEM32(scratch+8)=font;uint32_t args[2]={scratch,scratch+8};
    uint32_t result=void_call_guest_this(0xA08C33C0u,renderer+32,2,args);
    uint32_t node=MEM32(scratch);
    int valid=result==scratch&&node&&void_vm_readable(node,0x2C)&&MEM32(node+8)==font&&font_renderer_valid(renderer);
    memcpy(GPTR(scratch),previous,12);g_esp=stack;
    if(!valid||font_existing_cache(renderer,font)!=node)return 0;
    MEM32(renderer+abi->r_node)=node; /* exact original Begin selection field, fresh map membership */
    return node;
#endif
}

void sub_A08C2670(void)
{
    void_regs entry;void_regs_save(&entry);
    uint32_t renderer=g_ecx,original=ARG(0),target=ARG(1);
    if(font_scope_count==FONT_SCOPE_MAX||font_overflow){
        if(!font_overflow){
            font_overflow_states=0;uint32_t seen[FONT_SCOPE_MAX];unsigned seen_count=0;
            for(unsigned n=font_scope_count;n>0;--n){
                font_scope *parent=font_scopes+n-1;uint32_t r=parent->renderer;int duplicate=0;
                for(unsigned k=0;k<seen_count;++k)if(seen[k]==r)duplicate=1;
                if(duplicate)continue;seen[seen_count++]=r;
                if(parent->clone_node)font_renderer_save(font_overflow_state+font_overflow_states++,r);
            }
        }
        ++font_overflow;void_regs_load(&entry);font_begin_lifted();
        void_regs result;void_regs_save(&result);
        if(!(g_eax&255)&&!--font_overflow){
            for(unsigned n=0;n<font_overflow_states;++n)font_renderer_restore(font_overflow_state+n);
            font_overflow_states=0;
        }
        void_regs_load(&result);return;
    }
    font_scope *scope=font_scopes+font_scope_count++;memset(scope,0,sizeof *scope);
    scope->renderer=renderer;scope->original=original;scope->target=target;
    for(unsigned n=font_scope_count-1;n>0;--n)if(font_scopes[n-1].renderer==renderer){
        if(font_scopes[n-1].clone_node)font_renderer_save(&scope->parent,renderer);break;
    }
    void_regs_load(&entry);font_begin_lifted();
    void_regs result;void_regs_save(&result);
    if(!(g_eax&255)){
        if(scope->parent.renderer)font_renderer_restore(&scope->parent);
        --font_scope_count;void_regs_load(&result);return;
    }
    const font_abi *abi=font_use();
    const char *cs_reason=NULL;
    unsigned cs_density=0;
    if(font_renderer_valid(renderer)&&!MEM8(renderer+abi->r_soft)){
        scope->canvas=MEM32(renderer+abi->r_canvas);scope->epoch=font_layout_epoch();
        void_input_screen_size(&scope->width,&scope->height);s2_physical_size(&scope->physical_width,&scope->physical_height);
        unsigned density=font_density_for(scope->width,scope->height,scope->physical_width,scope->physical_height);
        cs_density=density;
        if(font_scope_hardware(scope)&&font_scale_representable(original,density))
            scope->clone=font_clone_acquire(original,renderer,density,&scope->lease);
        if(scope->clone&&font_scope_current(scope)&&font_scope_hardware(scope))
            scope->clone_node=font_select_cache(renderer,scope->clone);
        if(!scope->clone_node){
            if(scope->lease)font_clone_release(scope->lease);
            scope->clone=scope->lease=0;
            if(density<2)cs_reason="density";
            else if(!font_scope_hardware(scope))cs_reason="canvas";
            else if(!font_scale_representable(original,density))cs_reason="scale";
            else if(!scope->clone)cs_reason="acquire";
            else cs_reason="cache";
        }else if(font_clone_log_count<8){
            cs_reason="clone";
            int seen=0;for(unsigned n=0;n<font_clone_log_count;++n)if(font_logged_clones[n]==scope->clone)seen=1;
            if(!seen){font_logged_clones[font_clone_log_count++]=scope->clone;
                void_log("[ui-font] clone originalSize=%u cloneSize=%u density=%u hardware=1",
                    MEM32(original+abi->f_size),MEM32(scope->clone+abi->f_size),density);}
        }else cs_reason="clone";
    }else cs_reason=font_renderer_valid(renderer)?"software":"renderer";
    font_cs_installed(cs_density,cs_reason?cs_reason:"begin");
    if(font_trace_enabled()){
        uint32_t canvas=font_renderer_valid(renderer)?MEM32(renderer+abi->r_canvas):0;
        uint32_t canvas_vt=canvas&&void_vm_readable(canvas,4)?MEM32(canvas):0;
        static struct {uint32_t font,target_vt,canvas_vt,density;} seen[64];static unsigned seen_count;
        int found=0;for(unsigned n=0;n<seen_count;++n)if(seen[n].font==original&&
            seen[n].target_vt==MEM32(target)&&seen[n].canvas_vt==canvas_vt&&seen[n].density==cs_density)found=1;
        if(!found&&seen_count<64){
            seen[seen_count].font=original;seen[seen_count].target_vt=MEM32(target);
            seen[seen_count].canvas_vt=canvas_vt;seen[seen_count++].density=cs_density;
            void_log("[ui-font-trace] begin font=%08X size=%u mode=%u renderer=%08X target=%08X vt=%08X canvas=%08X cvt=%08X density=%u reason=%s",
                original,MEM32(original+abi->f_size),MEM32(original+abi->f_mode),renderer,target,MEM32(target),canvas,canvas_vt,
                cs_density,cs_reason?cs_reason:"begin");}
    }
    void_regs_load(&result);
}

void sub_A08C27E0(void)
{
    uint32_t renderer=g_ecx,original=ARG(0),target=ARG(1);
    font_end_lifted();void_regs result;void_regs_save(&result);
    if(font_overflow){
        if(!--font_overflow){for(unsigned n=0;n<font_overflow_states;++n)font_renderer_restore(font_overflow_state+n);font_overflow_states=0;}
    }else if(font_scope_count){
        font_scope *scope=font_scopes+font_scope_count-1;
        if(scope->renderer==renderer&&scope->original==original&&scope->target==target){
            if(scope->parent.renderer)font_renderer_restore(&scope->parent);
            if(scope->lease)font_clone_release(scope->lease);
            memset(scope,0,sizeof *scope);--font_scope_count;
        }
    }
    void_regs_load(&result);
}

/* Integer ink bounds round outwards. Centre narrow stems with transparent
 * columns in the bitmap itself. The guest draws the full original rectangle,
 * so shrinking the texture transform instead would sample adjacent glyphs.
 * Keep equal borders, leaving at most one texel of rounding. */
static unsigned font_ink_border(int64_t width,unsigned bitmap,unsigned density)
{
    if(density<2||width<=0||width>4096||density>4096)return 0;
    unsigned target=(unsigned)width*density;
    return target<=4096&&target>bitmap ? (target-bitmap)/2 : 0;
}

static void font_pad_rows(uint8_t *dst,const uint8_t *src,unsigned pitch,unsigned width,unsigned height,unsigned border)
{
    unsigned stride=width+2*border;
    for(unsigned y=0;y<height;++y){
        memset(dst,0,border);
        memcpy(dst+border,src+(size_t)y*pitch,width);
        memset(dst+border+width,0,border);
        dst+=stride;
    }
}

static uint32_t font_high_records(font_scope *scope,uint32_t records,unsigned count,uint32_t *padded)
{
    if(!count||count>FONT_GLYPHS_MAX||!void_vm_readable(records,count*36))return 0;
    uint32_t scratch=void_galloc(count*36);if(!scratch)return 0;
    memcpy(GPTR(scratch),GPTR(records),count*36);
    for(unsigned n=0;n<count;++n){
        uint32_t record=scratch+n*36,code=MEM32(record+32);
        if(code>0xFFFFu)goto fail;
        uint32_t glyph=font_method(scope->clone,0xF8,1,&code);
        if(!glyph||!void_vm_readable(glyph,24))goto fail;
        MEM32(record+16)=glyph; /* deferred CPU pointer conversion until all glyph loads finish */
    }
    uint32_t cache=font_method(scope->clone,0xF4,0,NULL);
    if(!cache||!void_vm_readable(cache,20))goto fail;
    uint32_t pixels=MEM32(cache+4),pitch=MEM32(cache+16),cache_width=MEM32(cache+8),cache_height=MEM32(cache+12);
    if(!cache_width||!cache_height||pitch<cache_width)goto fail;
    unsigned density=0,borders[FONT_GLYPHS_MAX],total=0;
#ifndef FONT_STORIES
    if(font_use()==&font_base)density=font_clones[scope->lease-1].density;
#endif
    for(unsigned n=0;n<count;++n){
        uint32_t record=scratch+n*36,glyph=MEM32(record+16);
        if(!void_vm_readable(glyph,24))goto fail;
        int64_t width=(int64_t)(int32_t)MEM32(glyph+8)-(int32_t)MEM32(glyph);
        int64_t height=(int64_t)(int32_t)MEM32(glyph+12)-(int32_t)MEM32(glyph+4);
        int64_t left=(int32_t)MEM32(glyph),top=(int32_t)MEM32(glyph+4);
        int64_t ink_width=(int64_t)(int32_t)MEM32(record+8)-(int32_t)MEM32(record);
        int64_t ink_height=(int64_t)(int32_t)MEM32(record+12)-(int32_t)MEM32(record+4);
        if(width<=0||height<=0||width>4096||height>4096||left<0||top<0||
            (uint64_t)left+(uint64_t)width>cache_width||(uint64_t)top+(uint64_t)height>cache_height||
            ink_width<=0||ink_height<=0)goto fail;
        uint64_t pointer=(uint64_t)pixels+(uint64_t)top*pitch+(uint64_t)left;
        uint64_t bytes=(uint64_t)(height-1)*pitch+(uint64_t)width;
        if(pointer>0xFFFFFFFFu||bytes>0xFFFFFFFFu||!void_vm_readable((uint32_t)pointer,(uint32_t)bytes))goto fail;
        MEM32(record+16)=(uint32_t)pointer;MEM32(record+20)=pitch;
        MEM32(record+24)=(uint32_t)width;MEM32(record+28)=(uint32_t)height;
        borders[n]=font_ink_border(ink_width,(unsigned)width,density);
        if(borders[n]){
            total+=((unsigned)width+2*borders[n])*(unsigned)height;
            if(total>4u*1024*1024)goto fail;
        }
        if(font_draw_log_count<16){++font_draw_log_count;
            void_log("[ui-font] source ink=%lldx%lld bitmap=%lldx%lld atlas=%ux%u hardware=1",
                (long long)ink_width,(long long)ink_height,(long long)width,(long long)height,MEM32(cache+8),MEM32(cache+12));}
    }
    if(total){
        uint32_t dst=void_galloc(total);if(!dst)goto fail;
        *padded=dst;
        for(unsigned n=0;n<count;++n)if(borders[n]){
            uint32_t record=scratch+n*36,width=MEM32(record+24),height=MEM32(record+28);
            uint32_t stride=width+2*borders[n];
            font_pad_rows(GPTR(dst),GPTR(MEM32(record+16)),pitch,width,height,borders[n]);
            MEM32(record+16)=dst;MEM32(record+20)=MEM32(record+24)=stride;
            dst+=stride*height;
        }
    }
    return scratch;
fail:
    void_gfree(scratch);return 0;
}
static int font_high_fits_atlas(uint32_t renderer,uint32_t records,unsigned count)
{
    uint32_t atlas=MEM32(renderer+16);
    if(!atlas||!void_vm_readable(atlas,4)||!void_vm_readable(MEM32(atlas),44))return 0;
    uint32_t table=MEM32(atlas);
    uint32_t width=void_call_guest_this(MEM32(table+36),atlas,0,NULL);
    uint32_t height=void_call_guest_this(MEM32(table+40),atlas,0,NULL);
    if(!width||!height||width>8192||height>8192||!font_renderer_valid(renderer)||MEM32(renderer+16)!=atlas)return 0;
    for(unsigned n=0;n<count;++n)if(MEM32(records+n*36+24)>width||MEM32(records+n*36+28)>height)return 0;
    return 1;
}

void sub_A08C2840(void)
{
    void_regs entry;void_regs_save(&entry);
    uint32_t renderer=g_ecx,original=ARG(0),target=ARG(1),records=ARG(2),count=ARG(3);
    font_scope *scope=!font_overflow&&font_scope_count?font_scopes+font_scope_count-1:NULL;
    uint32_t scratch=0,padded=0,slot=g_esp+12,font_slot=g_esp+4;int dispatch=1;
    if(scope&&scope->clone_node&&scope->renderer==renderer&&scope->original==original&&scope->target==target&&
        font_draw_count<FONT_DRAW_MAX&&font_scope_current(scope)&&font_scope_hardware(scope)&&
        font_select_cache(renderer,scope->clone)){
        scratch=font_high_records(scope,records,count,&padded);
        if(scratch&&(!font_high_fits_atlas(renderer,scratch,count)||!font_scope_current(scope)||!font_scope_hardware(scope)||
            !font_select_cache(renderer,scope->clone))){
            void_gfree(scratch);scratch=0;
        }
    }
    if(font_trace_enabled()){
        static uint64_t seen[128];static unsigned seen_count;
        uint64_t key=((uint64_t)original<<32)|((uint64_t)count<<1)|(scratch!=0);
        int found=0;for(unsigned n=0;n<seen_count;++n)if(seen[n]==key)found=1;
        if(!found&&seen_count<128){seen[seen_count++]=key;
            void_log("[ui-font-trace] draw font=%08X count=%u scope=%u clone=%08X high=%u code=%04X",
                original,count,font_scope_count,scope?scope->clone:0,scratch!=0,count?MEM32(records+32):0);}

    }
    if(scratch){
        font_draw_scope *draw=font_draw_scopes+font_draw_count++;
        const font_abi *abi=font_use();
        draw->renderer=renderer;draw->canvas=MEM32(renderer+abi->r_canvas);draw->font=scope->clone;draw->records=scratch;draw->count=count;
        MEM32(slot)=scratch;MEM32(font_slot)=scope->clone; /* miss packer keys by Draw's font argument */
    }else if(scope&&scope->clone_node&&font_renderer_valid(renderer)&&!MEM8(renderer+font_use()->r_soft))
        dispatch=font_select_cache(renderer,original)!=0; /* low records must never hit an unverified high-font key */
    void_regs_load(&entry);
    if(dispatch){++font_batch_depth;font_draw_lifted();--font_batch_depth;}
    else{
        g_eax&=~255u;g_esp+=32; /* original thiscall7 failure return, no unsafe draw */
        if(font_draw_log_count<16){++font_draw_log_count;void_log("[ui-font] draw skipped: original font key unavailable");}
    }
    void_regs result;void_regs_save(&result);
    if(padded)void_gfree(padded);
    if(scratch){--font_draw_count;memset(font_draw_scopes+font_draw_count,0,sizeof *font_draw_scopes);MEM32(slot)=records;MEM32(font_slot)=original;void_gfree(scratch);}
    if(font_draw_count&&scope&&font_scope_current(scope)&&font_scope_hardware(scope)){
        font_draw_scope *parent=font_draw_scopes+font_draw_count-1;
        if(parent->renderer==renderer&&parent->canvas==MEM32(renderer+font_use()->r_canvas))font_select_cache(renderer,parent->font);
    }
    void_regs_load(&result);
}

void sub_A08BB970(void)
{
    uint32_t arguments[5],sp=g_esp;int changed=0;
    font_draw_scope *draw=font_draw_count?font_draw_scopes+font_draw_count-1:NULL;
    const font_abi *abi=font_use();
    uint32_t record=abi->record_esi?g_esi:g_edi;
    if(draw&&MEM32(sp)==(abi->draw_site?abi->draw_site:0xDEAD0000u)&&g_cur_func==abi->draw_fn&&g_ecx==draw->canvas&&
        font_renderer_valid(draw->renderer)&&MEM32(draw->renderer+abi->r_canvas)==draw->canvas&&
        void_vm_readable(draw->canvas,4)&&MEM32(draw->canvas)==abi->canvas_vt&&ARG(0)==MEM32(draw->renderer+16)&&
        record>=draw->records&&(record-draw->records)%36==0&&(record-draw->records)/36<draw->count){
        int64_t width=(int64_t)(int32_t)MEM32(record+8)-(int32_t)MEM32(record);
        int64_t height=(int64_t)(int32_t)MEM32(record+12)-(int32_t)MEM32(record+4);
        uint32_t high_width=MEM32(record+24),high_height=MEM32(record+28);
        if(width>0&&height>0&&high_width&&high_height&&high_width<=4096&&high_height<=4096){
            for(unsigned n=0;n<5;++n)arguments[n]=MEM32(sp+4+n*4);
            float tx,ty;memcpy(&tx,arguments+1,4);memcpy(&ty,arguments+2,4);
            float sx=(float)width/high_width,sy=(float)height/high_height;
            float left=(float)(int32_t)MEM32(record),top=(float)(int32_t)MEM32(record+4);
            tx=left-sx*(left-tx);ty=top-sy*(top-ty);
            if(isfinite(tx)&&isfinite(ty)&&isfinite(sx)&&isfinite(sy)){
                memcpy(GPTR(sp+8),&tx,4);memcpy(GPTR(sp+12),&ty,4);
                memcpy(GPTR(sp+16),&sx,4);memcpy(GPTR(sp+20),&sy,4);changed=1;
                if(font_trace_enabled()){
                    static unsigned scales;if(scales++<16)void_log("[ui-font-trace] atlas record=%08X ink=%lldx%lld bitmap=%ux%u scale=%.4f,%.4f",
                        record,(long long)width,(long long)height,high_width,high_height,sx,sy);
                }
            }
        }
    }
    if(font_trace_enabled()){
        static unsigned missed;
        if(draw&&!changed&&missed++<16)void_log("[ui-font-trace] atlas missed site=%08X caller=%08X canvas=%08X expected=%08X record=%08X range=%08X+%u",
            MEM32(sp),g_cur_func,g_ecx,draw->canvas,record,draw->records,draw->count);
    }
    /* The value on the stack is only a call-site tag. Base's atlas `ret`
     * discards it and returns in C. Castaway's `ret` jumps to any address
     * other than the sentinel, and 0x00933795 is not a function entry. */
    if(MEM32(sp)!=0xDEAD0000u)MEM32(sp)=0xDEAD0000u;
    font_atlas_lifted();
    if(changed)for(unsigned n=0;n<5;++n)MEM32(sp+4+n*4)=arguments[n];
}

void sub_A090A94E(void)
{
    void_regs entry;void_regs_save(&entry);font_clone_drop_original(g_ecx);void_regs_load(&entry);
    font_dtor_lifted();
}

int s2_font_drawing(void) { return font_draw_count!=0; }
int s2_font_batch(void) { return font_batch_depth!=0; }

#ifdef VOID_HAS_CASTAWAY
void sub_00932F60(void) { sub_A08C2670(); }
void sub_00932B30(void) { sub_A08C27E0(); }
void sub_00933420(void) { sub_A08C2840(); }
void sub_009367D0(void) { sub_A08BB970(); }
void sub_00E26408(void) { sub_A090A94E(); }
#endif

#ifndef FONT_STORIES
/* Observe both the direct CPU renderer and hardware's offscreen fallback.
 * This also records the owning renderer, which distinguishes those paths. */
static void font_software_trace(void)
{
    if(!font_trace_enabled())return;
    const font_abi *abi=font_use();
    uint32_t original=ARG(0),target=ARG(1),records=ARG(2),count=ARG(3);
    if(!original||!target||!void_vm_readable(original,abi->font_bytes)||
        !void_vm_readable(target,4)||MEM32(original)!=abi->font_vt)return;
    uint32_t target_vt=MEM32(target);
    static struct {uint32_t font,target_vt,count;} seen[128];static unsigned seen_count;
    for(unsigned n=0;n<seen_count;++n)if(seen[n].font==original&&seen[n].target_vt==target_vt&&seen[n].count==count)return;
    if(seen_count==128)return;
    seen[seen_count].font=original;seen[seen_count].target_vt=target_vt;seen[seen_count++].count=count;
    uint32_t code=count&&void_vm_readable(records,36)?MEM32(records+32):0;
    void_log("[ui-font-trace] cpu font=%08X size=%u mode=%u renderer=%08X owner=%08X target=%08X vt=%08X count=%u code=%04X caller=%08X",
        original,MEM32(original+abi->f_size),MEM32(original+abi->f_mode),g_ecx,MEM32(original+abi->f_rend),
        target,target_vt,count,code,g_cur_func);
}
void sub_A090C0AF_lifted(void);
void sub_A090C0AF(void) { font_software_trace();sub_A090C0AF_lifted(); }
#ifdef VOID_HAS_CASTAWAY
void sub_00E25114_lifted(void);
void sub_00E25114(void) { font_software_trace();sub_00E25114_lifted(); }
#endif
#endif

/* GZ's font atlas initializer requests RGBA4444 even for supersampled fonts.
 * Keep the rasterizer's full alpha range, and room for the denser glyphs.
 * Both games call the same four-argument bitmap interface at this boundary. */
static void font_atlas_bitmap_init(void (*lifted)(void))
{
    uint32_t sp=g_esp,args[4];
    for(unsigned n=0;n<4;++n)args[n]=MEM32(sp+4+n*4);
    unsigned density=1;
    int changed=0;
    const font_abi *abi=font_use();
    /* SetSize may allocate the atlas before the first font Begin. */
    if(abi->enhance_atlas&&g_cur_func==abi->atlas_init&&font_quality_enabled()&&
        args[0]&&args[1]&&args[0]<=512&&args[1]<=512&&args[2]==7&&args[3]==16){
        int w,h,pw,ph;void_input_screen_size(&w,&h);s2_physical_size(&pw,&ph);
        density=font_density_for(w,h,pw,ph);
        if(density<abi->atlas_density_floor)density=abi->atlas_density_floor;
        if(density>1){
            unsigned grow=density>2?2:1;
            MEM32(sp+4)=args[0]*grow;MEM32(sp+8)=args[1]*grow;
            MEM32(sp+12)=9;MEM32(sp+16)=32;changed=1;
        }
    }
    lifted();
    if(changed){
        if(g_eax&255)void_log("[ui-font] atlas precision RGBA4 -> RGBA8 densityBudget=%u size=%ux%u",
            density,args[0]*(density>2?2:1),args[1]*(density>2?2:1));
        for(unsigned n=0;n<4;++n)MEM32(sp+4+n*4)=args[n];
    }
}
void sub_A08C58C0_lifted(void);
void sub_A08C58C0(void) { font_atlas_bitmap_init(sub_A08C58C0_lifted); }
#ifdef VOID_HAS_CASTAWAY
void sub_0092F290_lifted(void);
void sub_0092F290(void) { font_atlas_bitmap_init(sub_0092F290_lifted); }
#endif
