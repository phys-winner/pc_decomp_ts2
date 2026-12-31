/* Execute the production owner/camera modules; only guest and OS boundaries are mocked. */
#include <assert.h>
/* The NDK stdatomic.h depends on Android headers unavailable on this host. */
#define atomic_compare_exchange_strong(p,e,v) __c11_atomic_compare_exchange_strong(p,e,v,__ATOMIC_SEQ_CST,__ATOMIC_SEQ_CST)
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
typedef int pthread_mutex_t;
typedef int pthread_cond_t;
#define PTHREAD_MUTEX_INITIALIZER 0
#define PTHREAD_COND_INITIALIZER 0
static int pthread_mutex_lock(int *p){assert(!*p);*p=1;return 0;}
static int pthread_mutex_trylock(int *p){return *p?1:pthread_mutex_lock(p);}
static int pthread_mutex_unlock(int *p){assert(*p);*p=0;return 0;}
static int pthread_cond_broadcast(int *p){(void)p;return 0;}
static int wait_timeout;
static int pthread_cond_timedwait(int *p,int *lock,const struct timespec *t){(void)p;(void)t;assert(*lock);
    extern void (*wait_serves)(void);if(wait_serves){wait_serves();return wait_timeout;}return 1;}
static int pthread_cond_wait(int *p,int *lock){
    extern void (*wait_serves)(void);(void)p;assert(*lock&&wait_serves&&wait_timeout);
    wait_timeout=0;wait_serves();return 0;
}
void (*wait_serves)(void);
#ifndef CLOCK_REALTIME
#define CLOCK_REALTIME 0
#endif
static int clock_gettime(int clock,struct timespec *t){(void)clock;t->tv_sec=10;t->tv_nsec=0;return 0;}
#define BYTES 0x02000000u
static unsigned char *memory;
#define GPTR(a) (memory+(uint32_t)(a))
#define MEM8(a) (*(uint8_t *)GPTR(a))
#define MEM32(a) (*(uint32_t *)GPTR(a))
static int void_vm_readable(uint32_t p,uint32_t n){return p && p<BYTES && n<=BYTES-p;}
static int void_vm_writable(uint32_t p,uint32_t n){return void_vm_readable(p,n);}
typedef void (*void_fn)(void);
typedef struct {uint32_t sp,ax,cx;} void_regs;
static uint32_t g_esp=0x01000000u,g_eax,g_ecx;
static void void_regs_save(void_regs *r){*r=(void_regs){g_esp,g_eax,g_ecx};}
static void void_regs_load(const void_regs *r){g_esp=r->sp;g_eax=r->ax;g_ecx=r->cx;}
static uint64_t now=1000,paused;
static uint64_t void_monotonic_ns(void){return now;}
static uint64_t void_audio_pause_state(void){return paused;}
static uint32_t void_thread_id(void){return 1;}
static void void_log(const char *text,...){(void)text;}
static void void_wait_broadcast(void){}
static void s2_lifecycle_low_memory(void){}
static int screen_w=1280,screen_h=720;
static void void_input_screen_size(int *w,int *h){*w=screen_w;*h=screen_h;}
/* The window of the activity; none unless a case sets one. */
typedef struct {int w,h;} ANativeWindow;
static ANativeWindow window_mock;static unsigned window_refs;
void *void_android_window_acquire(uint32_t *serial){*serial=1;if(!window_mock.w)return NULL;++window_refs;return &window_mock;}
static int ANativeWindow_getWidth(ANativeWindow *w){return w->w;}
static int ANativeWindow_getHeight(ANativeWindow *w){return w->h;}
static void ANativeWindow_release(ANativeWindow *w){assert(w==&window_mock&&window_refs);--window_refs;}
int s2_stories_input_extent(int *w,int *h){(void)w;(void)h;return 0;}
static unsigned clicks,releases,moves,wheels,sets;
static int cursor_x=400,cursor_y=300,di_x,di_y;
// Same semantics as android/host/input.c: the Win32 cursor is clamped to the screen, the DirectInput step is the requested one.
static void void_input_cursor(uint32_t *x,uint32_t *y){*x=(uint32_t)cursor_x;*y=(uint32_t)cursor_y;}
static void void_input_mouse_warp(int x,int y){cursor_x=x<0?0:x>=screen_w?screen_w-1:x;cursor_y=y<0?0:y>=screen_h?screen_h-1:y;}
static void void_input_mouse_move(int x,int y){if(!x&&!y)return;di_x+=x;di_y+=y;cursor_x+=x;cursor_y+=y;
    if(cursor_x<0)cursor_x=0;if(cursor_y<0)cursor_y=0;if(cursor_x>=screen_w)cursor_x=screen_w-1;if(cursor_y>=screen_h)cursor_y=screen_h-1;moves++;}
static void void_input_mouse_button(int button,int down){assert(button==0);if(down)clicks++;else releases++;}
static void void_input_mouse_wheel(int amount){wheels+=(unsigned)abs(amount);}
static struct {uint32_t va;void_fn fn;} dispatch[256];
static unsigned dispatch_count;
static void_fn void_dispatch_find(uint32_t va){for(unsigned i=0;i<dispatch_count;++i)if(dispatch[i].va==va)return dispatch[i].fn;return NULL;}
static void void_dispatch_add(uint32_t va,void_fn fn){for(unsigned i=0;i<dispatch_count;++i)if(dispatch[i].va==va){dispatch[i].fn=fn;return;}assert(dispatch_count<256);dispatch[dispatch_count].va=va;dispatch[dispatch_count++].fn=fn;}
static void original(void){g_eax=1;}
enum { MANAGER=0x10000,ROOT=0x20000,SCENE=0x30000,GAME=0x40000,VIEW=0x50000,CAMERA=0x60000,
       ENTRIES=0x70000,LEVELS=0x80000,GAME_VT=0x90000,GETTER=0x500100,BUTTON=0xA0000,
       EDITOR=0xC0000,BAR=0xC4000,BAR2=0xC8000,LINES=0xD0000,
       ROUTER=0xE0000,TOOL_SLOT=0xE1000,TOOL=0xE2000,HAND=0xE4000,ALT_HAND=0xE5000,HELD=0xE6000,
       CATALOG=0xF0000,CATWIN=0xF1000,CATITEM=0xF2000,CATCELLS=0xF3000,CATPRODUCTS=0xF4000,CARD=0xF5000,CARDFRAME=0xF7000,CARDSETRECT=0x500550,CARDCURSOR=0x500560,
       CATITEMVT=0xF6000,CATQI=0x500500,CATINDEX=0x500510,CATIFACERELEASE=0x500520,CATSTART=0x500530,CATSTUB=0x500540,
       SIMPLE=0x110000,FAMILY=0x111000,TEXTDATA=0x112000,TEXTSTRING=0x113000,TEXTFONT=0x114000,
       ADDREF=0x500400,RELEASE=0x500410,REFRESH=0x500420 };
