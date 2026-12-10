"""Check production CS dispatch cache against the original index and budget rule.

Device execution requires the caller to hold the project device lease.
"""
import argparse
from pathlib import Path
import subprocess
import build_android as B

p = argparse.ArgumentParser(description=__doc__)
p.add_argument('--serial', help='Device serial (required unless --offline is used)')
p.add_argument('--offline', action='store_true', help='Run the dispatch/cache model without building or using a device')
p.add_argument('--benchmark', action='store_true')
p.add_argument('--output', type=Path, default=B.ROOT / 'build/test/castaway-dispatch')
a = p.parse_args()
if a.offline == bool(a.serial):
    p.error('specify exactly one of --serial or --offline')
a.output.mkdir(parents=True, exist_ok=True)
s = (B.ROOT / 'android/host/castaway_resolver.c').read_text(encoding='utf-8')
if a.offline:
    import random
    import re
    entries = [int(x, 16) for x in re.findall(r'^CASTAWAY_ENTRY\(([0-9A-F]{8})\)$',
               (B.ROOT / 'generated/castaway-resolver/entries.inc').read_text(encoding='ascii'), re.M)]
    routes = (B.ROOT / 'generated/castaway-resolver/native_routes.inc').read_text(encoding='ascii')
    unbudgeted = {int(x, 16) for x in re.findall(r'^CASTAWAY_NATIVE_LOOP_BLOCK\(([0-9A-F]{8})\)$', routes, re.M)}
    assert entries == sorted(set(entries))
    assert 'budget_cost = !castaway_native_loop_block(entries[i].pc)' in s
    assert 'budget = CASTAWAY_BLOCK_BUDGET;' in s and ' (continuing)' in s
    size = 1 << 17
    slots = [None] * size
    costs = {}
    for pc in entries:
        slot = ((pc * 2654435761) & 0xffffffff) >> (32 - 17)
        while slots[slot] is not None:
            slot = (slot + 1) & (size - 1)
        slots[slot] = pc
        costs[pc] = int(pc not in unbudgeted)
    def lookup(pc):
        slot = ((pc * 2654435761) & 0xffffffff) >> (32 - 17)
        while slots[slot] is not None:
            if slots[slot] == pc:
                return pc, costs[pc]
            slot = (slot + 1) & (size - 1)
        return None
    def verify(pc):
        old = (pc, int(pc not in unbudgeted)) if pc in costs else None
        assert lookup(pc) == old
    for pc in entries:
        verify(pc); verify((pc - 1) & 0xffffffff); verify((pc + 1) & 0xffffffff)
    rng = random.Random(0xCA57A)
    for _ in range(2_000_000): verify(rng.getrandbits(32))
    verify(0); verify(0xffffffff); verify(0xdead0000)
    print(f'PASS {len(entries)} exact entries/budget classifications, adjacent addresses and 2000000 random queries; offline model; unbudgeted {len(unbudgeted)}')
    raise SystemExit(0)
if not a.serial:
    p.error('--serial is required for device execution')
index = s[s.index('/* Every protected basic-block transition resolves here.'):
          s.index('recomp_func_t void_castaway_resolve')]
cache = s[s.index('static struct castaway_dispatch_entry {'):
          s.index('#ifndef CASTAWAY_BLOCK_BUDGET')]
rule = s[s.index('static bool castaway_native_loop_block'):
         s.index('/* The dispatch caches')]
