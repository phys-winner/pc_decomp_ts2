"""Run production GDI bitmap/DC lifetime and memdiag accounting on the host.

No device or game data. Zig compiles the actual system.c GDI section and
memdiag allocation/release functions against a bounded, reusable guest heap.
"""
from pathlib import Path
import shutil
import subprocess
import tempfile

import zig_build

ROOT = Path(__file__).resolve().parents[1]


def function(source, signature):
    start = source.index(signature)
    opening = source.index('{', start)
    depth = 1
    end = opening + 1
    while depth:
        depth += (source[end] == '{') - (source[end] == '}')
        end += 1
    return source[start:end]


PRELUDE = r'''
#undef NDEBUG
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#define MD_SITES 32u
#define MD_BLOCKS 512u
#define MD_BUCKETS 32u
#define PAGES 1u
static union { uint64_t align; unsigned char data[0x410000]; } arena;
#define GPTR(a) (arena.data+(a))
#define MEM8(a) (*(uint8_t *)GPTR(a))
#define MEM16(a) (*(uint16_t *)GPTR(a))
#define MEM32(a) (*(uint32_t *)GPTR(a))
static uint32_t args[7];
#define ARG(i) args[i]
#define WINAPI_EXPORT(dll,name,nargs) static uint32_t name(void)
#define GDI "gdi32.dll"
static void void_window_client_size(uint32_t h,int *w,int *height) {
    (void)h; *w=1280; *height=720;
}
static unsigned sizes[512], alloc_fail, free_fail, locks;
static uint64_t live_bytes, live_blocks, allocations, frees;
static int heap_lock;
static void pthread_mutex_lock(int *lock) { (void)lock; assert(!locks++); }
static void pthread_mutex_unlock(int *lock) { (void)lock; assert(locks--==1); }
static uint32_t void_process_heap(void) { return 1; }
static uint32_t heap_alloc_raw(uint32_t heap,uint32_t size,int zero) {
    assert(heap==1 && size && size<=8192);
    if(alloc_fail) return 0;
    for(unsigned i=0;i<512;++i) if(!sizes[i]) {
        sizes[i]=size; live_bytes+=size; ++live_blocks; ++allocations;
        uint32_t p=0x10000+i*8192;
        if(zero) memset(GPTR(p),0,size);
        return p;
    }
    return 0;
}
static int heap_free_raw(uint32_t heap,uint32_t p) {
    assert(heap==1 && p>=0x10000 && !((p-0x10000)%8192));
    unsigned i=(p-0x10000)/8192;
    assert(i<512 && sizes[i]);
    if(free_fail) return 0;
    live_bytes-=sizes[i]; --live_blocks; ++frees;
    memset(GPTR(p),0xDD,sizes[i]); sizes[i]=0; return 1;
}
static uint32_t void_galloc(uint32_t size) { return heap_alloc_raw(1,size,1); }
static int void_heap_free(uint32_t heap,uint32_t p) { return heap_free_raw(heap,p); }
#define void_heaptrack_enabled 0
typedef struct { uint32_t pc[3]; } ht_key;
#define ht_add(...) ((void)0)
#define ht_remove(...) ((void)0)
'''

