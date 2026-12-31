/* Executes production ARM32 branches on the build host; only OS services
 * and log/error services are mocked. Include libc before selecting ARM32. */
#include <assert.h>
#include <errno.h>
#include <math.h>
#include <setjmp.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "sims2_edition.h"
#undef assert
#define assert(condition) do { if (!(condition)) { \
    fprintf(stderr,"check failed at line %d: %s\n",__LINE__,#condition); abort(); \
} } while (0)
#define __arm__ 1
#include "recomp_types.h"

uint32_t s2_arm32_image_delta;
#define VOID_HAS_CASTAWAY 1
#define GUEST_PAGE 0x1000u
#define GUEST_GRANULARITY 0x10000u
#define GUEST_THUNK_BASE 0x7FF00000u
#define GUEST_THUNK_LIMIT 0x7FFD0000u
#define ERROR_INVALID_PARAMETER_ 87u
#define ERROR_INVALID_ADDRESS_ 487u
#define ERROR_NOT_ENOUGH_MEMORY_ 8u
#define ERROR_ACCESS_DENIED_ 5u
#define PROT_NONE 0
#define PROT_READ 1
#define PROT_WRITE 2
#define MAP_PRIVATE 2
#define MAP_SHARED 1
#define MAP_ANONYMOUS 32
#define MAP_NORESERVE 16384
#define MAP_FIXED 16
#define MAP_FAILED ((void *)-1)
#define MADV_DONTNEED 4
#define PTHREAD_MUTEX_INITIALIZER 0
#define _SC_PAGESIZE 1
typedef int pthread_mutex_t;
static const char *map_lines[16];
static unsigned map_index, map_calls, unmap_calls, protect_calls, fail_file_map;
static uint32_t rejected_address, error, words[32];
static uintptr_t protected_host, unmapped_host;
static size_t protected_bytes;
static int protected_mode;
static FILE *test_fopen(const char *path, const char *mode) {
    (void)mode; assert(!strcmp(path,"/proc/self/maps")); map_index=0; return (FILE *)map_lines;
}
static char *test_fgets(char *line, int bytes, FILE *file) {
    (void)file; if(!map_lines[map_index])return NULL;
    snprintf(line,(size_t)bytes,"%s",map_lines[map_index++]); return line;
}
static int test_fclose(FILE *file) { (void)file;return 0; }
static void test_rewind(FILE *file) { (void)file;map_index=0; }
#define fopen test_fopen
#define fgets test_fgets
#define fclose test_fclose
#define rewind test_rewind
static void *mmap(void *p,size_t n,int prot,int flags,int fd,long long off) {
    (void)n;(void)prot;(void)fd;(void)off;++map_calls;
    if(fd==7 && (flags&MAP_FIXED)) {
        if(fail_file_map) { fail_file_map=0;return MAP_FAILED; }
        return p; /* A file replaces only its own successful VM reservation. */
    }
    assert(!(flags&MAP_FIXED)); /* No destructive Android anonymous map replacement. */
    return (uintptr_t)p==rejected_address ? MAP_FAILED : p;
}
static int munmap(void *p,size_t n) { unmapped_host=(uintptr_t)p;(void)n;++unmap_calls;return 0; }
static int mprotect(void *p,size_t n,int mode) {
    ++protect_calls;protected_host=(uintptr_t)p;protected_bytes=n;protected_mode=mode;return 0;
}
static int madvise(void *p,size_t n,int mode) { (void)p;(void)n;(void)mode;return 0; }
static int prctl(int op,...) { (void)op;return 0; }
static long sysconf(int op) { (void)op;return 4096; }
static void pthread_mutex_lock(pthread_mutex_t *p) { (void)p; }
static void pthread_mutex_unlock(pthread_mutex_t *p) { (void)p; }
static void void_log(const char *fmt,...) { (void)fmt; }
static void void_set_last_error(uint32_t value) { error=value; }
static void ht_init(void) {}
#include "arm32_image_window.h"
/* Query output is a host fixture buffer; image mappings keep real ADDR. */
#undef GPTR
#define GPTR(a) ((uint32_t)(a)==0x07000000u ? (void *)words : (void *)ADDR(a))
#undef MEM32
#define MEM32(a) (*(uint32_t *)((uint32_t)(a)>=0x07000000u && (uint32_t)(a)<0x07000080u ? \
                  (void *)((uint8_t *)words+(uint32_t)(a)-0x07000000u) : (void *)ADDR(a)))