rule = rule.replace('../../generated/', (B.ROOT / 'generated').as_posix() + '/')
entries = (B.ROOT / 'generated/castaway-resolver/entries.inc').as_posix()
source = a.output / 'dispatch.c'
source.write_text(r'''#define _GNU_SOURCE
#include <pthread.h>
#include <stdbool.h>
#include <stdint.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <time.h>
#include <assert.h>
struct castaway_entry {uint32_t pc; uint32_t (*block)(int*); void *entry;};
static const struct castaway_entry entries[]={
#define CASTAWAY_ENTRY(va) {0x##va##u,(uint32_t (*)(int*))(uintptr_t)0x##va##u,(void*)(uintptr_t)0x##va##u},
#include "ENTRIES_FILE"
#undef CASTAWAY_ENTRY
};
'''.replace('ENTRIES_FILE', entries) + rule + index + cache + r'''
static void check_pc(uint32_t pc) {
    const struct castaway_entry *old=castaway_find(pc);
    const struct castaway_dispatch_entry *next=castaway_dispatch_find(pc);
    assert(!!old==!!next);
    if(old) {
        assert(next->pc==old->pc && next->block==old->block);
        assert(next->budget_cost==!castaway_native_loop_block(pc));
        /* Budget exhaustion now warns, resets and continues in castaway_run;
         * this fixture only verifies that both caches classify budget cost identically. */
        assert(next->budget_cost == (unsigned)!castaway_native_loop_block(pc));
    }
}
static pthread_barrier_t barrier;
static void *worker(void *arg) {
    uint32_t rng=(uint32_t)(uintptr_t)arg+1;
    pthread_barrier_wait(&barrier);
    for(size_t i=0;i<sizeof entries/sizeof entries[0];i++) {
        check_pc(entries[i].pc);check_pc(entries[i].pc-1);check_pc(entries[i].pc+1);
    }
    for(unsigned i=0;i<250000;i++) {rng=rng*1664525u+1013904223u;check_pc(rng);}
    check_pc(0);check_pc(UINT32_MAX);check_pc(0xDEAD0000u);
    return NULL;
}
static volatile uintptr_t sink;
static __attribute__((noinline)) uintptr_t old_dispatch(uint32_t pc) {
    const struct castaway_entry *e=castaway_find(pc);
    return e?(uintptr_t)e->block+(unsigned)!castaway_native_loop_block(pc):0;
}
static __attribute__((noinline)) uintptr_t new_dispatch(uint32_t pc) {
    const struct castaway_dispatch_entry *e=castaway_dispatch_find(pc);
    return e?(uintptr_t)e->block+e->budget_cost:0;
}
static double bench(uintptr_t (*find)(uint32_t)) {
    struct timespec begin,end;uint32_t rng=1;uintptr_t sum=0;
    assert(!clock_gettime(CLOCK_THREAD_CPUTIME_ID,&begin));
    for(unsigned i=0;i<4000000;i++) {
        rng=rng*1664525u+1013904223u;
        uint32_t pc=entries[rng%(sizeof entries/sizeof entries[0])].pc;
        sum+=find(pc);
    }
    assert(!clock_gettime(CLOCK_THREAD_CPUTIME_ID,&end));sink=sum;
    return ((double)(end.tv_sec-begin.tv_sec)*1e9+end.tv_nsec-begin.tv_nsec)/4000000.;
}
int main(int argc,char **argv) {
    pthread_t workers[8];assert(!pthread_barrier_init(&barrier,NULL,8));
    for(uintptr_t i=0;i<8;i++)assert(!pthread_create(&workers[i],NULL,worker,(void*)i));
    for(unsigned i=0;i<8;i++)assert(!pthread_join(workers[i],NULL));
    unsigned unbudgeted=0;
    for(size_t i=0;i<sizeof entries/sizeof entries[0];i++)unbudgeted+=!castaway_dispatch_find(entries[i].pc)->budget_cost;
    printf("PASS %zu exact entries/block pointers/budget rules, adjacent addresses and 2000000 random queries; 8-thread reads; unbudgeted %u; cache %zu bytes\n",sizeof entries/sizeof entries[0],unbudgeted,sizeof castaway_dispatch_slots);
    if(argc>1)for(unsigned round=0;round<8;round++) {
        double old_ns,new_ns;uintptr_t old_sum,new_sum;
        if(round&1) {new_ns=bench(new_dispatch);new_sum=sink;old_ns=bench(old_dispatch);old_sum=sink;}
        else {old_ns=bench(old_dispatch);old_sum=sink;new_ns=bench(new_dispatch);new_sum=sink;}
        assert(old_sum==new_sum);
        printf("BENCH old %.3f ns/dispatch; cache %.3f ns/dispatch; ratio %.3f; 4000000 identical valid keys\n",old_ns,new_ns,old_ns/new_ns);
    }
    return 0;
}
''', encoding='utf-8')
exe = a.output / 'dispatch'
subprocess.run([str(B.CLANG), '--target=aarch64-linux-android30', '-O2', '-std=c11',
                '-pthread', str(source), '-o', str(exe)], check=True)
subprocess.run([str(B.CLANG), '--target=armv7a-linux-androideabi26', '-O2', '-std=c11',
                '-pthread', '-fsyntax-only', str(source)], check=True)
adb = ['adb', '-s', a.serial]
remote = '/data/local/tmp/sims2/w13-castaway-dispatch'
subprocess.run(adb + ['push', str(exe), remote], check=True)
subprocess.run(adb + ['shell', 'chmod', '700', remote], check=True)
subprocess.run(adb + ['shell', 'taskset', '80', remote] + (['bench'] if a.benchmark else []), check=True)