static unsigned editor_refs,bar_refs,bar2_refs,tool_refs,refreshes;
static unsigned catalog_refs,catalog_item_refs,catalog_prepares,catalog_shows,catalog_pauses;
static unsigned pie_refs;
static int catalog_change_product,catalog_cursor_x=5,catalog_cursor_y=5;
static unsigned simple_refs,family_refs,text_native_sets,text_bytes;
static int text_native_mutate,text_fixture_active;
static void catalog_original(void){++catalog_shows;}
static uint64_t input_generation=1;
static int change_input_during_pick,expire_during_pick;
static uint64_t void_input_generation(void){return input_generation;}
static int void_input_point_if_generation(int x,int y,int detents,uint64_t generation);
static unsigned drawing_marker;
static int reject_marker;
void s2_controls_drawing_drop(unsigned);
static int void_input_drawing_barrier(unsigned serial,uint64_t *generation){
    drawing_marker=serial;*generation=input_generation;
    if(reject_marker==2)s2_controls_drawing_drop(serial);
    return reject_marker!=1;
}
static int void_input_drawing_edge(int x,int y,int press,uint64_t *generation,uint32_t *keys){
    *keys=0;return press?void_input_point_if_generation(x,y,0,*generation):input_generation==*generation;
}
static uint32_t next_hit=SCENE;static int picked_x,picked_y;
static int pie_item_at_point,pie_label_only;
static int near_button_hit;
static uint32_t void_galloc(uint32_t size){assert(size<=513);return 0xD8000;}
static void void_gfree(uint32_t address){assert(address==0xD8000);}
static int target_mock,eligible_mock=1;static uint16_t target_id_mock=50;
static uint32_t void_call_guest_this(uint32_t target,uint32_t object,int n,const uint32_t *args);
static uint32_t void_call_guest(uint32_t target,int n,const uint32_t *args,int entry);
static void s2_setting_hooks_init(void);
static int void_files_neighborhood_active(int interaction){assert(interaction==1);return 1;}
static int16_t void_input_key_state(uint32_t key){(void)key;return 0;}
static unsigned key_downs,key_ups;
#define VOID_KEY_DRAW_PAIR 0x21Cu
#define VOID_KEY_CANCEL_TOOL 0x21Bu /* input.h */
static void void_input_key(uint32_t vk,int down){assert(vk==0x74);if(down)key_downs++;else{assert(key_downs==key_ups+1);key_ups++;}}
static unsigned help_shows;
static void help_original(void){help_shows++;g_eax=0;g_esp+=4;}
static int input_active_mock,shared_scale_mock=300,resize_ok_mock=1,resize_count_mock;
static int batch_open_mock;
static int s2_setting_batch_open(void){return batch_open_mock;}
static int void_input_active(void){return input_active_mock;}
static int void_is_main_guest_thread(void){return 1;}
static void s2_physical_size(int *w,int *h){*w=2424;*h=1080;}
static int s2_setting_read(const char *key,int fallback){assert(!strcmp(key,"s2UIScale"));(void)fallback;return shared_scale_mock;}
static void s2_policy_committed(const char *key,int value){assert(!strcmp(key,"s2UIScale")&&value==shared_scale_mock);}
int s2_ui_scale_resize(int value){assert(value==shared_scale_mock);++resize_count_mock;return resize_ok_mock;}
static int fill_fixture_active;static unsigned fill_fixture_refs[4],fill_fixture_downs,fill_fixture_ups;
/* INSERT HEADERS AND PRODUCTION HERE */
/* The adaptive layout is off here; tools/check_stories_adaptive.py proves its bindings. */
static double test_ui_factor=1.0;
double s2_ui_factor(void){return test_ui_factor;}
int s2_stories_fit_tick(uint32_t root,int play){(void)root;(void)play;return 0;}
int s2_stories_modal_panel(uint32_t manager,uint32_t root,uint32_t window){(void)manager;(void)root;(void)window;return 0;}
int s2_stories_modal_fit(uint32_t manager,uint32_t root,uint32_t window){(void)manager;(void)root;(void)window;return 0;}
void s2_stories_adaptive_init(void){}
static int loading_mock;
int s2_stories_loading(void){return loading_mock;}
static uint32_t caf_reframed;
void s2_stories_caf_reframe(uint32_t editor){caf_reframed=editor;}
static unsigned view_deletes,view_delete_flags;
static void view_delete_case(void){assert(g_ecx==VIEW&&!observed.view&&MEM32(g_esp+4)==view_delete_flags);++view_deletes;g_eax=0xABCDEF01;g_esp+=8;}
void s2_graphics_choices_tick(void){}
int s2_graphics_preset_pending(void){return 0;}
int s2_graphics_preset_desired(void){return 0;}
int s2_graphics_preset_active(void){return 0;}
int s2_graphics_preset_apply(int on,int resume,s2_graphics_guard guard,void *scope)
{(void)on;(void)resume;return guard&&guard(scope);}
static unsigned cold_mode,cold_calls;
int s2_graphics_preset_user_apply(int on,s2_graphics_guard guard,void *scope)
{
    if(cold_mode){
        ++cold_calls;
        assert(guard(scope));
        now+=UINT64_C(900000000);
        if(cold_mode==2)++input_generation;
        if(cold_mode==3)++observed.epoch;
        if(cold_mode==4)MEM32(MANAGER+binding->manager_capture)=BUTTON;
    }
    return s2_graphics_preset_apply(on,0,guard,scope);
}
static void s2_setting_hooks_init(void){} /* Settings dispatch/store is exercised separately. */
const s2_cheat_binding *s2_cheat_registry_binding(void){return 0;}
unsigned s2_cheat_registry_run(const s2_cheat_binding *b,const char *command,char ***rows,unsigned *count,s2_cheat_guard guard,void *scope)
{(void)b;(void)command;(void)rows;(void)count;assert(guard(scope));return S2_SLIDER_CHANGED;}
static int void_input_point_if_generation(int x,int y,int detents,uint64_t generation)
{
    assert(control_lock);if(generation!=input_generation)return 0;
    ++input_generation;void_input_mouse_warp(x,y);
    if(detents)void_input_mouse_wheel(detents*120);else{void_input_mouse_button(0,1);void_input_mouse_button(0,0);}
    return 1;
}
static void put_float(uint32_t address,float f){memcpy(GPTR(address),&f,4);}
static uint32_t target_mock_call(uint32_t va,uint32_t object,int n,const uint32_t *args)
{
    const s2_target_binding *b=s2_targets_binding();
    if(va==0x500700){assert(n==5&&object==TOOL);return 0x120000;}
    if(va==0x500710){assert(n==1&&object==0x120000);return 0x121000;}
    if(va==b->kind_get){assert(!n&&object==0x121000);return 4;}
    if(va==b->id_get){assert(!n&&object==0x121000);return target_id_mock;}
    if(va==0x500720){assert(!n&&object==0x122000);return 0x123000;}
    if(va==0x500730){assert(n==2&&object==0x123000&&args[1]==0x121000);return eligible_mock;}
    assert(!"unexpected target mock call");return 0;
}
static uint32_t void_call_guest_this(uint32_t target,uint32_t object,int n,const uint32_t *args)
{
    if(fill_fixture_active){
        if(target==ADDREF||target==RELEASE){unsigned i=object==MANAGER?0:object==ROOT?1:object==SCENE?2:3;assert(!n&&(i<3||object==TOOL));if(target==ADDREF)return ++fill_fixture_refs[i];assert(fill_fixture_refs[i]);return --fill_fixture_refs[i];}
        const fill_binding *f=fill_current();
        if(target==f->floor_set){assert(object==TOOL&&n==1);MEM32(TOOL+0x80)=MEM32(TOOL+0x7C)=(args[0]&0xffff)-1;return 0;}
        if(target==f->event){assert(object==TOOL&&n==4&&!args[3]);if(!args[0]){assert(args[1]==3&&!MEM8(TOOL+0x10));return 1;}assert(args[0]==1);if(args[1]==4){++fill_fixture_downs;MEM8(TOOL+0x10)=1;MEM32(MANAGER+binding->manager_capture)=SCENE;}else{assert(args[1]==5);++fill_fixture_ups;MEM8(TOOL+0x10)=0;MEM32(MANAGER+binding->manager_capture)=0;}return 1;}
    }

    if(target==ADDREF||target==RELEASE){
        assert(!n&&(object==EDITOR||object==BAR||object==BAR2||object==TOOL||object==CATALOG||object==SIMPLE||object==FAMILY||object==BUTTON));
        unsigned *ref=object==EDITOR?&editor_refs:object==BAR?&bar_refs:object==TOOL?&tool_refs:object==CATALOG?&catalog_refs:object==SIMPLE?&simple_refs:object==FAMILY?&family_refs:object==BUTTON?&pie_refs:&bar2_refs;
        if(target==ADDREF)return ++*ref;assert(*ref);return --*ref;
    }
    if(target_mock&&target!=binding->root_pick&&target!=binding->tools->router_get)
        return target_mock_call(target,object,n,args);
    if(target==REFRESH){assert((object==EDITOR||object==FAMILY)&&!n);++refreshes;return 0;}
    if(text_fixture_active&&binding&&binding->text){
        const s2_text_binding *b=binding->text;
        uint32_t windows[]={EDITOR,SIMPLE,FAMILY};
        for(unsigned k=0;k<3;++k){
            const s2_editor_api *a=b->editors+k;uint32_t w=windows[k];
            unsigned *refs=k==0?&editor_refs:k==1?&simple_refs:&family_refs;
            if(target==a->qi){assert(object==w&&n==2&&args[0]==a->iid);MEM32(args[1])=w+0xE8;++*refs;return 1;}
            if(target==a->get||target==a->length){
                uint32_t expected=k==0?EDITOR+0xE8:k==1?SIMPLE+0x100:TEXTSTRING;
                if(object!=expected)continue;assert(!n);return target==a->get?TEXTDATA:text_bytes;
            }
            if(target==a->set){
                uint32_t expected=k==2?TEXTSTRING:w+0xE8;if(object!=expected)continue;
                assert(n==(k==0?3:1));if(k==0)assert(args[2]==1);
                text_bytes=k==1?(unsigned)strlen((char *)GPTR(args[0])):args[1];assert(text_bytes<=512);
                memcpy(GPTR(TEXTDATA),GPTR(args[0]),text_bytes);MEM8(TEXTDATA+text_bytes)=0;++text_native_sets;
                if(text_native_mutate)++text_native_epoch;return 1;
            }
        }
    }
    if(target==CATQI){assert(object==CATITEM&&n==2&&binding->catalog&&args[0]==binding->catalog->thumbnail_iid);MEM32(args[1])=CATITEM;++catalog_item_refs;return 1;}
    if(target==CATSTUB){assert(!"a catalog cell stub slot was called");}
    if(target==CATINDEX){assert(object==CATITEM&&!n&&catalog_item_refs);return 2;}
    if(target==CATIFACERELEASE){assert(object==CATITEM&&!n&&catalog_item_refs);return --catalog_item_refs;}
    if(target==CATSTART){assert(object==CATALOG&&n==1&&catalog_refs);MEM32(CATALOG+0x24)=args[0];return 0;}
    if(target==0x500600){assert(object==SCENE&&n==2);return args[0]<1200&&args[1]<600?SCENE:0;}
    if(binding&&binding->catalog){
        const s2_catalog_binding *b=binding->catalog;
        if(target==b->prepare){
            assert(object==CATALOG&&n==(int)b->prepare_argc&&catalog_refs);++catalog_prepares;
            if(b->restore_selection){assert(args[1]==0);MEM32(CATALOG+b->selection)=args[0];MEM32(CATALOG+0x24)=0;}
            if(args[0]==2){MEM32(CATALOG+b->adapter_field)=CARD+0x90;if(catalog_change_product)MEM32(CATPRODUCTS+8)++;}
            return 0;
        }
        /* The original Show makes the hidden frame visible; the next popup tick hides the card again
         * when the cursor is outside popup+74 (executed on the original bytes: PS 59E16B, CS 5AF4D6, LS 578E72). */
        if(target==b->show){assert(object==CARD+8&&!n);assert(s2_catalog_explicit(object));++catalog_shows;MEM32(CARDFRAME+0xD8)|=1;
            int *rect=(int *)GPTR(CARD+0x7C);assert(catalog_cursor_x>=rect[0]&&catalog_cursor_y>=rect[1]&&catalog_cursor_x<=rect[2]&&catalog_cursor_y<=rect[3]);return 0;}
        if(target==CARDCURSOR){assert(object==MANAGER&&n==2);MEM32(args[0])=(uint32_t)catalog_cursor_x;MEM32(args[1])=(uint32_t)catalog_cursor_y;return 0;}
        if(target==CARDSETRECT){assert(object==CARD+8&&n==1);memcpy(GPTR(CARD+0x7C),GPTR(args[0]),16);return 0;}
        if(target==b->pause_timer){assert(object==CARD+0x38&&!n);++catalog_pauses;return 0;}
    }
    if(binding&&binding->tools){
        const s2_tool_binding *b=binding->tools;
        if(target==b->router_get){assert(object==ROUTER-8&&n==1&&args[0]==1);return TOOL_SLOT;}
        if(target==b->cost_get){assert(object==TOOL&&!n&&tool_refs);return 125;}
    }
    if(binding&&binding->widgets){
        const s2_widget_binding *b=binding->widgets;
        if(target==b->position_get){assert(object==BAR+0xE8&&!n);return MEM32(object+4);}
        if(target==b->position_set){assert(object==BAR+0xE8&&n==1);MEM32(object+4)=args[0];return 1;}
        if(target==b->catalog_set){assert(object==BAR2+0xE8&&n==2&&args[1]==1);MEM32(object+4)=args[0];return 1;}
    }
    if(target==0x500300){assert(object==ROOT&&n==2);return 0;}
    if(target==0x576500||target==0x559BF9){assert(object==BUTTON&&n==3&&args[0]==7);return pie_item_at_point||(pie_label_only&&args[1]==400&&args[2]==288);}
    if(target==GETTER){assert(object==GAME&&n==0);return VIEW;}
    if(target==binding->root_pick){assert(object==ROOT&&n==2&&args[0]<(uint32_t)screen_w&&args[1]<(uint32_t)screen_h);picked_x=(int)args[0];picked_y=(int)args[1];if(change_input_during_pick)++input_generation;if(expire_during_pick)now+=1000000;
        if(near_button_hit&&args[0]>=MEM32(BUTTON+0x24)&&args[0]<MEM32(BUTTON+0x2C)&&args[1]>=MEM32(BUTTON+0x28)&&args[1]<MEM32(BUTTON+0x30))return BUTTON;
        return next_hit;}
    if(target==binding->camera_basis){assert(object==CAMERA&&n==4);float q[4]={0,0,0,1};memcpy(GPTR(args[1]),q,sizeof q);return 0;}
    if(target!=binding->camera_setter&&target!=binding->alternate_camera.setter&&target!=binding->town_camera.setter)fprintf(stderr,"unhandled guest=%X object=%X argc=%d targetmock=%d\n",target,object,n,target_mock);
    assert((target==binding->camera_setter||target==binding->alternate_camera.setter||target==binding->town_camera.setter)&&object==CAMERA&&n==1);
    assert(!MEM8(CAMERA+binding->camera_layout->immediate));
    memcpy(GPTR(CAMERA+binding->camera_layout->position),GPTR(args[0]),12);sets++;return 0;
}
static uint32_t void_call_guest(uint32_t target,int n,const uint32_t *args,int entry)
{if(target_mock){const s2_target_binding *b=s2_targets_binding();assert(!n&&!args&&!entry&&(target==b->actor_get||target==b->app_get));return target==b->actor_get?0x124000:0x122000;}
assert(target==binding->rotate_vector&&n==2&&!entry);(void)args;return 0;}
static int64_t bits(float f){uint32_t b;memcpy(&b,&f,4);return b;}
static struct request command(unsigned op)
{
    return (struct request){.operation=op,.epoch=observed.epoch,.expiry=now+1000000,.generation=input_generation};
}
static void modal_case(void)
{
    unsigned before=sets;assert(observed.modal_scope==1);s2_controls_pump();assert(s2_controls_context()==S2_TOUCH_MODAL);
    struct request pan=command(S2_OP_nativeTouchCamera);pan.args[2]=bits(.3f);process(&pan);assert(!pan.result&&sets==before);
}
static int catalog_guard(void *scope){return *(int *)scope;}
static void text_focus_assignment(void){MEM32(MANAGER+0x34)=MEM32(g_esp+4);}
static void text_cases(const s2_control_binding *b,int owner_cases)
{
    text_fixture_active=1;const s2_text_binding *t=b->text;assert(t);
    uint32_t windows[]={EDITOR,SIMPLE,FAMILY};
    for(unsigned k=0;k<3;++k){
        uint32_t w=windows[k];const s2_editor_api *a=t->editors+k;
        memset(GPTR(w),0,0x300);MEM32(w)=a->primary;MEM32(w+4)=MANAGER;MEM32(w+0x58)=ROOT;
        MEM32(w+0xD8)=0x8003;MEM32(w+0xE8)=a->secondary;
        MEM32(w+0x24)=100;MEM32(w+0x28)=100;MEM32(w+0x2C)=500;MEM32(w+0x30)=400;
        MEM32(a->primary)=a->qi;MEM32(a->primary+4)=ADDREF;MEM32(a->primary+8)=RELEASE;
        uint32_t methods[]={a->qi,a->get,a->length,a->set};for(unsigned n=0;n<4;++n)void_dispatch_add(methods[n],original);
        if(k==0){MEM8(w+0x138)=1;MEM32(a->secondary+0xC0)=a->get;MEM32(a->secondary+0xC4)=a->length;MEM32(a->secondary+0xCC)=a->set;}
        else{
            uint32_t string=k==1?w+0x100:TEXTSTRING;MEM32(string)=t->string;
            MEM32(t->string+0x18)=a->get;MEM32(t->string+0x1C)=a->length;
            if(k==1){MEM32(a->secondary+0x58)=a->set;MEM8(w+0x149)=1;MEM32(w+0x118)=TEXTFONT;}
            else{MEM32(w+0xEC)=string;MEM32(t->string+t->string_set_slot)=a->set;MEM32(a->primary+t->refresh_slot)=REFRESH;void_dispatch_add(REFRESH,original);}
        }
        assert(s2_text_editable(t,w));uint8_t readback[513];unsigned length=0;
        memcpy(GPTR(TEXTDATA),"old",4);text_bytes=3;
        assert(s2_text_get_shared(t,w+0xE8,a->primary,readback,&length)&&length==3&&!strcmp((char *)readback,"old"));
        memcpy(GPTR(0xD8000),"new",4);unsigned before=text_native_sets;
        assert(s2_text_set_shared(t,w,w+0xE8,0xD8000,3)&&text_native_sets==before+1&&text_bytes==3);
        assert(!strcmp((char *)GPTR(TEXTDATA),"new"));
        MEM32(w+0xD8)|=0x200000;assert(!s2_text_editable(t,w));MEM32(w+0xD8)&=~0x200000u;
    }
    assert(!s2_text_valid_utf8((const uint8_t *)"\xED\xA0\x80",3));
    assert(!s2_text_valid_utf8((const uint8_t *)"\xC0\x80",2));
    assert(s2_text_valid_utf8((const uint8_t *)"\xF0\x9F\x98\x80",4));
    if(owner_cases){
        MEM32(MANAGER+0x34)=EDITOR;next_hit=EDITOR;text_bytes=3;memcpy(GPTR(TEXTDATA),"old",4);
        struct request classify=command(S2_OP_nativeTouchHitKind);classify.args[0]=bits(.3f);classify.args[1]=bits(.4f);
        process(&classify);assert(classify.result==(1|16)&&text_offer.window==EDITOR&&editor_refs==1);
        // The press captures the offered editor and its Up releases it: neither may drop the offer or bump the epoch;
        // a capture by any other window still does.
        assert(text_offer_capture(0,EDITOR)&&text_offer_capture(EDITOR,0)&&!text_offer_capture(0,BUTTON)&&!text_offer_capture(BUTTON,0)&&!text_offer_capture(0,0));
        MEM32(MANAGER+binding->manager_capture)=EDITOR;assert(text_scope_current(0));
        MEM32(MANAGER+binding->manager_capture)=BUTTON;assert(!text_scope_current(0));
        MEM32(MANAGER+binding->manager_capture)=0;assert(text_scope_current(0)&&editor_refs==1);
        struct request read=command(S2_OP_nativeReadText);read.args[0]=bits(.3f);read.args[1]=bits(.4f);process(&read);
        assert(read.result==S2_SLIDER_CHANGED&&read.text_length==3&&!strcmp(read.text,"old")&&editor_refs==1&&!text_offer.window);
        struct request replace=command(S2_OP_nativeReplaceText);strcpy(replace.text,"changed");process(&replace);
        assert(replace.result==S2_SLIDER_CHANGED&&!strcmp((char *)GPTR(TEXTDATA),"changed")&&!editor_refs&&!text_session.window);
        // A native value edit between opening and confirming the Android dialog cannot be overwritten.
        process(&classify);read=command(S2_OP_nativeReadText);read.args[0]=bits(.3f);read.args[1]=bits(.4f);process(&read);assert(read.result==2);
        memcpy(GPTR(TEXTDATA),"external",9);text_bytes=8;unsigned before=text_native_sets;
        replace=command(S2_OP_nativeReplaceText);strcpy(replace.text,"wrong");process(&replace);assert(replace.result==S2_SLIDER_REJECTED&&text_native_sets==before);
        text_scope_drop(1);assert(!editor_refs);
        // Focus-away/back is observed even if the pointer is identical again before the next pump.
        classify=command(S2_OP_nativeTouchHitKind);classify.args[0]=bits(.3f);classify.args[1]=bits(.4f);process(&classify);
        read=command(S2_OP_nativeReadText);read.args[0]=bits(.3f);read.args[1]=bits(.4f);process(&read);assert(read.result==2);
        void_fn previous=original_focus;original_focus=text_focus_assignment;uint32_t sp=g_esp;
        g_ecx=MANAGER;MEM32(sp+4)=BUTTON;focus_hook();g_ecx=MANAGER;MEM32(sp+4)=EDITOR;focus_hook();original_focus=previous;
        replace=command(S2_OP_nativeReplaceText);strcpy(replace.text,"stale");process(&replace);assert(replace.result==S2_SLIDER_REJECTED&&text_native_sets==before);
        text_scope_drop(1);assert(!editor_refs);
        // A setter callback that replaces focus cannot authorize stale readback.
        classify=command(S2_OP_nativeTouchHitKind);classify.args[0]=bits(.3f);classify.args[1]=bits(.4f);process(&classify);
        read=command(S2_OP_nativeReadText);read.args[0]=bits(.3f);read.args[1]=bits(.4f);process(&read);assert(read.result==2);
        text_native_mutate=1;replace=command(S2_OP_nativeReplaceText);strcpy(replace.text,"callback");process(&replace);text_native_mutate=0;
        assert(replace.result==S2_SLIDER_FAILED&&!editor_refs&&!text_session.window);
        MEM32(MANAGER+0x34)=0;next_hit=SCENE;
    }
    text_fixture_active=0;
}
static void catalog_cases(const s2_control_binding *b)
{
    const s2_catalog_binding *c=b->catalog;assert(c);
    memset(GPTR(CATALOG),0,0x300);memset(GPTR(CATWIN),0,0x300);memset(GPTR(CARD),0,0x300);
    /* The LS catalogue keeps its window at +E4; its +54 is a byte flag the constructor sets to 1 (5784C8, 578566). */
    unsigned owner=b->edition==S2_EDITION_LS?0xE4:0x54;MEM32(CATALOG+0x54)=1;
    MEM32(CATALOG)=c->catalog_vt;MEM32(CATALOG+owner)=CATWIN;
    MEM32(CATALOG+0x10)=CATCELLS;MEM32(CATALOG+0x14)=CATCELLS+8;
    MEM32(CATCELLS)=CATWIN;MEM32(CATCELLS+4)=CATITEM;
    MEM32(CATALOG+c->products)=CATPRODUCTS;MEM32(CATALOG+c->products_end)=CATPRODUCTS+16;
    MEM32(CATPRODUCTS+8)=HELD;MEM32(CATALOG+0x24)=7;MEM32(CATALOG+c->selection)=3;
    MEM32(CATWIN+4)=MANAGER;MEM32(CATWIN+0x58)=ROOT;MEM32(CATWIN+0xD8)=3;MEM32(CATWIN+0x11C)=CATALOG;
    MEM32(BUTTON)=c->button_vt;MEM32(BUTTON+4)=MANAGER;MEM32(BUTTON+0x58)=CATWIN;
    MEM32(BUTTON+0xD8)=3;MEM32(BUTTON+0x10)=3;
    MEM32(CATITEM)=CATITEMVT;MEM32(CATITEMVT)=CATQI;assert(c->thumbnail_iid&&c->thumbnail_index_slot);assert(b->edition==S2_EDITION_LS?(c->thumbnail_iid==0x0BD78A90u&&c->thumbnail_index_slot==0x38):(c->thumbnail_iid==0x0BD78A90u&&c->thumbnail_index_slot==0x64));MEM32(CATITEMVT+c->thumbnail_index_slot)=CATINDEX;MEM32(CATITEMVT+0x18)=CATSTUB;if(c->thumbnail_index_slot!=0x38)MEM32(CATITEMVT+0x38)=CATSTUB;MEM32(CATITEMVT+8)=CATIFACERELEASE;
    MEM32(c->catalog_vt+4)=ADDREF;MEM32(c->catalog_vt+8)=RELEASE;MEM32(c->catalog_vt+0x64)=CATSTART;
    MEM32(CARD)=c->card_vt;MEM32(CARD+8)=c->popup_vt;MEM32(CARD+0x90)=c->adapter_vt;
    /* The attach hides the frame (PS 59E3A9, CS 5AF71F, LS 5790B0), so it is not visible when the card is prepared. */
    MEM32(CARDFRAME)=b->root_vt;MEM32(CARDFRAME+4)=MANAGER;MEM32(CARDFRAME+0x58)=ROOT;MEM32(CARDFRAME+0xD8)=0x8C102;
    MEM32(CARD+0x68)=CARDFRAME;MEM32(CARD+0x60)=CATWIN;MEM32(CARD+0x7C)=0;MEM32(CARD+0x80)=0;MEM32(CARD+0x84)=9;MEM32(CARD+0x88)=9;
    MEM32(MANAGER)=b->manager_vt;MEM32(b->manager_vt+0x88)=CARDCURSOR;MEM32(c->popup_vt+0x28)=CARDSETRECT;
    void_dispatch_add(CARDCURSOR,original);void_dispatch_add(CARDSETRECT,original);catalog_cursor_x=catalog_cursor_y=5;
    uint32_t fns[]={CATQI,CATINDEX,CATSTUB,CATIFACERELEASE,CATSTART,c->prepare,c->pause_timer,ADDREF,RELEASE};
    for(unsigned n=0;n<sizeof fns/sizeof *fns;++n)void_dispatch_add(fns[n],original);
    void_dispatch_add(c->show,catalog_original);assert(s2_catalog_install(c));
    int current=1;s2_catalog_scope target={0};uint32_t sp=g_esp;
    assert(s2_catalog_target(c,BUTTON,MANAGER,ROOT,&target)&&target.index==2&&target.product==HELD);
    assert(!catalog_item_refs&&g_esp==sp);
    unsigned before=catalog_shows,prepares=catalog_prepares;
    assert(s2_catalog_info_shared(c,&target,catalog_guard,&current));
    assert(catalog_shows==before+1&&catalog_prepares==prepares+(c->restore_selection?2:1));
    assert(!catalog_refs&&!catalog_item_refs&&MEM32(CATALOG+0x24)==7&&MEM32(CATALOG+c->selection)==3);
    assert((MEM32(CARDFRAME+0xD8)&1)&&MEM32(CARD+0x84)==9&&g_esp==sp);
    /* A hold leaves the cursor on the last tap: outside the catalogue the card must still survive the tick. */
    MEM32(CARDFRAME+0xD8)&=~1u;catalog_cursor_x=-40;catalog_cursor_y=70;
    assert(s2_catalog_info_shared(c,&target,catalog_guard,&current)&&(int)MEM32(CARD+0x7C)==-40&&MEM32(CARD+0x88)==70&&g_esp==sp);
    current=0;assert(!s2_catalog_info_shared(c,&target,catalog_guard,&current));current=1;
    catalog_change_product=1;before=catalog_pauses;
    assert(!s2_catalog_info_shared(c,&target,catalog_guard,&current)&&catalog_pauses==before+1);
    assert(!catalog_refs&&!catalog_item_refs);catalog_change_product=0;MEM32(CATPRODUCTS+8)=HELD;
    MEM32(CATWIN+0x58)=0;assert(!s2_catalog_target(c,BUTTON,MANAGER,ROOT,&target));MEM32(CATWIN+0x58)=ROOT;
    s2_catalog_context(S2_TOUCH_BUY);g_ecx=CARD+8;sp=g_esp;before=catalog_shows;
    void_dispatch_find(c->show)();assert(catalog_shows==before&&g_esp==sp+4);g_esp=sp;
    s2_catalog_context(S2_TOUCH_LIVE);void_dispatch_find(c->show)();assert(catalog_shows==before+1);
    MEM32(BUTTON+0x58)=ROOT;MEM32(BUTTON+0x10)=0;
}
static void widget_cases(const s2_control_binding *b,int owner_cases)
{
    const s2_widget_binding *w=b->widgets;assert(w);
    uint32_t objects[]={EDITOR,BAR,BAR2},types[]={w->editor_vt,w->bar_window_vt,w->bar2_window_vt};
    for(unsigned n=0;n<3;++n){
        memset(GPTR(objects[n]),0,0x300);MEM32(objects[n])=types[n];MEM32(objects[n]+4)=MANAGER;
        MEM32(objects[n]+0x58)=ROOT;MEM32(objects[n]+0xD8)=3;
        MEM32(objects[n]+0x24)=100;MEM32(objects[n]+0x28)=100;MEM32(objects[n]+0x2C)=500;MEM32(objects[n]+0x30)=400;
        MEM32(types[n]+4)=ADDREF;MEM32(types[n]+8)=RELEASE;
    }
    MEM32(w->editor_vt+w->refresh_slot)=REFRESH;
    MEM8(EDITOR+0x138)=8;MEM32(EDITOR+w->editor_bar)=BAR+0x134;
    MEM32(EDITOR+w->editor_line)=5;MEM32(EDITOR+w->editor_visible)=3;
    MEM32(EDITOR+w->editor_line_height)=20;MEM32(EDITOR+0x118)=LINES;MEM32(EDITOR+0x11C)=LINES+80;
    MEM32(BAR+0xE8)=w->bar_inner_vt;MEM32(BAR+0x134)=w->bar_iface_vt;
    MEM32(BAR+0xEC)=5;MEM32(BAR+0xF0)=0;MEM32(BAR+0xF4)=20;
    MEM32(BAR2+0xE8)=w->bar2_inner_vt;MEM32(BAR2+0xEC)=15;MEM32(BAR2+0xF0)=0;MEM32(BAR2+0xF4)=20;MEM32(BAR2+0xF8)=5;
    uint32_t methods[]={ADDREF,RELEASE,REFRESH,w->position_get,w->position_set,w->catalog_set};
    for(unsigned n=0;n<6;++n)void_dispatch_add(methods[n],original);
    assert(s2_widgets_editor(w,EDITOR,-2,NULL,NULL)&&MEM32(EDITOR+w->editor_line)==7&&!editor_refs);
    assert(s2_widgets_catalog(w,BAR2+0xE8,8,NULL,NULL)&&MEM32(BAR2+0xEC)==7&&!bar2_refs);
    assert(s2_widgets_catalog(w,BAR2+0xE8,-8,NULL,NULL)&&MEM32(BAR2+0xEC)==15&&!bar2_refs);
    MEM32(EDITOR+w->editor_bar)=0;
    assert(s2_widgets_editor(w,EDITOR,-8,NULL,NULL)&&MEM32(EDITOR+w->editor_line)==15&&!editor_refs);
    assert(s2_widgets_editor(w,EDITOR,-8,NULL,NULL)&&MEM32(EDITOR+w->editor_line)==17&&!editor_refs);
    if(!owner_cases){
        assert(!_putenv_s("PORT_DISTRIBUTION","castaway"));
        MEM32(MANAGER+0x40)=ROOT;MEM32(MANAGER+0x30)=MEM32(MANAGER+0x38)=MEM32(MANAGER+0x17C)=0;
        MEM32(ROOT+0xD8)=3;MEM32(EDITOR+w->editor_bar)=BAR+0x134;
        MEM32(EDITOR+w->editor_line)=5;MEM32(BAR+0xEC)=5;
        s2_cs_scroll_offer(EDITOR,MANAGER,ROOT,0,200,200);uint64_t token=s2_cs_scroll_owner();assert(token&&editor_refs==1);
        int line=(int)MEM32(EDITOR+w->editor_line);
        assert(!s2_cs_menu_fling(MANAGER,ROOT,-1,token+1));
        assert(s2_cs_menu_fling(MANAGER,ROOT,-1,token)&&MEM32(EDITOR+w->editor_line)==(uint32_t)(line+1)&&editor_refs==1);
        MEM32(EDITOR+0x24)++;assert(!s2_cs_menu_fling(MANAGER,ROOT,-1,token));s2_cs_scroll_tick();assert(!editor_refs&&!s2_cs_scroll_owner());MEM32(EDITOR+0x24)--;
        s2_cs_scroll_offer(BAR2,MANAGER,ROOT,0,200,200);token=s2_cs_scroll_owner();assert(token&&bar2_refs==1);
        assert(s2_cs_menu_fling(MANAGER,ROOT,1,token));s2_cs_scroll_cancel();assert(!s2_cs_menu_fling(MANAGER,ROOT,1,token));s2_cs_scroll_tick();assert(!bar2_refs);
        MEM32(EDITOR)=w->paragraph_vt;MEM32(EDITOR+0x108)=1;MEM32(w->paragraph_vt+4)=ADDREF;MEM32(w->paragraph_vt+8)=RELEASE;
        MEM32(ROOT+0xD8)=1; // Modal story text may disable the desktop root, which remains visible.
        next_hit=EDITOR;void_dispatch_add(b->root_pick,original);s2_cs_scroll_offer(EDITOR,MANAGER,ROOT,0,200,200);token=s2_cs_scroll_owner();assert(token&&editor_refs==1);
        unsigned before_wheels=wheels;assert(s2_cs_menu_fling(MANAGER,ROOT,1,token)&&wheels==before_wheels+120);
        next_hit=BUTTON;assert(!s2_cs_menu_fling(MANAGER,ROOT,1,token)&&wheels==before_wheels+120);s2_cs_scroll_tick();assert(!editor_refs);
        MEM32(ROOT+0xD8)=3;
        return;
    }
    MEM32(EDITOR+w->editor_bar)=BAR+0x134;next_hit=EDITOR;
    struct request hit=command(S2_OP_nativeTouchHitKind);hit.args[0]=bits(.3f);hit.args[1]=bits(.4f);process(&hit);
    assert(hit.result==9&&scroll_token&&editor_refs==1);
    struct request scroll=command(S2_OP_nativeTouchScroll);scroll.args[0]=bits(.3f);scroll.args[1]=bits(.4f);scroll.args[2]=-1;
    scroll.args[3]=observed.context;scroll.args[4]=(int64_t)observed.size;scroll.args[5]=observed.epoch;
    process(&scroll);assert(scroll.result&&MEM32(EDITOR+w->editor_line)==8&&editor_refs==1);
    struct request fling=scroll;fling.operation=S2_OP_nativeTouchFling;fling.args[6]=(int64_t)scroll_token+1;fling.result=0;
    process(&fling);assert(!fling.result&&MEM32(EDITOR+w->editor_line)==8);
    fling.args[6]=(int64_t)scroll_token;process(&fling);assert(fling.result&&MEM32(EDITOR+w->editor_line)==9);
    MEM32(EDITOR+0x58)=0;fling.result=0;process(&fling);assert(!fling.result&&MEM32(EDITOR+w->editor_line)==9);
    MEM32(EDITOR+0x58)=ROOT;scroll_token=0;s2_controls_pump();assert(!editor_refs&&!scroll_owner);
    next_hit=BAR2;hit=command(S2_OP_nativeTouchHitKind);hit.args[0]=bits(.3f);hit.args[1]=bits(.4f);process(&hit);
    assert(hit.result==45&&bar2_refs==1&&scroll_token); // a slider or scroll bar follows the finger (4); the editor body above does not
    s2_controls_cancel();s2_controls_pump();assert(!bar2_refs&&!editor_refs&&!bar_refs&&!scroll_owner);
    next_hit=SCENE;
}
/* The tab strip of the simulator panel, as in the live trees of both games (build/gen153/C/hud-ps.txt): with the panel
 * closed no tab is pressed. Then the tools menu and the floor buttons. */