CASES = r'''
static uint32_t bitmap(int w,int h) {
    args[0]=0; args[1]=(uint32_t)w; args[2]=(uint32_t)h;
    return CreateCompatibleBitmap();
}
static uint32_t dib(int bpp,int h) {
    memset(GPTR(0x1000),0,64);
    MEM32(0x1000)=40; MEM32(0x1004)=32; MEM32(0x1008)=(uint32_t)h;
    MEM16(0x100c)=1; MEM16(0x100e)=(uint16_t)bpp;
    args[0]=0; args[1]=0x1000; args[2]=0; args[3]=0x1100;
    args[4]=args[5]=0; return CreateDIBSection();
}
static uint32_t select_bitmap(uint32_t dc,uint32_t b) {
    args[0]=dc; args[1]=b; return SelectObject();
}
static uint32_t delete_bitmap(uint32_t b) { args[0]=b; return DeleteObject(); }
static uint32_t delete_dc(uint32_t dc) { args[0]=dc; return DeleteDC(); }
static uint32_t get_object(uint32_t b) {
    args[0]=b; args[1]=24; args[2]=0x1200; return GetObjectA();
}
static uint64_t releases(void) {
    uint64_t n=0;
    for(unsigned i=0;i<md->guest_count;++i) n+=md->guest[i].releases;
    return n;
}
static void balanced(uint64_t bytes,uint64_t blocks) {
    assert(live_bytes==bytes && live_blocks==blocks && !locks);
    uint64_t b=0,n=0,c=0,r=0;
    for(unsigned i=0;i<md->guest_count;++i) {
        b+=md->guest[i].bytes; n+=md->guest[i].blocks;
        c+=md->guest[i].creates; r+=md->guest[i].releases;
    }
    if(void_mem_diag_enabled) {
        assert(b==bytes && n==blocks && c==allocations && r==frees);
    } else assert(!b && !n && !c && !r);
}
static void exercise(void) {
    /* Each transition creates a 4096-byte color + 128-byte monochrome pair. */
    for(unsigned cycle=0;cycle<600;++cycle) {
        uint64_t before=releases();
        uint32_t a=bitmap(32,32), b=dib(1,-32), bits=MEM32(0x1100);
        assert(a && b && a!=b && bits); balanced(4224,2);
        memset(GPTR(bits),0x5A,128);
        uint32_t dc=CreateCompatibleDC(), other=CreateCompatibleDC();
        assert(dc && other && dc!=other);
        uint32_t stock=select_bitmap(dc,a); assert(stock);
        assert(select_bitmap(dc,a)==a); /* Selecting twice keeps the reference. */
        assert(!delete_bitmap(a) && get_object(a)==24); balanced(4224,2);
        assert(!select_bitmap(other,a)); /* No bitmap in two DCs. */
        assert(!select_bitmap(0x00040001u,b)); /* No bitmap in a screen DC. */
        args[0]=0; uint32_t font=0x00060001u;
        uint32_t previous_font=select_bitmap(dc,font); assert(previous_font);
        assert(select_bitmap(dc,previous_font)); assert(!delete_bitmap(a));
        assert(select_bitmap(dc,b)==a);
        assert(delete_bitmap(a) && !get_object(a) && !delete_bitmap(a));
        balanced(128,1);
        assert(!delete_bitmap(b));
        /* Failed deletion cannot invalidate the selected bits/GetDIBits. */
        assert(get_object(b)==24 && MEM32(0x1214)==bits);
        args[0]=dc; args[1]=b; args[2]=0; args[3]=32;
        args[4]=0x2000; args[5]=0x1000; args[6]=0;
        assert(GetDIBits()==32);
        for(unsigned j=0;j<128;++j) assert(MEM8(0x2000+j)==0x5A);
        /* DeleteDC deselects; it must not destroy a caller-owned bitmap. */
        if(cycle%2) {
            assert(delete_dc(dc) && !delete_dc(dc));
            assert(get_object(b)==24 && MEM8(bits)==0x5A);
            assert(select_bitmap(other,b)==stock);
            assert(select_bitmap(other,stock)==b);
        } else {
            assert(select_bitmap(dc,stock)==b);
            assert(delete_dc(dc));
        }
        assert(delete_bitmap(b) && !get_object(b));
        assert(delete_dc(other)); balanced(0,0);
        assert(releases()==before+(void_mem_diag_enabled?2:0));
    }
    /* Failure keeps both the object record and its bits intact. */
    uint32_t a=bitmap(32,32); assert(a);
    free_fail=1; assert(!delete_bitmap(a) && get_object(a)==24); balanced(4096,1);
    free_fail=0; assert(delete_bitmap(a)); balanced(0,0);
    alloc_fail=1; assert(!bitmap(32,32));
    assert(!dib(32,32) && !MEM32(0x1100)); balanced(0,0); alloc_fail=0;
    /* Both creation paths share deletion across every supported DIB format. */
    const unsigned formats[]={1,8,16,24,32};
    for(unsigned i=0;i<5;++i) {
        uint32_t b=dib((int)formats[i],i%2?32:-32);
        assert(b && get_object(b)==24 && MEM16(0x1212)==formats[i]);
        unsigned bytes=MEM32(0x120c)*32;
        memset(GPTR(0x2000),0x6B,bytes);
        args[0]=0; args[1]=b; args[2]=0; args[3]=32;
        args[4]=0x2000; args[5]=0x1000; args[6]=0;
        assert(SetDIBits()==32);
        memset(GPTR(0x2000),0,bytes);
        assert(GetDIBits()==32);
        for(unsigned j=0;j<bytes;++j) assert(MEM8(0x2000+j)==0x6B);
        assert(delete_bitmap(b)); balanced(0,0);
    }
    /* All bitmap/DC slots must be reusable beyond their table capacity. */
    uint32_t bm[256],dc[256];
    for(unsigned i=0;i<256;++i) { bm[i]=bitmap(1,1); dc[i]=CreateCompatibleDC(); assert(bm[i] && dc[i]); }
    assert(!bitmap(1,1) && !CreateCompatibleDC()); balanced(1024,256);
    for(unsigned i=0;i<256;++i) {
        assert(select_bitmap(dc[i],bm[i]));
        assert(delete_dc(dc[i]) && get_object(bm[i])==24);
        assert(delete_bitmap(bm[i]));
    }
    balanced(0,0);
    uint32_t display=CreateDCA(), b=bitmap(1,1); assert(display && b);
    assert(!select_bitmap(display,b)); assert(delete_dc(display) && delete_bitmap(b));
    assert(!delete_bitmap(0)); balanced(0,0);
}
int main(void) {
    static md_table table; md=&table; md->guest_count=1;
    exercise(); /* Diagnostic mode off. */
    allocations=frees=0; void_mem_diag_enabled=1;
    exercise();
    assert(allocations==frees && releases()==frees);
    printf("PASS production GDI: 600 transitions/mode, selected-delete failure, replacement, independent DCs, DC deletion preserves bits, table exhaustion/reuse, allocation/free failures, memdiag releases=%llu live_bytes=0\n",(unsigned long long)releases());
    return 0;
}
'''


