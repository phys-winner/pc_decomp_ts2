"""The resource caches of cTSPersistSystem between two guest threads, four games: the loader adds, the main thread trims.

Runs lifted code on this PC: the manager's insert (which takes the manager's lock), its trim and flush (which do not in
the original), the cache's own functions and its hash map; in Legacy with the real operator new and malloc. One of the
two threads works, and at one of its offers of the machine the other one does all it wants, or waits if the lock is
taken. Every offer is tried in turn: every loop round, and every call that may wait in the port (memory manager of the
older games, listeners, destructors). Old and freed memory holds addresses of a waste area.
  as lifted          the caches must end up damaged, or this check is blind
  with cache_locks   (tools/build_android.py; the lock functions are the real ones of android/host/threads.c)
                     map and lists agree, no key twice, nobody waits for ever, no destructor runs under the lock
Then: all builders apply the rewrite, a changed body stops the build, the profile's hash of the bodies stays.
"""
import argparse
import re
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_android as B
import zig_build

# module: (folder below generated/, {part: function}); the parts without a stub run as lifted
OLDER = 'insert trim flush cache_insert cache_trim cache_flush find list_node at erase splice rebuild map_node map_insert ' \
        'listeners after_flush new delete prime allocator vector'.split()
GAMES = {
    'sims2': ('sims2-x86', dict(insert='A09B4360', trim='A01DF160', flush='A01DEF30', cache_insert='A01FB580', cache_trim='A01FB870', cache_flush='A01FB830',
                                find='A01F5570', link='A01FC200', grow='A01FC260', rebuild='A01FB0F0', assign='A015FDC0', operator_new='A0824632', malloc='A0831A6F',
                                listeners='A01DE870', after_flush='A01F24D0', delete='A0824624', ceil='A082F6E0', to_int='A08248D0')),
    'castaway': ('castaway-x86', dict(zip(OLDER, '007895D0 007102E0 00710260 00734380 00734420 00733B50 00733D40 0070F890 00734300 00733DC0 00CECA20 '
                                          '00733E40 00733CF0 00734060 0070F660 0072A420 0040E74A 0040E75B 0040363C 00403414 00403675'.split()))),
    'petstories': ('petstories/petstories-x86', dict(zip(OLDER, '0076DE50 006F51F0 006F5170 00718DB0 00718E50 007185E0 007958D0 006F45B0 00718D30 007187F0 00C7BBE0 '
                                                         '00718870 00718780 00718A90 006F43E0 0070F060 0040E7ED 0040E7FE 004035DF 00403371 00403618'.split()))),
    'lifestories': ('lifestories/lifestories-x86', dict(zip(OLDER, '00738640 006C0F10 006C0E90 006E3500 006E35A0 006E2D30 00761140 006E2DF0 006E3480 006E2F40 00C0FCC0 '
                                                            '006E2FC0 006E2ED0 006E31E0 006C0430 006D9ED0 0040E4BC 0040E4CD 00403576 0055909F 004035AF'.split()))),
}
STUBS = {   # callees of the caches, with their calling conventions; offer() is a possible change of the thread
    'listeners': 'offer(); g_eax = 0; g_esp += 12;',
    'after_flush': 'offer(); g_eax = 0; g_esp += 4;',
    'new': 'offer(); g_eax = take(MEM32(g_esp + 4)); offer(); g_ecx = g_edx = JUNK; g_esp += 4;',
    'delete': 'offer(); give(MEM32(g_esp + 4)); offer(); g_eax = g_ecx = g_edx = JUNK; g_esp += 4;',
    'prime': 'MEM32(PRIME) = MEM32(MEM32(g_esp + 12)); g_eax = PRIME; g_ecx = g_edx = JUNK; g_esp += 4;',
    'allocator': 'g_eax = MEM32(g_esp + 4); g_ecx = g_edx = JUNK; g_esp += 8;',
    'vector': 'uint32_t v = g_ecx, n = MEM32(g_esp + 4) * 4, at; offer(); at = take(n); offer(); for (uint32_t i = 0; i < n; i += 4) MEM32(at + i) = MEM32(MEM32(g_esp + 8));'
              ' MEM32(v) = at; MEM32(v + 4) = MEM32(v + 8) = at + n; g_eax = v; g_ecx = g_edx = JUNK; g_esp += 16;',
}
CODE_STUBS = {  # these two pass their value in a floating-point register
    'ceil': 'RECOMP_REGS_LOCALS fp_push(ceil(*(double *)ADDR(esp + 4))); esp += 4; RECOMP_REGS_OUT(); offer();',
    'to_int': 'RECOMP_REGS_LOCALS eax = (uint32_t)_xmm[0].f32[0]; ecx = edx = 0; esp += 4; RECOMP_REGS_OUT();',
}
HARNESS = r'''
#include <math.h>
#include <setjmp.h>
#include <stdint.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define SPACE 0x4000000u
uint8_t *guest_memory;
#define VOID_GUEST_BASE ((uintptr_t)guest_memory)
#define __aarch64__ 1
#include "recomp_types.h"
#undef __aarch64__
recomp_machine_t g_m;
uint32_t g_icall_trace[ICALL_TRACE_SIZE], g_icall_from[ICALL_TRACE_SIZE], g_icall_trace_idx, g_icall_count;
int void_heaptrack_enabled, g_fp_bias;
uint16_t g_fpu_sw, g_fpu_tw = 0xFFFF;
unsigned g_fpu_top_bias;
x87_window_t g_x87;
void void_heaptrack_call(recomp_func_t f, uint32_t pc) { (void)pc; f(); }
void void_lift_trap(uint32_t pc, const char *why) { printf("trap %08X %s\n", pc, why); exit(3); }
void recomp_eh_push(recomp_ehframe_t *f) { (void)f; }
void recomp_eh_pop(recomp_ehframe_t *f) { (void)f; }
void (*recomp_yield_hook)(void);

#define JUNK 0x3000000u         /* waste area: every word is its own address, so old pointers lead nowhere else */
#define JUNK_SIZE 0x10000u
#define MANAGER 0x10000u
#define CACHE 0x10400u
#define SETTINGS 0x10500u
#define PRIME 0x10600u
#define KEYS 0x10700u
#define RESULT 0x10800u
#define ENDS 0x10900u           /* sentinels: the manager's cache list, four generations, the map */
#define TABLES 0x10C00u
#define RESOURCE(i) (0x11000u + (i) * 0x20u)    /* +0 methods, +4 references, +8 number */
#define LOADER_TIB 0x18000u
#define MAIN_TIB 0x19000u
#define LOADER_SP 0x30000u
#define MAIN_SP 0x38000u
#define START_SP 0x3C000u
#define HEAP 0x100000u
#define HEAP_END 0x180000u
#define METHOD(i) (0xF0000000u + (i))
enum { MAX_RESOURCES = 64, LOADER = 1, MAIN = 2, LIMIT = 200000 };

static uint32_t top, resources, running, owner, depth, offers, turn, used, steps, waited, destructors, under_lock, gone[MAX_RESOURCES];
static uint32_t size_of[HEAP_END / 16];     /* bytes of the block that starts here */
static uint8_t freed[HEAP_END / 16];
static int nested, done, watching, repeats, double_free;
static jmp_buf other_out, all_out;
static void (*other_work)(void);

static uint32_t take(uint32_t bytes)
{
    uint32_t at = top;
    top += (bytes + 31u) & ~15u; if (top > HEAP_END) { puts("test memory too small"); exit(3); }
    for (uint32_t i = 0; i < bytes; i += 4) MEM32(at + i) = JUNK;
    size_of[at / 16] = bytes; return at;
}
static void give(uint32_t at)
{
    if (at < HEAP || at >= top || at % 16 || !size_of[at / 16] || freed[at / 16]) { double_free = 1; return; }
    for (uint32_t i = 0; i < size_of[at / 16]; i += 4) { MEM32(at + i) = JUNK; freed[(at + i) / 16] = 1; }
}
static void guest_switch(uint32_t thread)
{
    running = thread;
    g_fs_base = thread == LOADER ? LOADER_TIB : MAIN_TIB; g_esp = thread == LOADER ? LOADER_SP : MAIN_SP;
    g_ebx = g_esi = g_edi = g_ebp = JUNK;
}
/* The running thread offers the machine: at the chosen offer, or the first after it that finds the lock free, the other one works. */
void offer(void)
{
    if (!watching) return;
    if (nested) { if (++steps > LIMIT) longjmp(all_out, 2); return; }
    if (++offers > LIMIT) longjmp(all_out, 2);
    if (done || offers <= turn) return;
    recomp_machine_t saved = g_m; const uint32_t me = running, known = resources;
    nested = 1; guest_switch(me == LOADER ? MAIN : LOADER);
    if (!setjmp(other_out)) { other_work(); done = 1; used = offers; } else { waited++; resources = known; }
    nested = 0; g_m = saved; running = me;
}
static void on_loop(void) { offer(); g_backedges = RECOMP_YIELD_EVERY - 1u; }

/* cRZCriticalSection */
static void lock_enter(void)
{
    if (owner && owner != running) { if (!nested) { puts("waits for ever"); exit(4); } longjmp(other_out, 1); }
    owner = running; depth++; g_esp += 4;
}
static void lock_leave(void)
{
    if (owner != running || !depth) { puts("leaves a lock it does not have"); exit(4); }
    if (!--depth) owner = 0;
    g_eax = g_ecx = g_edx = JUNK; g_esp += 4;
}
#define KEY_OF(i, k) ((k) == 0 ? 0x856DDBACu : (k) == 1 ? ((i) & 1 ? 0x1C0532FAu : 0x1C0532FAu - (i)) : (k) == 2 ? (i) : 0u)   /* even numbers meet in one bucket */
static void resource_add(void) { g_eax = ++MEM32(g_ecx + 4); g_esp += 4; }
static void resource_release(void)
{
    const uint32_t r = g_ecx;
    if (!--MEM32(r + 4)) { destructors++; under_lock += owner == running; gone[MEM32(r + 8)]++; offer(); }
    g_eax = g_ecx = g_edx = JUNK; g_esp += 4;
}
static void resource_key(void) { uint32_t to = MEM32(g_esp + 4); for (uint32_t k = 0; k < 4; k++) MEM32(to + k * 4) = KEY_OF(MEM32(g_ecx + 8), k); g_eax = to; g_esp += 8; }
static void resource_set_key(void) { g_esp += 8; }
static void resource_count(void) { g_eax = MEM32(g_ecx + 4); g_esp += 4; }
static void accepts(void) { g_eax = 1; g_esp += 8; }
static void heap_alloc(void) { g_eax = take(MEM32(g_esp + 12)); g_ecx = g_edx = JUNK; g_esp += 16; }
@STUBS@
recomp_func_t void_resolve(uint32_t va)
{
    static const recomp_func_t methods[] = {lock_enter, lock_leave, resource_add, resource_release, resource_key, resource_set_key, resource_count, accepts,
                                            @CACHE_INSERT@, @CACHE_FLUSH@, @CACHE_TRIM@, heap_alloc};
    if (va - METHOD(0) < sizeof methods / sizeof *methods) return methods[va - METHOD(0)];
    printf("indirect call of %08X\n", va); exit(5);
}
static void call(recomp_func_t f, uint32_t self, int args, const uint32_t *v)
{
    const uint32_t sp = g_esp;
    for (int i = args; i--;) PUSH32(g_esp, v[i]);
    PUSH32(g_esp, RECOMP_RETADDR); g_ecx = self; f();
    if (g_esp != sp) { printf("stack %08X, not %08X\n", g_esp, sp); exit(3); }
}
uint32_t void_call_guest_this(uint32_t va, uint32_t self, int args, const uint32_t *v)
{
    const uint32_t ebx = g_ebx, esi = g_esi, edi = g_edi, ebp = g_ebp;
    call(void_resolve(va), self, args, v); g_ebx = ebx; g_esi = esi; g_edi = edi; g_ebp = ebp; g_eax = g_ecx = g_edx = JUNK; return 0;
}
#define __thread
@HOST@

/* Layouts: list node {next, previous, resource, +10h age}; map node {next, previous, key, list node} or {next, key, list node} */
#ifdef LEGACY
enum { LOCK = 0x88, CACHES = 0x90, INTERFACE = 0xA8, GENERATIONS = 0xC, STRIDE = 8, MAP = CACHE + 0x2C, AGE = CACHE + 0x50, TOTAL = CACHE + 0x54, LEAST = CACHE + 0x58, LIMITS = CACHE + 0x5C, MAP_SIZE = 8, KEY = 8, VALUE = 0x18 };
static uint32_t find(uint32_t k) { const uint32_t v[3] = {RESULT, k, MEM32(k) + MEM32(k + 4) + MEM32(k + 8) + MEM32(k + 12)}; call(@FIND@, MAP, 3, v); return MEM32(RESULT + 4); }
static uint32_t first_node(void) { return MEM32(MEM32(MAP + 4)); }
static uint32_t next_node(uint32_t n) { return MEM32(n); }
static int is_end(uint32_t n) { return n == MEM32(MAP + 4); }
static void empty_map(uint32_t buckets)
{
    const uint32_t end = ENDS + 0x100, at = take(buckets * 8);
    MEM32(end) = MEM32(end + 4) = end; MEM32(MAP) = 0x3F800000u; MEM32(MAP + 4) = end; MEM32(MAP + 8) = 0;
    for (uint32_t i = 0; i < buckets * 2; i++) MEM32(at + i * 4) = end;
    MEM32(MAP + 0xC) = at; MEM32(MAP + 0x10) = MEM32(MAP + 0x14) = at + buckets * 8; MEM32(MAP + 0x18) = buckets - 1; MEM32(MAP + 0x1C) = buckets;
}
#else
enum { LOCK = 0x84, CACHES = 0x8C, INTERFACE = 0xA0, GENERATIONS = 0xC, STRIDE = 4, MAP = CACHE + 0x1C, AGE = CACHE + 0x34, TOTAL = CACHE + 0x38, LEAST = CACHE + 0x3C, LIMITS = CACHE + 0x40, MAP_SIZE = 0x10, KEY = 4, VALUE = 0x14 };
static uint32_t find(uint32_t k) { call(@FIND@, MAP, 1, &k); return g_eax; }
static uint32_t at_bucket(uint32_t i) { for (; i < (MEM32(MAP + 8) - MEM32(MAP + 4)) / 4; i++) if (MEM32(MEM32(MAP + 4) + i * 4)) return MEM32(MEM32(MAP + 4) + i * 4); return 0; }
static uint32_t first_node(void) { return at_bucket(0); }
static uint32_t next_node(uint32_t n) { return MEM32(n) ? MEM32(n) : at_bucket((MEM32(n + 4) + MEM32(n + 8) + MEM32(n + 12)) % ((MEM32(MAP + 8) - MEM32(MAP + 4)) / 4) + 1); }
static int is_end(uint32_t n) { return !n; }
static void empty_map(uint32_t buckets)
{
    const uint32_t at = take(buckets * 4);
    for (uint32_t i = 0; i < buckets; i++) MEM32(at + i * 4) = 0;
    MEM32(MAP + 4) = at; MEM32(MAP + 8) = MEM32(MAP + 12) = at + buckets * 4; MEM32(MAP + 0x10) = 0;
}
#endif

static void add(uint32_t references)     /* the loader's way: through the manager, under its lock */
{
    const uint32_t i = resources++, r = RESOURCE(i), k = KEYS + 0x20 * (running == LOADER), v[2] = {k, r};
    MEM32(r) = TABLES; MEM32(r + 4) = 0; MEM32(r + 8) = i;
    for (uint32_t j = 0; j < 4; j++) MEM32(k + j * 4) = KEY_OF(i, j);
    call(@INSERT@, MANAGER, 2, v); MEM32(r + 4) += references - 1;
}
static uint32_t to_add, flushes;
static void loader_adds(void) { for (uint32_t i = 0; i < to_add; i++) add(1 + (i & 1)); }
static void main_trims(void) { for (int i = 0; i < repeats; i++) call(flushes ? @FLUSH@ : @TRIM@, MANAGER + INTERFACE, 0, 0); }

static void begin(uint32_t buckets, uint32_t first, uint32_t ripe)
{
    memset(guest_memory + 0x10000u, 0, HEAP - 0x10000u); memset(freed, 0, sizeof freed); memset(size_of, 0, sizeof size_of); memset(gone, 0, sizeof gone);
    g_stp = g_stbuf + X87_CENTRE; top = HEAP; resources = owner = depth = offers = steps = waited = used = 0; nested = done = watching = double_free = 0; recomp_yield_hook = 0; g_backedges = 0;
    for (uint32_t i = 0; i < 0x200; i += 4) MEM32(TABLES + i) = METHOD(0xFFF);
    MEM32(TABLES + 4) = METHOD(2); MEM32(TABLES + 8) = METHOD(3); MEM32(TABLES + 0xC) = METHOD(4); MEM32(TABLES + 0x10) = METHOD(5); MEM32(TABLES + 0x2C) = METHOD(6);
    MEM32(TABLES + 0x100 + 0x2C) = METHOD(7); MEM32(TABLES + 0x100 + 0x20) = METHOD(8); MEM32(TABLES + 0x100 + 0x44) = METHOD(9); MEM32(TABLES + 0x100 + 0x5C) = METHOD(10);
    MEM32(TABLES + 0x204) = METHOD(0); MEM32(TABLES + 0x208) = METHOD(1);
    MEM32(MANAGER + LOCK) = TABLES + 0x200; MEM32(MANAGER + INTERFACE + 0x38) = CACHE; MEM32(CACHE) = TABLES + 0x100;
    MEM32(MANAGER + CACHES) = ENDS; MEM32(ENDS) = MEM32(ENDS + 4) = ENDS + 0x10; MEM32(ENDS + 0x10) = MEM32(ENDS + 0x14) = ENDS; MEM32(ENDS + 0x18) = CACHE;
    for (uint32_t i = 0; i < 4; i++) { const uint32_t end = ENDS + 0x40 + i * 0x20; MEM32(end) = MEM32(end + 4) = end; MEM32(CACHE + GENERATIONS + i * STRIDE) = end; }
    for (uint32_t i = 0; i < 16; i++) MEM8(SETTINGS + 0x18 + i) = 3;    /* visits until a resource moves to the next generation */
    MEM32(LIMITS) = SETTINGS; MEM32(LEAST) = 0;
@CONSTANTS@
    empty_map(buckets);
    guest_switch(MAIN); g_esp = START_SP;
    for (uint32_t i = 0; i < first; i++) add(i % 3 ? 1 : 2);
    int keep = repeats; repeats = 1;
    for (uint32_t i = 0, f = flushes; i < ripe; i++) { flushes = 0; main_trims(); flushes = f; if (i + 1 < ripe) for (uint32_t r = 0; r < resources; r++) MEM32(RESOURCE(r) + 4) += !gone[r]; }
    for (uint32_t r = 0; ripe > 1 && r < resources; r++) MEM32(RESOURCE(r) + 4) -= (ripe - 1) * !gone[r];
    repeats = keep; destructors = under_lock = 0;
}
/* Map and lists tell the same story, and every resource is in the cache once or was released once. */
static const char *verdict(void)
{
    static uint32_t listed[MAX_RESOURCES]; uint32_t in_lists = 0, in_map = 0, left = 4096;
    memset(listed, 0, sizeof listed);
    for (uint32_t i = 0; i < JUNK_SIZE; i += 4) if (MEM32(JUNK + i) != JUNK) return "wrote through an old pointer";
    if (owner || depth) return "the lock stays taken";
    if (double_free) return "freed what is no block";
    for (uint32_t g = 0; g < 4; g++) {
        const uint32_t end = MEM32(CACHE + GENERATIONS + g * STRIDE); uint32_t back = end;
        for (uint32_t n = MEM32(end); n != end; back = n, n = MEM32(n), in_lists++) {
            const uint32_t i = (MEM32(n + 8) - RESOURCE(0)) / 0x20;
            if (!left-- || n < HEAP || n >= top || freed[n / 16] || MEM32(n + 4) != back) return "broken generation list";
            if (MEM32(n + 8) < RESOURCE(0) || i >= resources || gone[i] || listed[i]) return "wrong resource in a list";
            listed[i] = n;
        }
    }
    for (uint32_t n = first_node(); !is_end(n); n = next_node(n), in_map++) {
        if (!left-- || n < HEAP || n >= top || freed[n / 16]) return "freed or endless map nodes";
        const uint32_t i = MEM32(n + KEY + 8);
        if (i >= resources || !listed[i] || MEM32(n + VALUE) != listed[i]) return "map entry without its resource";
        if (find(n + KEY) != n) return "map entry that is not found, or a key twice";
    }
    if (in_map != in_lists || in_map != MEM32(MAP + MAP_SIZE) || in_lists != MEM32(TOTAL)) return "different counts";
    for (uint32_t i = 0; i < resources; i++) if (!listed[i] == !gone[i] || gone[i] > 1) return "resource lost or released twice";
    return 0;
}
int main(int argc, char **argv)
{
    const uint32_t enough = argc > 1 ? (uint32_t)atoi(argv[1]) : 0;     /* faults to stop at: a damaged map may not end */
    uint32_t cases = 0, bad = 0, removed = 0, waits = 0; const char *why = "";
    guest_memory = calloc(1, SPACE);
    for (uint32_t i = 0; i < JUNK_SIZE; i += 4) MEM32(JUNK + i) = JUNK;
    for (uint32_t plan = 0; plan < 96 && (!enough || bad < enough); plan++) {
        const int loader_first = plan & 1; const uint32_t roomy = plan >> 1 & 1, ripe = (plan >> 3) % 3; const uint32_t kind = (plan >> 3) / 3;
        flushes = plan >> 2 & 1; to_add = kind & 1 ? 9 : 1; repeats = kind & 2 ? 3 : 1;
        for (turn = 0;; turn++) {
            begin(roomy ? 64 : 8, roomy ? 10 : 8, ripe);
            const char *fault = 0; int out = setjmp(all_out);
            if (!out) {
                other_work = loader_first ? main_trims : loader_adds;
                guest_switch(loader_first ? LOADER : MAIN);
                recomp_yield_hook = on_loop; g_backedges = RECOMP_YIELD_EVERY - 1u; watching = 1;
                if (loader_first) loader_adds(); else main_trims();
                watching = 0; recomp_yield_hook = 0; g_backedges = 0;
                const int in_time = done;
                if (!done) { guest_switch(loader_first ? MAIN : LOADER); other_work(); }
                guest_switch(MAIN); g_esp = START_SP;
                fault = verdict(); cases++; removed += destructors; waits += waited;
                if (!fault && under_lock) fault = "destructor under the lock";
                if (fault) { bad++; why = fault; }
                if (!in_time && turn >= offers) break;
            } else { watching = nested = 0; recomp_yield_hook = 0; g_backedges = 0; bad++; cases++; why = "endless loop"; memset(guest_memory + HEAP, 0, HEAP_END - HEAP); }
            for (uint32_t i = 0; fault && i < JUNK_SIZE; i += 4) MEM32(JUNK + i) = JUNK;
            if (enough && bad >= enough) break;
            if (turn > 100000) { puts("too many offers"); exit(3); }
        }
    }
    printf("%u|%u|%u|%u|%s\n", cases, bad, removed, waits, why); return 0;
}
'''


