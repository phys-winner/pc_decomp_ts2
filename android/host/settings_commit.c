/* Canonical requested settings. Loading/fitting/preset internals cannot publish user intent. */
#include "host.h"
#include "settings_commit.h"
#include "settings_policy.h"
#include "settings_xml.h"
#include "graphics_preset.h"
#include <errno.h>
static s2_setting_store store;
static void *store_context;
static _Thread_local unsigned internal_depth;
static _Thread_local unsigned command_depth;
static void (*observer)(const char *,uint32_t);
typedef struct {
    uint32_t radio,integer_return,boolean_return,notify,getter,uint32_type,boolean_type;
    unsigned getter_slot;
    /* Restore Defaults of the Game and the Audio options page: slot 0x68 of the page class, reached only by the
     * page's own message AABBCCDD. Both write through the same user-set accessor and wrapper as the radio. */
    uint32_t restore[2];
} setting_binding;
/* radio: ENTRY of the original radio-click handler that writes the user property set. Base is A0649C97
 * (push ebp; sub esp,54h precede the EH-prolog setup that the catalog also lifted as A0649C9B; the
 * binding class table at A0DE54D0 and the dispatch table hold only A0649C97). The return columns
 * document the proved x86 call sites; the lifted engine never pushes them (see s2_setting_user_entry). */
static const setting_binding setting_editions[]={
    {0xA0649C97,0xA0649E62,0xA0649E62,0xA0C299E2,0xA01BF670,0xA0D9F534,0xA0D9C670,0x20,{0xA0650E0D,0xA064EC93}},
    {0x4FFC0A,0x4FFDE5,0x4FFE3F,0xE6FF8E,0xE4FBBD,0x11A8878,0x1197B64,0x24,{0x506C48,0x5096EE}},
    {0x4F0F5A,0x4F1134,0x4F1184,0xE032ED,0xDE3B5A,0x112A534,0x1122ABC,0x20,{0x4F767B,0x4F9F39}},
    {0x4DF483,0x4DF65D,0x4DF6AD,0xD927BC,0xD7334F,0x1080868,0x1079A44,0x20,{0x4E44EC,0x4E6915}}
};
static const setting_binding *setting_current(void){unsigned ed=s2_edition()->id;return ed<4?setting_editions+ed:0;}
/* Key-specific original audio user writes. Zero means no proven user binding.
 * audio-settings-witnesses.json checks typed native branches and silent refresh. */
typedef struct { uint32_t gain, gain_return[4], group, group_return[4],sound_vt,sound_apply;int16_t sound_frame; } audio_binding;
static const audio_binding audio_editions[]={
    {0xA064E64C,{0xA064E789,0xA064E789,0xA064E789,0xA064E789},0xA064FEFB,{0xA06501AF,0xA0650050,0xA0650050,0xA0650050},0xA0DA92E0,0xA021B81A,-0x10},
    {0x5084FA,{0x508590,0x5085E4,0x508638,0x5086B5},0x508890,{0x508D04,0x508C73,0x508BDF,0x508B4C},0x1212058,0xBB4A59,0xC},
    {0x4F8E6C,{0x4F8F02,0x4F8F4C,0x4F8F96,0x4F9009},0x4F91C6,{0x4F961C,0x4F9595,0x4F950B,0x4F9482},0x1197CA0,0xB5198C,0xC},
    {0x4E5A74,{0x4E5B07,0x4E5B4E,0x4E5B95,0x4E5C05},0x4E5DBC,{0x4E62A7,0x4E621B,0x4E6192,0x4E610B},0x10E5A20,0xAF10F8,-0x10}
};
static const char *audio_gains[]={"MusicVolume","VOXVolume","AmbienceVolume","FXVolume"};
static const char *audio_groups[]={"SoundMasterGroupVoxEnabled","SoundMasterGroupFXEnabled",
    "SoundMasterGroupMusicEnabled","SoundMasterGroupAmbienceEnabled"};
static int audio_index(const char *key,const char *const *keys)
{ for(int i=0;i<4;i++)if(!strcmp(key,keys[i]))return i;return -1; }
static int audio_gain(const char *key){return audio_index(key,audio_gains)>=0;}
static int audio_group(const char *key){return audio_index(key,audio_groups)>=0;}
static int user_frame(uint32_t origin,uint32_t caller,uint32_t sp);
/* gain_return/group_return document the proved x86 write sites (prove_audio_settings.py); the lifted
 * engine never pushes them, so they are not compared. The handler entry is: see user_frame(). */
static int audio_user_entry(uint32_t caller,uint32_t sp,const char *key)
{
    const setting_binding *b=setting_current();unsigned ed=s2_edition()->id;
    if(internal_depth||!b||ed>=4)return 0;
    const audio_binding *a=audio_editions+ed;int i=audio_index(key,audio_gains);
    uint32_t fn,ret;if(i>=0){fn=a->gain;ret=a->gain_return[i];}
    else {i=audio_index(key,audio_groups);if(i<0)return 0;fn=a->group;ret=a->group_return[i];}
    if(!fn||!ret)return 0;
    return user_frame(fn,caller,sp);
}
/* The original group button updates SND before its property write. Restore
 * that exact retained interface too on a failed durable commit. Original QI
 * IID4BA8123A, slotCC/thiscall2, frame local and group IDs are witnessed. */
static uint32_t audio_manager(const char *key)
{
    unsigned ed=s2_edition()->id;if(ed>=4||!audio_group(key))return 0;
    const audio_binding *b=audio_editions+ed;uint32_t slot=g_ebp+b->sound_frame;
    if(!void_vm_readable(slot,4)){void_log("[settings-audio] unreadable original SND lease slot=%08X key=%s",slot,key);return 0;}
    uint32_t manager=MEM32(slot),type=void_vm_readable(manager,4)?MEM32(manager):0;
    uint32_t target=void_vm_readable(b->sound_vt+0xCC,4)?MEM32(b->sound_vt+0xCC):0;
    if(type!=b->sound_vt||target!=b->sound_apply||!void_dispatch_find(b->sound_apply)){
        void_log("[settings-audio] rejected original SND lease=%08X type=%08X expected=%08X expected-table-CC=%08X key=%s",manager,type,b->sound_vt,target,key);return 0;
    }
    static _Thread_local unsigned probed;
    if(!(probed&(1u<<ed))){probed|=1u<<ed;void_log("[settings-audio] typed original SND lease=%08X type=%08X CC=%08X frame=%08X key=%s",manager,type,target,slot,key);}
    return manager;
}
static void audio_restore(const char *key,int value,uint32_t manager)
{
    unsigned ed=s2_edition()->id;int i=audio_index(key,audio_groups);
    if(i<0||ed>=4)return;
    if(!manager){void_log("[settings] audio group rollback unavailable: original retained SND interface missing");return;}
    static const uint32_t groups[]={1,0,4,2};uint32_t args[]={groups[i],(uint32_t)value};
    ++internal_depth;void_call_guest_this(audio_editions[ed].sound_apply,manager,2,args);--internal_depth;
}
static const char *boolean_tastes[]={"edgeScrolling","displayCustomObjectInfo","simInBackground",
    "rotateCameraSims1Mode","clickableLotImposters","quickTips","showXRayCursor","showWantHints","force12HrTime","videoCaptureAudioOn"};
