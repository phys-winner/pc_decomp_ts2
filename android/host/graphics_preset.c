/* One original-options transaction and durable restore snapshot for all editions.
 * Native contracts: parityport/graphics-witnesses.json. */
#include "host.h"
#include "graphics_preset.h"
#include "settings_commit.h"
#include <stdio.h>
#include <stdatomic.h>
#include <sys/stat.h>
#include <unistd.h>
static const s2_graphics_binding graphics_editions[]={
    {0xA020DDFB,0xA064C42A,0xA0001000,0xA0D99800,0x54,0x38,0x34},
    {0x772BA8,0x509D9F,0x401000,0x1195000,0x54,0x38,0x34},
    {0x75744D,0x4FA590,0x401000,0x111F19E,0x54,0x38,0x34},
    {0x721DE5,0x4E6F3D,0x401000,0x10766D6,0x54,0x38,0x34}
};
static const struct {const char *name;uint32_t minimum;} options[]={
    {"MaterialDetail",1},{"ObjectDetail",2},{"Shadows",1},{"EffectsQuality",1},
    {"LightingQuality",1},{"Reflection",0},{"SnowOnGround",0},{"EnableLotImpostersInLot",0},
    {"EnableNeighborhoodOccupantsInLot",0},{"LotSkirtSizeIncrease",0},{"AnimationSamplingLevel",1}
};
#define OPTIONS (sizeof options/sizeof *options)
static char snapshot_path[1300];
static atomic_int preset_active;
static int preset_pending;
static int preset_desired;
const s2_graphics_binding *s2_graphics_binding_current(void)
{ unsigned edition=s2_edition()->id;return edition<4?graphics_editions+edition:0; }
void s2_graphics_preset_init(const char *user_props)
{
    snapshot_path[0]=0;atomic_store(&preset_active,0);preset_pending=0;
    if(!user_props||!strrchr(user_props,'/'))return;
    int n=snprintf(snapshot_path,sizeof snapshot_path,"%.*s/port-graphics-before-minimal.txt",
        (int)(strrchr(user_props,'/')-user_props),user_props);
    if(n<0||(size_t)n>=sizeof snapshot_path){snapshot_path[0]=0;return;}
    struct stat saved;int resume=!stat(snapshot_path,&saved)&&saved.st_size>0;
    const char *request=getenv("PORT_OPTION_MINIMAL_GRAPHICS");
    int shared=s2_setting_read("s2MinimalGraphics",-1);
    preset_desired=shared>=0?shared:resume||(request&&!strcmp(request,"1"));
    preset_pending=resume||preset_desired;
}
int s2_graphics_preset_active(void){return atomic_load(&preset_active);}
int s2_graphics_preset_pending(void){return preset_pending;}
int s2_graphics_preset_desired(void){return preset_desired;}
static uint32_t method(const s2_graphics_binding *b,uint32_t object,unsigned slot)
{
    if(!object||!void_vm_readable(object,4)||!void_vm_readable(MEM32(object),slot+4))return 0;
    uint32_t target=MEM32(MEM32(object)+slot);
    return target>=b->text_begin&&target<b->text_end&&void_dispatch_find(target)?target:0;
}
static uint32_t manager(const s2_graphics_binding *b)
{
    if(!b||!void_dispatch_find(b->app_get))return 0;
    uint32_t app=void_call_guest_this(b->app_get,0,0,0),get=method(b,app,b->manager_slot);
    return get?void_call_guest_this(get,app,0,0):0;
}
static int current(const s2_graphics_binding *b,uint32_t owner,s2_graphics_guard guard,void *scope)
{ return (!guard||guard(scope))&&manager(b)==owner&&(!guard||guard(scope)); }
static int read_option(const s2_graphics_binding *b,uint32_t owner,uint32_t block,unsigned index,uint32_t *value)
{
    uint32_t get=method(b,owner,b->get_slot);if(!get)return 0;
    snprintf((char*)GPTR(block),48,"%s",options[index].name);MEM32(block+56)=0xFFFFFFFFu;
    uint32_t args[]={block,block+56};void_call_guest_this(get,owner,2,args);*value=MEM32(block+56);
    return *value!=0xFFFFFFFFu;
}
int s2_graphics_preset_apply(int on,int resume,s2_graphics_guard guard,void *scope)
{
    on=!!on;if(on==s2_graphics_preset_active()&&!preset_pending)return 1;
    if(!snapshot_path[0]||(guard&&!guard(scope)))return 0;
    const s2_graphics_binding *b=s2_graphics_binding_current();
    if(!b||!void_dispatch_find(b->apply))return 0;
    void_regs saved;void_regs_save(&saved);
    s2_setting_internal_begin();
    uint32_t owner=manager(b),block=0,before[OPTIONS]={0},target[OPTIONS];int known[OPTIONS],restore[OPTIONS]={0},ok=0;
    if(!owner||!method(b,owner,b->set_slot)||!current(b,owner,guard,scope))goto done;
    block=void_galloc(64);if(!block)goto done;
    unsigned available=0;
    for(unsigned i=0;i<OPTIONS;++i){
        if(!current(b,owner,guard,scope))goto done;
        known[i]=read_option(b,owner,block,i,before+i);target[i]=on?options[i].minimum:before[i];available+=known[i];
    }
    if(!available||!current(b,owner,guard,scope))goto done;
    struct stat existing;int have_snapshot=!stat(snapshot_path,&existing)&&existing.st_size>0;
    resume=resume||have_snapshot;
    if(on&&!resume){
        char temporary[sizeof snapshot_path+4];snprintf(temporary,sizeof temporary,"%s.tmp",snapshot_path);
        FILE *file=fopen(temporary,"w");if(!file)goto done;
        unsigned written=0;for(unsigned i=0;i<OPTIONS;++i)if(known[i]&&fprintf(file,"%s %u\n",options[i].name,before[i])>0)++written;
        int durable=written==available&&!ferror(file)&&!fflush(file)&&!fsync(fileno(file));if(fclose(file))durable=0;
        if(durable)durable=!rename(temporary,snapshot_path);
        if(!durable){remove(temporary);goto done;}
    }else if(!on||resume){
        FILE *file=fopen(snapshot_path,"r");if(!file)goto done;
        char line[96],key[64],extra;unsigned value,count=0;int invalid=0;
        while(fgets(line,sizeof line,file)){
            if(sscanf(line,"%63s %u %c",key,&value,&extra)!=2){invalid=1;break;}
            unsigned i=0;while(i<OPTIONS&&strcmp(key,options[i].name))++i;
            if(i==OPTIONS||restore[i]){invalid=1;break;}restore[i]=1;if(!on)target[i]=value;++count;
        }
        invalid|=ferror(file);fclose(file);if(invalid||!count)goto done;
        // A missing original option must preserve the restore snapshot for retry.
        for(unsigned i=0;i<OPTIONS;++i)if(restore[i]&&!known[i])goto done;
    }
    for(unsigned i=0;i<OPTIONS;++i){
        if(!known[i]||(!on&&!restore[i])||before[i]==target[i])continue;
        if(!current(b,owner,guard,scope))goto done;
        uint32_t set=method(b,owner,b->set_slot);if(!set)goto done;
        snprintf((char*)GPTR(block),48,"%s",options[i].name);uint32_t args[]={block,target[i]};
        void_call_guest_this(set,owner,2,args);uint32_t actual;
        if(!current(b,owner,guard,scope)||!read_option(b,owner,block,i,&actual)||actual!=target[i])goto done;
    }
    if(!current(b,owner,guard,scope))goto done;
    void_call_guest_this(b->apply,0,0,0);
    if(!current(b,owner,guard,scope))goto done;
    // Keep originals until every setter, readback and native apply succeeded.
    if(!on&&remove(snapshot_path))goto done;
    atomic_store(&preset_active,on);preset_pending=0;ok=1;
    if(on){const char *once=getenv("PORT_MINIMAL_GRAPHICS_ONCE");if(once&&*once)unlink(once);}
    void_log("[settings] %s original minimal graphics %s (%u known options)",s2_edition()->distribution,on?"on":"restored",available);
done:
    if(block)void_gfree(block);s2_setting_internal_end();void_regs_load(&saved);return ok;
}
int s2_graphics_preset_user_apply(int on,s2_graphics_guard guard,void *scope)
{
    int previous=s2_graphics_preset_active();
    if(!s2_graphics_preset_apply(on,0,guard,scope))return 0;
    if(s2_setting_commit("s2MinimalGraphics",!!on,0)==!!on){preset_desired=!!on;return 1;}
    int restored=s2_graphics_preset_apply(previous,0,guard,scope);
    void_log("[settings] minimal request save failed; native rollback=%d",restored);
    return 0;
}
