"""Exercise production Vulkan sampler cache saturation and submission-delayed retirement."""
from pathlib import Path
from audio_probe import compile_probe
from build_android import NDK
from check_virtual_query import function

root = Path(__file__).resolve().parents[1]
source = (root / 'android/render/s2r_vulkan.c').read_text(encoding='utf-8')
assert 'X(vkDestroySampler)' in source, 'sampler retirement must use the active Vulkan driver dispatch'
start = source.index('typedef struct vk_deferred {')
type_body = source[start:source.index('} vk_deferred;', start) + len('} vk_deferred;')]
prelude = r'''
#define VK_NO_PROTOTYPES
#include <vulkan/vulkan_core.h>
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#define unusable(what) abort()
#include <string.h>
#define LOGVK(...) ((void)0)
typedef struct { int unused; } vk_mem;
'''
state = r'''
static struct {
    VkDevice dev; VkPhysicalDeviceProperties props;
    int has_aniso; float max_aniso;
    struct {uint64_t key; VkSampler s;} samplers[256]; int sampler_count;
    uint32_t serial,completed;
    vk_deferred *deferred; int deferred_count,deferred_cap;
} V;
static unsigned created,destroyed,live,peak;
static unsigned char alive[20000];
static VkResult vkCreateSampler(VkDevice dev,const VkSamplerCreateInfo *ci,const VkAllocationCallbacks *a,VkSampler *s){
    (void)dev;(void)a;
    assert(ci->sType==VK_STRUCTURE_TYPE_SAMPLER_CREATE_INFO);
    assert(ci->mipLodBias>-16 && ci->mipLodBias<16);
    assert(ci->mipLodBias<=V.props.limits.maxSamplerLodBias);
    *s=(VkSampler)(uintptr_t)++created;alive[created]=1;++live;if(live>peak)peak=live;
    return VK_SUCCESS;
}
static void vkDestroySampler(VkDevice dev,VkSampler s,const VkAllocationCallbacks *a){
    (void)dev;(void)a;unsigned id=(unsigned)(uintptr_t)s;assert(alive[id]);alive[id]=0;--live;++destroyed;
}
#define DESTROY(name,type) static void name(VkDevice d,type h,const VkAllocationCallbacks *a){(void)d;(void)h;(void)a;assert(0);}
DESTROY(vkDestroyImageView,VkImageView)
DESTROY(vkDestroyFramebuffer,VkFramebuffer)
DESTROY(vkDestroyImage,VkImage)
DESTROY(vkDestroyBuffer,VkBuffer)
DESTROY(vkDestroyRenderPass,VkRenderPass)
static void mem_free_now(vk_mem *m){(void)m;}
static void check(VkResult r,const char *label){(void)label;assert(r==VK_SUCCESS);}
'''
checks = r'''
static VkSampler select(unsigned n){
    uint32_t ss[16]={0};ss[1]=ss[2]=ss[3]=1;ss[5]=ss[6]=2;ss[7]=2;
    float bias=(float)(n%1024)/64.f;memcpy(&ss[8],&bias,4);
    return sampler_for(ss,8,0,n/1024);
}
int main(void){
    V.props.limits.maxSamplerLodBias=16.f;
    V.serial=1;
    for(unsigned n=0;n<256;++n)assert(select(n));
    assert(live==256 && V.sampler_count==256);
    // Selected samplers survive the rest of the same draw, even across a miss.
    VkSampler selected[20];for(unsigned n=0;n<19;++n)selected[n]=select(n);
    selected[19]=select(256);for(unsigned n=0;n<20;++n)assert(alive[(uintptr_t)selected[n]]);
    unsigned before=created;
    for(unsigned n=0;n<10000;++n)assert(select(256)==selected[19]);
    assert(created==before && live==257 && V.deferred_count==1);
    deferred_run(0);assert(destroyed==0 && V.deferred_count==1);
    V.completed=1;deferred_run(0);assert(live==256 && destroyed==1);
    // Thousands of different states across submitted frames remain bounded.
    for(unsigned frame=0;frame<20;++frame){
        ++V.serial;
        for(unsigned n=0;n<512;++n)assert(select((frame*512+n)%4096));
        V.completed=V.serial-1;deferred_run(0);
        assert(live<=768 && V.sampler_count==256);
    }
    V.completed=V.serial;deferred_run(0);assert(live==256 && !V.deferred_count && peak<=1280);
    // A low device limit must clamp before both key generation and creation.
    V.props.limits.maxSamplerLodBias=2.f;
    ++V.serial;
    VkSampler clamped=select(128);
    assert(select(129)==clamped && select(1023)==clamped && select(127)!=clamped);
    V.completed=V.serial;deferred_run(0);
    for(unsigned n=0;n<256;++n)vkDestroySampler(V.dev,V.samplers[n].s,NULL);
    assert(!live && created==destroyed);free(V.deferred);
    printf("PASS production Vulkan sampler cache: overflow hits cached, LRU draw selection safe, retirement waits for completed submission; %u allocations fully reclaimed, peak %u\n",created,peak);
    return 0;
}
'''
bodies='\n'.join(function(source,name) for name in ('static vk_deferred *defer_new(', 'static void deferred_run(', 'static VkSampler sampler_for('))
vk_include=NDK/'toolchains/llvm/prebuilt/windows-x86_64/sysroot/usr/include/vulkan'
prelude=prelude.replace('<vulkan/vulkan_core.h>', '"vulkan_core.h"')
headers={p.name:p.read_text(encoding='utf-8') for p in vk_include.glob('*.h')}
(root/'build/tests/vulkan-sampler-cache/vk_video').mkdir(parents=True,exist_ok=True)
headers.update({'vk_video/'+p.name:p.read_text(encoding='utf-8') for p in (vk_include.parent/'vk_video').glob('*.h')})
compile_probe('vulkan-sampler-cache', prelude+type_body+state+bodies+checks, headers)