static int boolean_taste(const char *key)
{ for(unsigned i=0;i<sizeof boolean_tastes/sizeof *boolean_tastes;++i)if(!strcmp(key,boolean_tastes[i]))return 1;return audio_group(key); }
void s2_setting_observe(void (*callback)(const char *,uint32_t)){observer=callback;}
void s2_setting_command_begin(void){++command_depth;}
void s2_setting_command_end(void){if(command_depth)--command_depth;}
void s2_setting_store_bind(s2_setting_store callback,void *context)
{ store=callback;store_context=context; }
void s2_setting_internal_begin(void){++internal_depth;}
void s2_setting_internal_end(void){if(internal_depth)--internal_depth;}
/* Actual native UI domains, executed from all four binaries in graphics-original-ui.json. */
int s2_setting_graphics_valid(const char *key,int value)
{
    if(!strncmp(key,"graphics.",9)){
        const char *name=key+9;
        if(!strcmp(name,"ObjectDetail"))return value>=2&&value<=3;
        if(!strcmp(name,"Reflection")||!strcmp(name,"ObjectHiding"))return value==0||value==1;
        if(!strcmp(name,"SoundQuality")||!strcmp(name,"EffectsQuality")||!strcmp(name,"LightingQuality")||!strcmp(name,"MaterialDetail")||!strcmp(name,"Shadows"))
            return value>=1&&value<=3;
    }
    return 0;
}
/* Original camera page. Its buttons pass static Any constants, while the
 * duration spinner and edit field construct separate stack AnyUint32s.
 * Legacy's button vtable points four bytes before the EH body A0652A22. */
static const struct {uint32_t button,constants,spinner,edit,defaults;} capture_page[]={
    {0xA0652A1E,0xA102186C,0xA0652671,0xA06519A5,0xA0652119},
    {0x50550B,0x143627C,0x50476F,0x50523A,0x504CCE},
    {0x4F6376,0x13AA844,0x4F5724,0x4F60AF,0x4F5C1F},
    {0x4E329C,0x12DDD64,0x4E2680,0x4E2FD8,0x4E2B5D}
};
static int capture_max(const char *key)
{
    if(!strcmp(key,"videoCaptureAudioOn"))return 1;
    if(!strcmp(key,"snapshotPictureQuality")||!strcmp(key,"snapshotPictureSize")||!strcmp(key,"videoCaptureSize"))return 3;
    if(!strcmp(key,"videoCaptureQuality"))return 4;
    if(!strcmp(key,"videoCaptureMaxRecordingSeconds"))return 9999;
    return 0;
}
static uint32_t capture_constant(unsigned ed,int maximum,int value)
{
    if(ed>=4||value<(maximum!=1)||value>maximum||maximum==9999)return 0;
    return capture_page[ed].constants+8u*(unsigned)(maximum==1?1-value:1+value);
}
static int capture_user(unsigned ed,int maximum,uint32_t any,int value)
{
    if(ed>=4)return 0;
    if(maximum==9999)
        return (any==g_ebp-0x14&&user_frame(capture_page[ed].spinner,g_cur_func,g_esp))||
               (any==g_ebp-(ed?0x1C:0x18)&&user_frame(capture_page[ed].edit,g_cur_func,g_esp));
    return any==capture_constant(ed,maximum,value)&&user_frame(capture_page[ed].button,g_cur_func,g_esp);
}
static const char *output_modes[]={"mono","stereo","4.0","5.1"};
static int valid(const char *key,int value)
{
    if(!key)return 0;
    unsigned ed=s2_edition()->id;
    if(!strcmp(key,"showXRayCursor")&&ed>1)return 0;
    if(!strcmp(key,"showWantHints")&&ed!=S2_EDITION_CS)return 0;
    if(!strcmp(key,"force12HrTime")&&ed!=S2_EDITION_BASE)return 0;
    if(!strcmp(key,"s2FrameRateLimit"))return !value||(value>=5&&value<=240);
    if(!strcmp(key,"s2RenderScale"))return value>=25&&value<=200;
    if(!strcmp(key,"s2RenderMSAA"))return !value||value==2||value==4;
    if(!strcmp(key,"s2UIScale"))return value>=100&&value<=300;
    if(!strcmp(key,"s2MinimalGraphics"))return value==0||value==1;
    if(!strcmp(key,"verboseLogging")||!strcmp(key,"singleCore"))return value==0||value==1;
    if(s2_setting_graphics_valid(key,value))return 1;
    if(!strcmp(key,"SoundOutputMode"))return value>=1&&value<=4;
    int maximum=capture_max(key);if(maximum)return ed<4&&value>=(maximum!=1)&&value<=maximum;
    if(boolean_taste(key))return value==0||value==1;
    if(audio_gain(key))return value>=0&&value<=100;
    if(!strcmp(key,"neighborhoodPropFadeDistance"))return !value||value==25||value==50||value==100||value==500;
    return 0;
}
/* Original-profile projection of the shared request. The game reloads userProps.xml (lot and neighborhood
 * loads, a restart after a kill) and publishes what it finds, so a user edit that only reached the
 * launcher store comes back as the old value. Every user commit therefore also writes the XML. */