static void panel_window(uint32_t w,uint32_t vt,uint32_t id,uint32_t parent,int l,int t,int r,int b)
{
    memset(GPTR(w),0,0x100);MEM32(w)=vt;MEM32(w+4)=MANAGER;MEM32(w+0x10)=id;MEM32(w+0x58)=parent;MEM32(w+0xD8)=3;
    MEM32(w+0x24)=(uint32_t)l;MEM32(w+0x28)=(uint32_t)t;MEM32(w+0x2C)=(uint32_t)r;MEM32(w+0x30)=(uint32_t)b;
}
static void panel_children(uint32_t w,uint32_t at,const uint32_t *child,unsigned count)
{
    MEM32(w+0x54)=at;MEM32(at)=at+16;uint32_t last=at+16;
    for(unsigned i=0;i<count;++i){uint32_t node=at+32+i*16;MEM32(last)=node;MEM32(node+8)=child[i];last=node;}
    MEM32(last)=at+16;
}
static struct request panel_scroll(int amount)
{
    struct request r=command(S2_OP_nativeTouchScroll);r.args[0]=bits(515.f/1280);r.args[1]=bits(425.f/720);r.args[2]=amount;
    r.args[3]=observed.context;r.args[4]=(int64_t)observed.size;r.args[5]=observed.epoch;return r;
}
static void panel_cases(const s2_control_binding *b)
{
    enum {STRIP=0x130000,TAB=0x131000,HUD=0x132000,PANEL=0x133000,TOOLS=0x134000,PAGE=0x135000,LISTS=0x138000};
    static const uint32_t tabs[]={0x8B85BA4E,0x47DEFBF2,0x57DEFBF4,0x17DEFBF5,0x0D8AB291};
    static const int top[]={439,415,384,359,328},bottom[]={464,434,409,381,354};
    unsigned kept=clicks,children=MEM32(ROOT+0x54);uint32_t buttons[5],hud=HUD,strip=STRIP;
    panel_window(HUD,0x1134B60,0x77D986A1,ROOT,5,186,852,466);panel_window(STRIP,0x1134828,0xA94E97F4,HUD,477,322,540,469);
    for(unsigned i=0;i<5;++i){buttons[i]=TAB+i*0x200;panel_window(buttons[i],b->menu_button_vt,tabs[i],STRIP,505,top[i],525,bottom[i]);}
    panel_children(ROOT,LISTS,&hud,1);panel_children(HUD,LISTS+0x100,&strip,1);panel_children(STRIP,LISTS+0x200,buttons,5);
    s2_controls_pump();assert(observed.context==S2_TOUCH_LIVE);
    next_hit=buttons[1]; /* the finger is on the fourth tab */
    struct request pick=command(S2_OP_nativeTouchUiPick);pick.args[0]=bits(515.f/1280);pick.args[1]=bits(425.f/720);pick.args[2]=bits(48.f/1280);
    process(&pick);assert((pick.result&(512|256|65536|3))==(512|65536|1));
    pick=command(S2_OP_nativeTouchUiPick);pick.args[0]=bits(480.f/1280);pick.args[1]=bits(425.f/720);pick.args[2]=bits(48.f/1280);
    process(&pick);assert(!(pick.result&512)); /* beside the strip: the enlarged target must not promise a swipe */
    struct request r=panel_scroll(1);process(&r);assert(r.result&&clicks==kept+1&&cursor_x==515&&cursor_y==341); /* closed, down: the first */
    r=panel_scroll(-1);process(&r);assert(r.result&&clicks==kept+2&&cursor_y==451);                              /* closed, up: the last */
    MEM32(buttons[4]+0xE8)=1;r=panel_scroll(1);process(&r);assert(r.result&&clicks==kept+3&&cursor_y==370);
    int64_t before=s2_swipe_feedback();s2_swipe_pump(observed.context);assert(s2_swipe_feedback()==before);
    MEM32(buttons[4]+0xE8)=0;MEM32(buttons[3]+0xE8)=1;s2_swipe_pump(observed.context);
    assert((uint32_t)s2_swipe_feedback()==0x17DEFBF5&&((s2_swipe_feedback()>>32)&0xFFF)==0x152); /* family 1, five tabs, the second */
    MEM32(buttons[3]+0xE8)=0;MEM32(buttons[0]+0xE8)=1;r=panel_scroll(1);process(&r);assert(r.result&&clicks==kept+3); /* already the last */

    /* The page of the Wants panel lies over the tabs and takes the original pick. A tab under the finger still wins
     * against the button beside the strip, and a point outside every tab goes to that button. */
    {
        uint32_t panels[]={STRIP,PAGE};panel_window(PAGE,0x10A4A60,0x2E9E02BA,HUD,338,322,529,469);panel_children(HUD,LISTS+0x100,panels,2);
        panel_window(BUTTON,b->menu_button_vt,0x9601,ROOT,527,416,547,434);uint32_t tops[]={HUD,BUTTON};panel_children(ROOT,LISTS,tops,2);
        next_hit=PAGE;near_button_hit=1;
        pick=command(S2_OP_nativeTouchUiPick);pick.args[0]=bits(515.f/1280);pick.args[1]=bits(425.f/720);pick.args[2]=bits(48.f/1280);
        process(&pick);assert((pick.result&3)==1&&fabsf(pick.point[1]*1280-515)<1&&fabsf(pick.point[2]*720-424)<1);
        MEM32(PAGE+0x58)=ROOT; /* the same page as a panel of its own: it is no overlay of the strip */
        pick=command(S2_OP_nativeTouchUiPick);pick.args[0]=bits(515.f/1280);pick.args[1]=bits(425.f/720);pick.args[2]=bits(48.f/1280);
        process(&pick);assert((pick.result&3)==1&&fabsf(pick.point[1]*1280-537)<1);
        near_button_hit=0;panel_children(ROOT,LISTS,&hud,1);panel_children(HUD,LISTS+0x100,&strip,1);
    }

    panel_window(PANEL,0x1134B60,0xF15C6B85,ROOT,0,272,190,472);panel_window(BUTTON,b->menu_button_vt,0x2001,PANEL,7,368,67,393);
    for(unsigned floor_id=0x2000;floor_id<=0x2001;++floor_id){
    floor_button_used=floor_button_touched=0;MEM32(BUTTON+0x10)=floor_id;MEM32(PANEL+0x58)=ROOT;
    next_hit=BUTTON;pick=command(S2_OP_nativeTouchUiPick);pick.args[0]=bits(30.f/1280);pick.args[1]=bits(380.f/720);pick.args[2]=bits(48.f/1280);
    MEM32(PANEL+0x10)=0x4BDEFFAB;process(&pick);assert(!floor_button_used); /* portraits use the id 2000 too */
    MEM32(PANEL+0x10)=0;pick.result=0;process(&pick);assert(!floor_button_touched); /* not under the main HUD */
    MEM32(PANEL+0x58)=HUD;MEM32(HUD+0x10)=0x480E8304;
    MEM32(PANEL+0x10)=b->edition==S2_EDITION_LS?0:0xF15C6B85;
    pick.result=0;process(&pick);assert((pick.result&65536)&&floor_button_touched&&!floor_button_used); /* touched, not yet used */
    floor_click(0,0);floor_click(1,1);assert(!floor_button_used);floor_click(0,1);assert(floor_button_used==1);
    }

    static const uint32_t ids[2][2]={{0x37D986A2,0xCC607036},{0x17D986A3,0xA3}};
    unsigned context=observed.context;uint32_t panel=PANEL,tool=TOOLS;
    for(unsigned build=0;build<2;++build){
        panel_window(PANEL,0x1134B60,ids[build][0],ROOT,85,193,1005,469);panel_window(TOOLS,b->menu_button_vt,ids[build][1],PANEL,161,431,185,463);
        panel_children(ROOT,LISTS,&panel,1);panel_children(PANEL,LISTS+0x100,&tool,1);next_hit=TOOLS;
        observed.context=build?S2_TOUCH_BUILD:S2_TOUCH_BUY;
        struct request menu=command(S2_OP_nativeTouchToolMenu);menu.args[0]=6;menu.args[1]=observed.context;
        menu.args[2]=(int64_t)observed.size;menu.args[3]=observed.epoch;struct request again=menu;
        process(&menu);assert(menu.result&&cursor_x==173&&cursor_y==447);
        again.generation=input_generation;unsigned count=clicks;
        for(unsigned bad=0;bad<7;++bad){
            menu=again;if(bad==0)menu.args[0]=5;else if(bad==1)menu.args[0]=9;else if(bad==2)menu.args[1]^=S2_TOUCH_BUY|S2_TOUCH_BUILD;
            else if(bad==3)menu.args[3]++;else if(bad==4)MEM32(TOOLS+0xD8)=1;else if(bad==5)next_hit=SCENE;else MEM32(PANEL+0xD8)=0;
            process(&menu);assert(!menu.result&&clicks==count);MEM32(TOOLS+0xD8)=MEM32(PANEL+0xD8)=3;next_hit=TOOLS;
        }
    }
    /* Options is a mode of the owner itself (6). Over the rewards panel (11, a Buy context) the drawer belongs to Live. */
    {
        const uint32_t owner=MEM32(b->owner_global),mode_object=MEM32(owner+b->owner_mode_object),mode_vt=MEM32(mode_object),drawer=PANEL;
        static const struct {unsigned mode,shown,kept;} modes[]={{2,S2_TOUCH_LIVE,S2_TOUCH_LIVE},{11,S2_TOUCH_BUY,S2_TOUCH_LIVE},
            {3,S2_TOUCH_BUY,S2_TOUCH_BUY},{11,S2_TOUCH_BUY,S2_TOUCH_LIVE},{4,S2_TOUCH_BUILD,S2_TOUCH_BUILD}};
        for(unsigned n=0;n<sizeof modes/sizeof *modes;++n){
            panel_window(PANEL,0x1134B60,0xA2,ROOT,0,272,190,472);panel_children(ROOT,LISTS,&drawer,1);
            MEM32(owner+b->owner_mode)=MEM32(owner+b->owner_requested)=modes[n].mode;
            MEM32(mode_object)=modes[n].mode==2?b->live_mode_vt:b->tools->mode_vt[modes[n].mode]?b->tools->mode_vt[modes[n].mode]:0x123456;
            s2_controls_pump();assert(observed.context==modes[n].shown);
            MEM32(owner+b->owner_mode)=MEM32(owner+b->owner_requested)=6;MEM32(PANEL+0x10)=0xA240;
            for(unsigned tick=0;tick<9;++tick)s2_controls_pump();
            assert(observed.context==(S2_TOUCH_OPTIONS|modes[n].kept));
        }
        /* An open page hides the icons: their panel A200 still tells. A button of the build catalogue has the same id and is no drawer. */
        for(unsigned kind=0;kind<3;++kind){
            const uint32_t icons=STRIP;panel_window(PANEL,kind?0x1134B60:b->button_vt,0xA200,ROOT,0,272,190,472);
            panel_window(STRIP,0x1134B60,kind==1?0xA240:0xA241,PANEL,0,272,190,472);MEM32(STRIP+b->window_flags)=2;
            if(kind)panel_children(PANEL,LISTS+0x800,&icons,1);
            for(unsigned tick=0;tick<9;++tick)s2_controls_pump();
            assert(!(observed.context&S2_TOUCH_OPTIONS)==(kind!=1));
        }
        MEM32(PANEL+0x10)=0xA2;MEM32(owner+b->owner_mode)=MEM32(owner+b->owner_requested)=2;MEM32(mode_object)=mode_vt;s2_controls_pump();
    }
    observed.context=context;MEM32(ROOT+0x54)=children;memset(GPTR(BUTTON),0,0x100);
    next_hit=SCENE;clicks=kept;floor_button_used=0;s2_controls_cancel();s2_controls_pump();
    printf("PASS %s panel swipes (closed and open), tabs under the Wants page, floor button, tools menu and the mode behind Options\n",s2_edition()->distribution);
}
static void preview_cases(const s2_control_binding *b)
{
    const s2_tool_binding *t=b->tools;assert(t);
    enum{OWNER=0xB0000,MODE_OBJECT=0xB1000};
    MEM32(OWNER+t->owner_router)=ROUTER;MEM32(ROUTER)=t->router_vt;MEM32(TOOL_SLOT)=TOOL;
    MEM32(TOOL)=t->object_vt;MEM32(TOOL+t->selection_primary)=HAND;MEM32(TOOL+t->selection_alternate)=ALT_HAND;
    MEM32(HAND)=MEM32(ALT_HAND)=t->hand_vt;
    /* A cleared catalogue returns to idle Hand: neither covering modifier
     * applies. A held object and an unproved selector retain the old mode. */
    MEM8(TOOL+t->selector_flag)=0;
    MEM32(HAND+t->hand_state)=MEM32(HAND+t->hand_object)=0;
    assert(s2_build_tool_mode(TOOL)==S2_BUILD_PLAIN);
    MEM32(HAND+t->hand_state)=1;MEM32(HAND+t->hand_object)=HELD;
    assert(s2_build_tool_mode(TOOL)==S2_BUILD_REMOVE);
    MEM8(TOOL+t->selector_flag)=1;
    MEM32(ALT_HAND+t->hand_state)=MEM32(ALT_HAND+t->hand_object)=0;
    assert(s2_build_tool_mode(TOOL)==S2_BUILD_PLAIN);
    MEM32(ALT_HAND)=0;assert(s2_build_tool_mode(TOOL)==S2_BUILD_REMOVE);
    MEM32(ALT_HAND)=t->hand_vt;MEM8(TOOL+t->selector_flag)=0;
    MEM32(HAND+t->hand_state)=MEM32(ALT_HAND+t->hand_state)=1;
    MEM32(HAND+t->hand_object)=MEM32(ALT_HAND+t->hand_object)=HELD;MEM32(HELD)=0x1234;
    MEM32(t->object_vt+4)=ADDREF;MEM32(t->object_vt+8)=RELEASE;
    void_dispatch_add(t->router_get,original);void_dispatch_add(t->cost_get,original);
    for(unsigned mode=3;mode<=4;++mode){
        MEM32(OWNER+b->owner_mode)=MEM32(OWNER+b->owner_requested)=mode;
        MEM32(MODE_OBJECT)=t->mode_vt[mode]?t->mode_vt[mode]:0x123456; // Unknown mode vtable is a nonce, never invoked.
        next_hit=SCENE;s2_controls_pump();assert(observed.context==(mode==3?S2_TOUCH_BUY:S2_TOUCH_BUILD));
        assert((uint32_t)shown_tool_token==2&&shown_tool_cost==125&&!tool_refs);
        struct request preview=command(S2_OP_nativeTouchObjectPreview);preview.args[0]=(int64_t)shown_tool_token;process(&preview);assert(preview.result);
        uint64_t before_token=shown_tool_token;MEM8(TOOL+t->selector_flag)=1;s2_controls_pump();
        assert(shown_tool_token!=before_token&&(uint32_t)shown_tool_token==2&&!tool_refs);
        preview=command(S2_OP_nativeTouchObjectPreview);preview.args[0]=(int64_t)before_token;process(&preview);assert(!preview.result);
        preview.args[0]=(int64_t)shown_tool_token;process(&preview);assert(preview.result);
        MEM32(ALT_HAND+t->hand_state)=2;preview.result=0;process(&preview);assert(!preview.result);
        MEM32(ALT_HAND+t->hand_state)=1;MEM8(TOOL+t->selector_flag)=0;
    }
    /* Build mode: the wall tool is drawn by dragging (3), the others keep Base's kinds, an unknown tool stays 0. */
    static const uint32_t build[][4]={{0x11A3FA0,0x112DFF0,0x1083D28,3},{0x11A3BA0,0x112DC28,0x1083950,3},{0x11A1DD0,0x112BE90,0x1082058,3},
        {0x11A4F68,0x112F178,0x1084E60,3},{0x11A4460,0x112E680,0x1084388,4},{0x11A2170,0x112C230,0,5},{0x11A22F8,0x112C3B0,0x1082418,0}};
    for(unsigned n=0;n<sizeof build/sizeof *build;++n){
        uint32_t vt=build[n][b->edition-S2_EDITION_CS];if(!vt)continue;
        MEM32(TOOL)=vt;s2_controls_pump();
        assert(observed.context==S2_TOUCH_BUILD&&(uint32_t)shown_tool_token==build[n][3]&&s2_build_tool_kind(TOOL)==build[n][3]);
        if(build[n][3]==3||build[n][3]==4){
            unsigned count=clicks;
            uint64_t before_time=now, before_generation=input_generation;
            int64_t xy[]={bits(.3f),bits(.4f),0,observed.epoch};
            uint32_t lp,keys;
            assert(!drawing_submit(xy,shown_tool_token+(1ULL<<32)));
            reject_marker=1;assert(!drawing_submit(xy,shown_tool_token)&&!drawing_ticket);
            reject_marker=2;assert(drawing_submit(xy,shown_tool_token)&&!drawing_ticket);
            reject_marker=0;
            assert(drawing_submit(xy,shown_tool_token)&&drawing_ticket);
            assert(!drawing_submit(xy,shown_tool_token));
            unsigned stale=drawing_marker;
            drawing_ticket=0;s2_controls_pump();assert(clicks==count);
            assert(drawing_submit(xy,shown_tool_token));
            now+=UINT64_C(4000000000);s2_controls_pump();
            assert(drawing_ticket==drawing_marker&&clicks==count); /* still behind prior messages */
            s2_controls_drawing_drop(stale);
            assert(!s2_controls_drawing_take(stale,0,&lp,&keys));
            assert(s2_controls_drawing_take(drawing_marker,0,&lp,&keys));
            assert(s2_controls_drawing_take(drawing_marker,1,&lp,&keys));
            assert(!s2_controls_drawing_take(drawing_marker,1,&lp,&keys)&&clicks==count+1);
            assert(drawing_submit(xy,shown_tool_token));drawing.expiry=now;
            s2_controls_pump();assert(!drawing_ticket&&clicks==count+1);
            for(unsigned change=0;change<5;++change){
                assert(drawing_submit(xy,shown_tool_token));
                if(change==0)++input_generation;
                if(change==1)MEM32(TOOL)=0;
                int moved=s2_controls_drawing_take(drawing_marker,0,&lp,&keys);
                assert(moved==(change>=2));
                if(change==2)shown_tool_token+=1ULL<<32;
                if(change==3)drawing_ticket=0;
                if(change==4)change_input_during_pick=1;
                assert(!s2_controls_drawing_take(drawing_marker,1,&lp,&keys)&&clicks==count+1);
                s2_controls_drawing_drop(drawing_marker);
                change_input_during_pick=0;
                MEM32(TOOL)=vt;s2_controls_pump();
            }
            clicks=count;now=before_time;input_generation=before_generation;
        }
        unsigned stable_build=s2_build_mode_shown();
        MEM32(MANAGER+b->manager_capture)=ROOT; s2_controls_pump();
        assert(!shown_tool_token && s2_build_mode_shown()==stable_build);
        MEM32(MANAGER+b->manager_capture)=0; s2_controls_pump();
        assert(shown_tool_token && s2_build_mode_shown()==stable_build);
        for(unsigned ed=0;ed<3;++ed)if(ed!=(unsigned)b->edition-S2_EDITION_CS&&build[n][ed]){MEM32(TOOL)=build[n][ed];assert(!s2_build_tool_kind(TOOL));}
    }
    MEM32(TOOL)=t->object_vt;s2_controls_pump();
    MEM32(OWNER+b->owner_mode)=MEM32(OWNER+b->owner_requested)=2;MEM32(MODE_OBJECT)=b->live_mode_vt;
    MEM32(TOOL)=t->live_vt;s2_controls_pump();assert(observed.context==S2_TOUCH_LIVE&&(uint32_t)shown_tool_token==1&&!tool_refs);
}
static void target_owner_cases(const s2_control_binding *b)
{
    const s2_target_binding *t=s2_targets_binding();assert(t);
    uint32_t vt=t->code_end+0x10000;
    MEM32(TOOL)=b->tools->live_vt;MEM32(TOOL+4)=SCENE+0xE8;MEM32(TOOL_SLOT)=TOOL;
    MEM32(b->tools->live_vt+4)=ADDREF;MEM32(b->tools->live_vt+8)=RELEASE;
    MEM32(b->tools->live_vt+0x20)=t->live_click;MEM32(b->tools->live_vt+0x3C)=t->live_id;
    MEM32(b->tools->live_vt+0x74)=0x500700;MEM32(b->tools->live_vt+0x78)=t->ground;
    MEM32(0x120000)=vt;MEM32(vt+t->node_slot)=0x500710;
    MEM32(0x121000)=vt+0x1000;MEM32(vt+0x1000+0x180)=t->kind_get;MEM32(vt+0x1000+0xB8)=t->id_get;MEM32(vt+0x1000+0x34)=0x500740;
    MEM32(0x122000)=vt+0x2000;MEM32(vt+0x2000+0x3C)=0x500720;
    MEM32(0x123000)=vt+0x3000;MEM32(vt+0x3000+0x48)=0x500730;
    uint32_t dispatches[]={t->live_click,t->live_id,t->kind_get,t->id_get,t->ground,0x500700,0x500710,0x500720,0x500730,0x500740};
    for(unsigned i=0;i<sizeof dispatches/sizeof *dispatches;++i)void_dispatch_add(dispatches[i],original);
    target_mock=1;next_hit=SCENE;
    for(unsigned scenario=0;scenario<5;++scenario){
        struct request query=command(S2_OP_nativeTouchTargets);query.args[0]=bits(.3f);query.args[1]=bits(.4f);query.args[2]=4;
        process(&query);assert(query.result&&query.targets&&query.targets->count==1&&tool_refs==1&&target_offer.release);
        s2_world_target item=query.targets->items[0];free(query.targets);
        struct request confirm=command(S2_OP_nativeTouchConfirmTarget);confirm.args[0]=item.x;confirm.args[1]=item.y;confirm.args[2]=(int64_t)item.key;
        if(scenario==1)++target_id_mock;
        if(scenario==2)eligible_mock=0;
        if(scenario==3)++input_generation;
        if(scenario==4)MEM32(TOOL_SLOT)=0;
        process(&confirm);assert(!!confirm.result==(scenario==0));
        if(scenario<3)assert(!tool_refs&&!target_offer.release);
        else{target_offer_drop();assert(!tool_refs);}
        eligible_mock=1;target_id_mock=50;MEM32(TOOL_SLOT)=TOOL;
    }
    if(t->sledge_vt){
        uint32_t owner=MEM32(b->owner_global),mode_object=MEM32(owner+b->owner_mode_object),old_type=MEM32(mode_object);
        MEM32(owner+b->owner_mode)=MEM32(owner+b->owner_requested)=4;
        if(b->tools->mode_vt[4])MEM32(mode_object)=b->tools->mode_vt[4];
        MEM32(TOOL)=t->sledge_vt;MEM32(t->sledge_vt+4)=ADDREF;MEM32(t->sledge_vt+8)=RELEASE;
        MEM32(t->sledge_vt+0x20)=t->hand_click;MEM32(t->sledge_vt+0x3C)=t->sledge_id;
        MEM32(t->sledge_vt+0x74)=0x500700;MEM32(t->sledge_vt+0x78)=t->ground;
        void_dispatch_add(t->hand_click,original);void_dispatch_add(t->sledge_id,original);
        target_mock=0;s2_controls_pump();assert(observed.context==S2_TOUCH_BUILD&&shown_tool_token&&(uint32_t)shown_tool_token==5);
        uint64_t old_token=shown_tool_token;MEM32(TOOL+0x100)=t->sledge_vt;MEM32(TOOL+0x104)=SCENE+0xE8;MEM32(TOOL_SLOT)=TOOL+0x100;
        s2_controls_pump();assert(shown_tool_token!=old_token&&(uint32_t)shown_tool_token==5);MEM32(TOOL_SLOT)=TOOL;s2_controls_pump();
        MEM32(TOOL+0x100)=0x160000;MEM32(TOOL_SLOT)=TOOL+0x100;s2_controls_pump();
        assert(shown_tool_token&&(uint32_t)shown_tool_token==0);old_token=shown_tool_token;
        MEM32(TOOL+0x200)=0x160000;MEM32(TOOL+0x204)=SCENE+0xE8;MEM32(TOOL_SLOT)=TOOL+0x200;s2_controls_pump();
        assert(shown_tool_token!=old_token&&(uint32_t)shown_tool_token==0);MEM32(TOOL_SLOT)=TOOL;s2_controls_pump();
        target_mock=1;eligible_mock=0;
        struct request query=command(S2_OP_nativeTouchTargets);query.args[0]=bits(.3f);query.args[1]=bits(.4f);query.args[2]=4;
        process(&query);assert(query.result&&query.targets&&query.targets->count==1&&tool_refs==1);
        s2_world_target item=query.targets->items[0];free(query.targets);
        struct request confirm=command(S2_OP_nativeTouchConfirmTarget);confirm.args[0]=item.x;confirm.args[1]=item.y;confirm.args[2]=(int64_t)item.key;
        process(&confirm);assert(confirm.result&&!tool_refs);eligible_mock=1;
        MEM32(owner+b->owner_mode)=MEM32(owner+b->owner_requested)=2;MEM32(mode_object)=old_type;MEM32(TOOL)=b->tools->live_vt;target_mock=0;s2_controls_pump();
    }
    target_mock=0;
    printf("PASS %s actual owner area offers: retained tool, fresh object ID/action eligibility, stale input and changed tool reject, balanced lifetime\n",s2_edition()->distribution);
}
static unsigned preview_original_calls,anchor_original_calls;
static uint32_t anchor_argument,anchor_point[3];
static void anchor_original_mock(void){++anchor_original_calls;anchor_argument=MEM32(g_esp+4);memcpy(anchor_point,GPTR(anchor_argument),12);g_esp+=8;g_eax=0x5678;}
static void preview_original_mock(void){++preview_original_calls;g_esp+=8;g_eax=0x1234;}
static void fill_owner_cases(const s2_control_binding *b){
    enum{OWNER=0xB0000,MODE_OBJECT=0xB1000,PAINTER=0x130000,PVT=0x131000};
    unsigned char tool_copy[0x200];memcpy(tool_copy,GPTR(TOOL),sizeof tool_copy);
    uint32_t old_mode=MEM32(OWNER+b->owner_mode),old_requested=MEM32(OWNER+b->owner_requested),old_mode_vt=MEM32(MODE_OBJECT);
    const fill_binding *f=fill_current();MEM32(OWNER+b->owner_mode)=MEM32(OWNER+b->owner_requested)=4;MEM32(MODE_OBJECT)=b->tools->mode_vt[4]?b->tools->mode_vt[4]:0x123456;
    MEM32(TOOL_SLOT)=TOOL;MEM32(TOOL)=f->floor;MEM32(TOOL+4)=SCENE+b->scene_interface;MEM32(TOOL+0x20)=1;MEM8(TOOL+0x10)=MEM8(TOOL+0x1C)=0;
    MEM32(TOOL+0x54)=PAINTER;MEM32(PAINTER)=PVT;MEM32(TOOL+0x80)=MEM32(TOOL+0x7C)=1;
    uint32_t vts[]={b->manager_vt,b->root_vt,b->concrete_root_vt,b->scene_vt,f->floor};for(unsigned n=0;n<5;++n){MEM32(vts[n]+4)=ADDREF;MEM32(vts[n]+8)=RELEASE;}
    MEM32(f->floor+0x2C)=f->floor_set;MEM32(f->floor+0x20)=f->event;
    void_dispatch_add(f->floor_set,original);void_dispatch_add(f->event,original);
    next_hit=SCENE;fill_fixture_active=1;s2_controls_pump();assert(observed.context==S2_TOUCH_BUILD&&(uint32_t)shown_tool_token==3&&s2_fill_visible()==1);
    uint64_t receipt=s2_fill_request(400,300,shown_tool_token,observed.context,observed.size,observed.epoch);assert((unsigned)receipt==S2_SLIDER_IN_PROGRESS);
    s2_controls_pump();
    if((unsigned)s2_fill_status((unsigned)(receipt>>32))!=S2_SLIDER_CHANGED)fprintf(stderr,"fill status=%u downs=%u ups=%u sceneparent=%X sceneflags=%X rootflags=%X toolowner=%X\n",(unsigned)s2_fill_status((unsigned)(receipt>>32)),fill_fixture_downs,fill_fixture_ups,MEM32(SCENE+0x58),MEM32(SCENE+0xD8),MEM32(ROOT+0xD8),MEM32(TOOL+4));
    assert((unsigned)s2_fill_status((unsigned)(receipt>>32))==S2_SLIDER_CHANGED&&fill_fixture_downs==1&&fill_fixture_ups==1);
    assert(!fill_fixture_refs[0]&&!fill_fixture_refs[1]&&!fill_fixture_refs[2]&&!fill_fixture_refs[3]);
    fill_fixture_active=0;memcpy(GPTR(TOOL),tool_copy,sizeof tool_copy);MEM32(OWNER+b->owner_mode)=old_mode;MEM32(OWNER+b->owner_requested)=old_requested;MEM32(MODE_OBJECT)=old_mode_vt;s2_controls_pump();
    printf("PASS %s actual owner fill mailbox executes outside owner mutex, preserves refs/modes and completes one original Down/Up\n",s2_edition()->distribution);
}
static void freeze_cases(const s2_control_binding *b)
{
    const preview_binding *p=preview_bindings+(s2_edition()->id-S2_EDITION_CS);
    MEM32(TOOL)=b->tools->object_vt;MEM32(TOOL+b->tools->selection_primary)=HAND;MEM8(TOOL+b->tools->selector_flag)=0;
    MEM32(HAND)=b->tools->hand_vt;MEM32(HAND+b->tools->hand_state)=3;MEM32(HAND+b->tools->hand_object)=HELD;
    MEM32(0xB0000+b->owner_mode)=MEM32(0xB0000+b->owner_requested)=3;MEM32(0xB1000)=b->tools->mode_vt[3];
    MEM32(b->tools->object_vt+p->move_slot)=p->move;MEM32(b->tools->object_vt+p->quantize_slot)=p->quantize;MEM32(b->tools->object_vt+p->anchor_slot)=p->anchor;
    void_dispatch_add(p->move,preview_original_mock);void_dispatch_add(p->quantize,preview_original_mock);void_dispatch_add(p->anchor,anchor_original_mock);s2_preview_hooks_init();
    s2_preview_publish(TOOL,HAND,HELD);s2_preview_reset();g_ecx=TOOL;uint32_t sp=g_esp;g_eax=0xABCD0000;
    void_dispatch_find(p->move)();assert(!preview_original_calls&&g_esp==sp+8&&g_eax==0xABCD0001);
    s2_preview_approve(HELD);g_ecx=TOOL;void_dispatch_find(p->move)();assert(preview_original_calls==1&&g_eax==0x1234);
    g_ecx=TOOL;void_dispatch_find(p->quantize)();assert(preview_original_calls==1);
    MEM32(HAND+b->tools->hand_state)=1;s2_preview_reset();g_ecx=TOOL;void_dispatch_find(p->move)();assert(preview_original_calls==2);
    MEM32(HAND+b->tools->hand_state)=3;s2_preview_approve(HELD);s2_preview_publish(TOOL,HAND,HELD+4);assert(!preview_approved);
    s2_preview_publish(TOOL,HAND,HELD);s2_preview_approve(HELD);s2_preview_reset();assert(!preview_approved);
    uint32_t hover=0xE7000;MEM32(hover)=999;MEM32(hover+4)=888;MEM32(hover+8)=777;
    MEM32(HAND+p->hand_point)=11;MEM32(HAND+p->hand_point+4)=22;MEM32(HAND+p->hand_point+8)=3;
    MEM8(HAND+p->valid)=1;MEM32(HAND+p->container)=0;g_ecx=TOOL;sp=g_esp;MEM32(sp+4)=hover;
    void_dispatch_find(p->anchor)();assert(anchor_original_calls==1&&anchor_argument==TOOL+p->tool_point&&anchor_point[0]==11&&anchor_point[1]==22&&anchor_point[2]==3);
    assert(g_esp==sp+8&&g_eax==0x5678&&MEM32(sp+4)==hover);
    MEM32(HAND+p->container)=HELD;g_ecx=TOOL;sp=g_esp;MEM32(sp+4)=hover;void_dispatch_find(p->anchor)();assert(anchor_original_calls==1&&g_esp==sp+8&&MEM32(sp+4)==hover);
    MEM32(HAND+p->container)=0;MEM8(HAND+p->valid)=0;g_ecx=TOOL;sp=g_esp;MEM32(sp+4)=hover;void_dispatch_find(p->anchor)();assert(anchor_original_calls==1&&g_esp==sp+8);
    MEM8(HAND+p->valid)=1;s2_preview_approve(HELD);g_ecx=TOOL;sp=g_esp;MEM32(sp+4)=hover;void_dispatch_find(p->anchor)();assert(anchor_original_calls==2&&anchor_argument==hover&&anchor_point[0]==999&&MEM32(sp+4)==hover);
    s2_preview_reset();
    MEM32(TOOL)=b->tools->live_vt;MEM32(0xB0000+b->owner_mode)=MEM32(0xB0000+b->owner_requested)=2;MEM32(0xB1000)=b->live_mode_vt;
    printf("PASS %s actual owned preview hooks: frozen native return ABI, explicit resume, catalog state, stationary rotation and changed-selection reset\n",s2_edition()->distribution);
}
static void caf_cases(const s2_control_binding *b,int owner_cases)
{
    const s2_caf_binding *c=s2_caf_binding_for(b->edition);enum {CAF=0x130000,RESOURCE=0x131000,ROT=0x132000,HEAD=0x133000,NODE=0x133100};
    MEM32(MANAGER)=b->manager_vt;MEM32(MANAGER+b->manager_root)=ROOT;MEM32(MANAGER+b->manager_capture)=0;
    MEM32(0xB0000)=b->owner_vt;MEM32(b->owner_global)=0xB0000;MEM32(0xB0000+b->owner_mode)=MEM32(0xB0000+b->owner_requested)=1;
    memset(GPTR(CAF),0,0x600);MEM32(CAF)=c->editor;MEM32(CAF+4)=MANAGER;MEM32(CAF+0x58)=ROOT;MEM32(CAF+0xD8)=3;
    MEM32(CAF+c->resource)=RESOURCE;MEM32(CAF+c->ready)=1;MEM32(CAF+c->procedure_offset)=c->procedure;
    MEM32(ROT+4)=MANAGER;MEM32(ROT+0x58)=CAF;MEM32(ROT+0xD8)=3;MEM32(ROT+0x10)=0x4D097B6D;MEM32(ROT+0x98)=HEAD;
    MEM32(HEAD)=MEM32(HEAD+4)=NODE;MEM32(NODE)=MEM32(NODE+4)=HEAD;MEM32(NODE+8)=CAF+c->procedure_offset;
    assert(s2_caf_ready(b,CAF,MANAGER,ROOT)&&s2_caf_rotation(c,ROT,CAF,MANAGER));
    MEM32(CAF+c->closing)=1;assert(!s2_caf_ready(b,CAF,MANAGER,ROOT));MEM32(CAF+c->closing)=0;
    MEM32(NODE+8)++;assert(!s2_caf_rotation(c,ROT,CAF,MANAGER));MEM32(NODE+8)--;
    if(owner_cases){
        g_ecx=CAF;void_dispatch_find(c->paint)();assert(observed.caf==CAF);next_hit=ROT;s2_controls_pump();assert(observed.context==S2_TOUCH_CAS);
        assert(caf_reframed==CAF&&s2_controls_caf_view()==CAF);
        MEM32(MANAGER+b->manager_modal)=BUTTON;assert(!s2_caf_ready(b,CAF,MANAGER,ROOT)&&s2_controls_caf_view()==CAF);MEM32(MANAGER+b->manager_modal)=0;
        MEM32(CAF+0xD8)=2;assert(!s2_controls_caf_view());MEM32(CAF+0xD8)=3;
        struct request hit=command(S2_OP_nativeTouchHitKind);hit.args[0]=bits(.3f);hit.args[1]=bits(.4f);process(&hit);assert(hit.result==2);
        unsigned epoch=observed.epoch;MEM32(MANAGER+b->manager_capture)=ROT;s2_controls_pump();assert(observed.context==S2_TOUCH_CAS&&observed.epoch==epoch);
        MEM32(MANAGER+b->manager_capture)=BUTTON;s2_controls_pump();assert(observed.context!=S2_TOUCH_CAS&&observed.epoch!=epoch);
        MEM32(MANAGER+b->manager_capture)=0;s2_controls_pump();assert(observed.context==S2_TOUCH_CAS);
        g_ecx=CAF;void_dispatch_find(0x5007A0)();assert(!observed.caf);s2_controls_pump();assert(observed.context!=S2_TOUCH_CAS&&!caf_reframed&&!s2_controls_caf_view());
    }
    MEM32(0xB0000+b->owner_mode)=MEM32(0xB0000+b->owner_requested)=2;next_hit=SCENE;
    printf("PASS %s actual CAF core/owner: typed editor, ready/closing, original registered rotation procedure, allowed capture and destruction invalidation\n",owner_cases?s2_edition()->distribution:"castaway");
}
static void scale_cases(void)
{
    s2_controls_pump();s2_stories_scale_start(300);shared_scale_mock=150;
    struct request scale=command(S2_OP_nativeSetUiScale);scale.args[0]=200;process(&scale);assert(!scale.result&&!resize_count_mock&&s2_stories_scale_value()==300);
    scale.args[0]=150;input_active_mock=1;process(&scale);input_active_mock=0;assert(!scale.result&&!resize_count_mock);
    batch_open_mock=1;process(&scale);batch_open_mock=0;assert(!scale.result&&!resize_count_mock&&s2_stories_scale_value()==300);
    resize_ok_mock=0;process(&scale);assert(!scale.result&&resize_count_mock==1&&s2_stories_scale_value()==300);resize_ok_mock=1;
    unsigned epoch=observed.epoch;process(&scale);assert(scale.result&&resize_count_mock==2&&s2_stories_scale_value()==150&&observed.epoch!=epoch);
    scale=command(S2_OP_nativeSetUiScale);scale.args[0]=150;_putenv_s("S2_UI_SCALE","250");process(&scale);assert(!scale.result&&s2_stories_scale_value()==250&&resize_count_mock==2);_putenv_s("S2_UI_SCALE","");
    s2_controls_pump();printf("PASS %s actual live-scale owner: fresh durable intent, idle-input guard, resize failure rollback, QA exclusion and epoch invalidation\n",s2_edition()->distribution);
}
// nativeMouseMove/nativeMouseWarp (production pointer_input) and the legacy on_input clamp (stories_input.h): no position outside the
// game rect reaches the guest and the DirectInput step equals the cursor step whenever the point is absolute.
static void pointer_cases(void)
{
    int64_t a[3]={0};
    cursor_x=400;cursor_y=300;di_x=di_y=0;
    a[0]=bits(-.1f);a[1]=bits(1.2f);a[2]=0;pointer_input(S2_OP_nativeMouseMove,a);
    assert(cursor_x==0&&cursor_y==719&&di_x==-400&&di_y==419); // clamped absolute point; DI delta == cursor delta
    a[0]=bits(1.5f);a[1]=bits(-3.f);pointer_input(S2_OP_nativeMouseMove,a);
    assert(cursor_x==1279&&cursor_y==0&&di_x==-400+1279&&di_y==419-719);
    a[0]=bits(-.1f);a[1]=bits(1.2f);pointer_input(S2_OP_nativeMouseWarp,a);assert(cursor_x==0&&cursor_y==719);
    /* Ground/object chooser confirmation uses integer pixels. The following
     * normalized mouse path must preserve every one, especially the right
     * half where the old w-1 transform shifted a point onto a neighbour. */
    for(int px=0;px<1280;px++){
        a[0]=bits(px/1280.f);a[1]=bits(499.f/720);a[2]=0;
        pointer_input(S2_OP_nativeMouseWarp,a);assert(cursor_x==px&&cursor_y==499);
    }
    for(int py=0;py<720;py++){
        a[0]=bits(950.f/1280);a[1]=bits(py/720.f);a[2]=0;
        pointer_input(S2_OP_nativeMouseWarp,a);assert(cursor_x==950&&cursor_y==py);
    }
    a[0]=bits(NAN);a[1]=bits(.5f);cursor_x=7;cursor_y=9;pointer_input(S2_OP_nativeMouseMove,a);pointer_input(S2_OP_nativeMouseWarp,a);
    assert(cursor_x==7&&cursor_y==9); // not finite: ignored
    cursor_x=3;cursor_y=715;di_x=di_y=0;
    a[0]=bits(-.5f);a[1]=bits(2.f);a[2]=1;pointer_input(S2_OP_nativeMouseMove,a); // relative, far outside: limited to one screen
    assert(cursor_x==0&&cursor_y==719&&di_x==-640&&di_y==720);
    a[0]=bits(.25f);a[1]=bits(-.25f);pointer_input(S2_OP_nativeMouseMove,a);
    assert(cursor_x==320&&cursor_y==539&&cursor_x>=0&&cursor_x<1280&&cursor_y>=0&&cursor_y<720);
    // legacy on_input: x,y computed from the window can be negative (swipe from the edge: -17x330) or beyond the rect
    int x=-17,y=330;s2_stories_clamp_pointer(&x,&y,1280,720);assert(x==0&&y==330);
    x=1300;y=800;s2_stories_clamp_pointer(&x,&y,1280,720);assert(x==1279&&y==719);
    x=640;y=360;s2_stories_clamp_pointer(&x,&y,1280,720);assert(x==640&&y==360);
    x=-5;y=-5;s2_stories_clamp_pointer(&x,&y,0,0);assert(x==-5&&y==-5); // no extent: untouched (on_input returns before)
    for(int raw=-60;raw<1400;raw+=37){ // the on_input sequence: clamp, step to the cursor, DirectInput step == cursor step
        unsigned ux,uy;int px=raw,py=raw/2-20;cursor_x=500;cursor_y=100;di_x=di_y=0;
        s2_stories_clamp_pointer(&px,&py,1280,720);void_input_cursor(&ux,&uy);void_input_mouse_move(px-(int)ux,py-(int)uy);
        assert(cursor_x>=0&&cursor_x<1280&&cursor_y>=0&&cursor_y<720&&cursor_x==px&&cursor_y==py&&di_x==cursor_x-500&&di_y==cursor_y-100);
    }
    printf("PASS %s pointer input: absolute -0.1,1.2 and relative moves keep the cursor in range, DirectInput step == cursor step, on_input clamp\n",s2_edition()->distribution);
}
/* The Java entry points (input_call, input_query) with the picture fitted into a window: every position, distance and
 * size of the wire counts from the window, the game counts from the picture. */