#include "vm.inc"

static void mapped_views(void) {
    for(unsigned page=4096;page<=16384;page*=4) {
        host_page=page;
        for(unsigned access=0;access<3;++access) {
            uint32_t view=void_vm_map_file(7,0,0x18000,access!=2,access!=1);
            assert(view && view!=S2_ARM32_IMAGE_BASE && !s2_arm32_image_alias(view,0x18000));
            assert(alloc_file_backed[view>>16]);
            uint32_t old;
            assert(void_vm_protect(view+4096,4096,0x104,&old));
            unsigned maps=map_calls,unmaps=unmap_calls,protects=protect_calls;
            uint64_t generation=void_vm_generation();
            for(unsigned op=0;op<6;++op) {
                uint32_t address=view+(op==1?4096:op==4?0x10000:0);
                uint32_t size=(op==2 || op==3)?0:op==5?0x18000:4096;
                error=0;
                assert(!void_vm_free(address,size,op==3?0x8000:0x4000) && error==87);
                assert(map_calls==maps && unmap_calls==unmaps && protect_calls==protects);
                assert(void_vm_generation()==generation);
                assert(page_state[view>>12]==ST_COMMIT && page_state[(view+0x10000)>>12]==ST_COMMIT);
                assert(page_protect[(view>>12)+1]==0x104);
            }
            assert(void_vm_unmap_file(view));
            assert(unmapped_host==ADDR(view) && !alloc_file_backed[view>>16]);
            assert(!void_vm_readable(view,1));
        }
        fail_file_map=1;
        assert(!void_vm_map_file(7,0,0x18000,1,1));
        uint32_t view=void_vm_map_file(7,0,0x18000,1,0);
        assert(view && alloc_file_backed[view>>16]);
        assert(void_vm_unmap_file(view));
        uint32_t anonymous=void_vm_alloc(0,4096,0x3000,4);
        assert(anonymous && !alloc_file_backed[anonymous>>16]);
        assert(void_vm_unmap_file(anonymous)); /* direct-read/ZIP materialized views */
    }
    host_page=4096;
    puts("PASS: ARM32 mapped views on 4/16 KiB hosts: Windows free errors, guard/tail metadata, no host mutation, unmap, failed map retry, anonymous cleanup");
}