static char profile_xml[1500];
static int store_owned(const char *key)
{ return boolean_taste(key)||audio_gain(key)||capture_max(key)||!strcmp(key,"SoundOutputMode")||!strcmp(key,"neighborhoodPropFadeDistance"); }
static int mirror_commit(const char *key,int value)
{
    if(!profile_xml[0]||!store_owned(key))return 1;
    if(!strcmp(key,"SoundOutputMode")){
        if(!valid(key,value))return 0;
        const s2_xml_change output={key,"AnyString","0x0b8bea18",output_modes[value-1]};
        return s2_xml_update(profile_xml,&output,1);
    }
    const char *name=key;
    if(!strcmp(key,"VOXVolume")){ /* the authored savedProps spell VoxVolume; never create a second key */
        char *text=s2_xml_read(profile_xml,0);int voice,native=s2_xml_uint(text,"VOXVolume",&voice),saved=s2_xml_uint(text,"VoxVolume",&voice);
        free(text);if(native&&saved)return 1;if(saved)name="VoxVolume";
    }
    int boolean=boolean_taste(key);char text[16];
    if(boolean)snprintf(text,sizeof text,"%s",value?"true":"false");else snprintf(text,sizeof text,"%d",value);
    const s2_xml_change change={name,boolean?"AnyBoolean":"AnyUint32",boolean?"0xcba908e1":"0xeb61e4f7",text};
    return s2_xml_update(profile_xml,&change,1);
}
/* Original Apply and page resets may pump recursively. Never hold the choices
 * lock over guest calls. A nested handler cannot publish its parent's trial. */
static _Thread_local struct {
    unsigned depth,count;
    int defaults,decided,failed,camera;
    struct {char key[48];int value;} changes[30];
} batch;
void s2_setting_batch_begin(int defaults)
{
    if(batch.depth++)return;
    batch.count=batch.decided=batch.failed=batch.camera=0;
    batch.defaults=defaults;
}
int s2_setting_batch_open(void)
{ return batch.depth!=0; }
int s2_setting_applying(void)
{ return batch.depth==1&&!batch.decided&&!batch.defaults&&!batch.camera; }
static int stage(const char *key,int value)
{
    if(batch.depth!=1||batch.decided)return value;
    unsigned i=0;while(i<batch.count&&strcmp(batch.changes[i].key,key))++i;
    if(i>=30||strlen(key)>=sizeof batch.changes[i].key){batch.failed=1;return value;}
    if(i==batch.count)++batch.count;
    strcpy(batch.changes[i].key,key);batch.changes[i].value=value;
    return value;
}
static int publish_batch(void)
{
    char packet[30*64];size_t used=0;
    for(unsigned i=0;i<batch.count;++i){
        int n=snprintf(packet+used,sizeof packet-used,"%s%s=%d",i?",":"",batch.changes[i].key,batch.changes[i].value);
        if(n<0||(size_t)n>=sizeof packet-used)return -1;
        used+=(size_t)n;
    }
    int mask=store&&!batch.failed?store(packet,batch.defaults,3,store_context):-1;
    void_log("[settings] original %s %s %s",batch.defaults?"defaults":batch.camera?"camera":"Apply",mask<0?"save failed":"saved",packet);
    return mask;
}
int s2_setting_batch_decide(int accept)
{
    if(batch.depth!=1||batch.decided)return 1;
    batch.decided=1;
    if(!accept||!batch.count){
        if(batch.count)void_log("[settings] original Apply rejected; discarded %u",batch.count);
        return 1;
    }
    int mask=publish_batch();
    if(mask<0)return 0;
    for(unsigned i=0;i<batch.count;++i)if(mask&(1<<i)){
        const char *key=batch.changes[i].key;int value=batch.changes[i].value;
        s2_policy_committed(key,value);
        if(!mirror_commit(key,value))void_log("[settings] %s profile mirror unavailable",key);
        if(observer&&store_owned(key))observer(key,(uint32_t)value);
    }
    return 1;
}
void s2_setting_batch_end(void)
{
    if(batch.depth==1&&batch.defaults)s2_setting_batch_decide(1);
    if(batch.depth&&!--batch.depth)batch.camera=0;
}
int s2_setting_commit(const char *key,int value,int migrate)
{
    if(internal_depth||!valid(key,value)||!store)return -1;
    if(batch.depth&&!migrate)return !strncmp(key,"s2",2)?-1:stage(key,value);
    int saved=store(key,value,!!migrate,store_context);
    if(!valid(key,saved))return -1;
    s2_policy_committed(key,saved);
    return saved;
}
/* Only the two witnessed quality/audio call pairs enter this scope.
 * The first key string is destroyed before the second setter. Retain the
 * property set (owned by the caller through both calls) and typed Any
 * constants, never pointers into either temporary string. */
static const char *const camera_keys[]={"videoCaptureQuality","videoCaptureAudioOn"};
static _Thread_local struct {
    uint32_t props[2],prior[2];
} camera_undo;