uint64_t s2_frame_stats_read(uint32_t *intervals,unsigned count){(void)intervals;(void)count;return 0;}
void s2_frame_stats_gpu_get(char text[300]){text[0]=0;}
int s2_policy_fps_limit(void){return 0;}
int s2r_selected_backend(void){return 0;}
int s2_cheat_testing_enabled(void){return 0;}
int s2_setting_java_bind(JNIEnv *env,jobject activity){(void)env;(void)activity;return 1;}
jboolean Java_org_sims2_port_GameActivity_nativeNeighborhoodActive(JNIEnv *env,jclass c,jboolean on){(void)env;(void)c;return on;}
jboolean Java_org_sims2_port_GameActivity_nativeNeighborhoodBackground(JNIEnv *env,jclass c){(void)env;(void)c;return 0;}
static jlong wire_args[8];static jsize wire_count;static float wire_point[3];
static jint cursor_previous;static unsigned cursor_calls;
jintArray s2_cursor_sample_jni(JNIEnv *env,jint previous){(void)env;cursor_previous=previous;++cursor_calls;return (jintArray)(uintptr_t)0x7151;}
static jsize JNICALL jni_length(JNIEnv *env,jarray a){(void)env;(void)a;return wire_count;}
static void JNICALL jni_longs(JNIEnv *env,jlongArray a,jsize at,jsize n,jlong *out){(void)env;(void)a;assert(!at&&n==wire_count);memcpy(out,wire_args,(size_t)n*sizeof *out);}
static jfloatArray JNICALL jni_new_floats(JNIEnv *env,jsize n){(void)env;assert(n==3);return (jfloatArray)wire_point;}
static void JNICALL jni_floats(JNIEnv *env,jfloatArray a,jsize at,jsize n,const jfloat *in){(void)env;(void)a;assert(!at&&n==3);memcpy(wire_point,in,sizeof wire_point);}
static struct request served;
/* The timed wait expires while the owner still holds the local result.
 * The next wake publishes it, even after the 500 ms admission deadline. */
