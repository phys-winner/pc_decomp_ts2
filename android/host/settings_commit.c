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
    "rotateCameraSims1Mode","clickableLotImposters","quickTips"};
static int boolean_taste(const char *key)
{ for(unsigned i=0;i<sizeof boolean_tastes/sizeof *boolean_tastes;++i)if(!strcmp(key,boolean_tastes[i]))return 1;return audio_group(key); }
void s2_setting_observe(void (*callback)(const char *,uint32_t)){observer=callback;}
void s2_setting_command_begin(void){++command_depth;}
void s2_setting_command_end(void){if(command_depth)--command_depth;}
void s2_setting_store_bind(s2_setting_store callback,void *context)
{ store=callback;store_context=context; }
void s2_setting_internal_begin(void){++internal_depth;}
void s2_setting_internal_end(void){if(internal_depth)--internal_depth;}
static int valid(const char *key,int value)
{
    if(!key)return 0;
    if(!strcmp(key,"s2FrameRateLimit"))return !value||(value>=5&&value<=240);
    if(!strcmp(key,"s2RenderScale"))return value>=25&&value<=200;
    if(!strcmp(key,"s2RenderMSAA"))return !value||value==2||value==4;
    if(!strcmp(key,"s2UIScale"))return value>=100&&value<=300;
    if(!strcmp(key,"s2MinimalGraphics"))return value==0||value==1;
    if(!strcmp(key,"verboseLogging")||!strcmp(key,"singleCore"))return value==0||value==1;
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
{ return boolean_taste(key)||audio_gain(key)||!strcmp(key,"neighborhoodPropFadeDistance"); }
static int mirror_commit(const char *key,int value)
{
    if(!profile_xml[0]||!store_owned(key))return 1;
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
int s2_setting_commit(const char *key,int value,int migrate)
{
    if(internal_depth||!valid(key,value)||!store)return -1;
    int saved=store(key,value,!!migrate,store_context);
    if(!valid(key,saved))return -1;
    s2_policy_committed(key,saved);
    return saved;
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
    if(!store_owned(key)||unshared_edge(key))return;
    int held=s2_setting_read(key,-1);if(held<0||held==value)return;
    if(s2_setting_commit(key,value,0)!=value){void_log("[settings] restored default %s=%d not saved in the shared store; %d stays requested",key,value,held);return;}
    if(!mirror_commit(key,value))void_log("[settings] %s=%d kept in the shared store; profile XML not updated",key,value);
    if(observer)observer(key,(uint32_t)value);
}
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
    if(boolean_taste(key)||audio_gain(key)||!strcmp(key,"neighborhoodPropFadeDistance"))return s2_setting_read(key,-1);
    return -1;
}
static int overridden(const char *key)
{
    const char *name=!strcmp(key,"s2FrameRateLimit")?"S2_FPS_LIMIT":
        !strcmp(key,"s2RenderScale")?"S2_RENDER_SCALE":!strcmp(key,"s2UIScale")?"S2_UI_SCALE":0;
    return name&&getenv(name)&&*getenv(name);
}
void s2_setting_property(void (*original)(void),int sso,uint32_t uint32_type)
{
    void_regs entry;void_regs_save(&entry);
    const setting_binding *b=setting_current();
    uint32_t name=0,any=0,value=0,bits=0,sound=0;char key[40]={0};int trusted=0,restored=0,old=-1,is_boolean=0;
    if(!internal_depth&&void_vm_readable(g_esp,12)){
        name=MEM32(g_esp+4);any=MEM32(g_esp+8);
        if(b&&void_vm_readable(name,sso?24:12)&&void_vm_readable(any,8)&&
           (MEM32(any)==uint32_type||MEM32(any)==b->boolean_type)){
            is_boolean=MEM32(any)==b->boolean_type;
            uint32_t chars=MEM32(name),length;
            if(sso){length=MEM32(name+16);if(MEM32(name+20)<=15)chars=name;}
            else length=MEM32(name+4)>=chars?MEM32(name+4)-chars:UINT32_MAX;
            if(length<sizeof key&&length>=3&&void_vm_readable(chars,length)){
                memcpy(key,GPTR(chars),length);bits=MEM32(any+4);value=is_boolean?bits&255:bits;
                restored=!command_depth&&restore_entry(g_cur_func,g_esp);
                /* That handler spells SimInBackground; the set ignores case, the store and the XML do not. */
                if(restored&&!strcmp(key,"SimInBackground"))key[0]='s';
                if(is_boolean!=boolean_taste(key)){key[0]=0;}
                trusted=(audio_gain(key)||audio_group(key))?audio_user_entry(g_cur_func,g_esp,key):s2_setting_user_entry(g_cur_func,g_esp);
                if(trusted&&audio_group(key)){
                    sound=audio_manager(key);if(!sound){trusted=0;void_log("[settings] audio group commit disabled: original retained SND interface not proved live");}
                }
                if(key[0])write_probe(key,value,trusted||restored,g_cur_func,g_esp);
                if(key[0]&&(trusted||command_depth))old=requested(key);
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
    original();
    if(restored){if(key[0]&&(g_eax&255))restore_commit(key,(int)value);return;}
    if(!key[0]||old<0)return;
    if(!(g_eax&255)){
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
        if(!mirror_commit(key,(int)value))void_log("[settings] %s=%u kept in the shared store; profile XML not updated",key,value);
        if(observer)observer(key,value);return;
    }
    /* The original notifying wrapper publishes this restored value to its bindings.
     * The caller's const Any and post-call guest registers remain intact. */
    old=s2_setting_read(key,old);
    void_regs result;void_regs_save(&result);MEM32(any+4)=is_boolean?(bits&~255u)|(uint32_t)old:(uint32_t)old;
    void_regs_load(&entry);++internal_depth;
    /* Hook entered from the wrapper: its return slot holds the engine's dummy return (never notify+17). */
    if(b&&g_cur_func==b->notify&&void_vm_readable(g_esp,4)&&MEM32(g_esp)==RECOMP_RETADDR&&void_dispatch_find(b->notify)){
        /* Inside the raw setter, returning failure suppresses the OUTER notify.
         * Explicitly notify the restored value so an already-moved slider resets. */
        uint32_t args[]={name,any};void_call_guest_this(b->notify,g_ecx,2,args);
    }else original();
    --internal_depth;audio_restore(key,old,sound);MEM32(any+4)=bits;void_regs_load(&result);g_eax&=~255u;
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
        "edgeScrolling","displayCustomObjectInfo","simInBackground","rotateCameraSims1Mode","clickableLotImposters","quickTips","neighborhoodPropFadeDistance",
        "MusicVolume","VOXVolume","AmbienceVolume","FXVolume","SoundMasterGroupVoxEnabled","SoundMasterGroupFXEnabled","SoundMasterGroupMusicEnabled","SoundMasterGroupAmbienceEnabled"};
    for(unsigned i=0;i<sizeof keys/sizeof *keys;++i){
        if(vox_native&&vox_saved&&!strcmp(keys[i],"VOXVolume"))continue;
        int value;int present=boolean_taste(keys[i])?s2_xml_bool(text,keys[i],&value):s2_xml_uint(text,keys[i],&value);
        if(!present&&!strcmp(keys[i],"VOXVolume"))present=s2_xml_uint(text,"VoxVolume",&value);
        if(present&&unshared_edge(keys[i])){edge_on=value==1;continue;}
        if(present&&valid(keys[i],value))s2_setting_commit(keys[i],value,1);
    }
    free(text);
    s2_xml_change changes[sizeof keys/sizeof *keys];char values[sizeof keys/sizeof *keys][16];unsigned count=0;
    for(unsigned i=0;i<sizeof keys/sizeof *keys;++i){
        int value=s2_setting_read(keys[i],-1);if(value<0&&edge_on&&unshared_edge(keys[i]))value=0;
        if(value<0)continue;
        const char *name=keys[i];
        if(!strcmp(name,"VOXVolume")){
            if(vox_native&&vox_saved)continue;
            if(vox_saved)name="VoxVolume";
        }
        int boolean=boolean_taste(keys[i]);
        if(boolean)snprintf(values[count],sizeof values[count],"%s",value?"true":"false");
        else snprintf(values[count],sizeof values[count],"%d",value);
        changes[count]=(s2_xml_change){name,boolean?"AnyBoolean":"AnyUint32",boolean?"0xcba908e1":"0xeb61e4f7",values[count]};++count;
    }
    if(count&&!s2_xml_update(path,changes,count))void_log("[settings] canonical startup mirror unavailable; shared requests retained");
}
#ifdef __ANDROID__
static JavaVM *java_vm;
static jclass java_class;
static jmethodID java_commit;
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
    }else if(global)(*env)->DeleteGlobalRef(env,global);
    if((*env)->ExceptionCheck(env))(*env)->ExceptionClear(env);
    if(target)(*env)->DeleteLocalRef(env,target);if(name)(*env)->DeleteLocalRef(env,name);
    if(loader_class)(*env)->DeleteLocalRef(env,loader_class);if(loader)(*env)->DeleteLocalRef(env,loader);
    if(owner)(*env)->DeleteLocalRef(env,owner);
    return java_class!=0;
}
#endif