def unit(generated, module, va):
    """The generated file with this function."""
    head = b'\nvoid sub_%s(void) {' % va.encode()
    found = [t for t in (p.read_bytes() for p in sorted((generated / GAMES[module][0]).glob('*%s*.c' % va[:3]))) if head in t]
    assert len(found) == 1, (module, va, len(found))
    return found[0]


def body(text, va):
    m = re.search(rb'\nvoid sub_%s\(void\) \{.*?\n\}\r?\n' % va.encode(), text, re.S)
    return m[0].replace(b'\r\n', b'\n').decode('latin-1')


def lifted(generated, module, repaired):
    parts = GAMES[module][1]
    distance, managers, trim = B.CACHE_LOCKS[module]
    assert {*managers, trim[0]} == {parts['trim'], parts['flush'], parts['cache_trim']}
    texts = []
    for part, va in parts.items():
        if part in STUBS or part in CODE_STUBS:
            continue
        raw = unit(generated, module, va)
        text = B.heaptrack_calls(raw)
        text = B.cache_locks(text, module) if repaired else text
        kept = b''.join(line for line in text.splitlines(True) if b'/* cache_locks */' not in line)
        assert kept == B.heaptrack_calls(raw), 'more than whole lines were added'
        texts.append(body(text, va))
    return '\n'.join(texts)


