"""Exercise production Vulkan render-pass cache overflow with submission-delayed destruction."""
from pathlib import Path
from audio_probe import compile_probe
from build_android import NDK
from check_virtual_query import function

root=Path(__file__).resolve().parents[1]
source=(root/'android/render/s2r_vulkan.c').read_text(encoding='utf-8')
def typedef(name):
    start=source.index('typedef struct '+name+' {')
    return source[start:source.index('} '+name+';',start)+len('} '+name+';')]
prelude=r'''
#define VK_NO_PROTOTYPES
#include "vulkan_core.h"
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#define unusable(what) abort()
#include <string.h>
typedef struct {int unused;} vk_mem;
'''
state=r'''
static struct {
    VkDevice dev;
    struct {vk_rp_key key; VkRenderPass rp;} rps[64]; int rp_count;
    uint32_t serial,completed;
    vk_deferred *deferred; int deferred_count,deferred_cap;
} V;
static unsigned created,destroyed,live,peak;
static unsigned char alive[20000];
static VkResult vkCreateRenderPass(VkDevice d,const VkRenderPassCreateInfo *ci,const VkAllocationCallbacks *a,VkRenderPass *rp){
    (void)d;(void)a;
    assert(ci->sType==VK_STRUCTURE_TYPE_RENDER_PASS_CREATE_INFO && ci->attachmentCount==2 && ci->subpassCount==1 && ci->dependencyCount==2);
    *rp=(VkRenderPass)(uintptr_t)++created;alive[created]=1;++live;if(live>peak)peak=live;return VK_SUCCESS;
}
static void vkDestroyRenderPass(VkDevice d,VkRenderPass rp,const VkAllocationCallbacks *a){
    (void)d;(void)a;unsigned id=(unsigned)(uintptr_t)rp;assert(alive[id]);alive[id]=0;--live;++destroyed;
}
#define DESTROY(name,type) static void name(VkDevice d,type h,const VkAllocationCallbacks *a){(void)d;(void)h;(void)a;assert(0);}
DESTROY(vkDestroyImageView,VkImageView)
DESTROY(vkDestroyFramebuffer,VkFramebuffer)
DESTROY(vkDestroyImage,VkImage)
DESTROY(vkDestroyBuffer,VkBuffer)
DESTROY(vkDestroySampler,VkSampler)
static void mem_free_now(vk_mem *m){(void)m;}
static void check(VkResult r,const char *label){(void)label;assert(r==VK_SUCCESS);}
'''
checks=r'''
static VkRenderPass select(unsigned n){
    static const VkFormat formats[]={VK_FORMAT_R8G8B8A8_UNORM,VK_FORMAT_B8G8R8A8_UNORM,VK_FORMAT_R5G6B5_UNORM_PACK16,VK_FORMAT_R8_UNORM,VK_FORMAT_R8G8_UNORM,VK_FORMAT_R16G16B16A16_SFLOAT,VK_FORMAT_A2R10G10B10_UNORM_PACK32,VK_FORMAT_R32_SFLOAT};
    vk_rp_key k={0};k.cfmt=formats[n/9%8];k.dfmt=VK_FORMAT_D24_UNORM_S8_UINT;k.samples=1;
    k.cload=(uint8_t)(n%3);k.dload=(uint8_t)(n/3%3);
    k.cinit=VK_IMAGE_LAYOUT_COLOR_ATTACHMENT_OPTIMAL;k.cfinal=n/72?VK_IMAGE_LAYOUT_SHADER_READ_ONLY_OPTIMAL:VK_IMAGE_LAYOUT_COLOR_ATTACHMENT_OPTIMAL;
    k.dinit=k.dfinal=VK_IMAGE_LAYOUT_DEPTH_STENCIL_ATTACHMENT_OPTIMAL;
    return render_pass(&k);
}
int main(void){
    V.serial=1;
    for(unsigned n=0;n<64;++n)assert(select(n));
    assert(live==64 && V.rp_count==64);
    VkRenderPass old=select(0),fresh=select(64);
    assert(alive[(uintptr_t)old] && alive[(uintptr_t)fresh] && V.deferred_count==1);
    unsigned before=created;
    for(unsigned n=0;n<10000;++n)assert(select(64)==fresh);
    assert(created==before && live==65);
    deferred_run(0);assert(destroyed==0 && V.deferred_count==1);
    V.completed=1;deferred_run(0);assert(live==64 && destroyed==1);
    for(unsigned frame=0;frame<32;++frame){
        ++V.serial;
        for(unsigned n=0;n<128;++n)assert(select((frame*128+n)%144));
        V.completed=V.serial-1;deferred_run(0);assert(live<=192 && V.rp_count==64);
    }
    V.completed=V.serial;deferred_run(0);assert(live==64 && !V.deferred_count && peak<=320);
    for(unsigned n=0;n<64;++n)vkDestroyRenderPass(V.dev,V.rps[n].rp,NULL);
    assert(!live && created==destroyed);free(V.deferred);
    printf("PASS production Vulkan render-pass cache: saturated states remain cached; LRU selected handles survive; retirement waits for completed submission; %u allocations reclaimed, peak %u\n",created,peak);
    return 0;
}
'''
bodies='\n'.join(function(source,name) for name in ('static vk_deferred *defer_new(', 'static void deferred_run(', 'static VkRenderPass render_pass('))
format_helper=next(line for line in source.splitlines() if line.startswith('static int format_has_stencil('))
vk_include=NDK/'toolchains/llvm/prebuilt/windows-x86_64/sysroot/usr/include/vulkan'
headers={p.name:p.read_text(encoding='utf-8') for p in vk_include.glob('*.h')}
(root/'build/tests/vulkan-renderpass-cache/vk_video').mkdir(parents=True,exist_ok=True)
headers.update({'vk_video/'+p.name:p.read_text(encoding='utf-8') for p in (vk_include.parent/'vk_video').glob('*.h')})
compile_probe('vulkan-renderpass-cache',prelude+typedef('vk_rp_key')+typedef('vk_deferred')+state+format_helper+bodies+checks,headers)
