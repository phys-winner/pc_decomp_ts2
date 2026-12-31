/* One original-options transaction and durable restore snapshot for all editions.
 * Native contracts: parityport/graphics-witnesses.json. */
#include "host.h"
#include "graphics_preset.h"
#include "settings_commit.h"
#include "settings_xml.h"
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
static char snapshot_path[1300],preset_profile[1500];
static atomic_int preset_active;
static int preset_pending;
static unsigned service_waits,graphics_busy;
static int preset_desired, preset_snapshot;
/* A committed Off can outlive a failed userProps write or snapshot removal.
 * Only reuse Apply after checking the same live owner, service and values. */
static struct {
    uint32_t owner,service;
    int durable;
    unsigned delay;
    uint64_t retry;
} restore_state;
static void retry_restore(void)
{
    restore_state.delay=restore_state.delay<16?restore_state.delay*2:30;
    if(!restore_state.delay)restore_state.delay=1;
    restore_state.retry=void_monotonic_ns()+restore_state.delay*UINT64_C(1000000000);
}
static void choices_reset(void);
const s2_graphics_binding *s2_graphics_binding_current(void)
{ unsigned edition=s2_edition()->id;return edition<4?graphics_editions+edition:0; }
void s2_graphics_preset_init(const char *user_props)
{
    choices_reset();service_waits=graphics_busy=0;
    memset(&restore_state,0,sizeof restore_state);
    snapshot_path[0]=0;atomic_store(&preset_active,0);preset_pending=preset_snapshot=preset_desired=0;
    if(!user_props||!strrchr(user_props,'/')||strlen(user_props)>=sizeof preset_profile)return;
    strcpy(preset_profile,user_props);
    int n=snprintf(snapshot_path,sizeof snapshot_path,"%.*s/port-graphics-before-minimal.txt",
        (int)(strrchr(user_props,'/')-user_props),user_props);
    if(n<0||(size_t)n>=sizeof snapshot_path){snapshot_path[0]=0;return;}
    struct stat saved;int resume=!stat(snapshot_path,&saved)&&saved.st_size>0;
    const char *request=getenv("PORT_OPTION_MINIMAL_GRAPHICS");
    int shared=s2_setting_read("s2MinimalGraphics",-1);
    /* Older snapshots implied On. A fresh uncommitted enable with no
     * previous shared key must instead recover Off after a process kill. */
    int implicit=resume;
    if(resume&&shared<0){
        FILE *f=fopen(snapshot_path,"r");char line[96];
        if(f){if(fgets(line,sizeof line,f)&&!strcmp(line,"# prior-off\n"))implicit=0;fclose(f);}
    }
    preset_desired=shared>=0?shared:implicit||(request&&!strcmp(request,"1"));
    preset_snapshot=resume;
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
/* A064C42A / 509D9F / 4FA590 / 4E6F3D all unconditionally dispatch
 * app vt+58 -> config vt+50 -> display vt+18. On PS/LS the second getter
 * can return NULL long after GetOption works. Probe on the owner only.
 * Both startup pumps retry at most once per second; log each missing link once. */
static uint32_t apply_service(const s2_graphics_binding *b)
{
    if(!void_dispatch_find(b->apply)||!void_dispatch_find(b->app_get))return 0;
    uint32_t app=void_call_guest_this(b->app_get,0,0,0),get=method(b,app,0x58);
    uint32_t config=get?void_call_guest_this(get,app,0,0):0;
    get=method(b,config,0x50);
    uint32_t display=get?void_call_guest_this(get,config,0,0):0;
    if(method(b,display,0x18)){
        if(service_waits)void_log("[settings] %s graphics Apply service ready",s2_edition()->distribution);
        service_waits=0;
        return display;
    }
    unsigned missing=!config?1u:!display?2u:4u;
    if(!(service_waits&missing)){
        service_waits|=missing;
        void_log("[settings] %s graphics pending: Apply vt+%02X unavailable (minimal=%d snapshot=%d)",
            s2_edition()->distribution,!config?0x58:!display?0x50:0x18,preset_desired,preset_snapshot);
    }
    return 0;
}
static int current(const s2_graphics_binding *b,uint32_t owner,s2_graphics_guard guard,void *scope)
{ return (!guard||guard(scope))&&manager(b)==owner&&(!guard||guard(scope)); }
/* A cancelled UI request no longer authorizes new work. Undo its writes
 * synchronously on the same manager, including a setter whose readback failed.
 * If the owner disappeared the durable snapshot belongs to the next pump. */
struct option_undo {const char *name;uint32_t value;};
static void rollback_options(const s2_graphics_binding *b,uint32_t owner,uint32_t block,
        const struct option_undo *undo,unsigned count,uint32_t applied)
{
    int restored=1;
    s2_setting_internal_begin();
    while(count){
        const struct option_undo *u=&undo[--count];
        if(manager(b)!=owner){restored=0;break;}
        uint32_t set=method(b,owner,b->set_slot);
        if(!set){restored=0;break;}
        snprintf((char*)GPTR(block),48,"%s",u->name);
        uint32_t args[]={block,u->value};
        void_call_guest_this(set,owner,2,args);
        if(manager(b)!=owner){restored=0;break;}
        uint32_t get=method(b,owner,b->get_slot);
        if(!get){restored=0;continue;}
        args[1]=block+56;MEM32(block+56)=UINT32_MAX;
        void_call_guest_this(get,owner,2,args);
        if(MEM32(block+56)!=u->value)restored=0;
    }
    if(applied&&restored&&manager(b)==owner&&apply_service(b)==applied)
        void_call_guest_this(b->apply,0,0,0);
    s2_setting_internal_end();
    void_log("[settings] graphics rollback verified=%d",restored);
}
static int read_option(const s2_graphics_binding *b,uint32_t owner,uint32_t block,unsigned index,uint32_t *value)
{
    uint32_t get=method(b,owner,b->get_slot);if(!get)return 0;
    snprintf((char*)GPTR(block),48,"%s",options[index].name);MEM32(block+56)=0xFFFFFFFFu;
    uint32_t args[]={block,block+56};void_call_guest_this(get,owner,2,args);*value=MEM32(block+56);
    return *value!=0xFFFFFFFFu;
}
static int persist_originals(const uint32_t *target,const int *restore)
{
    s2_xml_change changes[OPTIONS];char names[OPTIONS][64],values[OPTIONS][16];unsigned n=0;
    for(unsigned i=0;i<OPTIONS;i++)if(restore[i]){
        snprintf(names[n],sizeof names[n],"option%s",options[i].name);
        snprintf(values[n],sizeof values[n],"%u",target[i]);
        changes[n]=(s2_xml_change){names[n],"AnyUint32","0xeb61e4f7",values[n]};
        ++n;
    }
    return n&&s2_xml_update(preset_profile,changes,n);
}
/* User edits defer retirement until the shared decision is committed.
 * A failed cleanup stays queued, even if the live state already matches. */
static void finish_preset(int on)
{
    atomic_store(&preset_active,on);preset_desired=on;
    if(!on&&preset_snapshot){
        if(remove(snapshot_path)){preset_pending=1;retry_restore();return;}
        preset_snapshot=0;choices_reset();
    }
    memset(&restore_state,0,sizeof restore_state);
    preset_pending=0;
    if(on){const char *once=getenv("PORT_MINIMAL_GRAPHICS_ONCE");if(once&&*once)unlink(once);}
}
static int apply_options(int on,int resume,s2_graphics_guard guard,void *scope,int user)
{
    if(graphics_busy||s2_setting_batch_open())return 0; /* Apply can pump guest messages recursively. */
    on=!!on;if(on==s2_graphics_preset_active()&&!preset_pending)return 1;
    if(!on&&!user&&void_monotonic_ns()<restore_state.retry)return 0;
    if(!snapshot_path[0]||(guard&&!guard(scope)))return 0;
    const s2_graphics_binding *b=s2_graphics_binding_current();
    if(!b||!void_dispatch_find(b->apply))return 0;
    void_regs saved;void_regs_save(&saved);graphics_busy=1;
    s2_setting_internal_begin();
    struct option_undo undo[OPTIONS];unsigned touched=0,verified=0;
    uint32_t service=0,applied=0;
    uint32_t owner=manager(b),block=0,before[OPTIONS]={0},target[OPTIONS];int known[OPTIONS],restore[OPTIONS]={0},ok=0;
    if(!owner||!method(b,owner,b->set_slot)||!current(b,owner,guard,scope))goto done;
    service=apply_service(b);if(!service)goto done;
    block=void_galloc(64);if(!block)goto done;
    unsigned available=0;
    for(unsigned i=0;i<OPTIONS;++i){
        if(!current(b,owner,guard,scope))goto done;
        known[i]=read_option(b,owner,block,i,before+i);target[i]=on?options[i].minimum:before[i];available+=known[i];
    }
    if(!available||!current(b,owner,guard,scope))goto done;
    struct stat existing;int have_snapshot=!stat(snapshot_path,&existing)&&existing.st_size>0;
    resume=resume||have_snapshot||preset_snapshot;
    if(on&&!resume){
        char temporary[sizeof snapshot_path+4];snprintf(temporary,sizeof temporary,"%s.tmp",snapshot_path);
        FILE *file=fopen(temporary,"w");if(!file)goto done;
        if(!preset_desired)fprintf(file,"# prior-off\n");
        unsigned written=0;for(unsigned i=0;i<OPTIONS;++i)if(known[i]&&fprintf(file,"%s %u\n",options[i].name,before[i])>0)++written;
        int durable=written==available&&!ferror(file)&&!fflush(file)&&!fsync(fileno(file));if(fclose(file))durable=0;
        if(durable)durable=!rename(temporary,snapshot_path);
        if(!durable){remove(temporary);goto done;}
        preset_snapshot=preset_pending=1;
    }else if(!on||resume){
        FILE *file=fopen(snapshot_path,"r");if(!file)goto done;
        char line[96],key[64],extra;unsigned value,count=0;int invalid=0;
        while(fgets(line,sizeof line,file)){
            if(!count&&!strcmp(line,"# prior-off\n"))continue;
            if(sscanf(line,"%63s %u %c",key,&value,&extra)!=2){invalid=1;break;}
            unsigned i=0;while(i<OPTIONS&&strcmp(key,options[i].name))++i;
            if(i==OPTIONS||restore[i]){invalid=1;break;}restore[i]=1;if(!on)target[i]=value;++count;
        }
        invalid|=ferror(file);fclose(file);if(invalid||!count)goto done;
        // A missing original option must preserve the restore snapshot for retry.
        for(unsigned i=0;i<OPTIONS;++i)if(restore[i]&&!known[i])goto done;
    }
    preset_pending=1;
    int retry=!on&&owner==restore_state.owner&&service==restore_state.service;
    for(unsigned i=0;retry&&i<OPTIONS;++i)
        if(restore[i]&&before[i]!=target[i])retry=0;
    if(retry){
        if(apply_service(b)!=service)goto done;
        goto persist;
    }
    memset(&restore_state,0,sizeof restore_state);
    for(unsigned i=0;i<OPTIONS;++i){
        /* Never lower a newly available option missing from an older snapshot. */
        if(!known[i]||((resume||!on)&&!restore[i])||before[i]==target[i])continue;
        if(!current(b,owner,guard,scope)||apply_service(b)!=service)goto done;
        uint32_t set=method(b,owner,b->set_slot);if(!set)goto done;
        snprintf((char*)GPTR(block),48,"%s",options[i].name);uint32_t args[]={block,target[i]};
        undo[touched++]=(struct option_undo){options[i].name,before[i]};
        void_call_guest_this(set,owner,2,args);uint32_t actual;
        if(!current(b,owner,guard,scope)||!read_option(b,owner,block,i,&actual)||actual!=target[i])goto done;
    }
    if(!current(b,owner,guard,scope)||apply_service(b)!=service)goto done;
    applied=service;
    void_call_guest_this(b->apply,0,0,0);
    for(unsigned i=0;i<OPTIONS;++i){
        if(!known[i]||((resume||!on)&&!restore[i]))continue;
        uint32_t actual;
        if(!current(b,owner,guard,scope)||!read_option(b,owner,block,i,&actual)||actual!=target[i])goto done;
        verified|=1u<<i;
    }
    if(apply_service(b)!=service||!current(b,owner,guard,scope))goto done;
    if(!on&&!user){
        touched=0; /* Off was already committed. Keep the verified live restore. */
        restore_state.owner=owner;restore_state.service=service;
    }
persist:
    if(!on){
        if(!current(b,owner,guard,scope))goto done;
        if(!restore_state.durable&&!persist_originals(target,restore)){
            if(!user)retry_restore();
            goto done;
        }
        if(!current(b,owner,guard,scope))goto done;
        restore_state.owner=owner;restore_state.service=service;restore_state.durable=1;
    }
    touched=0;
    if(!user)finish_preset(on);
    ok=user||!preset_pending;
    if(!retry)void_log("[settings] %s original minimal graphics %s (%u known options) verified=%03X",
        s2_edition()->distribution,on?"on":"restored",available,verified);
done:
    if(touched)rollback_options(b,owner,block,undo,touched,applied);
    if(block)void_gfree(block);s2_setting_internal_end();graphics_busy=0;void_regs_load(&saved);return ok;
}
int s2_graphics_preset_apply(int on,int resume,s2_graphics_guard guard,void *scope)
{ return apply_options(on,resume,guard,scope,0); }

int s2_graphics_preset_user_try(int on,s2_graphics_guard guard,void *scope)
{
    if(s2_setting_batch_open()){
        void_log("[settings] minimal request refused during original settings batch");
        return 0;
    }
    on=!!on;
    int previous=preset_desired;
    int cancel=!on&&preset_pending&&!preset_snapshot&&!s2_graphics_preset_active();
    if(guard&&!guard(scope))return -1;
    if(!cancel&&!apply_options(on,0,guard,scope,1)){
        /* The next owner pump supplies a fresh guard. Never reuse an expired
         * widget lease, nor retry a partially executed user request as intent. */
        if(!preset_snapshot)return -1;
        preset_pending=1;
        void_log("[settings] minimal request incomplete; recovery queued to %d",previous);
        return 0;
    }
    if(s2_setting_commit("s2MinimalGraphics",on,0)==on){finish_preset(on);return 1;}
    if(!cancel&&preset_snapshot){
        preset_pending=1;
        if(!guard||guard(scope))s2_graphics_preset_apply(previous,0,guard,scope);
    }
    void_log("[settings] minimal request save failed; recovery pending=%d",preset_pending);
    return 0;
}

int s2_graphics_preset_user_apply(int on,s2_graphics_guard guard,void *scope)
{ return s2_graphics_preset_user_try(on,guard,scope)>0; }

/* Original graphics and sound qualities. They use the typed option manager,
 * rather than the string/Any radio-property writer. The same domains and caller
 * ABI are proved by executing each binary's own click branches to SetOption. */
static const char *choice_names[]={"MaterialDetail","EffectsQuality","LightingQuality","ObjectDetail","Shadows","Reflection","ObjectHiding","SoundQuality"};
/* SoundQuality uses the same manager from the original audio slider. */
static const uint32_t sound_slider[]={0xA064E64C,0x5084FA,0x4F8E6C,0x4E5A74};
static const uint32_t choice_click[]={0xA064D4AD,0x50AD24,0x4FB4F0,0x4E7E70};
/* Apply reads the checked original controls and calls SetOption only when that
 * value differs from GetOption. B's real entry includes its split EH preamble.
 * graphics-original-apply.json executes all 18 changed-only cases per binary. */
static const uint32_t choice_apply[]={0xA064ADC6,0x50BFA4,0x4FC683,0x4E8FE9};
static void (*choice_original)(void);
static uint32_t choice_entry,choice_apply_owner;
static unsigned choice_depth,choice_finished;
static uint64_t choice_retry;
extern int void_is_main_guest_thread(void);
static void choices_reset(void){choice_finished=0;choice_retry=0;choice_apply_owner=0;}
static int choice_index(const char *name)
{ for(unsigned i=0;i<sizeof choice_names/sizeof *choice_names;i++)if(!strcmp(name,choice_names[i]))return (int)i;return -1; }
static int choice_read(const s2_graphics_binding *b,uint32_t owner,uint32_t block,unsigned index,uint32_t *value)
{
    uint32_t get=method(b,owner,b->get_slot);if(!get)return 0;
    snprintf((char*)GPTR(block),48,"%s",choice_names[index]);MEM32(block+56)=UINT32_MAX;
    uint32_t args[]={block,block+56};void_call_guest_this(get,owner,2,args);*value=MEM32(block+56);
    char key[48];snprintf(key,sizeof key,"graphics.%s",choice_names[index]);
    return s2_setting_graphics_valid(key,(int)*value);
}
static void graphics_choice_set(void)
{
    unsigned ed=s2_edition()->id;
    if(!choice_original)return;
    int audio=ed<4&&s2_setting_user_call(sound_slider[ed],choice_entry);
    static const uint32_t audio_defaults[]={0xA064EC93,0x5096EE,0x4F9F39,0x4E6915};
    int reset=ed<4&&s2_setting_user_call(audio_defaults[ed],choice_entry);
    int applying=ed<4&&s2_setting_user_call(choice_apply[ed],choice_entry);
    if(applying&&!s2_setting_applying()){choice_original();return;}
    int user=ed<4&&(audio||reset||applying||s2_setting_user_call(choice_click[ed],choice_entry));
    static unsigned probed;
    if(!choice_depth&&probed<12){++probed;void_log("[settings] graphics setter caller=%08X entry=%08X user=%d",g_cur_func,choice_entry,user);}
    if(choice_depth||ed>=4||!user||!void_vm_readable(g_esp,12)){
        choice_original();return;
    }
    uint32_t name=MEM32(g_esp+4),value=MEM32(g_esp+8),owner=g_ecx;char text[32]={0},key[48];unsigned n=0;int terminated=0;
    while(n<sizeof text-1&&void_vm_readable(name+n,1)){text[n]=(char)MEM8(name+n);if(!text[n]){terminated=1;break;}++n;}
    int index=terminated&&n<sizeof text-1?choice_index(text):-1;
    if(index<0||(audio||reset)!=(!strcmp(text,"SoundQuality"))){choice_original();return;}
    snprintf(key,sizeof key,"graphics.%s",text);
    if(!s2_setting_graphics_valid(key,(int)value)){choice_original();return;}
    const s2_graphics_binding *b=s2_graphics_binding_current();void_regs entry;void_regs_save(&entry);
    ++choice_depth;uint32_t block=void_galloc(64),before=UINT32_MAX;
    int have=block&&current(b,owner,0,0)&&choice_read(b,owner,block,(unsigned)index,&before)&&current(b,owner,0,0);
    void_regs_load(&entry);choice_original();void_regs result;void_regs_save(&result);
    uint32_t actual;
    if(have&&current(b,owner,0,0)&&choice_read(b,owner,block,(unsigned)index,&actual)&&actual==value&&current(b,owner,0,0)){
        if(reset)s2_setting_restore_quality((int)value);
        else if(s2_setting_commit(key,(int)value,0)!=(int)value){
            uint32_t args[]={name,before};s2_setting_internal_begin();
            void_call_guest_this(choice_entry,owner,2,args);s2_setting_internal_end();
            int restored=current(b,owner,0,0)&&choice_read(b,owner,block,(unsigned)index,&actual)&&actual==before;
            void_log("[settings] original graphics %s=%u shared save failed; rollback=%d",text,value,restored);
        }else void_log("[settings] original graphics %s=%u %s",text,value,applying?"staged":"user saved");
    }
    if(block)void_gfree(block);--choice_depth;void_regs_load(&result);
}
void s2_graphics_choices_tick(void)
{
    if(!void_is_main_guest_thread()||graphics_busy||s2_setting_batch_open()||choice_finished||choice_depth||void_monotonic_ns()<choice_retry)return;
    choice_retry=void_monotonic_ns()+UINT64_C(1000000000);
    const s2_graphics_binding *b=s2_graphics_binding_current();if(!b)return;
    void_regs saved;void_regs_save(&saved);++choice_depth;graphics_busy=1;
    enum { COUNT=sizeof choice_names/sizeof *choice_names };
    struct option_undo undo[COUNT];unsigned touched=0;
    uint32_t service=0,applied=0;
    uint32_t owner=manager(b),set=method(b,owner,b->set_slot),block=0;int complete=0;
    if(!set||!method(b,owner,b->get_slot)||!current(b,owner,0,0))goto done;
    if(choice_apply_owner!=owner)choice_apply_owner=0;
    if(!choice_entry){
        choice_original=void_dispatch_find(set);if(!choice_original)goto done;
        choice_entry=set;void_dispatch_add(set,graphics_choice_set);
        void_log("[settings] original graphics user hook %08X edition=%u",set,s2_edition()->id);
    }else if(choice_entry!=set)goto done; /* No unproved replacement manager ABI. */
    service=apply_service(b);if(!service)goto done;
    /* Project individual requests before a fresh snapshot. During resume or
     * restore the snapshot owns the values until its transaction finishes. */
    int masked=s2_graphics_preset_active()||(preset_pending&&preset_snapshot);
    int wanted[COUNT];uint32_t before[COUNT];
    for(unsigned i=0;i<COUNT;i++){
        unsigned j=0;while(j<OPTIONS&&strcmp(options[j].name,choice_names[i]))++j;
        if(masked&&j<OPTIONS){wanted[i]=-1;continue;}
        char key[48];snprintf(key,sizeof key,"graphics.%s",choice_names[i]);wanted[i]=s2_setting_read(key,-1);
        if(wanted[i]<0)continue;
        if(!block){block=void_galloc(64);if(!block)goto done;}
        if(!current(b,owner,0,0)||!choice_read(b,owner,block,i,before+i))goto done;
    }
    for(unsigned i=0;i<COUNT;i++){
        if(wanted[i]<0||before[i]==(uint32_t)wanted[i])continue;
        if(!current(b,owner,0,0)||apply_service(b)!=service)goto done;
        undo[touched++]=(struct option_undo){choice_names[i],before[i]};
        snprintf((char*)GPTR(block),48,"%s",choice_names[i]);uint32_t args[]={block,(uint32_t)wanted[i]};
        /* Readback can fail even when the setter took effect. Keep Apply owed
         * to this manager until a complete pass, including the owner check. */
        choice_apply_owner=owner;
        s2_setting_internal_begin();void_call_guest_this(set,owner,2,args);s2_setting_internal_end();
        uint32_t actual;if(!current(b,owner,0,0)||!choice_read(b,owner,block,i,&actual)||actual!=(uint32_t)wanted[i])goto done;
    }
    if(choice_apply_owner){
        if(!current(b,owner,0,0)||apply_service(b)!=service)goto done;
        applied=service;
        s2_setting_internal_begin();void_call_guest_this(b->apply,0,0,0);s2_setting_internal_end();
        if(!current(b,owner,0,0)||apply_service(b)!=service)goto done;
        for(unsigned i=0;i<COUNT;i++){
            if(wanted[i]<0)continue;
            uint32_t actual;
            if(!current(b,owner,0,0)||!choice_read(b,owner,block,i,&actual)||actual!=(uint32_t)wanted[i])goto done;
            if(before[i]!=actual)void_log("[settings] original graphics verified %s=%u (was %u)",choice_names[i],actual,before[i]);
        }
        if(!current(b,owner,0,0))goto done;
        choice_apply_owner=0;
        void_log("[settings] original graphics shared requests applied");
    }
    complete=1;
done:
    if(!complete&&touched)rollback_options(b,owner,block,undo,touched,applied);
    if(block)void_gfree(block);choice_finished=complete;--choice_depth;graphics_busy=0;void_regs_load(&saved);
}