def main():
    source = (ROOT / 'android/host/system.c').read_text(encoding='utf-8')
    diag = (ROOT / 'android/host/memdiag.inc').read_text(encoding='utf-8')
    host = (ROOT / 'android/host/host.h').read_text(encoding='utf-8')
    declarations = diag[diag.index('typedef struct {'):diag.index('typedef struct { const char *file; uint32_t line, caller; } md_context;')]
    accounting = '\n'.join(function(diag, name) for name in (
        'static uint32_t md_site_find(', 'static uint32_t md_bucket(',
        'static uint32_t *md_link(', 'static void md_guest_add(',
        'static void md_guest_remove(', 'uint32_t void_md_galloc(',
        'int void_md_heap_free('))
    macros = '\n'.join(line for line in host.splitlines()
                       if line.startswith(('#define void_galloc(', '#define void_heap_free(')))
    gdi = source[source.index('typedef struct { int w, h, bpp;'):]
    harness = PRELUDE + declarations + accounting + '\n' + macros + '\n' + gdi + CASES
    zig = shutil.which('zig')
    assert zig, 'host zig cc is required'
    with tempfile.TemporaryDirectory(prefix='sims2-gdi-release-') as tmp:
        folder = Path(tmp)
        probe, exe = folder / 'probe.c', folder / 'probe.exe'
        probe.write_text(harness, encoding='utf-8')
        zig_build.run([zig, 'cc', '-std=c11', '-O2', '-Wall', '-Wextra', '-Werror',
                       '-Wno-unused-function', str(probe), '-o', str(exe)], check=True)
        subprocess.run([str(exe)], check=True, timeout=30)


if __name__ == '__main__':
    main()
