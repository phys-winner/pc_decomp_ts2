/* Isolated NativeActivity development surface; no Legacy/CS Java or profiles. */
#if defined(VOID_LIFESTORIES) && defined(VOID_ANDROID_APP)
#define _GNU_SOURCE
#include "host.h"
#include "game_alert.h"
#include "input.h"
#include "../render/s2r.h"
#include "stories_renderer.h"
#include "stories_features.h"
#include "stories_controls.h"
#include "stories_input.h"
#include "frame_stats.h"
#include "lifecycle_policy.h"
#include "lifestories_bootstrap.h"
#include <android_native_app_glue.h>
#include <android/asset_manager.h>
#include <android/native_window.h>
#include <android/keycodes.h>
#include <pthread.h>
#include <math.h>
int lifestories_input_extent(int *width,int *height);
#include <fcntl.h>
#include <sys/stat.h>
#include <unistd.h>
static pthread_mutex_t window_lock=PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t window_cond=PTHREAD_COND_INITIALIZER;
static int window_terminating;
/* Physical storage geometry survives a missing Android surface. */
static int window_width=1280,window_height=720;
static ANativeWindow *window;
static uint32_t window_serial;
static struct android_app *application;
static int started;
static int main_session;
/* Every call uses this thread's JNIEnv, including render/guest/looper exits. */
static void stories_callback(const char *method, int code)
{
    if(!main_session || !application || !application->activity) return;
    JavaVM *vm=application->activity->vm; JNIEnv *env=NULL; int attached=0;
    jint status=(*vm)->GetEnv(vm,(void **)&env,JNI_VERSION_1_6);
    if(status==JNI_EDETACHED) {
        if((*vm)->AttachCurrentThread(vm,&env,NULL)!=JNI_OK) return;
        attached=1;
    } else if(status!=JNI_OK) return;
    jobject activity=application->activity->clazz;
    jclass clazz=(*env)->GetObjectClass(env,activity);
    jmethodID id=clazz?(*env)->GetMethodID(env,clazz,method,(!strcmp(method,"storiesExited") || !strcmp(method,"storiesPictureReady"))?"(I)V":"()V"):NULL;
    if(id) {
        if((!strcmp(method,"storiesExited") || !strcmp(method,"storiesPictureReady"))) (*env)->CallVoidMethod(env,activity,id,(jint)code);
        else (*env)->CallVoidMethod(env,activity,id);
    }
    if((*env)->ExceptionCheck(env)) { (*env)->ExceptionDescribe(env); (*env)->ExceptionClear(env); }
    if(clazz) (*env)->DeleteLocalRef(env,clazz);
    if(attached) (*vm)->DetachCurrentThread(vm);
}
void s2_android_game_alert(const char *caption, const char *text, int fatal)
{
    if (main_session && application && application->activity)
        s2_game_alert_relay(application->activity->vm, application->activity->clazz, caption, text, fatal);
}

void void_android_game_exited(int code)
{
    static int notified;
    if(!__atomic_exchange_n(&notified,1,__ATOMIC_ACQ_REL)) stories_callback("storiesExited",code);
}
void s2_stories_renderer_failed(const char *reason, int lost, int recorded)
{
    if (main_session && application && application->activity)
        s2_stories_renderer_relay(application->activity->vm, application->activity->clazz, reason, lost, recorded);
}
int void_android_game_started(void) { return __atomic_load_n(&started,__ATOMIC_ACQUIRE); }
static uint64_t pause_state;
uint64_t void_audio_pause_state(void) { return __atomic_load_n(&pause_state,__ATOMIC_ACQUIRE); }
void void_android_frame_presented(void)
{
    s2_frame_stats_present();
    static int notified, previous = -1;
    int ready=s2_stories_picture_ready();
    if (ready != previous) {
        previous=ready;
        stories_callback("storiesPictureReady",ready);
    }
    if (ready && !notified) {
        notified=1;
        void_log("[stories-startup] complete first picture presented");
        stories_callback("storiesFirstFrame",0);
    }
}
extern const char *void_command_line;
int void_game_main(const char *game,const char *data,const char *images,int selftest);
void void_process_exit(uint32_t code,int detach);
/* Both renderers compare this snapshot with the acquired window's serial.
 * A weak NULL/serial-zero fallback makes every present recreate its surface. */
