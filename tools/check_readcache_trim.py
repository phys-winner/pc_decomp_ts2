"""Exercise production clean-cache eviction, including hash tombstone rebuilds."""
from pathlib import Path
import audio_probe
root=Path(__file__).resolve().parents[1]
text=(root/'android/host/readcache.c').read_text(encoding='utf-8')
def function(name):
    import re
    at=re.search(r'^(?:static )?[^\n;]+\b'+name+r'\([^;]*?\)\s*\{',text,re.M)
    assert at,name
    end=at.end();depth=1
    while depth:
        depth+=(text[end]=='{')-(text[end]=='}');end+=1
    return text[at.start():end]
types=text[text.index('typedef struct {'):text.index('typedef struct {',text.index('typedef struct {')+1)]
parts=[function(n) for n in ('gen_of','hash_slot','index_put','index_rebuild','index_drop','unindex','find','void_readcache_trim_clean')]
source=r'''
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define RC_SLOTS 8u
#define RC_INDEX 16u
#define RC_GENS 4096u
#define RC_BLOCK 32768u
#define RC_EMPTY 0u
#define RC_DELETED 0xFFFFFFFFu
static unsigned held;
static int rc_lock;
static void pthread_mutex_lock(int *lock){assert(lock==&rc_lock&&!held);held=1;}
static void pthread_mutex_unlock(int *lock){assert(lock==&rc_lock&&held);held=0;}
TYPES
static rc_slot slots[RC_SLOTS];
static uint32_t index_of[RC_INDEX],tombstones,gens[RC_GENS];
PRODUCTION
static void fill(unsigned i,int dirty){
    slots[i].key=1+i*RC_INDEX;slots[i].block=0;slots[i].gen=gen_of(slots[i].key);
    slots[i].data=malloc(RC_BLOCK);assert(slots[i].data);memset(slots[i].data,(int)(40+i),RC_BLOCK);
    slots[i].len=RC_BLOCK;slots[i].loaded=1;slots[i].lo=dirty?7:0;slots[i].hi=dirty?12:0;index_put(i);
}
int main(void){
    for(unsigned i=0;i<RC_SLOTS;++i)fill(i,i==3||i==6);
    uint8_t *a=slots[3].data,*b=slots[6].data;rc_slot saved_a=slots[3],saved_b=slots[6];
    assert(void_readcache_trim_clean()==6*RC_BLOCK&&!held);
    assert(!memcmp(&slots[3],&saved_a,sizeof saved_a)&&!memcmp(&slots[6],&saved_b,sizeof saved_b));
    assert(slots[3].data==a&&a[7]==43&&slots[6].data==b&&b[11]==46);
    for(unsigned i=0;i<RC_SLOTS;++i)assert(find(1+i*RC_INDEX,0)==((i==3||i==6)?(int)i:-1));
    assert(!void_readcache_trim_clean());
    for(unsigned i=0;i<RC_SLOTS;++i)if(i!=3&&i!=6)fill(i,0);
    for(unsigned i=0;i<RC_SLOTS;++i)assert(find(1+i*RC_INDEX,0)==(int)i);
    assert(void_readcache_trim_clean()==6*RC_BLOCK);
    slots[3].lo=slots[3].hi;slots[6].lo=slots[6].hi;
    assert(void_readcache_trim_clean()==2*RC_BLOCK);
    // Allocated empty-key storage is also reclaimable; it must never be indexed.
    slots[0].data=malloc(RC_BLOCK);assert(slots[0].data);
    assert(void_readcache_trim_clean()==RC_BLOCK&&!void_readcache_trim_clean());
    puts("PASS clean-cache eviction: dirty bytes/metadata retained, collisions, tombstones, refill, repeated pressure");
    return 0;
}
'''.replace('TYPES',types).replace('PRODUCTION','\n'.join(parts))
audio_probe.compile_probe('readcache-trim',source,{})
