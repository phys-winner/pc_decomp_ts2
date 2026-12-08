"""Exercise the exact descriptor-signature handle pair with 32-bit uintptr_t and both Vulkan handle ABIs."""
from pathlib import Path
import re
from audio_probe import compile_probe
from build_android import NDK
root=Path(__file__).resolve().parents[1]
source=(root/'android/render/s2r_vulkan.c').read_text(encoding='utf-8')
pair=re.search(r'uint64_t pair\[2\] = \{[^;]+;',source).group()
vk_include=NDK/'toolchains/llvm/prebuilt/windows-x86_64/sysroot/usr/include/vulkan'
headers={p.name:p.read_text(encoding='utf-8') for p in vk_include.glob('*.h')}
headers.update({'vk_video/'+p.name:p.read_text(encoding='utf-8') for p in (vk_include.parent/'vk_video').glob('*.h')})
harness=r'''
#define VK_NO_PROTOTYPES
#define VK_USE_64_BIT_PTR_DEFINES HANDLE_POINTERS
#include "vulkan_core.h"
#include <assert.h>
#include <stdio.h>
/* Model ARMv7's uintptr_t after parsing the real API types. */
#define uintptr_t uint32_t
static void actual_pair(uint64_t image,uint64_t sampler,uint64_t out[2]){
    typedef struct {VkImageView view;} probe_texture;
    probe_texture texture={(VkImageView)image},*views[24];VkSampler samplers[24];unsigned b=4;
    views[b]=&texture;samplers[b]=(VkSampler)sampler;
    PAIR
    out[0]=pair[0];out[1]=pair[1];
}
int main(void){
    const uint64_t handles[]={0,1,UINT64_C(0x0000000112345678),UINT64_C(0xFEDCBA9812345678),UINT64_C(0x12345678FFFFFFFF),UINT64_MAX};
    for(unsigned a=0;a<6;++a)for(unsigned b=0;b<6;++b){
        uint64_t out[2];actual_pair(handles[a],handles[b],out);assert(out[0]==handles[a] && out[1]==handles[b]);
    }
    puts("PASS actual Vulkan descriptor-signature pair: all handle bits retained with 32-bit uintptr_t, including equal low words");
    return 0;
}
'''.replace('PAIR',pair)
for pointers in (0,1):
 name='vulkan-descriptor-handles-'+str(pointers)
 (root/'build/tests'/name/'vk_video').mkdir(parents=True,exist_ok=True)
 compile_probe(name,harness.replace('HANDLE_POINTERS',str(pointers)),headers)