void *void_android_window_current(uint32_t *serial,int wait)
{
    pthread_mutex_lock(&window_lock);
    while(wait && !window && !window_terminating)
        pthread_cond_wait(&window_cond,&window_lock);
    ANativeWindow *current=window;
    if(current) ANativeWindow_acquire(current);
    *serial=window_serial;
    pthread_mutex_unlock(&window_lock);
    return current;
}
void *void_android_window_acquire(uint32_t *serial)
{
    return void_android_window_current(serial,0);
}
void lifestories_native_size(int *w,int *h)
{
    pthread_mutex_lock(&window_lock);
    if(window) {
        int width=ANativeWindow_getWidth(window),height=ANativeWindow_getHeight(window);
        if(width>0 && height>0) { window_width=width; window_height=height; }
    }
    *w=window_width; *h=window_height;
    pthread_mutex_unlock(&window_lock);
}
static void *game_thread(void *unused)
{
    (void)unused;
    struct lifestories_paths session;
    int mode=lifestories_bootstrap_paths(&session);
    if(mode<0) { void_android_game_exited(64); void_fatal("LS invalid launcher bootstrap paths"); }
    if(mode) {
        static char command[512];
        snprintf(command,sizeof command,"\"%s\" -w",s2_game_image_path()); void_command_line=command;
        int code=void_game_main(session.data,session.profile,session.images,0);
        void_process_exit((uint32_t)code,0); return NULL;
    }
    char images[1200],path[1280];
    snprintf(images,sizeof images,"%s/images",application->activity->internalDataPath);
    mkdir(images,0700);
    const char *names[] = {"SimsLS.exe", "ijl15.dll"};
    for (unsigned index=0; index<2; ++index) {
        snprintf(path,sizeof path,"%s/%s",images,names[index]);
        AAsset *asset=AAssetManager_open(application->activity->assetManager,names[index],AASSET_MODE_STREAMING);
        if(!asset) void_fatal("LS APK missing asset %s",names[index]);
        int fd=open(path,O_CREAT|O_TRUNC|O_WRONLY,0600);
        if(fd<0) void_fatal("LS cannot create private image");
        char buffer[65536]; int n;
        while((n=AAsset_read(asset,buffer,sizeof buffer))>0) {
            int at=0;
            while(at<n) { ssize_t wrote=write(fd,buffer+at,n-at); if(wrote<=0) void_fatal("LS image extraction failed"); at+=(int)wrote; }
        }
        close(fd); AAsset_close(asset);
        if(n<0) void_fatal("LS asset read failed");
    }
    setenv("PORT_DISTRIBUTION","lifestories",1);
    static char command[512]; snprintf(command,sizeof command,"\"%s\" -w",s2_game_image_path()); void_command_line=command;
    int code=void_game_main("/sdcard/Sims2/lifestories","/sdcard/Sims2/lifestories-userdata-qa-firstboot",images,0);
    void_process_exit((uint32_t)code,0); return NULL;
}
static void on_command(struct android_app *app,int32_t command)
{
    if(command==APP_CMD_PAUSE || command==APP_CMD_RESUME) {
        int paused=command==APP_CMD_PAUSE;
        if(paused)s2_controls_cancel();
        uint64_t state=void_audio_pause_state();
        __atomic_store_n(&pause_state,((state&~UINT64_C(1))+2u)|(paused?1u:0u),__ATOMIC_RELEASE);
        void_clock_pause(paused); void_audio_wake();
        if(paused){s2_lifecycle_pause_flush();void_registry_flush();}
        else d3d_rt_window_changed();
    }
    if(command==APP_CMD_INIT_WINDOW || command==APP_CMD_TERM_WINDOW) {
        pthread_mutex_lock(&window_lock);
        if(window) ANativeWindow_release(window);
        window=command==APP_CMD_INIT_WINDOW?app->window:NULL;
        if(window) {
            ANativeWindow_acquire(window);
            int width=ANativeWindow_getWidth(window),height=ANativeWindow_getHeight(window);
            if(width>0 && height>0) { window_width=width; window_height=height; }
        }
        ++window_serial;
        pthread_cond_broadcast(&window_cond);
        pthread_mutex_unlock(&window_lock);
        if(window) d3d_rt_window_changed();
        if(window && !__atomic_exchange_n(&started,1,__ATOMIC_ACQ_REL)) {
            /* Match the shared Android engine's native guest-thread stack. */
            pthread_t t; pthread_attr_t attributes;
            int error=pthread_attr_init(&attributes);
            if(error) void_fatal("LS game-thread attributes failed: %d",error);
            error=pthread_attr_setstacksize(&attributes,64u<<20);
            if(!error) error=pthread_create(&t,&attributes,game_thread,NULL);
            pthread_attr_destroy(&attributes);
            if(error) void_fatal("LS game-thread creation failed: %d",error);
            pthread_detach(t);
        }
    }
    if(command==APP_CMD_LOW_MEMORY)s2_controls_low_memory();
    if(command==APP_CMD_DESTROY) {
        pthread_mutex_lock(&window_lock);
        window_terminating=1;
        pthread_cond_broadcast(&window_cond);
        pthread_mutex_unlock(&window_lock);
        void_process_exit(0,0);
    }
}
static int32_t on_input(struct android_app *app,AInputEvent *event)
{
    if(!void_files_neighborhood_active(1))return 1;
    (void)app;
    if(AInputEvent_getType(event)==AINPUT_EVENT_TYPE_KEY) {
        /* A NativeActivity offers each key here first. The game's own Java layer (Back, gamepad, keyboard) gets it. */
        if(main_session) return 0;
        int key=AKeyEvent_getKeyCode(event), vk=0;
        int action=AKeyEvent_getAction(event);
        if(action!=AKEY_EVENT_ACTION_DOWN && action!=AKEY_EVENT_ACTION_UP) return 0;
        if(key>=AKEYCODE_A && key<=AKEYCODE_Z) vk='A'+key-AKEYCODE_A;
        else if(key>=AKEYCODE_0 && key<=AKEYCODE_9) vk='0'+key-AKEYCODE_0;
        else switch(key) {
            case AKEYCODE_BACK: case AKEYCODE_ESCAPE: vk=0x1B; break;
            case AKEYCODE_SPACE: vk=0x20; break;
            case AKEYCODE_ENTER: vk=0x0D; break;
            case AKEYCODE_TAB: vk=0x09; break;
            case AKEYCODE_DEL: vk=0x08; break;
            case AKEYCODE_DPAD_LEFT: vk=0x25; break;
            case AKEYCODE_DPAD_UP: vk=0x26; break;
            case AKEYCODE_DPAD_RIGHT: vk=0x27; break;
            case AKEYCODE_DPAD_DOWN: vk=0x28; break;
            case AKEYCODE_SHIFT_LEFT: vk=0xA0; break;
            case AKEYCODE_SHIFT_RIGHT: vk=0xA1; break;
            case AKEYCODE_CTRL_LEFT: vk=0xA2; break;
            case AKEYCODE_CTRL_RIGHT: vk=0xA3; break;
        }
        if(!vk) return 0;
        int down=action==AKEY_EVENT_ACTION_DOWN;
        void_input_key((uint32_t)vk,down);
        void_log("[lifestories] key vk=%02X down=%d",vk,down);
        return 1;
    }
    if(AInputEvent_getType(event)==AINPUT_EVENT_TYPE_MOTION) {
        int w,h,gw,gh; lifestories_native_size(&w,&h);
        if(!lifestories_input_extent(&gw,&gh)) void_input_screen_size(&gw,&gh);
        if(w<=0 || h<=0 || gw<=0 || gh<=0) return 0;
        /* Fit the original UI's actual backbuffer, which can differ from the
         * bootstrap Win32 desktop (800x600 versus 1280x720 on first boot).
         * Relative packets also feed the original DirectInput mouse; a warp
         * alone only updates Win32 cursor/messages and leaves DI motion zero. */
        float scale=fminf((float)w/gw,(float)h/gh);
        float dx=(w-gw*scale)*0.5f, dy=(h-gh*scale)*0.5f;
        int x=(int)lroundf((AMotionEvent_getX(event,0)-dx)/scale);
        int y=(int)lroundf((AMotionEvent_getY(event,0)-dy)/scale);
        /* A touch in the letterbox or at the screen edge maps outside the game rect (x=-17 was seen). The guest gets only
         * positions inside it, and the DirectInput step then equals the step of the Win32 cursor. */
        int sw,sh; void_input_screen_size(&sw,&sh); /* the cursor lives in this rect; the backbuffer extent can be larger */
        s2_stories_clamp_pointer(&x,&y,sw>0&&sw<gw?sw:gw,sh>0&&sh<gh?sh:gh);
        uint32_t cx,cy; void_input_cursor(&cx,&cy);
        void_input_mouse_move(x-(int)cx,y-(int)cy);
        int action=AMotionEvent_getAction(event)&AMOTION_EVENT_ACTION_MASK;
        if(action==AMOTION_EVENT_ACTION_DOWN || action==AMOTION_EVENT_ACTION_UP)
            void_log("[lifestories] pointer action=%d view=%gx%g input=%dx%d size=%dx%d window=%dx%d",
                action,(double)AMotionEvent_getX(event,0),(double)AMotionEvent_getY(event,0),x,y,gw,gh,w,h);
        if(action==AMOTION_EVENT_ACTION_DOWN) void_input_mouse_button(0,1);
        if(action==AMOTION_EVENT_ACTION_UP || action==AMOTION_EVENT_ACTION_CANCEL) void_input_mouse_button(0,0);
        return 1;
    }
    return 0;
}
void android_main(struct android_app *app)
{
    application=app;
    main_session=getenv("PORT_STORIES_BOOTSTRAP")!=NULL;
    if (!s2r_configure_startup(getenv("PORT_RENDERER"), getenv("PORT_NATIVE_LIBRARY_DIR"), getenv("PORT_CACHE_DIR")))
        void_fatal("Stories renderer startup configuration is invalid");
    if(main_session && !s2_controls_register(app->activity->vm,app->activity->clazz))
        void_fatal("Stories input JNI registration failed");
    app->onAppCmd=on_command; app->onInputEvent=on_input;
    while(!app->destroyRequested) {
        int events; struct android_poll_source *source=NULL;
        int ident=ALooper_pollOnce(-1,NULL,&events,(void**)&source);
        if(ident>=0 && source) source->process(app,source);
    }
}
#endif
