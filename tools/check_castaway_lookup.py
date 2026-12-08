"""Check the production CS index against binary search, including concurrent first use.

Device execution requires the caller to hold the project device lease.
"""
import argparse
from pathlib import Path
import subprocess
import build_android as B

p = argparse.ArgumentParser(description=__doc__)
p.add_argument('--serial', required=True)
p.add_argument('--benchmark', action='store_true')
p.add_argument('--output', type=Path, default=B.ROOT / 'build/test/castaway-lookup')
a = p.parse_args()
a.output.mkdir(parents=True, exist_ok=True)
s = (B.ROOT / 'android/host/castaway_resolver.c').read_text(encoding='utf-8')
start = s.index('/* Every protected basic-block transition resolves here.')
end = s.index('recomp_func_t void_castaway_resolve', start)
body = s[start:end]
entries = (B.ROOT / 'generated/castaway-resolver/entries.inc').as_posix()
source = a.output / 'lookup.c'
source.write_text(r'''#define _GNU_SOURCE
#include <pthread.h>
#include <stdint.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <time.h>
#include <assert.h>
struct castaway_entry { uint32_t pc; void *block, *entry; };
static const struct castaway_entry entries[] = {
#define CASTAWAY_ENTRY(va) { 0x##va##u, (void *)(uintptr_t)0x##va##u, (void *)(uintptr_t)0x##va##u },
#include "ENTRIES_FILE"
#undef CASTAWAY_ENTRY
};
'''.replace('ENTRIES_FILE', entries) + body + r'''
static const struct castaway_entry *reference(uint32_t pc) {
    size_t lo=0, hi=sizeof entries/sizeof entries[0];
    while (lo<hi) { size_t mid=lo+(hi-lo)/2;
        if(entries[mid].pc==pc)return &entries[mid];
        if(entries[mid].pc<pc)lo=mid+1; else hi=mid;
    } return NULL;
}
static pthread_barrier_t barrier;
static void *check(void *arg) {
    uint32_t rng=(uint32_t)(uintptr_t)arg+1;
    pthread_barrier_wait(&barrier);
    for(size_t i=0;i<sizeof entries/sizeof entries[0];++i) {
        assert(!i || entries[i-1].pc<entries[i].pc);
        assert(castaway_find(entries[i].pc)==&entries[i]);
        assert(castaway_find(entries[i].pc+1)==reference(entries[i].pc+1));
        assert(castaway_find(entries[i].pc-1)==reference(entries[i].pc-1));
    }
    for(unsigned i=0;i<250000;++i) {
        rng=rng*1664525u+1013904223u;
        assert(castaway_find(rng)==reference(rng));
    }
    assert(castaway_find(0)==reference(0));
    assert(castaway_find(UINT32_MAX)==reference(UINT32_MAX));
    assert(castaway_find(0xDEAD0000u)==reference(0xDEAD0000u));
    return NULL;
}
static volatile uintptr_t bench_sink;
static __attribute__((noinline)) double bench(const struct castaway_entry *(*find)(uint32_t)) {
    struct timespec begin,end;uint32_t rng=1;
    assert(!clock_gettime(CLOCK_THREAD_CPUTIME_ID,&begin));
    for(unsigned i=0;i<2000000;++i) {
        rng=rng*1664525u+1013904223u;
        uint32_t pc=entries[rng%(sizeof entries/sizeof entries[0])].pc;
        bench_sink^=(uintptr_t)find(pc);
    }
    assert(!clock_gettime(CLOCK_THREAD_CPUTIME_ID,&end));
    return ((double)(end.tv_sec-begin.tv_sec)*1e9+end.tv_nsec-begin.tv_nsec)/2000000.;
}
int main(int argc,char **argv) {
    pthread_t workers[8];
    assert(!pthread_barrier_init(&barrier,NULL,8));
    for(uintptr_t i=0;i<8;++i)assert(!pthread_create(&workers[i],NULL,check,(void*)i));
    for(unsigned i=0;i<8;++i)assert(!pthread_join(workers[i],NULL));
    unsigned max=0;uint64_t probes=0;
    for(size_t i=0;i<sizeof entries/sizeof entries[0];++i) {
        uint32_t slot=castaway_lookup_hash(entries[i].pc);unsigned n=1;
        while(castaway_lookup_slots[slot]!=i+1) {++n;slot=(slot+1)&(CASTAWAY_LOOKUP_SIZE-1);}
        probes+=n;if(n>max)max=n;
    }
    printf("PASS %zu exact entries, adjacent and 2000000 random queries; 8-thread first use; index %zu bytes; probes mean %.3f max %u\n",
        sizeof entries/sizeof entries[0],sizeof castaway_lookup_slots,(double)probes/(sizeof entries/sizeof entries[0]),max);
    if(argc>1)for(unsigned round=0;round<4;++round) {
        double old_ns,new_ns;
        if(round&1) {new_ns=bench(castaway_find);old_ns=bench(reference);}
        else {old_ns=bench(reference);new_ns=bench(castaway_find);}
        printf("BENCH binary %.2f ns/query; index %.2f ns/query; ratio %.3f; 2000000 identical valid keys\n",old_ns,new_ns,old_ns/new_ns);
    }
    return 0;
}
''', encoding='utf-8')
exe = a.output / 'lookup'
subprocess.run([str(B.CLANG), '--target=aarch64-linux-android30', '-O2', '-std=c11', '-pthread', str(source), '-o', str(exe)], check=True)
adb = ['adb', '-s', a.serial]
remote = '/data/local/tmp/sims2/castaway-lookup'
subprocess.run(adb + ['push', str(exe), remote], check=True)
subprocess.run(adb + ['shell', 'chmod', '700', remote], check=True)
subprocess.run(adb + ['shell', remote] + (['bench'] if a.benchmark else []), check=True)