def host_functions():
    text = (B.ROOT / 'android/host/threads.c').read_text(encoding='utf-8')
    m = re.search(r'void s2_cache_lock\(uint32_t lock\);.*?\nvoid s2_cache_released\(uint32_t lock\)\n\{.*?\n\}\n', text, re.S)
    return m[0]


def constants(text):
    """High addresses of Legacy's data get a place in the test's memory."""
    where, lines = {}, []
    def place(m):
        value = -int(m[1], 16) & 0xFFFFFFFF if m[1] else int(m[2], 16)
        at = where.setdefault(value & ~15, 0x17000 + 16 * len(where)) + (value & 15)
        return '0x%Xu' % at
    text = re.sub(r'\(-0x([0-9A-F]{8})\)|(?<=MEM32\()0x(A[0-9A-F]{7})u?(?=\))', place, text)
    for value, at in where.items():
        if value == 0xA0D9B740:     # {0.0, 2^32}, the correction of an unsigned number
            lines.append('    MEM32(0x%X) = 0x41F00000u;' % (at + 12))
        elif value == 0xA0D9A1D0:   # import table: HeapAlloc
            lines.append('    MEM32(0x%X) = METHOD(11);' % (at + 8))
    return text, '\n'.join(lines)


def program(out, generated, module, repaired):
    parts = GAMES[module][1]
    name = '%s-%s' % (module, 'repaired' if repaired else 'lifted')
    text, places = constants(lifted(generated, module, repaired))
    names = set(re.findall(r'\bsub_[0-9A-F]{8}\b', text))
    known = {'sub_' + va for va in parts.values()}
    stubs = ''.join('void %s(void);\n' % n for n in sorted(known))
    stubs += ''.join('void sub_%s(void) { %s }\n' % (va, STUBS[part]) for part, va in parts.items() if part in STUBS)
    stubs += ''.join('void %s(void) { puts("%s"); exit(5); }\n' % (n, n) for n in sorted(names - known))
    own = ''.join('void sub_%s(void) { %s }\n' % (va, CODE_STUBS[part]) for part, va in parts.items() if part in CODE_STUBS)
    (out / (name + '-code.c')).write_text(
        ''.join('#include <%s.h>\n' % h for h in ('math', 'setjmp', 'stdint', 'stdio', 'stdlib', 'string')) +
        '#define __aarch64__ 1\nextern uint8_t *guest_memory;\n#define VOID_GUEST_BASE ((uintptr_t)guest_memory)\n'
        '#define RECOMP_GENERATED_CODE\n#define RECOMP_LOCAL_REGS\n#include "recomp_types.h"\n#undef __aarch64__\nvoid offer(void);\n'
        + ''.join('void %s(void);\n' % n for n in sorted(names | known)) + text + own, encoding='latin-1')
    harness = HARNESS.replace('@STUBS@', stubs).replace('@HOST@', host_functions()).replace('@CONSTANTS@', places)
    for part in ('cache_insert', 'cache_flush', 'cache_trim', 'find', 'insert', 'flush', 'trim'):
        harness = harness.replace('@%s@' % part.upper(), 'sub_' + parts[part])
    (out / (name + '.c')).write_text(('#define LEGACY 1\n' if module == 'sims2' else '') + harness, encoding='utf-8')
    exe = out / (name + '.exe')
    zig_build.run(['zig', 'cc', '-target', 'x86_64-windows-gnu', '-O2', '-w', '-fno-strict-aliasing', '-I' + str(B.ROOT / 'android/runtime'),
                   str(out / (name + '.c')), str(out / (name + '-code.c')), '-o', str(exe)], check=True)
    return exe