static void serve_cold_preset(void)
{
    assert(control_lock&&request.operation==S2_OP_nativeSetMinimalGraphics);
    if(request.state==1){
        request.state=2;served=request;control_lock=0;
        if(cold_mode==5)now=request.expiry;
        process(&served);
        control_lock=1;wait_timeout=1;
    }else{
        assert(request.state==2);served.state=3;request=served;
        if(cold_mode==6)invalidate_locked();
    }
}
static void cold_preset_cases(void)
{
    uint64_t saved_time=now,saved_input=input_generation;
    int64_t on[]={1};
    assert(!wait_serves&&!exchange(S2_OP_nativeSetMinimalGraphics,on,1,NULL)&&!request.state);
    wait_serves=serve_cold_preset;
    for(cold_mode=1;cold_mode<=6;++cold_mode){
        unsigned prior=cold_calls;
        int64_t result=exchange(S2_OP_nativeSetMinimalGraphics,on,1,NULL);
        assert(result==(cold_mode==1||cold_mode==6));
        assert(cold_calls==prior+(cold_mode!=5)&&!request.state&&!wait_timeout);
        MEM32(MANAGER+binding->manager_capture)=0;
    }
    cold_mode=0;wait_serves=NULL;now=saved_time;input_generation=saved_input;s2_controls_pump();
    puts("PASS cold preset receipt, late queue rejection, input/epoch/capture loss and post-commit wake");
}
static void serve(void)
{
    assert(control_lock&&request.state==1);request.state=2;served=request;control_lock=0;process(&served);
    control_lock=1;served.state=3;request=served;
}
static const struct JNINativeInterface jni_table={.GetArrayLength=jni_length,.GetLongArrayRegion=jni_longs,.NewFloatArray=jni_new_floats,.SetFloatArrayRegion=jni_floats};
static int64_t java(int op,int n,const int64_t *args)
{
    JNIEnv env=&jni_table;wire_count=n;memset(wire_args,0,sizeof wire_args);for(int i=0;i<n;++i)wire_args[i]=args[i];
    memset(&served,0,sizeof served);picked_x=picked_y=-1;
    if(op==S2_OP_nativeTouchUiPick||op==S2_OP_nativeReadText||op==S2_OP_nativeTouchReadText||op==S2_OP_nativeTouchTargets)
        return input_query(&env,NULL,op,(jlongArray)wire_args)!=NULL;
    return input_call(&env,NULL,op,(jlongArray)wire_args,NULL);
}
#define JAVA(op,...) java(S2_OP_##op,(int)(sizeof((int64_t[]){__VA_ARGS__})/sizeof(int64_t)),(int64_t[]){__VA_ARGS__})
#define FILL_TOKEN ((int64_t)((UINT64_C(7)<<32)|3))
struct view_case {int game_w,game_h,window_w,window_h;};
/* Where the window shows a game pixel: the rectangle of the renderers. */
static float seen_x(const struct view_case *c,float gx)
{int32_t x,y,w,h;s2r_fit((uint32_t)c->game_w,(uint32_t)c->game_h,(uint32_t)c->window_w,(uint32_t)c->window_h,&x,&y,&w,&h);return (gx*w/c->game_w+x)/c->window_w;}
static float seen_y(const struct view_case *c,float gy)
{int32_t x,y,w,h;s2r_fit((uint32_t)c->game_w,(uint32_t)c->game_h,(uint32_t)c->window_w,(uint32_t)c->window_h,&x,&y,&w,&h);return (gy*h/c->game_h+y)/c->window_h;}
static void near_point(int x,int y,int wx,int wy){if(abs(x-wx)>1||abs(y-wy)>1){printf("point %d,%d, expected %d,%d\n",x,y,wx,wy);fflush(stdout);}assert(abs(x-wx)<=1&&abs(y-wy)<=1);}
static void view_case_run(const struct view_case *c)
{
    const int w=c->game_w,h=c->game_h;const unsigned context=observed.context;const uint64_t size=observed.size;
    screen_w=w;screen_h=h;window_mock=(ANativeWindow){c->window_w,c->window_h};
    observed.size=((uint64_t)(uint32_t)h<<32)|(uint32_t)w;wait_serves=serve;near_button_hit=0;
    const float fit=fminf((float)c->window_w/w,(float)c->window_h/h);
    const int side_bars=c->window_w-w*fit>2,top_bars=c->window_h-h*fit>2;
    /* What the player sees at a game pixel is what the touch reaches: the corners, the rows near the edges, the middle. */
    const int points[][2]={{20,20},{w-20,20},{20,h-20},{w-20,h-20},{w/2,h/2},{w/3,h-20},{w/2,20}};
    for(unsigned i=0;i<sizeof points/sizeof *points;++i){
        const int gx=points[i][0],gy=points[i][1];const int64_t x=bits(seen_x(c,(float)gx)),y=bits(seen_y(c,(float)gy));
        const int64_t epoch=observed.epoch,mode=(int64_t)observed.context;const int64_t area=(int64_t)observed.size;
        next_hit=SCENE;
        assert(JAVA(nativeTouchHitKind,x,y)==2);near_point(picked_x,picked_y,gx,gy);
        assert(JAVA(nativeTouchUiPick,x,y,bits(48.f/c->window_w)));near_point(picked_x,picked_y,gx,gy);
        assert(wire_point[0]==2&&fabsf(wire_point[1]-real(x))*c->window_w<=2&&fabsf(wire_point[2]-real(y))*c->window_h<=2);
        /* 48 view pixels stay 48 view pixels of the picture. */
        assert(fabsf(real(served.args[2])*w*fit-48)<1);
        JAVA(nativeTouchTargets,x,y,24);near_point(picked_x,picked_y,gx,gy);
        const unsigned clicked=clicks;
        assert(JAVA(nativeCsPoint,x,y,0,epoch,shown_tool_token));near_point(cursor_x,cursor_y,gx,gy);assert(clicks==clicked+1);
        JAVA(nativeTouchScroll,x,y,1,mode,area,epoch);near_point(picked_x,picked_y,gx,gy);
        JAVA(nativeTouchFling,x,y,1,mode,area,epoch,1);near_point(picked_x,picked_y,gx,gy);
        observed.context=S2_TOUCH_BUY;
        JAVA(nativeTouchCatalogInfo,x,y,S2_TOUCH_BUY,area,epoch);near_point(picked_x,picked_y,gx,gy);
        observed.context=context;
        JAVA(nativeReadText,x,y);near_point((int)lroundf(real(served.args[0])*(w-1)),(int)lroundf(real(served.args[1])*(h-1)),gx,gy);
        JAVA(nativeTouchReadText,x,y);near_point((int)lroundf(real(served.args[0])*(w-1)),(int)lroundf(real(served.args[1])*(h-1)),gx,gy);
        tip_x=tip_y=-1;assert(JAVA(nativeTouchTooltip,x,y,0));near_point(tip_x,tip_y,gx,gy);
        fill_shown=1;fill_token=FILL_TOKEN;fill_request.state=0;
        assert(JAVA(nativeTouchFillRoom,x,y,FILL_TOKEN,S2_TOUCH_BUILD,area,epoch)!=S2_SLIDER_REJECTED);near_point(fill_request.x,fill_request.y,gx,gy);
        fill_request.state=0;
        cursor_x=cursor_y=0;JAVA(nativeMouseMove,x,y,0);near_point(cursor_x,cursor_y,gx,gy);
        cursor_x=cursor_y=0;JAVA(nativeMouseWarp,x,y);near_point(cursor_x,cursor_y,gx,gy);
    }
    /* A button found beside the finger: Java gets back the point of the window where the button is seen. */
    const uint32_t kept[]={MEM32(BUTTON+0x24),MEM32(BUTTON+0x28),MEM32(BUTTON+0x2C),MEM32(BUTTON+0x30)};
    MEM32(BUTTON+0x24)=(uint32_t)w/2-10;MEM32(BUTTON+0x28)=(uint32_t)h-30;MEM32(BUTTON+0x2C)=(uint32_t)w/2+10;MEM32(BUTTON+0x30)=(uint32_t)h-10;
    near_button_hit=1;next_hit=SCENE;
    JAVA(nativeTouchUiPick,bits(seen_x(c,(float)(w/2-12))),bits(seen_y(c,(float)(h-20))),bits(48.f/c->window_w));
    assert((int)wire_point[0]==(1|65536)&&fabsf(wire_point[1]-seen_x(c,(float)(w/2)))*c->window_w<=2&&
        fabsf(wire_point[2]-seen_y(c,(float)(h-20)))*c->window_h<=2);
    near_button_hit=0;
    /* The camera follows the finger: a pan of a tenth of the picture is a tenth, whatever the window. The same for a stick. */
    float moved[2];
    JAVA(nativeTouchPan,bits(seen_x(c,w*.4f)),bits(seen_y(c,h*.4f)),bits(seen_x(c,w*.5f)),bits(seen_y(c,h*.5f)));
    assert(served.result==1);moved[0]=real(served.args[2])-real(served.args[0]);moved[1]=real(served.args[3])-real(served.args[1]);
    assert(fabsf(moved[0]-.1f)<.0005f&&fabsf(moved[1]-.1f)<.0005f);
    JAVA(nativeTouchCamera,bits(.1f*w*fit/c->window_w),bits(.1f*h*fit/c->window_h),0,0,0);
    assert(served.result==1&&fabsf(real(served.args[0])-.1f)<.0005f&&fabsf(real(served.args[1])-.1f)<.0005f);
    /* Outside the window nothing is asked, as before. */
    served.id=0;assert(!JAVA(nativeTouchPan,bits(-.1f),bits(.5f),bits(.2f),bits(.5f))&&!served.result);
    /* Back: one view pixel in the corner of the window finds the button of the drawer, also from a bar. */
    observed.context=S2_TOUCH_LIVE|S2_TOUCH_OPTIONS;MEM32(BUTTON+0x10)=0x37D97B25u;next_hit=BUTTON;near_button_hit=1;
    JAVA(nativeTouchUiPick,bits(.5f/c->window_w),bits(.5f/c->window_h),bits(1.5f/c->window_w));
    assert((int)wire_point[0]==(1|131072));
    assert(fabsf(wire_point[1]-seen_x(c,(float)(w/2)))*c->window_w<=2&&fabsf(wire_point[2]-seen_y(c,(float)(h-20)))*c->window_h<=2);
    /* A finger is no Back, however small the picture. */
    next_hit=SCENE;JAVA(nativeTouchUiPick,bits(seen_x(c,w*.5f)),bits(seen_y(c,h*.5f)),bits(48.f/c->window_w));assert(!((int)wire_point[0]&131072));
    near_button_hit=0;MEM32(BUTTON+0x10)=0;observed.context=context;
    for(unsigned i=0;i<4;++i)MEM32(BUTTON+0x24+i*4)=kept[i];
    /* Beside the picture. */
    const float bars[][2]={{side_bars?.001f:.5f,top_bars?.001f:.5f},{side_bars?.999f:.5f,top_bars?.999f:.5f}};
    for(unsigned i=0;i<2&&(side_bars||top_bars);++i){
        const int64_t x=bits(bars[i][0]),y=bits(bars[i][1]);const unsigned clicked=clicks,released=releases;
        next_hit=BUTTON;
        assert(!JAVA(nativeTouchHitKind,x,y)&&picked_x<0);
        JAVA(nativeTouchUiPick,x,y,bits(48.f/c->window_w));assert(!wire_point[0]&&picked_x<0);
        assert(!JAVA(nativeCsPoint,x,y,0,observed.epoch,shown_tool_token)&&!JAVA(nativeTouchTooltip,x,y,0)&&picked_x<0);
        assert(JAVA(nativeTouchFillRoom,x,y,FILL_TOKEN,S2_TOUCH_BUILD,(int64_t)observed.size,observed.epoch)==S2_SLIDER_REJECTED);
        /* Mouse and pen: the cursor waits at the edge, the press and its release do not arrive. */
        JAVA(nativeMouseMove,x,y,0);JAVA(nativeMouseButton,0,1);JAVA(nativeMouseButton,0,0);
        assert(clicks==clicked&&releases==released&&cursor_x>=0&&cursor_x<w&&cursor_y>=0&&cursor_y<h);
        /* A drag that began in the picture ends in the bar; one that began in the bar never starts. */
        JAVA(nativeMouseMove,bits(.5f),bits(.5f),0);JAVA(nativeMouseButton,0,1);JAVA(nativeMouseMove,x,y,0);JAVA(nativeMouseButton,0,0);
        assert(clicks==clicked+1&&releases==released+1);
        JAVA(nativeMouseMove,x,y,0);JAVA(nativeMouseButton,0,1);JAVA(nativeMouseMove,bits(.5f),bits(.5f),0);JAVA(nativeMouseButton,0,0);
        assert(clicks==clicked+1&&releases==released+1);
        JAVA(nativeMouseButton,0,1);JAVA(nativeMouseButton,0,0);assert(clicks==clicked+2&&releases==released+2);
        /* The camera keeps following a finger that has left the picture; the HUD at the edge does not stop it. */
        const float back=i?-.05f:.05f;
        JAVA(nativeTouchPan,x,y,bits(bars[i][0]+back),bits(bars[i][1]+back));assert(served.result==1);
        /* The window changes while the button is down: the release still arrives. */
        JAVA(nativeMouseMove,bits(.5f),bits(.5f),0);JAVA(nativeMouseButton,0,1);window_mock.h+=400;JAVA(nativeMouseMove,x,y,0);
        JAVA(nativeMouseButton,0,0);window_mock.h-=400;assert(clicks==clicked+3&&releases==released+3);
    }
    if(!side_bars&&!top_bars){
        /* The picture fills the window: the bits of the wire arrive untouched. */
        for(unsigned i=0;i<1000;++i){
            const int64_t x=bits((float)i/999),y=bits((float)(i*7%1000)/999),d=bits(48.f/c->window_w);
            next_hit=SCENE;JAVA(nativeTouchUiPick,x,y,d);assert(served.args[0]==x&&served.args[1]==y&&served.args[2]==d);
            JAVA(nativeTouchPan,x,y,y,x);assert(served.args[0]==x&&served.args[1]==y&&served.args[2]==y&&served.args[3]==x);
        }
    }
    assert(!window_refs);next_hit=BUTTON;near_button_hit=0;wait_serves=NULL;screen_w=1280;screen_h=720;window_mock=(ANativeWindow){0,0};
    observed.context=context;observed.size=size;
}
static void view_cases(void)
{
    static const struct view_case list[]={
        {1300,600,1118,1080},{1300,600,2340,1080},{1300,600,1080,2340},{1300,600,2340,1000},{800,600,2340,1080},
        {2340,1080,1118,1080},{2340,1080,1118,516},{1300,600,1300,602}};
    const struct fill_request was_fill=fill_request;const unsigned was_clicks=clicks,was_wheels=wheels,was_sets=sets;const int x=cursor_x,y=cursor_y;const uint64_t generation=input_generation;
    for(unsigned i=0;i<sizeof list/sizeof *list;++i)view_case_run(&list[i]);
    clicks=was_clicks;wheels=was_wheels;sets=was_sets;cursor_x=x;cursor_y=y;input_generation=generation;
    fill_request=was_fill;s2_fill_publish(0,0);
    printf("PASS %s fitted picture: every wire position, size and distance, Back from a bar, no press beside the picture, untouched bits in full screen\n",s2_edition()->distribution);
}
int main(void)
{
    s2_build_tool_publish(S2_BUILD_FLOOR,0x100,0x200);
    unsigned build_identity=s2_build_mode_shown()>>17;
    s2_build_tool_publish(S2_BUILD_FLOOR,0x100,0x200);
    assert((s2_build_mode_shown()>>17)==build_identity);
    s2_build_tool_publish(S2_BUILD_FLOOR,0x101,0x200);
    assert((s2_build_mode_shown()>>17)!=build_identity); /* same mode, different tool */
    test_ui_factor=3.0;
    assert(((s2_build_mode_shown()>>8)&511)==258); /* upper UI scale still fits the width field */
    test_ui_factor=1.0;
#ifdef TEST_LS
    assert(!_putenv_s("PORT_DISTRIBUTION","lifestories"));
#else
    assert(!_putenv_s("PORT_DISTRIBUTION","petstories"));
#endif
    assert(s2_controls_args_valid(S2_OP_nativeTouchCamera,5)&&!s2_controls_args_valid(S2_OP_nativeTouchCamera,4));
    assert(!s2_controls_args_valid(0,0)&&!s2_controls_args_valid(S2_OP_nativeCursorFrame+1,0));
    assert(s2_controls_args_valid(S2_OP_nativeCursorFrame,1)&&!s2_controls_args_valid(S2_OP_nativeCursorFrame,0)&&!s2_controls_args_valid(S2_OP_nativeCursorFrame,2));
    {JNIEnv env=&jni_table;wire_count=1;wire_args[0]=(jint)0xF1234567u;
     assert(input_query(&env,NULL,S2_OP_nativeCursorFrame,(jlongArray)wire_args)==(jobject)(uintptr_t)0x7151);
     assert(cursor_calls==1&&(uint32_t)cursor_previous==0xF1234567u);
     wire_count=0;assert(!input_query(&env,NULL,S2_OP_nativeCursorFrame,(jlongArray)wire_args)&&cursor_calls==1);}
    assert(raw_ui_hit(.5f,.5f)==(1|4)&&!raw_ui_hit(-.1f,.5f));
    /* No owner pump between expiry and the next finger pick. */
    drawing.id=drawing_ticket=77;drawing.expiry=now+1;
    assert(JAVA(nativeTouchUiPick,bits(.5f),bits(.5f),bits(.03f))&&wire_point[0]==-1);
    ++now;
    assert(JAVA(nativeTouchUiPick,bits(.5f),bits(.5f),bits(.03f))&&wire_point[0]==(1|4)&&!drawing_ticket);
    paused=1;assert(!raw_ui_hit(.5f,.5f));paused=0;
    memory=calloc(1,BYTES);assert(memory);
    const s2_control_binding *b=s2_controls_binding();assert(b);
    MEM32(MANAGER)=b->manager_vt;MEM32(MANAGER+4)=b->manager_init_vt;MEM8(MANAGER+0x2C)=1;MEM32(MANAGER+b->manager_root)=ROOT;
    MEM32(ROOT)=b->concrete_root_vt;MEM32(ROOT+4)=MANAGER;MEM32(ROOT+0xD8)=3;
    MEM32(SCENE)=b->scene_vt;MEM32(SCENE+4)=MANAGER;MEM32(SCENE+0x58)=ROOT;MEM32(SCENE+0xD8)=3;MEM32(SCENE+b->scene_game)=GAME;
    enum {OWNER=0xB0000,MODE_OBJECT=0xB1000};
    MEM32(b->owner_global)=OWNER;MEM32(OWNER)=b->owner_vt;MEM32(OWNER+b->owner_mode)=2;MEM32(OWNER+b->owner_requested)=2;
    MEM32(OWNER+b->owner_mode_object)=MODE_OBJECT;MEM32(MODE_OBJECT)=b->live_mode_vt;MEM32(OWNER+b->owner_scene)=SCENE+b->scene_interface;
    MEM32(GAME)=GAME_VT;MEM32(GAME_VT+b->game_camera)=GETTER;
    MEM32(VIEW)=b->view_vt;MEM32(VIEW+0x10)=ENTRIES;MEM32(VIEW+0x14)=ENTRIES+4;MEM32(ENTRIES)=CAMERA+b->camera_adjust;
    MEM32(CAMERA)=b->camera_vt;MEM32(CAMERA+4)=b->camera_layout_vt;MEM32(CAMERA+b->camera_adjust)=b->camera_entry_vt;
    MEM32(b->camera_layout_vt+8)=b->camera_adjust-4;MEM32(b->camera_vt+0xC)=b->camera_setter;MEM32(b->camera_vt+b->camera_basis_slot)=b->camera_basis;
    MEM32(b->concrete_root_vt+b->root_pick_slot)=b->root_pick;
    put_float(CAMERA+0x130,1);put_float(CAMERA+0xDC,40);put_float(CAMERA+0x14C,.5f);
    MEM32(CAMERA+0x6C)=LEVELS;MEM32(CAMERA+0x70)=LEVELS+8;put_float(LEVELS,80);put_float(LEVELS+4,5);
    uint32_t ordinary[]={b->manager_init,b->manager_shutdown,b->root_paint,b->scene_paint,GETTER,b->root_pick,b->camera_setter,b->camera_basis,b->rotate_vector};
    for(unsigned i=0;i<sizeof ordinary/sizeof *ordinary;++i)void_dispatch_add(ordinary[i],original);
    uint32_t view_delete=b->edition==S2_EDITION_PS?0xFE5660:0xF4ECB0;
    MEM32(b->view_vt+0xA4)=view_delete;void_dispatch_add(view_delete,view_delete_case);
    const s2_caf_binding *caf=s2_caf_binding_for(b->edition);MEM32(caf->editor+b->window_destroy_slot)=0x5007A0;
    void_dispatch_add(caf->paint,original);void_dispatch_add(0x5007A0,original);
    uint32_t types[]={b->scene_vt,b->root_vt,b->concrete_root_vt};
    for(unsigned i=0;i<3;++i){MEM32(types[i]+b->window_destroy_slot)=0x500200+i*16;void_dispatch_add(0x500200+i*16,original);}
    void_dispatch_add(b->manager_run_modal,modal_case);
    void_dispatch_add(b->text->focus,original);void_dispatch_add(b->catalog->show,original);void_dispatch_add(0x5D4CB8,help_original);s2_controls_init();assert(admitted==b->enabled&&destroy_count==3);
    { // Escape with nothing to cancel: the help, except in Life Stories right after Back, where F5 opens the drawer.
        const uint32_t sp=g_esp;const uint64_t seen=now;void_fn help=void_dispatch_find(0x5D4CB8);
        assert((help==help_original)==(b->edition!=S2_EDITION_LS));
        help();assert(help_shows==1&&!key_downs&&g_esp==sp+4);g_esp=sp;
        if(b->edition==S2_EDITION_LS){
            back_escape=now+10;help();assert(help_shows==1&&key_downs==1&&key_ups==1&&g_esp==sp+4&&(g_eax&255)==1);g_esp=sp;
            help();assert(help_shows==2&&key_downs==1);g_esp=sp; // One Back, one drawer.
            back_escape=now+10;now+=10;help();assert(help_shows==3&&key_downs==1&&!back_escape);g_esp=sp; // Too old.
        }
        now=seen;help_shows=key_downs=key_ups=0;
    }
    g_ecx=MANAGER+4;void_dispatch_find(b->manager_init)();assert(observed.root==ROOT&&!raw_ui_allowed());
    g_ecx=SCENE;void_dispatch_find(b->scene_paint)();s2_controls_pump();assert(s2_controls_context()==S2_TOUCH_LIVE);
    unsigned epoch=s2_controls_epoch();uint32_t saved_sp=g_esp;
    struct request pan=command(S2_OP_nativeTouchPan);pan.args[0]=bits(.3f);pan.args[1]=bits(.4f);pan.args[2]=bits(.4f);pan.args[3]=bits(.4f);
    process(&pan);assert(pan.result==1&&sets==1&&scalar(CAMERA+0x168)<0&&g_esp==saved_sp);
    struct request turn=command(S2_OP_nativeTouchCamera);turn.args[2]=bits(.3f);turn.args[3]=bits(.2f);turn.args[4]=bits(.1f);
    process(&turn);assert(turn.result==1&&scalar(CAMERA+0xC0)>.29f&&scalar(CAMERA+0xDC)<40&&scalar(CAMERA+0x14C)>.59f);
    assert(MEM8(CAMERA+0x1F0)&&MEM8(CAMERA+0x1F1));
    struct camera_scope primary_scope;assert(camera_resolve(&primary_scope,s2_controls_epoch()));
    /* Original view+C IsPlaying must be checked on EVERY final snapshot too,
       including a cinematic starting during a native setter callback. */
    MEM32(VIEW+0xC)=1;assert(!camera_snapshot(&primary_scope));
    struct camera_scope cinematic;assert(!camera_resolve(&cinematic,s2_controls_epoch()));
    MEM32(VIEW+0xC)=0;assert(camera_snapshot(&primary_scope));
    for(unsigned flags=0;flags<2;flags++){
        unsigned view_epoch=s2_controls_epoch();uint32_t delete_sp=g_esp;g_ecx=VIEW;MEM32(g_esp+4)=view_delete_flags=flags;
        void_dispatch_find(view_delete)();assert(view_deletes==flags+1&&g_eax==0xABCDEF01&&g_esp==delete_sp+8);
        assert(s2_controls_epoch()!=view_epoch&&!camera_snapshot(&primary_scope));g_esp=delete_sp;
        /* Even identical allocation addresses cannot revive the old view epoch. */
        s2_controls_pump();assert(observed.view==VIEW&&!camera_snapshot(&primary_scope));
        assert(camera_resolve(&primary_scope,s2_controls_epoch()));
    }
    pan.epoch=s2_controls_epoch();
    const s2_camera_type *alt=&b->alternate_camera;unsigned old_epoch=s2_controls_epoch();
    MEM32(CAMERA)=alt->base;MEM32(CAMERA+4)=alt->layout;MEM32(CAMERA+alt->adjustment)=alt->entry;
    MEM32(alt->layout+8)=alt->adjustment-4;MEM32(alt->base+12)=alt->setter;MEM32(alt->base+b->camera_basis_slot)=b->camera_basis;
    void_dispatch_add(alt->setter,original);MEM32(ENTRIES)=CAMERA+alt->adjustment;s2_controls_pump();
    assert(s2_controls_context()==S2_TOUCH_LIVE&&s2_controls_epoch()!=old_epoch&&!camera_snapshot(&primary_scope));
    struct request alternate=command(S2_OP_nativeTouchCamera);alternate.args[0]=bits(.05f);unsigned old_sets=sets;
    process(&alternate);assert(alternate.result&&sets==old_sets+1);
    MEM32(alt->layout+8)++;alternate.result=0;process(&alternate);assert(!alternate.result);MEM32(alt->layout+8)--;
    MEM32(CAMERA)=b->camera_vt;MEM32(CAMERA+4)=b->camera_layout_vt;MEM32(ENTRIES)=CAMERA+b->camera_adjust;s2_controls_pump();
    const s2_camera_type *town=&b->town_camera;
    MEM32(CAMERA)=town->base;MEM32(CAMERA+4)=town->layout;MEM32(CAMERA+town->adjustment)=town->entry;
    MEM32(town->layout+8)=town->adjustment-4;MEM32(town->base+12)=town->setter;MEM32(town->base+b->camera_basis_slot)=b->camera_basis;
    void_dispatch_add(town->setter,original);MEM32(OWNER+b->owner_mode)=MEM32(OWNER+b->owner_requested)=8;
    MEM32(MODE_OBJECT)=b->tools->mode_vt[8];MEM32(OWNER+0xCC)=SCENE+b->scene_interface;MEM32(OWNER+b->owner_scene)=0;
    s2_controls_pump();assert(!observed.camera); // A type candidate alone cannot become the map camera.
    g_ecx=CAMERA;void_dispatch_find(b->camera_basis)();s2_controls_pump();assert(s2_controls_context()==S2_TOUCH_TOWN&&observed.camera==CAMERA);
    struct request map_pan=command(S2_OP_nativeTouchCamera);map_pan.args[0]=bits(.05f);old_sets=sets;
    process(&map_pan);assert(map_pan.result&&sets==old_sets+1);
    MEM32(OWNER+0xCC)=0;s2_controls_pump();assert(!observed.camera);MEM32(OWNER+0xCC)=SCENE;
    MEM32(OWNER+b->owner_mode)=MEM32(OWNER+b->owner_requested)=2;MEM32(MODE_OBJECT)=b->live_mode_vt;
    MEM32(OWNER+b->owner_scene)=SCENE+b->scene_interface;
    MEM32(CAMERA)=b->camera_vt;MEM32(CAMERA+4)=b->camera_layout_vt;MEM32(ENTRIES)=CAMERA+b->camera_adjust;s2_controls_pump();
    pan.epoch=s2_controls_epoch();pan.result=0;
    unsigned before=sets;MEM32(MANAGER+b->manager_capture)=SCENE;pan.result=0;process(&pan);assert(!pan.result&&sets==before);MEM32(MANAGER+b->manager_capture)=0;
    MEM32(MANAGER+b->manager_depth)=1;process(&pan);assert(!pan.result&&sets==before);MEM32(MANAGER+b->manager_depth)=0;
    paused=1;process(&pan);assert(!pan.result&&sets==before);paused=0;
    now=pan.expiry;process(&pan);assert(!pan.result&&sets==before);now=1000;
    unsigned modal_epoch=s2_controls_epoch();g_ecx=MANAGER;void_dispatch_find(b->manager_run_modal)();
    assert(!observed.modal_scope&&s2_controls_epoch()!=modal_epoch);s2_controls_pump();assert(s2_controls_context()==S2_TOUCH_LIVE);
    // Build/Buy and transitioning owners preserve the original scene drag path.
    MEM32(OWNER+b->owner_mode)=3;s2_controls_pump();assert(!s2_controls_context()&&!observed.camera);
    struct request build_hit=command(S2_OP_nativeTouchHitKind);build_hit.args[0]=bits(.3f);build_hit.args[1]=bits(.4f);process(&build_hit);assert(build_hit.result==(1|4));
    MEM32(OWNER+b->owner_mode)=2;MEM32(OWNER+b->owner_requested)=3;s2_controls_pump();assert(!observed.camera);
    MEM32(OWNER+b->owner_requested)=2;MEM32(MODE_OBJECT)=GAME_VT;s2_controls_pump();assert(!observed.camera);
    MEM32(MODE_OBJECT)=b->live_mode_vt;MEM32(OWNER+b->owner_scene)=SCENE+4;s2_controls_pump();assert(!observed.camera);
    MEM32(OWNER+b->owner_scene)=SCENE+b->scene_interface;s2_controls_pump();assert(s2_controls_context()==S2_TOUCH_LIVE);
    MEM32(SCENE+0xD8)=1;s2_controls_pump();assert(!observed.camera);
    MEM32(SCENE+0xD8)=3;MEM32(ROOT+0xD8)=3|0x200000;s2_controls_pump();assert(!observed.camera);
    MEM32(ROOT+0xD8)=3;s2_controls_pump();assert(s2_controls_context()==S2_TOUCH_LIVE);
    MEM32(BUTTON)=b->button_vt;MEM32(BUTTON+4)=MANAGER;MEM32(BUTTON+0x58)=ROOT;MEM32(BUTTON+0xD8)=3;next_hit=BUTTON;
    struct request hit=command(S2_OP_nativeTouchHitKind);hit.args[0]=bits(.3f);hit.args[1]=bits(.4f);process(&hit);assert((hit.result&65537)==65537);
    pan=command(S2_OP_nativeTouchPan);pan.args[0]=bits(.3f);pan.args[1]=bits(.4f);pan.args[2]=bits(.4f);pan.args[3]=bits(.4f);process(&pan);assert(!pan.result&&sets==before);
    MEM32(BUTTON)=GAME_VT;hit.result=0;process(&hit);assert(hit.result==(1|4)); // Original drag fallback, no guessed widget ABI.
    enum {NL=0xA6000,NH=0xA6100,NN=0xA6200};
    MEM32(ROOT+0x54)=NL;MEM32(NL)=NH;MEM32(NH)=NN;MEM32(NN)=NH;MEM32(NN+8)=BUTTON;
    MEM32(BUTTON)=b->button_vt;MEM32(BUTTON+0x24)=394;MEM32(BUTTON+0x28)=270;MEM32(BUTTON+0x2C)=414;MEM32(BUTTON+0x30)=290;
    near_button_hit=1;next_hit=SCENE;struct request snap=command(S2_OP_nativeTouchUiPick);
    snap.args[0]=bits(.3f);snap.args[1]=bits(.4f);snap.args[2]=bits(48.f/1280);process(&snap);
    assert(snap.result==(1|65536)&&fabsf(snap.point[1]-404.f/1280)<.00001f);
    MEM32(BUTTON+0x10)=0x27D7258F;snap.result=0;process(&snap);assert(snap.result==2);MEM32(BUTTON+0x10)=0;
    MEM32(BUTTON+0xD8)=1;snap.result=0;process(&snap);assert(snap.result==2);MEM32(BUTTON+0xD8)=3;
    { // A loading screen: a touch query is refused at once, it neither waits nor times out into a new epoch.
        const unsigned before_epoch=observed.epoch;int64_t at[3]={bits(.3f),bits(.4f),bits(48.f/1280)};float point[3]={0};
        loading_mock=1;assert(!exchange(S2_OP_nativeTouchUiPick,at,3,point)&&!exchange(S2_OP_nativeTouchHitKind,at,2,0));loading_mock=0;
        assert(observed.epoch==before_epoch&&!request.state);
    }
    { // Back with the "..." drawer open: the button of the current mode, no other one, and only when the original pick hits it.
        const unsigned seen=observed.context,modes[]={S2_TOUCH_LIVE,S2_TOUCH_BUY,S2_TOUCH_BUILD,S2_TOUCH_TOWN};
        const uint32_t ids[]={0x37D97B25u,0x67D97B2Au,0x77D97B28u,0x2BF08BECu,0x67D97B2Fu,0xCCB70002u}; // the town has its own "..." id
        struct request leave=command(S2_OP_nativeTouchUiPick);leave.args[0]=leave.args[1]=bits(.5f/1280);leave.args[2]=bits(1.5f/1280);
        for(unsigned m=0;m<4;++m)for(unsigned i=0;i<6;++i){
            observed.context=modes[m]|S2_TOUCH_OPTIONS;MEM32(BUTTON+0x10)=ids[i];next_hit=BUTTON;leave.result=0;process(&leave);
            int exit=i<3?m==i:m==3;assert(((leave.result&131072)!=0)==exit);
            if(exit)assert(fabsf(leave.point[1]-404.f/1280)<.00001f&&fabsf(leave.point[2]-280.f/720)<.00001f);
        }
        { // The rewards panel is a Buy context with or without the drawer: the Live button leaves it, no other one does.
            const s2_tool_scope kept_scope=shown_scope;shown_scope.owner=OWNER;
            for(unsigned mode=10;mode<12;++mode)for(unsigned drawer=0;drawer<2;++drawer)for(unsigned i=0;i<6;++i){
                shown_scope.mode=mode;observed.context=S2_TOUCH_BUY|(drawer?S2_TOUCH_OPTIONS:0);MEM32(BUTTON+0x10)=ids[i];next_hit=BUTTON;leave.result=0;process(&leave);
                assert(((leave.result&131072)!=0)==(mode==11?i==0:drawer&&i==1));
            }
            shown_scope=kept_scope;
        }
        { // Create-a-Sim reports no drawer: its visible panel tells, and one of the two household tabs closes it.
            enum {NP=0xA6300,DRAWER=0xA6400};const uint32_t tabs[]={0xCCB70000u,0xCCB70003u,0xCCB70001u,0xCCB70002u};
            MEM32(NN)=NP;MEM32(NP)=NH;MEM32(NP+8)=DRAWER;MEM32(DRAWER)=GAME_VT;MEM32(DRAWER+4)=MEM32(BUTTON+4);
            MEM32(DRAWER+0x58)=ROOT;MEM32(DRAWER+0x10)=0xA240;MEM32(DRAWER+b->window_flags)=3;
            /* The family's name has the focus when the screen opens; the drawer over it closes all the same. */
            for(unsigned focus=0;focus<2;++focus)for(unsigned open=0;open<2;++open)for(unsigned i=0;i<4;++i){
                MEM32(DRAWER+b->window_flags)=open?3:2;observed.context=S2_TOUCH_CAS|(focus?S2_TOUCH_FOCUSED_TEXT:0);MEM32(BUTTON+0x10)=tabs[i];next_hit=BUTTON;leave.result=0;process(&leave);
                assert(((leave.result&131072)!=0)==(open&&i<2));
            }
            /* The same with a page open: the icons are hidden, their panel is not. Without the icons A200 is another window. */
            enum {ICONS=0xA6500,IL=0xA6600,IH=0xA6610,IN=0xA6620};MEM32(DRAWER+0x10)=0xA200;MEM32(DRAWER+b->window_flags)=3;
            MEM32(DRAWER+0x54)=IL;MEM32(IL)=IH;MEM32(IH)=IN;MEM32(IN)=IH;MEM32(IN+8)=ICONS;MEM32(ICONS+4)=MEM32(BUTTON+4);
            MEM32(ICONS+0x58)=DRAWER;MEM32(ICONS+b->window_flags)=2;observed.context=S2_TOUCH_CAS;MEM32(BUTTON+0x10)=tabs[0];
            for(unsigned icons=0;icons<2;++icons){
                MEM32(ICONS+0x10)=icons?0xA240:0xA241;next_hit=BUTTON;leave.result=0;process(&leave);assert(((leave.result&131072)!=0)==icons);
            }
            MEM32(NN)=NH;
        }
        next_hit=SCENE;near_button_hit=0;leave.result=0;process(&leave);assert(!(leave.result&131072));
        next_hit=BUTTON;observed.context=S2_TOUCH_BUILD;leave.result=0;process(&leave);assert(!(leave.result&131072));
        observed.context=seen;MEM32(BUTTON+0x10)=0;
    }
    view_cases();
    near_button_hit=0;next_hit=BUTTON;MEM32(ROOT+0x54)=0;
    MEM32(BUTTON)=b->pie_vt;MEM32(BUTTON+0x160)=7;MEM32(b->pie_vt+4)=ADDREF;MEM32(b->pie_vt+8)=RELEASE;void_dispatch_add(ADDREF,original);void_dispatch_add(RELEASE,original);
    MEM32(b->concrete_root_vt+(b->edition==S2_EDITION_LS?0xF4:0x128))=0x500300;
    void_dispatch_add(0x500300,original);void_dispatch_add(b->edition==S2_EDITION_LS?0x559BF9:0x576500,original);
    hit.result=0;process(&hit);assert(!hit.result); // Empty bubble never becomes a directional item.
    pie_item_at_point=1;process(&hit);assert(hit.result==(1|32768));pie_item_at_point=0;
    // The same native-validated near-item policy now runs for PS and LS.
    enum {ROW=0xA1000,LABEL=0xA2000,PL=0xA3000,PH=0xA3100,PN=0xA3200,RL=0xA3300,RH=0xA3400,RN=0xA3500};
    MEM32(BUTTON+0x54)=PL;MEM32(PL)=PH;MEM32(PH)=PN;MEM32(PN)=PH;MEM32(PN+8)=ROW;
    MEM32(ROW+4)=MANAGER;MEM32(ROW+0x58)=BUTTON;MEM32(ROW+0xD8)=3;
    MEM32(ROW+0x24)=380;MEM32(ROW+0x28)=260;MEM32(ROW+0x2C)=420;MEM32(ROW+0x30)=310;
    MEM32(ROW+0x54)=RL;MEM32(RL)=RH;MEM32(RH)=RN;MEM32(RN)=RH;MEM32(RN+8)=LABEL;
    MEM32(LABEL+4)=MANAGER;MEM32(LABEL+0x58)=ROW;MEM32(LABEL+0xD8)=3;MEM32(LABEL+0x10)=0xCB93E6FCu;
    MEM32(LABEL+0x24)=390;MEM32(LABEL+0x28)=278;MEM32(LABEL+0x2C)=410;MEM32(LABEL+0x30)=298;
    struct request near=command(S2_OP_nativeTouchUiPick);near.args[0]=bits(.3f);near.args[1]=bits(.4f);near.args[2]=bits(48.f/1280);
    pie_label_only=1;process(&near);assert(near.result==(1|32768)&&fabsf(near.point[1]-400.f/1280)<.00001f);
    MEM32(LABEL+0x10)=0;near.result=0;process(&near);assert(!near.result);MEM32(LABEL+0x10)=0xCB93E6FCu;
    pie_label_only=0;process(&near);assert(!near.result); // Label identity cannot bypass the original native item hit.
    // Empty-pie cancellation uses a real sibling scene recipient and retains
    // the pie through original native hit testing. It never clicks a HUD.
    enum {OL=0xA4000,OH=0xA4100,OP=0xA4200,OS=0xA4300};
    MEM32(ROOT+0x54)=OL;MEM32(OL)=OH;MEM32(OH)=OP;MEM32(OP)=OS;MEM32(OP+8)=BUTTON;MEM32(OS)=OH;MEM32(OS+8)=SCENE;
    MEM32(b->scene_vt+b->root_pick_slot)=0x500600;void_dispatch_add(0x500600,original);
    MEM32(BUTTON+0x24)=300;MEM32(BUTTON+0x28)=200;MEM32(BUTTON+0x2C)=500;MEM32(BUTTON+0x30)=400;MEM32(BUTTON+0xF0)=30;
    near.result=0;process(&near);assert(near.result==(1|16384)&&!pie_refs);
    int outside_x=(int)lroundf(near.point[1]*1280),outside_y=(int)lroundf(near.point[2]*720);
    assert(outside_x<270||outside_x>=530||outside_y<170||outside_y>=430);
    MEM32(OS+8)=BUTTON;near.result=0;process(&near);assert(!near.result&&!pie_refs);
    MEM32(OS+8)=SCENE;MEM32(ROOT+0x54)=0; // No surviving recipient: cancellation must fail closed.
    catalog_cases(b);widget_cases(b,1);text_cases(b,1);
    {static unsigned char kept[0x300];memcpy(kept,GPTR(BUTTON),sizeof kept);panel_cases(b);memcpy(GPTR(BUTTON),kept,sizeof kept);}
    pointer_cases();
    preview_cases(b);target_owner_cases(b);freeze_cases(b);caf_cases(b,1);scale_cases();fill_owner_cases(b);
    next_hit=SCENE;s2_controls_cancel();assert(s2_controls_epoch()!=epoch);process(&pan);assert(!pan.result&&sets==before);
    s2_controls_pump();struct request point=command(S2_OP_nativeCsPoint);point.args[0]=bits(.3f);point.args[1]=bits(.4f);point.args[3]=observed.epoch;point.args[4]=shown_tool_token;process(&point);assert(clicks==1);
    MEM32(TOOL_SLOT)=0;
    struct request targets=command(S2_OP_nativeTouchTargets);targets.args[0]=bits(.3f);targets.args[1]=bits(.4f);targets.args[2]=48;
    process(&targets);assert(!targets.result&&clicks==1); // No invented scan result without a valid typed original tool.
    next_hit=BUTTON;targets.result=0;process(&targets);assert(!targets.result);next_hit=SCENE;MEM32(TOOL_SLOT)=TOOL;
    struct request raced=command(S2_OP_nativeCsPoint);raced.args[0]=bits(.3f);raced.args[1]=bits(.4f);raced.args[3]=observed.epoch;
    change_input_during_pick=1;process(&raced);change_input_during_pick=0;assert(!raced.result&&clicks==1);
    struct request late=command(S2_OP_nativeCsPoint);late.args[0]=bits(.3f);late.args[1]=bits(.4f);late.args[3]=observed.epoch;
    expire_during_pick=1;process(&late);expire_during_pick=0;assert(!late.result&&clicks==1);now=1000;
    struct request scroll=command(S2_OP_nativeTouchScroll);scroll.args[0]=bits(.3f);scroll.args[1]=bits(.4f);
    scroll.args[3]=observed.context;scroll.args[4]=(int64_t)observed.size;scroll.args[5]=observed.epoch;
    process(&scroll);assert(!scroll.result&&clicks==1); // Zero scroll must not become an LMB packet.
    scroll.args[2]=1;expire_during_pick=1;process(&scroll);expire_during_pick=0;assert(!scroll.result&&!wheels&&clicks==1);now=1000;
    struct request invalid=command(S2_OP_nativeCsPoint);invalid.args[1]=bits(.4f);invalid.args[3]=observed.epoch;
    float bad_points[]={NAN,INFINITY,-.01f,1.01f};
    for(unsigned n=0;n<4;++n){invalid.args[0]=bits(bad_points[n]);invalid.result=0;process(&invalid);assert(!invalid.result&&clicks==1);}
    struct request stale=point;stale.result=0;stale.args[3]--;
    process(&stale);assert(!stale.result&&clicks==1);
    unsigned previous_epoch=s2_controls_epoch();MEM32(VIEW+0xC)=1;s2_controls_pump();
    assert(s2_controls_epoch()!=previous_epoch&&!s2_controls_context());
    MEM32(VIEW+0xC)=0;s2_controls_pump();point=command(S2_OP_nativeCsPoint);
    point.args[0]=bits(.3f);point.args[1]=bits(.4f);point.args[3]=observed.epoch;
    g_ecx=SCENE;void_dispatch_find(MEM32(b->scene_vt+b->window_destroy_slot))();assert(!observed.scene&&s2_controls_epoch()!=point.epoch);
    point.result=0;process(&point);assert(!point.result&&clicks==1);
    printf("PASS %s production owner: camera pan/yaw/pinch/pitch, native setter, capture/modal/pause/expiry/epoch guards, HUD hold/pie, original point and destruction invalidation\n",s2_edition()->distribution);
    cold_preset_cases();
    unsigned timeout_epoch=s2_controls_epoch();int64_t where[]={bits(.3f),bits(.4f)};
    assert(!exchange(S2_OP_nativeTouchHitKind,where,2,NULL));assert(request.state==0&&s2_controls_epoch()!=timeout_epoch);
    binding=&editions[0];catalog_cases(binding);widget_cases(binding,0);text_cases(binding,0);caf_cases(binding,0); // Actual CS binding uses the identical transaction core.
    free(memory);return 0;
}