void s2_setting_camera_begin(void)
{
    s2_setting_batch_begin(0);
    if(batch.depth==1){
        batch.camera=1;
        memset(&camera_undo,0,sizeof camera_undo);
    }
}
static void camera_rollback(void)
{
    const setting_binding *b=setting_current();
    void_regs saved;void_regs_save(&saved);
    ++internal_depth;
    for(unsigned i=0;i<2;++i){
        if(!camera_undo.prior[i])continue;
        /* Borrow stack storage for a const string argument. Both keys
         * exceed the Legacy SSO length. Stories use begin/end/capacity. */
        const char *key=camera_keys[i];
        uint32_t len=(uint32_t)strlen(key);
        void_regs_load(&saved);
        if(g_esp<64||!void_vm_writable(g_esp-64,64)||!b||!void_dispatch_find(b->notify)){
            void_log("[settings] cannot restore camera property %s",key);continue;
        }
        g_esp-=64;
        uint32_t name=g_esp,chars=name+32;
        memset(GPTR(name),0,64);memcpy(GPTR(chars),key,len+1);MEM32(name)=chars;
        if(s2_edition()->id==S2_EDITION_BASE){MEM32(name+16)=len;MEM32(name+20)=31;}
        else{MEM32(name+4)=chars+len;MEM32(name+8)=chars+32;}
        uint32_t args[]={name,camera_undo.prior[i]};
        if(!(void_call_guest_this(b->notify,camera_undo.props[i],2,args)&255))
            void_log("[settings] camera rollback rejected for %s",key);
    }
    --internal_depth;
    void_regs_load(&saved);
}
void s2_setting_camera_end(void)
{
    if(batch.depth==1&&batch.camera){
        batch.decided=1;
        if(batch.failed||batch.count!=2||strcmp(batch.changes[0].key,camera_keys[0])||
           strcmp(batch.changes[1].key,camera_keys[1])||publish_batch()!=3){
            camera_rollback();
            void_log("[settings] camera edit rejected; restored original pair");
        }else{
            int quality=batch.changes[0].value,audio=batch.changes[1].value;
            char level[12];snprintf(level,sizeof level,"%d",quality);
            const s2_xml_change pair[]={
                {camera_keys[0],"AnyUint32","0xeb61e4f7",level},
                {camera_keys[1],"AnyBoolean","0xcba908e1",audio?"true":"false"}
            };
            if(profile_xml[0]&&!s2_xml_update(profile_xml,pair,2))
                void_log("[settings] camera profile mirror unavailable; shared pair retained");
            for(unsigned i=0;i<2;++i){
                s2_policy_committed(camera_keys[i],batch.changes[i].value);
                if(observer)observer(camera_keys[i],(uint32_t)batch.changes[i].value);
            }
        }
    }
    s2_setting_batch_end();
}
int s2_setting_read(const char *key,int fallback)
{
    int saved=store?store(key,0,2,store_context):-1;
    if(!valid(key,saved))return fallback;s2_policy_committed(key,saved);return saved;
}
/* Exact original radio-write callsites, never the generic SetProperty caller alone.
 * Witnesses: parityport/settings-witnesses.json (bytes, ABI, typed values).
 *
 * The lifted engine never leaves an original return PC on the guest stack: RECOMP_CALL and
 * RECOMP_ICALL push RECOMP_RETADDR (0xDEAD0000) at every call site (only the three
 * UI_SAMPLING_RETURN_SITES of tools/build_android.py keep real PCs). A witness made of
 * "return == radio site" can therefore never match on a device (L5, build/gen114/launcher/L5_STATIC.md).
 * What the engine does keep is RECOMP_ICALL_RECORD: the last indirect call target and the lifted
 * function that made it. The original radio handler writes through the user property set's vtable
 * (slot 0xC, the notifying wrapper) by an indirect call, so a user edit is exactly:
 *   last indirect call = radio entry -> notifying wrapper, and the hook is entered
 *   a) from the wrapper (raw-setter hook): g_cur_func==notify, the dummy return at sp, and the
 *      radio's own dummy return plus its copy of key/any at sp+20/+24/+28; or
 *   b) as the wrapper (dispatch hook, isolated Stories): g_cur_func==radio, dummy return at sp.
 * Loads, defaults, refresh and geometry writes reach the setter from other functions or by host or
 * direct calls and fail the record and the frame shape. */
/* Lifted code without --trace writes every transfer into the last slot and never moves the index. Host sources
 * record a ring and do move it (castaway_run, the Stories raw_tail and ret_jump), so in CS, PS and LS "index - 1"
 * is an old host transfer; only Base, whose host never records, reads the last slot that way. */
static void last_indirect_call(uint32_t *from,uint32_t *target)
{
#ifdef S2_CRT_LIFT_TRACE
    uint32_t k=(g_icall_trace_idx-1)&(ICALL_TRACE_SIZE-1);
#else
    uint32_t k=ICALL_TRACE_SIZE-1;
#endif
    *from=g_icall_from[k];*target=g_icall_trace[k];
}
/* Direct original quality manager call: no notifying wrapper or copied radio frame. */
int s2_setting_user_call(uint32_t origin,uint32_t target)
{
    uint32_t from,to;last_indirect_call(&from,&to);
    return !internal_depth&&g_cur_func==origin&&from==origin&&to==target&&
        void_vm_readable(g_esp,4)&&MEM32(g_esp)==RECOMP_RETADDR;
}
/* The frame test shared by the radio and the audio slider/group handlers (origin = handler entry). */
static int user_frame(uint32_t origin,uint32_t caller,uint32_t sp)
{
    const setting_binding *b=setting_current();uint32_t from,target;
    if(!b||internal_depth||!origin||!void_vm_readable(sp,32))return 0;
    last_indirect_call(&from,&target);
    if(from!=origin||target!=b->notify||MEM32(sp)!=RECOMP_RETADDR)return 0;
    if(caller==origin)return 1;
    return caller==b->notify&&MEM32(sp+20)==RECOMP_RETADDR&&MEM32(sp+24)==MEM32(sp+4)&&MEM32(sp+28)==MEM32(sp+8);
}
int s2_setting_user_entry(uint32_t caller,uint32_t sp)
{
    const setting_binding *b=setting_current();
    return b&&user_frame(b->radio,caller,sp);
}
/* Original command branches, not the controller's initialization/default branches.
 * B A061DE68..DEBA: Any EBP-14/name EBP+28/EH3A/controller [EBP+50]+103.
 * CS 5362F6..53634D: Any EBP-28/name EBP-1E8/EH30/ESI already points at controller+F7.
 * CS want checkbox 501DBE..501E5C: Any EBP-20/name EBP-40/EH21.
 * The notifying wrapper saves its caller's ESI at raw-setter SP+12. */
static int help_user_entry(const char *key,uint32_t caller,uint32_t sp,uint32_t name,uint32_t any,uint32_t *live)
{
    unsigned ed=s2_edition()->id;uint32_t origin=0,from,target,field=0;
    int32_t name_offset=0,any_offset=0;unsigned eh=0;
    *live=0;
    if(!strcmp(key,"showXRayCursor")){
        if(ed==S2_EDITION_BASE){origin=0xA061BC58;name_offset=0x28;any_offset=-0x14;eh=0x3A;}
        else if(ed==S2_EDITION_CS){origin=0x533DD2;name_offset=-0x1E8;any_offset=-0x28;eh=0x30;}
    }else if(!strcmp(key,"showWantHints")&&ed==S2_EDITION_CS){origin=0x50158E;name_offset=-0x40;any_offset=-0x20;eh=0x21;}
    if(!origin||internal_depth||!void_vm_readable(g_ebp-4,4)||MEM8(g_ebp-4)!=eh||
       name!=g_ebp+name_offset||any!=g_ebp+any_offset||!user_frame(origin,caller,sp))return 0;
    last_indirect_call(&from,&target);(void)from;(void)target;
    if(!strcmp(key,"showXRayCursor")){
        if(ed==S2_EDITION_BASE){if(!void_vm_readable(g_ebp+0x50,4))return 0;field=MEM32(g_ebp+0x50)+0x103;}
        else field=caller==origin?g_esi:MEM32(sp+12);
        if(!void_vm_writable(field,1)||MEM8(field)!=(MEM32(any+4)&255))return 0;
        *live=field;
    }
    return 1;
}
static int help_key(const char *key){return !strcmp(key,"showXRayCursor")||!strcmp(key,"showWantHints");}
static int unshared_edge(const char *key);
/* The write comes from a Restore Defaults handler (same witness as the radio, other origin). */
static int restore_entry(uint32_t caller,uint32_t sp)
{
    const setting_binding *b=setting_current();
    return b&&(user_frame(b->restore[0],caller,sp)||user_frame(b->restore[1],caller,sp));
}
/* The user pressed Restore Defaults: a shared choice that already exists follows the restored value, or the next
 * start would bring the old one back. Nothing is added to the store and a failed save leaves the live value alone. */