def run(exe, *faults):
    try:
        r = subprocess.run([str(exe), *faults], capture_output=True, text=True, timeout=300)
    except subprocess.TimeoutExpired:
        return None, 'it does not end'
    if r.returncode:
        return None, 'exit %08X %s' % (r.returncode & 0xFFFFFFFF, r.stdout[-200:].strip())
    *numbers, why = r.stdout.strip().split('|')
    return [int(n) for n in numbers], why


def rules(generated):
    for module, (distance, managers, trim) in B.CACHE_LOCKS.items():
        added = sum(B.cache_locks(p.read_bytes(), module).count(b'/* cache_locks */') for p in (generated / GAMES[module][0]).glob('*.c'))
        assert added == 7, (module, added)     # two lines each in trim and flush, three in the cache's trim
        for va, slot, first in [(v, row[2], row[0]) for v, row in managers.items()] + [(trim[0], '0x8', trim[1])]:
            raw = unit(generated, module, va)
            at = raw.index(b'\nvoid sub_%s(void) {' % va.encode())
            call = re.search(rb'RECOMP_ICALL\(MEM32\(e[a-d]x \+ %s\)\);' % slot.encode(), raw[at:])[0]
            for old, new in ((call, b''), (call, call * 2), (b'/* 0x%s: ' % first.encode(), b'/* 0x00000000: '), (b'\nvoid sub_%s(' % va.encode(), b'\nvoid sub_00000000(')):
                try:
                    B.cache_locks(raw[:at] + raw[at:].replace(old, new, 1), module)
                except ValueError:
                    continue
                raise AssertionError('a changed body passes: ' + va)
    tools = Path(__file__).resolve().parent
    for tool, needed in (('build_android.py', 'text = cache_locks(text, module)'), ('build_petstories_module.py', 'text = build.cache_locks(text, "petstories")'),
                         ('build_lifestories_module.py', 'text = build.cache_locks(text, "lifestories")'), ('share_lifted.py', '"cache_locks"')):
        assert (tools / tool).read_text(encoding='utf-8').count(needed) == 1, tool