int main(void) {
    const uint32_t base=S2_ARM32_IMAGE_BASE,size=S2_ARM32_IMAGE_SIZE;
    uint32_t addresses[]={base-1,base,base+size-1,base+size,0,0x400000,0x60000000,0xffffffffu};
    for(unsigned w=0;w<2;++w) {
        uint32_t host=w ? 0x08000000u : 0x50000000u;
        s2_arm32_image_delta=host-base;
        for(unsigned i=0;i<sizeof addresses/sizeof addresses[0];++i) {
            uint32_t a=addresses[i];uintptr_t p=ADDR(a);
            assert(p==(a-base<size ? host+(a-base) : a));
            assert(GVA((void *)p)==a);
        }
        uint32_t a=base;assert(ADDR(a++)==host && a==base+1);
        uintptr_t p=host;assert(GVA((void *)p++)==base && p==host+1);
        assert((uintptr_t)&MEM8(base)==host);
        assert((uintptr_t)&MEM16(base+1)==host+1);
        assert((uintptr_t)&MEM64(base+3)==host+3);
        assert((uintptr_t)&MEMF(base+5)==host+5);
        assert((uintptr_t)&MEMD(base+7)==host+7);
        assert(s2_arm32_image_alias(host,1));
        assert(s2_arm32_image_alias(host+size-1,1));
        assert(s2_arm32_image_alias(host+size,1)); /* last partial granule */
        assert(!s2_arm32_image_alias(host-1,1));
        assert(!s2_arm32_image_alias(host+0x1210000u,1));
    }
    map_lines[0]="08000000-09000000 r--p 00000000 00:00 0 host\n";
    map_lines[1]="50000000-5120f000 ---p 00000000 00:00 0 [anon:sims2-image-window]\n";
    map_lines[2]="9ffe7000-a00ee000 rw-p 00000000 00:00 0 [anon:stack_and_tls]\n";
    map_lines[3]="a0906000-a2906000 r--p 00000000 00:00 0 /memfd:jit-cache\n";
    assert(s2_arm32_window_reserve()==0x50000000u && map_calls==0);
    assert(void_guest_reserve());
    assert(s2_arm32_image_host()==0x50000000u);
    assert(granule_used[0xA000]==0 && granule_mapped[0xA000]);
    assert(granule_used[0xA121]==HOST_OWNED);
    for(uint32_t a=0x50000000u;a<0x51210000u;a+=0x10000u) {
        assert(granule_used[a>>16]==HOST_OWNED);
        assert(!void_vm_alloc(a,4096,0x3000,4));
        assert(!void_vm_claim(a,4096,4));
    }
    assert(!void_vm_claim(base-0x10000u,size+0x10000u,4));
    assert(!void_vm_claim(base,size+0x1000u,4));
    assert(void_vm_claim(base,size,4));
    assert(protected_host==0x50000000u && protected_bytes==size);
    assert(void_vm_readable(base,size) && void_vm_writable(base,size));
    assert(!void_vm_readable(0x50000000u,1));
    assert(void_vm_query(base,0x07000000u)==28);
    assert(words[0]==base && words[1]==base && words[3]==size && words[4]==0x1000);
    uint32_t old=0;
    assert(void_vm_protect(base+0x1001,17,2,&old) && old==4);
    assert(protected_host==0x50001000u && protected_bytes==4096 && protected_mode==PROT_READ);
    assert(void_vm_query(base+0x1001,0x07000000u)==28 && words[5]==2);
    uint32_t fault=0;
    assert(void_fault_guest(0x50001003u,&fault) && fault==base+0x1003);
    assert(!void_fault_guest(base+0x1003,&fault));
    assert(!void_fault_guest(base+size,&fault)); /* partial image granule is still Android-owned */
    assert(!void_fault_guest(0x50000000u+size,&fault));
    assert(!void_vm_claim(0x50000000u,4096,4)); /* still refused after image claim */
    assert(void_vm_alloc(0,4096,0x3000,4)==0x10000u);
    map_lines[1]="60000000-60058000 ---p 00000000 00:00 0 [anon:sims2-guest]\n";
    map_calls=0;rejected_address=0x50000000u;
    assert(s2_arm32_window_reserve()==0x09000000u && map_calls==2);
    map_calls=0;rejected_address=0;
    assert(s2_arm32_window_reserve()==0x50000000u && map_calls==1);
    assert(!s2_arm32_window_valid(0x00400000u,0x0160f000u));
    assert(!s2_arm32_window_valid(0x50001000u,0x51210000u));
    assert(!s2_arm32_window_valid(0x60000000u,0x6120f000u));
    map_calls=0;rejected_address=0x50000000u;
    map_lines[0]="08000000-60000000 rw-p 00000000 00:00 0 host\n";
    map_lines[1]=NULL;
    assert(!s2_arm32_window_reserve() && map_calls==1); /* full low area fails safely */
    mapped_views();
    puts("PASS: ARM32 ADDR/GVA edges, MEM helpers, early hold/adoption/fallback, aliases refused, image claim/query/protect/faults");
    return 0;
}