static void restore_commit(const char *key,int value)
{
    if((!store_owned(key)&&strcmp(key,"graphics.SoundQuality"))||unshared_edge(key)||!valid(key,value))return;
    if(batch.depth){stage(key,value);return;}
    int held=s2_setting_read(key,-1);if(held<0||held==value)return;
    if(s2_setting_commit(key,value,0)!=value){void_log("[settings] restored default %s=%d not saved in the shared store; %d stays requested",key,value,held);return;}
    if(!mirror_commit(key,value))void_log("[settings] %s=%d kept in the shared store; profile XML not updated",key,value);
    if(observer)observer(key,(uint32_t)value);
}
void s2_setting_restore_quality(int value){restore_commit("graphics.SoundQuality",value);}
/* Device probe: every user edit, and the first rejected port-key writes that arrive through the
 * notifying wrapper, with the identities the witness uses. Observations never widen the witness. */
static void write_probe(const char *key,uint32_t value,int trusted,uint32_t caller,uint32_t sp)
{
    static unsigned rejected;uint32_t from,target;
    if(!void_vm_readable(sp,24))return;
    if(key[0]!='s'||key[1]!='2'){if(!trusted||!store_owned(key))return;}
    last_indirect_call(&from,&target);
    if(!trusted){const setting_binding *b=setting_current();if(!b||target!=b->notify||rejected>=24)return;++rejected;}
    void_log("[settings] original write %s=%u %s caller=%08X icall=%08X->%08X ret=%08X,%08X",
        key,value,trusted?"user":"rejected",caller,from,target,MEM32(sp),MEM32(sp+20));
}
static int requested(const char *key)
{
    if(!strcmp(key,"s2FrameRateLimit"))return s2_policy_requested(key,60);
    if(!strcmp(key,"s2RenderScale"))return s2_policy_requested(key,100);
    if(!strcmp(key,"s2RenderMSAA"))return s2_policy_msaa();
    if(!strcmp(key,"s2UIScale"))return s2_policy_ui_scale(300);
    if(!strcmp(key,"s2MinimalGraphics"))return s2_graphics_preset_active();
    if(store_owned(key))return s2_setting_read(key,-1);
    return -1;
}
static int overridden(const char *key)
{
    const char *name=!strcmp(key,"s2FrameRateLimit")?"S2_FPS_LIMIT":
        !strcmp(key,"s2RenderScale")?"S2_RENDER_SCALE":!strcmp(key,"s2UIScale")?"S2_UI_SCALE":0;
    return name&&getenv(name)&&*getenv(name);
}
/* Output is an AnyString containing a retained cRZString. The original
 * audio button handler keeps the old value at EBP-2C and the new at -24
 * through both SND+E8 and the notifying property write. Never copy a
 * string pointer into the integer rollback path. */