def profile_hashes(out, generated, module):
    """clang keeps trained counts only for a body whose control structure has the trained hash."""
    result = []
    for repaired in (False, True):
        source = out / ('hash-%s-%d.c' % (module, repaired))
        text = lifted(generated, module, repaired)
        source.write_text('#define RECOMP_GENERATED_CODE\n#define RECOMP_LOCAL_REGS\n#include "recomp_types.h"\n' +
                          ''.join('void %s(void);\n' % n for n in sorted(set(re.findall(r'\bsub_[0-9A-F]{8}\b', text)))) + text, encoding='latin-1')
        ir = {}
        for target in ('aarch64-linux-android29', 'armv7a-linux-androideabi29'):
            r = subprocess.run([str(B.CLANG), '--target=' + target, '-O1', '-w', '-fprofile-instr-generate', '-S', '-emit-llvm', '-o', '-',
                                '-I' + str(B.ROOT / 'android/runtime'), str(source)], check=True, capture_output=True, text=True)
            ir[target] = sorted(re.findall(r'@__profd_(sub_\w+) = [^{]*\{[^{]*\} \{ i64 -?\d+, i64 (-?\d+)', r.stdout))
            assert ir[target], 'no profile records in the test build'
        result.append(ir)
    assert result[0] == result[1], (module, result)


def main():
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--generated', type=Path, default=B.ROOT / 'generated')
    a = parser.parse_args()
    rules(a.generated)
    with tempfile.TemporaryDirectory(prefix='s2-cache-') as tmp:
        out = Path(tmp)
        for module in GAMES:
            old, how = run(program(out, a.generated, module, False), '10')
            assert old and old[1] == 10, ('the check does not see the fault', module, how)
            print('%-11s as lifted: 10 damaged caches in %d interruptions (last: %s)' % (module, old[0], how))
            new, why = run(program(out, a.generated, module, True))
            assert new and not new[1], (module, new, why)
            print('%-11s with the lock: 0 of %d; %d resources released, none under the lock; %d times the other thread had to wait' % (module, new[0], new[2], new[3]))
            assert new[2] and new[3], 'nothing was tried'
            profile_hashes(out, a.generated, module)
    print('PASS')


if __name__ == '__main__':
    main()