static const struct {uint32_t type,apply;unsigned lease;} outputs[]={
    {0xA0DA3D98,0xA021BE44,0x1C},{0x11A64DC,0xBB4423,0x18},
    {0x112A558,0xB51350,0x18},{0x108088C,0xAF0A96,0x14}
};
static int output_any(unsigned ed,uint32_t any)
{
    if(!void_vm_readable(any,8)||MEM32(any)!=outputs[ed].type)return -1;
    uint32_t object=MEM32(any+4);
    if(!object||!void_vm_readable(object,ed?20:32))return -1;
    uint32_t str=object+4,chars=MEM32(str),length;
    if(!ed){length=MEM32(str+16);if(MEM32(str+20)<=15)chars=str;}
    else length=MEM32(str+4)-chars;
    if(length<3||length>6||!void_vm_readable(chars,length))return -1;
    for(int i=0;i<4;i++)if(strlen(output_modes[i])==length&&!memcmp(GPTR(chars),output_modes[i],length))return i+1;
    return -1;
}
static void output_property(void (*original)(void),unsigned ed,uint32_t name,uint32_t any)
{
    const char *key="SoundOutputMode";
    const setting_binding *b=setting_editions+ed;
    int value=output_any(ed,any);
    int user=value>0&&!command_depth&&any==g_ebp-0x24&&user_frame(audio_editions[ed].group,g_cur_func,g_esp);
    int defaults=!command_depth&&value>0&&user_frame(b->restore[1],g_cur_func,g_esp);
    uint32_t old=g_ebp-0x2C,slot=g_ebp-outputs[ed].lease,props=g_ecx;
    uint32_t sound=user&&void_vm_readable(slot,4)?MEM32(slot):0;
    original();
    if(defaults&&(g_eax&255)){restore_commit(key,value);return;}
    if(!user)return;
    if((g_eax&255)&&s2_setting_commit(key,value,0)==value){
        if(batch.depth)return;
        if(!mirror_commit(key,value))void_log("[settings] audio output profile mirror failed");
        return;
    }
    int written=g_eax&255;
    if(output_any(ed,old)<1)return;
    void_regs result;void_regs_save(&result);++internal_depth;
    uint32_t vt=audio_editions[ed].sound_vt,apply=outputs[ed].apply;
    if(sound&&void_vm_readable(sound,4)&&MEM32(sound)==vt&&void_vm_readable(vt+0xE8,4)&&
       MEM32(vt+0xE8)==apply&&void_dispatch_find(apply)){
        uint32_t arg=MEM32(old+4);void_call_guest_this(apply,sound,1,&arg);
    }
    if(written&&void_dispatch_find(b->notify)){
        uint32_t args[]={name,old};void_call_guest_this(b->notify,props,2,args);
    }
    --internal_depth;void_regs_load(&result);g_eax&=~255u;
    void_log("[settings] audio output save failed");
}
void s2_setting_property(void (*original)(void),int sso,uint32_t uint32_type)
{
    unsigned ed=s2_edition()->id;
    void_regs entry;void_regs_save(&entry);
    const setting_binding *b=setting_current();
    uint32_t name=0,any=0,value=0,bits=0,sound=0,help_live=0;char key[40]={0};int trusted=0,restored=0,old=-1,is_boolean=0;
    if(!internal_depth&&void_vm_readable(g_esp,12)){
        name=MEM32(g_esp+4);any=MEM32(g_esp+8);
        if(b&&void_vm_readable(name,sso?24:12)&&void_vm_readable(any,8)&&
           (MEM32(any)==uint32_type||MEM32(any)==b->boolean_type||MEM32(any)==outputs[ed].type)){
            is_boolean=MEM32(any)==b->boolean_type;
            uint32_t chars=MEM32(name),length;
            if(sso){length=MEM32(name+16);if(MEM32(name+20)<=15)chars=name;}
            else length=MEM32(name+4)>=chars?MEM32(name+4)-chars:UINT32_MAX;
            if(length<sizeof key&&length>=3&&void_vm_readable(chars,length)){
                memcpy(key,GPTR(chars),length);bits=MEM32(any+4);value=is_boolean?bits&255:bits;
                if(MEM32(any)==outputs[ed].type){
                    if(!strcmp(key,"SoundOutputMode"))output_property(original,ed,name,any);
                    else original();
                    return;
                }
                if(!strcmp(key,"SoundOutputMode"))key[0]=0;
                int maximum=capture_max(key);
                restored=!command_depth&&(maximum?user_frame(capture_page[ed].defaults,g_cur_func,g_esp):restore_entry(g_cur_func,g_esp));
                /* That handler spells SimInBackground; the set ignores case, the store and the XML do not. */
                if(restored&&!strcmp(key,"SimInBackground"))key[0]='s';
                if(is_boolean!=boolean_taste(key)){key[0]=0;}
                trusted=maximum?key[0]&&valid(key,(int)value)&&capture_user(ed,maximum,any,(int)value):
                    help_key(key)?help_user_entry(key,g_cur_func,g_esp,name,any,&help_live):
                    (audio_gain(key)||audio_group(key))?audio_user_entry(g_cur_func,g_esp,key):s2_setting_user_entry(g_cur_func,g_esp);
                /* Original EP9 UI 49060F02, both layout groups: radio:showXRayCursor:bool:0:1.
                 * This later widget uses the generic radio writer, in addition to the older controller hotkey. */
                if(!trusted&&s2_edition()->id==S2_EDITION_BASE&&!strcmp(key,"showXRayCursor"))
                    trusted=s2_setting_user_entry(g_cur_func,g_esp);
                if(trusted&&audio_group(key)){
                    sound=audio_manager(key);if(!sound){trusted=0;void_log("[settings] audio group commit disabled: original retained SND interface not proved live");}
                }
                if(key[0])write_probe(key,value,trusted||restored,g_cur_func,g_esp);
                /* For a coupled edit roll back the live property, including
                 * when the other edition never set a shared preference. */
                if(key[0]&&(trusted||command_depth)&&!batch.camera)old=requested(key);
                if(trusted&&old<0&&valid(key,(int)value)&&is_boolean==boolean_taste(key)&&
                   void_vm_readable(g_ecx,4)&&void_vm_readable(MEM32(g_ecx),b->getter_slot+4)&&
                   MEM32(MEM32(g_ecx)+b->getter_slot)==b->getter&&void_dispatch_find(b->getter)){
                    uint32_t previous=void_call_guest_this(b->getter,g_ecx,1,&name);
                    if(void_vm_readable(previous,8)&&MEM32(previous)==MEM32(any)){
                        uint32_t prior=MEM32(previous+4);old=is_boolean?(int)(prior&255):(int)prior;
                        if(!valid(key,old))old=-1;
                    }
                    void_regs_load(&entry);
                }
            }
        }
    }
    /* Port controls do not belong to an original Apply trial. Reject before
     * the raw thiscall setter (ret 8) or its observer can publish a change. */
    if(batch.depth&&(trusted||command_depth)&&!strncmp(key,"s2",2)&&valid(key,(int)value)){
        g_esp+=12;g_eax&=~255u;return;
    }
    if(batch.depth==1&&batch.camera&&!batch.decided&&trusted&&!command_depth&&
       (!strcmp(key,camera_keys[0])||!strcmp(key,camera_keys[1]))){
        unsigned i=is_boolean?1:0;
        uint32_t prior=capture_constant(ed,capture_max(key),old);
        if(!prior||!void_vm_readable(prior,8)||MEM32(prior)!=MEM32(any)||
           (MEM32(prior+4)&(is_boolean?255u:UINT32_MAX))!=(uint32_t)old){
            /* Both original property methods are thiscall, ret 8. Refuse
             * an edit whose previous typed value cannot be restored. */
            batch.failed=1;g_esp+=12;g_eax&=~255u;return;
        }
        camera_undo.props[i]=g_ecx;camera_undo.prior[i]=prior;
        original();
        if(g_eax&255)stage(key,(int)value);else batch.failed=1;
        return;
    }
    original();
    if(restored){if(key[0]&&(g_eax&255))restore_commit(key,(int)value);return;}
    if(!key[0]||old<0)return;
    if(!(g_eax&255)){
        if(help_live&&void_vm_writable(help_live,1))MEM8(help_live)=(uint8_t)old;
        if(trusted&&audio_group(key)){
            void_regs failed;void_regs_save(&failed);audio_restore(key,s2_setting_read(key,old),sound);void_regs_load(&failed);
        }
        return;
    }
    if(command_depth){s2_policy_committed(key,(int)value);if(observer)observer(key,value);return;}
    if(!trusted||overridden(key))return;
    /* Preset internals are applied later by the owner; commit only after that succeeds. */
    if(!strcmp(key,"s2MinimalGraphics")){
        if(observer){observer(key,value);return;}
        if(s2_graphics_preset_user_apply((int)value,0,0))return;
    }else if(s2_setting_commit(key,(int)value,0)==(int)value){
        if(batch.depth)return;
        if(!mirror_commit(key,(int)value))void_log("[settings] %s=%u kept in the shared store; profile XML not updated",key,value);
        if(observer)observer(key,value);return;
    }
    /* The original notifying wrapper publishes this restored value to its bindings.
     * The caller's const Any and post-call guest registers remain intact. */
    old=s2_setting_read(key,old);
    int maximum=capture_max(key);
    if(maximum&&maximum!=9999){
        /* Static Any values are shared constants. Notify with the original
         * previous constant, never mutate one even transiently. */
        uint32_t prior=capture_constant(ed,maximum,old);
        void_regs result;void_regs_save(&result);void_regs_load(&entry);
        if(prior&&void_vm_readable(prior,8)&&MEM32(prior)==MEM32(any)&&
           (MEM32(prior+4)&(is_boolean?255u:UINT32_MAX))==(uint32_t)old&&void_dispatch_find(b->notify)){
            uint32_t args[]={name,prior};++internal_depth;void_call_guest_this(b->notify,g_ecx,2,args);--internal_depth;
        }
        void_regs_load(&result);g_eax&=~255u;return;
    }
    void_regs result;void_regs_save(&result);MEM32(any+4)=is_boolean?(bits&~255u)|(uint32_t)old:(uint32_t)old;
    void_regs_load(&entry);++internal_depth;
    /* Hook entered from the wrapper: its return slot holds the engine's dummy return (never notify+17). */
    if(b&&g_cur_func==b->notify&&void_vm_readable(g_esp,4)&&MEM32(g_esp)==RECOMP_RETADDR&&void_dispatch_find(b->notify)){
        /* Inside the raw setter, returning failure suppresses the OUTER notify.
         * Explicitly notify the restored value so an already-moved slider resets. */
        uint32_t args[]={name,any};void_call_guest_this(b->notify,g_ecx,2,args);
    }else original();
    --internal_depth;audio_restore(key,old,sound);
    if(help_live&&void_vm_writable(help_live,1))MEM8(help_live)=(uint8_t)old;
    MEM32(any+4)=bits;void_regs_load(&result);g_eax&=~255u;
    void_log("[settings] original user edit %s=%u rejected: shared save failed; restored %d",key,value,old);
}
static void_fn original_property;
static uint32_t property_uint;
static void property_hook(void){s2_setting_property(original_property,0,property_uint);}
void s2_setting_hooks_init(void)
{
    static int initialized;if(initialized||!s2_is_isolated_stories())return;
    const setting_binding *b=setting_current();if(!b)return;
    original_property=void_dispatch_find(b->notify);
    if(!original_property){void_log("[settings] original write-back hook disabled: missing dispatch");return;}
    initialized=1;property_uint=b->uint32_type;void_dispatch_add(b->notify,property_hook);
    void_log("[settings] original user write-back installed %08X",b->notify);
}
/* PS and LS always run windowed (-w): their options page greys the Edge Scrolling row and their lot camera skips
 * edge scrolling whatever the flag says (both ask the device's full-screen getter). An ON value in their XML is
 * therefore the shipped globalProps default or the page's Restore Defaults, never a user's choice, and must not
 * reach CS, whose full-screen device obeys the flag: a tap near the screen edge would keep the camera moving. */
static int unshared_edge(const char *key)
{ unsigned ed=s2_edition()->id;return (ed==S2_EDITION_PS||ed==S2_EDITION_LS)&&!strcmp(key,"edgeScrolling"); }
/* A profile stores effective values, including defaults and preset reductions.
 * Keep these local. Only explicit edits may fill an absent shared key. */
#ifdef __ANDROID__
static int java_read_profile(const char *const *keys,int *values,unsigned count);
#endif
void s2_setting_migrate_profile(const char *path)
{
    if(path&&strlen(path)<sizeof profile_xml)snprintf(profile_xml,sizeof profile_xml,"%s",path);
    char *text=s2_xml_read(path,0);
    /* Native widgets spell VOXVolume; all four authored savedProps lists spell
     * VoxVolume. Preserve the existing XML spelling without creating two keys. */
    int voice=0,vox_native=s2_xml_uint(text,"VOXVolume",&voice),vox_saved=s2_xml_uint(text,"VoxVolume",&voice);
    if(vox_native&&vox_saved)void_log("[settings] ambiguous VOXVolume/VoxVolume migration and mirror skipped; shared request retained");
    int edge_on=0;
    static const char *keys[]={"s2UIScale","s2FrameRateLimit","s2RenderScale","s2RenderMSAA","s2MinimalGraphics",
        "edgeScrolling","displayCustomObjectInfo","simInBackground","rotateCameraSims1Mode","clickableLotImposters","quickTips","showXRayCursor","showWantHints","force12HrTime","neighborhoodPropFadeDistance",
        "snapshotPictureQuality","snapshotPictureSize","videoCaptureSize","videoCaptureQuality","videoCaptureAudioOn","videoCaptureMaxRecordingSeconds","SoundOutputMode",
        "MusicVolume","VOXVolume","AmbienceVolume","FXVolume","SoundMasterGroupVoxEnabled","SoundMasterGroupFXEnabled","SoundMasterGroupMusicEnabled","SoundMasterGroupAmbienceEnabled"};
    if(!s2_xml_bool(text,"edgeScrolling",&edge_on))edge_on=0;
    free(text);
    enum { COUNT=sizeof keys/sizeof *keys };
    int shared[COUNT];
#ifdef __ANDROID__
    if(!java_read_profile(keys,shared,COUNT))
#endif
        for(unsigned i=0;i<COUNT;i++)shared[i]=s2_setting_read(keys[i],-1);
    s2_xml_change changes[sizeof keys/sizeof *keys];char values[sizeof keys/sizeof *keys][16];unsigned count=0;
    for(unsigned i=0;i<sizeof keys/sizeof *keys;++i){
        if(!valid(keys[i],0)&&!valid(keys[i],100)&&!valid(keys[i],1))continue;
        int value=shared[i];
        if(valid(keys[i],value))s2_policy_committed(keys[i],value);
        else value=edge_on&&unshared_edge(keys[i])?0:-1;
        if(value<0)continue;
        const char *name=keys[i];
        if(!strcmp(name,"SoundOutputMode")){
            changes[count++]=(s2_xml_change){name,"AnyString","0x0b8bea18",output_modes[value-1]};
            continue;
        }
        if(!strcmp(name,"VOXVolume")){
            if(vox_native&&vox_saved)continue;
            if(vox_saved)name="VoxVolume";
        }
        int boolean=boolean_taste(keys[i]);
        if(boolean)snprintf(values[count],sizeof values[count],"%s",value?"true":"false");
        else snprintf(values[count],sizeof values[count],"%d",value);
        changes[count]=(s2_xml_change){name,boolean?"AnyBoolean":"AnyUint32",boolean?"0xcba908e1":"0xeb61e4f7",values[count]};++count;
    }
    uint32_t skipped=0;
    if(count&&!s2_xml_project(path,changes,count,&skipped))void_log("[settings] canonical startup mirror unavailable; shared requests retained");
    for(unsigned i=0;i<count;++i)if(skipped&(UINT32_C(1)<<i))
        void_log("[settings] ambiguous startup property %s skipped",changes[i].name);
}
#ifdef __ANDROID__
static JavaVM *java_vm;
static jclass java_class;
static jmethodID java_commit;
static jmethodID java_extender,java_profile;
static int java_read_profile(const char *const *keys,int *values,unsigned count)
{
    if(!java_class||!java_profile)return 0;
    char packet[2048];size_t used=0;
    for(unsigned i=0;i<count;i++){
        int n=snprintf(packet+used,sizeof packet-used,"%s%s",i?",":"",keys[i]);
        if(n<0||(size_t)n>=sizeof packet-used)return 0;
        used+=(size_t)n;
    }
    JNIEnv *env=0;int attached=0,ok=0;
    jint status=(*java_vm)->GetEnv(java_vm,(void **)&env,JNI_VERSION_1_6);
    if(status==JNI_EDETACHED){if((*java_vm)->AttachCurrentThread(java_vm,&env,0)!=JNI_OK)return 0;attached=1;}
    else if(status!=JNI_OK)return 0;
    jstring names=(*env)->NewStringUTF(env,packet);
    jintArray result=names?(*env)->CallStaticObjectMethod(env,java_class,java_profile,names):0;
    if(!(*env)->ExceptionCheck(env)&&result&&(*env)->GetArrayLength(env,result)==(jsize)count){
        (*env)->GetIntArrayRegion(env,result,0,(jsize)count,values);
        ok=!(*env)->ExceptionCheck(env);
    }
    if((*env)->ExceptionCheck(env))(*env)->ExceptionClear(env);
    if(result)(*env)->DeleteLocalRef(env,result);
    if(names)(*env)->DeleteLocalRef(env,names);
    if(attached)(*java_vm)->DetachCurrentThread(java_vm);
    return ok;
}
double s2_setting_extender(const char *key,double fallback)
{
    if(!java_class||!java_extender)return fallback;
    JNIEnv *env=0;int attached=0;double result=fallback;
    jint status=(*java_vm)->GetEnv(java_vm,(void **)&env,JNI_VERSION_1_6);
    if(status==JNI_EDETACHED){if((*java_vm)->AttachCurrentThread(java_vm,&env,0)!=JNI_OK)return fallback;attached=1;}
    else if(status!=JNI_OK)return fallback;
    jstring name=(*env)->NewStringUTF(env,key);
    if(name)result=(*env)->CallStaticDoubleMethod(env,java_class,java_extender,name,(jdouble)fallback);
    if((*env)->ExceptionCheck(env)){(*env)->ExceptionClear(env);result=fallback;}
    if(name)(*env)->DeleteLocalRef(env,name);
    if(attached)(*java_vm)->DetachCurrentThread(java_vm);
    return result;
}
static int java_store(const char *key,int value,int migrate,void *unused)
{
    (void)unused;JNIEnv *env=0;int attached=0,result=-1;
    jint status=(*java_vm)->GetEnv(java_vm,(void **)&env,JNI_VERSION_1_6);
    if(status==JNI_EDETACHED){if((*java_vm)->AttachCurrentThread(java_vm,&env,0)!=JNI_OK)return -1;attached=1;}
    else if(status!=JNI_OK)return -1;
    jstring name=(*env)->NewStringUTF(env,key);
    if(name)result=(*env)->CallStaticIntMethod(env,java_class,java_commit,name,(jint)value,(jint)migrate);
    if((*env)->ExceptionCheck(env)){(*env)->ExceptionClear(env);result=-1;}
    if(name)(*env)->DeleteLocalRef(env,name);
    if(attached)(*java_vm)->DetachCurrentThread(java_vm);
    return result;
}
int s2_setting_java_bind(JNIEnv *env,jobject activity)
{
    if(java_class)return 1;
    jclass owner=(*env)->GetObjectClass(env,activity);
    jmethodID getter=owner?(*env)->GetMethodID(env,owner,"getClassLoader","()Ljava/lang/ClassLoader;"):0;
    jobject loader=getter?(*env)->CallObjectMethod(env,activity,getter):0;
    jclass loader_class=loader?(*env)->GetObjectClass(env,loader):0;
    jmethodID load=loader_class?(*env)->GetMethodID(env,loader_class,"loadClass","(Ljava/lang/String;)Ljava/lang/Class;"):0;
    jstring name=(*env)->NewStringUTF(env,"org.sims2.port.NativeSettings");
    jclass target=load&&name?(*env)->CallObjectMethod(env,loader,load,name):0;
    jmethodID commit=target?(*env)->GetStaticMethodID(env,target,"commit","(Ljava/lang/String;II)I"):0;
    jclass global=commit?(*env)->NewGlobalRef(env,target):0;
    if(global&&!(*env)->ExceptionCheck(env)&&(*env)->GetJavaVM(env,&java_vm)==JNI_OK){
        java_class=global;java_commit=commit;s2_setting_store_bind(java_store,0);
        java_profile=(*env)->GetStaticMethodID(env,target,"readProfile","(Ljava/lang/String;)[I");
        if((*env)->ExceptionCheck(env))(*env)->ExceptionClear(env);
        java_extender=(*env)->GetStaticMethodID(env,target,"extenderValue","(Ljava/lang/String;D)D");
        if((*env)->ExceptionCheck(env))(*env)->ExceptionClear(env);
    }else if(global)(*env)->DeleteGlobalRef(env,global);
    if((*env)->ExceptionCheck(env))(*env)->ExceptionClear(env);
    if(target)(*env)->DeleteLocalRef(env,target);if(name)(*env)->DeleteLocalRef(env,name);
    if(loader_class)(*env)->DeleteLocalRef(env,loader_class);if(loader)(*env)->DeleteLocalRef(env,loader);
    if(owner)(*env)->DeleteLocalRef(env,owner);
    return java_class!=0;
}
#else
double s2_setting_extender(const char *key,double fallback){(void)key;return fallback;}
#endif
