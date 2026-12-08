/* Shared children-first window search. The probe never mutates guest memory;
 * the ordinary walk keeps the exact edition-specific frames across callbacks. */
#define RECOMP_GENERATED_CODE
#define RECOMP_LOCAL_REGS
#define RECOMP_CALLER_VA (binding->entry)
#include "recomp_types.h"
#include "sims2_window_search.h"
#include <stdlib.h>
#if defined(VOID_ANDROID_APP)
#include <pthread.h>
#endif
#include <string.h>
void void_log(const char *fmt, ...);
int void_vm_readable(uint32_t, uint32_t), void_vm_writable(uint32_t, uint32_t);

/* App builds supply the VM map. Standalone embedders can opt in with
 * S2_WINDOW_SNAPSHOT_VM when they also supply the token and host allocator. */
#if !defined(VOID_ANDROID_APP) && !defined(S2_WINDOW_SNAPSHOT_VM)
#define SNAPSHOT_VM_AVAILABLE 0
static uint64_t snapshot_generation(void) { return 0; }
#else
#define SNAPSHOT_VM_AVAILABLE 1
extern uint64_t void_vm_generation(void);
#if defined(VOID_ANDROID_APP)
extern int void_vm_snapshot_safe(uint32_t);
#endif
#define snapshot_generation void_vm_generation
#endif
typedef struct window_snapshots window_snapshots;
typedef s2_window_visits visits;
/* Cooperative handoff requires TLS,
 * with independent slots even if editions are exercised on the same thread. */
static _Thread_local struct { uint32_t sp; visits count; window_snapshots *snapshots; } active_games[2];
enum fast_status { FAST_OK, FAST_METHOD, FAST_MEMORY, FAST_RING, FAST_ALIAS,
                   FAST_DEPTH, FAST_LIMIT, FAST_YIELD, FAST_STATUS_COUNT };

static int overlaps_word(uint32_t word, uint32_t first, unsigned bytes)
{
    return word - (first - 3) < bytes + 3;
}
static void native_active(const s2_window_binding *binding, unsigned *reported, const char *name)
{
    if (!__atomic_load_n(reported, __ATOMIC_RELAXED) &&
        !__atomic_exchange_n(reported, 1u, __ATOMIC_RELAXED))
        void_log("[native] %s %s active", binding->edition, name);
}
static void flush_rows(const s2_window_binding *binding, s2_window_state *state)
{
    for (unsigned i = 0; i < state->used; ++i) {
        void_log("[native] %s winsearch frame=%u root=%08x id=%08x searches=%u nodes=%u hits=%u misses=%u opaque=%u foreign=%u",
                 binding->edition, state->frame, state->rows[i].root, state->rows[i].id,
                 state->rows[i].hits + state->rows[i].misses + state->rows[i].opaque,
                 state->rows[i].nodes, state->rows[i].hits, state->rows[i].misses,
                 state->rows[i].opaque, state->rows[i].foreign);
    }
    state->used = 0;
}
void s2_window_present(const s2_window_binding *binding, s2_window_state *state, unsigned next_frame)
{
    if (state->count_mode == 1) {
        flush_rows(binding, state);
        if (state->fast_enabled) {
            unsigned *h = state->histogram, aborts = 0;
            for (unsigned i = 1; i < FAST_STATUS_COUNT; ++i) aborts += h[i];
            if (h[FAST_OK] || aborts)
                void_log("[native] %s fastwalk frame=%u successes=%u aborts=%u method=%u memory=%u ring=%u alias=%u depth=%u limit=%u yield=%u snapshot_hits=%u snapshot_misses=%u snapshot_invalid=%u snapshot_fills=%u",
                         binding->edition, state->frame, h[0], aborts, h[1], h[2], h[3], h[4], h[5], h[6], h[7],
                         state->snapshot_counts[0], state->snapshot_counts[1],
                         state->snapshot_counts[2], state->snapshot_counts[3]);
            memset(h, 0, sizeof state->histogram);
            memset(state->snapshot_counts, 0, sizeof state->snapshot_counts);
        }
    }
    state->frame = next_frame;
}
static void record_search(const s2_window_binding *binding, s2_window_state *state,
                          visits count, uint32_t root, uint32_t id, int opaque)
{
    unsigned i = 0;
    while (i < state->used && (state->rows[i].root != root || state->rows[i].id != id)) ++i;
    if (i == state->used) {
        if (state->used == sizeof state->rows / sizeof state->rows[0]) {
            flush_rows(binding, state);
            i = 0;
        }
        memset(&state->rows[i], 0, sizeof state->rows[i]);
        state->rows[i].root = root;
        state->rows[i].id = id;
        ++state->used;
    }
    state->rows[i].nodes += count.nodes;
    state->rows[i].foreign += count.foreign;
    if (opaque) ++state->rows[i].opaque;
    else if (g_eax) ++state->rows[i].hits;
    else ++state->rows[i].misses;
}

static void window_walk(const s2_window_binding *binding, visits *count)
{
    uint32_t _flag_k, _flag_a, _flag_b, _cf;
    unsigned depth = 0;
    const int base = binding->base_frame;
    RECOMP_REGS_LOCALS
enter_window:
    if (count) ++count->nodes;
    RECOMP_ENTER(binding->entry);
    if (base) {
        PUSH32(esp, ecx);
        PUSH32(esp, ebx);
        PUSH32(esp, ebp);
        PUSH32(esp, esi);
        PUSH32(esp, edi);
        ebp = ecx;
        ebx = 0;
        _flag_k = FK_TEST; _flag_a = _flag_b = _cf = 0;
        /* Preserve CALL's scratch write before the helper reads owner+54.
         * The helper remains a direct lifted call, including on aliases. */
        RECOMP_CALL_RUN(binding->pin_fn());
        RECOMP_FLAGS_IN();
        MEM32(esp + 0x10) = eax;
        edi = MEM32(eax);
        esi = MEM32(edi);
    } else {
        PUSH32(esp, ebp);
        ebp = esp;
        PUSH32(esp, ecx);
        PUSH32(esp, ecx);
        MEM32(ebp - 4) = 0;
        PUSH32(esp, ebx);
        PUSH32(esp, esi);
        esi = MEM32(ecx + 0x54);
        ebx = MEM32(esi);
        ++MEM32(esi + 4);
        PUSH32(esp, edi);
        edi = MEM32(ebx);
        MEM32(ebp - 8) = ecx;
    }
    for (;;) {
        _flag_k = FK_CMP;
        _flag_a = base ? esi : edi; _flag_b = base ? edi : ebx; _cf = _flag_a < _flag_b;
        if (binding->entry_backedge) { RECOMP_BACKEDGE(); }
        if (_flag_a == _flag_b) break;
        ecx = MEM32((base ? esi : edi) + 8);
        if (base) { PUSH32(esp, MEM32(esp + 0x18)); }
        else { PUSH32(esp, MEM32(ebp + 8)); }
        eax = MEM32(ecx);
        uint32_t target = MEM32(eax + 0x9C);
        recomp_func_t method;
        RECOMP_ICALL_RECORD(target);
        RECOMP_RESOLVE_CACHED(target, method);
        PUSH32(esp, RECOMP_RETADDR);
        RECOMP_FLAGS_OUT();
        if (target == binding->entry && method == binding->search_fn) {
            ++depth;
            goto enter_window;
        }
        if (count) ++count->foreign;
        RECOMP_REGS_OUT();
        method();
        RECOMP_REGS_IN();
child_returned:
        g_cur_func = binding->entry;
        _flag_k = FK_TEST; _flag_a = _flag_b = eax; _cf = 0;
        if (base) ebx = eax;
        else MEM32(ebp - 4) = eax;
        if (eax) break;
        if (base) {
            esi = MEM32(esi);
            _flag_k = FK_CMP; _flag_a = esi; _flag_b = edi; _cf = esi < edi;
            RECOMP_BACKEDGE();
            if (esi == edi) break;
        } else edi = MEM32(edi);
    }
    uint32_t list;
    if (base) {
        /* Both an empty ring and a completed child path use this saved list. */
        eax = MEM32(esp + 0x10);
        list = eax;
        PUSH32(esp, eax);
        ecx = ebp;
    } else {
        ecx = MEM32(ebp - 8);
        list = esi;
        PUSH32(esp, esi);
    }
    PUSH32(esp, RECOMP_RETADDR);
    uint32_t counter = list + binding->readers_offset;
    if (overlaps_word(counter, esp - 4, 12) || overlaps_word(ecx + 0x54, esp - 4, 4) ||
        overlaps_word(counter, ecx + 0x54, 4) ||
        (MEM32(counter) == 1 && MEM32(ecx + 0x54) != list)) {
        RECOMP_FLAGS_OUT();
        RECOMP_REGS_OUT();
        binding->release_fn();
        RECOMP_REGS_IN();
    } else {
        RECOMP_ENTER(binding->release);
        if (base) { PUSH32(esp, ebx); }
        else { PUSH32(esp, edi); }
        --MEM32(counter);
        if (base) ebx = POP32_VAL(esp);
        else edi = POP32_VAL(esp);
        esp += 8;
    }
    g_cur_func = binding->entry;
    _flag_k = base ? FK_TEST : FK_CMP;
    _flag_a = base ? ebx : MEM32(ebp - 4); _flag_b = base ? ebx : 0; _cf = 0;
    if (!_flag_a) {
        if (base) { eax = MEM32(ebp); ecx = ebp; }
        else { esi = ecx = MEM32(ebp - 8); eax = MEM32(esi); }
        uint32_t target = MEM32(eax + 0x138);
        recomp_func_t method;
        RECOMP_ICALL_RECORD(target);
        RECOMP_RESOLVE_CACHED(target, method);
        PUSH32(esp, RECOMP_RETADDR);
        if (target == binding->getter && method == binding->getter_fn) {
            RECOMP_ENTER(binding->getter);
            eax = MEM32(ecx + 0x10);
            esp += 4;
        } else {
            RECOMP_FLAGS_OUT();
            RECOMP_REGS_OUT();
            method();
            RECOMP_REGS_IN();
        }
        g_cur_func = binding->entry;
        _flag_k = FK_CMP; _flag_a = eax; _flag_b = base ? MEM32(esp + 0x18) : MEM32(ebp + 8); _cf = eax < _flag_b;
        if (eax == _flag_b) {
            if (base) ebx = ebp;
            else MEM32(ebp - 4) = esi;
        }
    }
    if (base) {
        edi = POP32_VAL(esp);
        esi = POP32_VAL(esp);
        ebp = POP32_VAL(esp);
        eax = ebx;
        ebx = POP32_VAL(esp);
        ecx = POP32_VAL(esp);
    } else {
        eax = MEM32(ebp - 4);
        edi = POP32_VAL(esp);
        esi = POP32_VAL(esp);
        ebx = POP32_VAL(esp);
        esp = ebp;
        ebp = POP32_VAL(esp);
    }
    uint32_t ret = MEM32(esp);
    esp += 8;
    RECOMP_FLAGS_OUT();
    if (ret != RECOMP_RETADDR) RECOMP_RET_JUMP(ret);
    if (depth) { --depth; goto child_returned; }
    RECOMP_REGS_OUT();
}

enum { FAST_LEVELS = 64, FAST_LIMIT_N = 200000 };
enum { SNAPSHOT_SLOTS = 32, SNAPSHOT_READS = 32768 };
typedef struct { uint32_t address, value; } snapshot_word;
typedef struct {
    const s2_window_binding *binding;
    uint32_t root, key, esp, result, root_id, final_ecx, final_getter;
    unsigned nodes, edges, used;
    uint64_t generation, age;
    snapshot_word words[SNAPSHOT_READS];
} window_snapshot;
/* CS 005FE7E9 updates eight timer fills through the original 006CC0A6.
 * Sharing is allowed only for that exact caller/stack/ID sequence, the pure
 * E5D705 root getter, the pure 6C889D visibility getter, and already-correct
 * visibility bits (so no setters/callbacks execute). Validate the FULL union
 * of all search dependencies before a segment, refuse searches that may
 * yield, and revalidate after any yield/sequence boundary. Each original
 * helper/getter still executes; only redundant host validation is shared. */
enum { TIMER_FIRST_ID = 0xb1e1e100u, TIMER_KEYS = 8, TIMER_GROUPS = 4, TIMER_HASH = 65536 };
typedef struct {
    uint32_t result, root_id, final_ecx, final_getter;
    unsigned nodes, edges;
} timer_result;
typedef struct {
    uint32_t root, helper_sp, actor, dispatch;
    uint64_t generation, age;
    unsigned complete, failed, failed_frame;
    timer_result entries[TIMER_KEYS];
    window_snapshot plan;
} timer_group;
typedef struct {
    timer_group *group;
    unsigned active, inside, replay, index, clock_index, captured;
    uint32_t expected, after_search;
} timer_phase;

struct window_snapshots {
    uint64_t clock;
    snapshot_word recording[SNAPSHOT_READS];
    window_snapshot slots[SNAPSHOT_SLOTS];
    timer_group timers[TIMER_GROUPS];
    timer_phase timer;
    uint64_t timer_seen[TIMER_HASH];
    unsigned timer_seen_epoch;
};
_Static_assert(sizeof(window_snapshots) <= 0xa00000, "bounded window snapshot pool");
/* C TLS destroys the pointer, not the pool it owns. App threads can exit
 * after any search, including one unwound by a guest exception. */
#if defined(VOID_ANDROID_APP)
static pthread_once_t snapshot_key_once = PTHREAD_ONCE_INIT;
static pthread_key_t snapshot_key;
static int snapshot_key_error;
static void snapshot_key_init(void)
{
    snapshot_key_error = pthread_key_create(&snapshot_key, free);
}
#endif
static window_snapshots *snapshot_pool_alloc(void)
{
#if defined(VOID_ANDROID_APP)
    if (pthread_once(&snapshot_key_once, snapshot_key_init) || snapshot_key_error) return NULL;
#endif
    window_snapshots *pool = calloc(1, sizeof *pool);
#if defined(VOID_ANDROID_APP)
    if (pool && pthread_setspecific(snapshot_key, pool)) { free(pool); return NULL; }
#endif
    return pool;
}

/* A probe executes no callback or cooperative yield. Its anonymous-backing
 * check can therefore share the last page until this one probe returns.
 * Persistent snapshots keep their existing VM epoch and permission guards. */
static int probe_cache_enabled = 1;
void s2_window_probe_cache(int enabled) { probe_cache_enabled = enabled != 0; }
static int timer_plan_enabled = 1;
void s2_window_timer_plan(int enabled)
{
    timer_plan_enabled = enabled != 0;
    window_snapshots *pool = active_games[0].snapshots;
    if (pool) {
        pool->timer.active = pool->timer.inside = 0;
        for (unsigned i = 0; i < TIMER_GROUPS; ++i)
            pool->timers[i].complete = pool->timers[i].failed = 0;
    }
}
typedef struct {
    const s2_window_binding *binding;
    unsigned stack_bytes;
    uint32_t counters[FAST_LEVELS];
    uint32_t writable_page, vtable;
    uint32_t stack_lo, key, result, root_id;
    unsigned nodes, links, edges, budget;
    uint32_t final_ecx, final_getter;
    snapshot_word *recording;
    unsigned reads, safe_only, unsafe;
    uint32_t backing_page;
    timer_result *timer_entries;
    unsigned timer_found;
} probe;

static inline int probe_backing_safe(probe *p, uint32_t address)
{
#if defined(VOID_ANDROID_APP)
    uint32_t page = (address >> 12) + 1;
    if (probe_cache_enabled && p->backing_page == page) return 1;
    if (!void_vm_snapshot_safe(address)) return 0;
    if (probe_cache_enabled) p->backing_page = page;
#else
    (void)p; (void)address;
#endif
    return 1;
}
static inline uint32_t probe_read(probe *p, uint32_t address)
{
    if (p->safe_only) {
        if (!probe_backing_safe(p, address)) { p->unsafe = 1; return 0; }
        if (!p->recording || p->reads == SNAPSHOT_READS) { p->unsafe = 1; return 0; }
    }
    uint32_t value = MEM32(address);
    if (p->recording) {
        /* File truncation can revoke backing without changing the page map.
         * Never retain such addresses for the independent validation loads. */
        if (!(probe_cache_enabled && p->safe_only) && !probe_backing_safe(p, address)) {
            p->recording = NULL;
            p->reads = SNAPSHOT_READS + 1;
            return value;
        }
        if (p->reads < SNAPSHOT_READS)
            p->recording[p->reads++] = (snapshot_word){address, value};
        else { p->recording = NULL; p->reads = SNAPSHOT_READS + 1; }
    }
    return value;
}

/* No dependent guest pointer chase: each address comes from host storage.
 * Eight independent loads share one mismatch branch. A changed batch rejects
 * the snapshot immediately; every recorded word must still match for replay.
 * The scalar QA mode retains the previous full reduction for device A/B. */
static uint32_t snapshot_diff(const window_snapshot *slot, int scalar)
{
    uint32_t diff = 0;
    unsigned i = 0;
    if (!scalar) {
        for (; slot->used - i >= 8; i += 8) {
            uint32_t a = MEM32(slot->words[i].address) ^ slot->words[i].value;
            uint32_t b = MEM32(slot->words[i + 1].address) ^ slot->words[i + 1].value;
            uint32_t c = MEM32(slot->words[i + 2].address) ^ slot->words[i + 2].value;
            uint32_t d = MEM32(slot->words[i + 3].address) ^ slot->words[i + 3].value;
            uint32_t e = MEM32(slot->words[i + 4].address) ^ slot->words[i + 4].value;
            uint32_t f = MEM32(slot->words[i + 5].address) ^ slot->words[i + 5].value;
            uint32_t g = MEM32(slot->words[i + 6].address) ^ slot->words[i + 6].value;
            uint32_t h = MEM32(slot->words[i + 7].address) ^ slot->words[i + 7].value;
            diff = ((a | b) | (c | d)) | ((e | f) | (g | h));
            if (diff) return diff;
        }
    }
    for (; i < slot->used; ++i)
        diff |= MEM32(slot->words[i].address) ^ slot->words[i].value;
    return diff;
}

/* Most neighbouring list fields occupy the same writable page. Cache only
 * a page whose permissions were checked during this uninterrupted walk. */
static inline int accessible(probe *p, uint32_t a, unsigned bytes, int write)
{
    if (a < 0x10000 || (a & 3) || a > UINT32_MAX - bytes ||
        a - (p->stack_lo - bytes + 1) < p->stack_bytes + 8 + bytes - 1) return 0;
    if (a - p->writable_page <= 4096 - bytes) return 1;
    if (write) {
        if (!void_vm_writable(a, bytes)) return 0;
        p->writable_page = a & ~4095u;
        return 1;
    }
    return void_vm_readable(a, bytes);
}

static enum fast_status probe_window(probe *p, unsigned depth, uint32_t obj)
{
    if (p->unsafe) return FAST_MEMORY;
    if (depth == FAST_LEVELS) return FAST_DEPTH;
    if (++p->nodes > FAST_LIMIT_N) return FAST_LIMIT;
    if (p->binding->entry_backedge && ++p->edges > p->budget) return FAST_YIELD;
    if (!accessible(p, obj, 0x58, 0)) return FAST_MEMORY;
    uint32_t vt = probe_read(p, obj), list = probe_read(p, obj + 0x54);
    if (!vt || vt != p->vtable) {
        if (!accessible(p, vt, 0x13c, 0)) return FAST_MEMORY;
        uint32_t getter = probe_read(p, vt + 0x138);
        if (probe_read(p, vt + 0x9c) != p->binding->entry ||
            (getter != p->binding->getter && getter != p->binding->thunk)) return FAST_METHOD;
        p->vtable = vt;
    }
    if (!accessible(p, list, p->binding->readers_offset + 4, 1)) return FAST_MEMORY;
    /* None of the accepted pointers or method VAs equals an admissible
     * unpinned counter. Only the integer ID can alias an active pin. */
    uint32_t readers = probe_read(p, list + p->binding->readers_offset);
    if (readers >= 0x10000 && readers != UINT32_MAX) return FAST_ALIAS;
    uint32_t head = probe_read(p, list);
    if (!accessible(p, head, 8, 0)) return FAST_MEMORY;
    p->counters[depth] = list + p->binding->readers_offset;

    uint32_t prev = head, node = probe_read(p, head);
    while (node != head) {
        if (p->unsafe) return FAST_MEMORY;
        if (++p->links > FAST_LIMIT_N) return FAST_LIMIT;
        if (!accessible(p, node, 12, 0)) return FAST_MEMORY;
        if (probe_read(p, node + 4) != prev) return FAST_RING;
        if (!p->result) {
            enum fast_status status = probe_window(p, depth + 1, probe_read(p, node + 8));
            if (status != FAST_OK) return status;
            if (!p->result && ++p->edges > p->budget) return FAST_YIELD;
        }
        prev = node;
        node = probe_read(p, node);
    }
    if (probe_read(p, head + 4) != prev) return FAST_RING;
    if (!p->result) {
        uint32_t id = probe_read(p, obj + 0x10);
        if ((id < 0x10000 || id == UINT32_MAX) && p->key - id <= depth) {
            for (unsigned i = 0; i < depth; ++i)
                if (p->counters[i] == obj + 0x10) return FAST_ALIAS;
        }
        if (!depth) p->root_id = id;
        if (p->timer_entries) {
            /* All eight timer IDs are large positive integers: none can
             * alias an admissible unpinned reader count. A single full
             * postorder walk has the same prefix at each first match as
             * the independent searches, including node/backedge counts.
             * After the last match, keep the ordinary ancestor ring checks
             * but skip unrelated later subtrees, just as all eight searches
             * would. Missing IDs still require the complete walk. */
            unsigned index = id - TIMER_FIRST_ID;
            if (index < TIMER_KEYS && !p->timer_entries[index].result) {
                p->timer_entries[index] = (timer_result){obj, depth ? 0 : id, 0, 0, p->nodes, p->edges};
                p->timer_found |= 1u << index;
                if (p->timer_found == (1u << TIMER_KEYS) - 1) p->result = obj;
            }
        } else if (id == p->key) p->result = obj;
    }
    return FAST_OK;
}

#ifdef VOID_HAS_CASTAWAY
void sub_00E5D705(void), sub_006C889D(void);
#endif
static int timer_outside_stack(uint32_t address, unsigned bytes, uint32_t sp)
{
    return address >= 0x10000 && address <= UINT32_MAX - bytes &&
           !(address < sp + 64 && address + bytes > sp - 4096);
}
static void timer_abort(window_snapshots *pool, s2_window_state *state, int backoff)
{
    timer_phase *phase = &pool->timer;
    if (backoff) ++state->clock_reject[4];
    if (backoff && phase->group && !phase->replay) {
        phase->group->complete = 0;
        phase->group->failed = 1;
        phase->group->failed_frame = state->frame;
    }
    phase->active = phase->inside = 0;
}
#ifdef VOID_HAS_CASTAWAY
static int timer_methods_valid(void)
{
    recomp_func_t method;
    RECOMP_RESOLVE_CACHED(0x00e5d705u, method);
    if (method != sub_00E5D705) return 0;
    RECOMP_RESOLVE_CACHED(0x006c889du, method);
    if (method != sub_006C889D) return 0;
    const s2_window_binding *b = &s2_cs_window_binding;
    RECOMP_RESOLVE_CACHED(b->entry, method); if (method != b->search_fn) return 0;
    RECOMP_RESOLVE_CACHED(b->getter, method); if (method != b->getter_fn) return 0;
    RECOMP_RESOLVE_CACHED(b->thunk, method); if (method != b->thunk_fn) return 0;
    RECOMP_RESOLVE_CACHED(b->adjust, method); return method == b->adjust_fn;
}
/* Cold plans do not consume guest backedges or execute guest callbacks.
 * Populate all IDs independently, so a regular cooperative yield cannot
 * prevent the large HUD tree from ever reaching a complete cache state. */
static int timer_build_group(window_snapshots *pool, timer_group *group, uint32_t sp)
{
    const s2_window_binding *binding = &s2_cs_window_binding;
    unsigned stack_bytes = binding->frame_stride * FAST_LEVELS + 16;
    uint32_t search_sp = sp - 16;
    if (search_sp < stack_bytes || (search_sp & 3) ||
        !void_vm_writable(search_sp - stack_bytes, stack_bytes) ||
        !void_vm_readable(search_sp, 8)) return 0;
    group->plan.used = 0;
    if (!++pool->timer_seen_epoch) {
        volatile uint64_t *seen = pool->timer_seen;
        for (unsigned i = 0; i < TIMER_HASH; ++i) seen[i] = 0;
        ++pool->timer_seen_epoch;
    }
    group->generation = snapshot_generation(); group->dispatch = g_dispatch_gen;
    if (timer_plan_enabled) memset(group->entries, 0, sizeof group->entries);
    for (unsigned index = 0; index < TIMER_KEYS; ++index) {
        probe p = {0};
        p.binding = binding; p.stack_bytes = stack_bytes; p.stack_lo = search_sp - stack_bytes;
        p.key = TIMER_FIRST_ID + index; p.budget = UINT32_MAX;
        p.recording = pool->recording; p.safe_only = 1;
        if (timer_plan_enabled) p.timer_entries = group->entries;
        if (probe_window(&p, 0, group->root) != FAST_OK || p.unsafe) return 0;
        uint32_t vt = probe_read(&p, p.result ? p.result : group->root);
        p.final_getter = probe_read(&p, vt + 0x138); p.final_ecx = group->root;
        if (p.unsafe || !p.recording) return 0;
        if (timer_plan_enabled) {
            for (unsigned i = 0; i < TIMER_KEYS; ++i) {
                timer_result *entry = &group->entries[i];
                if (!entry->result)
                    *entry = (timer_result){0,p.root_id,0,0,p.nodes,p.edges};
                uint32_t table = probe_read(&p, entry->result ? entry->result : group->root);
                entry->final_getter = probe_read(&p, table + 0x138);
                entry->final_ecx = group->root;
            }
            if (p.unsafe || !p.recording) return 0;
        } else group->entries[index] = (timer_result){p.result,p.root_id,p.final_ecx,p.final_getter,p.nodes,p.edges};
        for (unsigned i = 0; i < p.reads; ++i) {
            snapshot_word word = p.recording[i];
            unsigned bucket = ((word.address >> 2) * 0x9e3779b1u) >> 16;
            unsigned duplicate = 0, insert = UINT32_MAX;
            for (unsigned n = 0; n < 32; ++n, bucket = (bucket + 1) & (TIMER_HASH - 1)) {
                uint64_t seen = pool->timer_seen[bucket];
                if ((unsigned)(seen >> 32) != pool->timer_seen_epoch) { insert = bucket; break; }
                snapshot_word previous = group->plan.words[(unsigned)seen - 1];
                if (previous.address == word.address && previous.value == word.value) { duplicate = 1; break; }
            }
            if (duplicate) continue;
            if (group->plan.used == SNAPSHOT_READS) return 0;
            group->plan.words[group->plan.used++] = word;
            if (insert != UINT32_MAX) pool->timer_seen[insert] = ((uint64_t)pool->timer_seen_epoch << 32) | group->plan.used;
        }
        if (timer_plan_enabled) break;
    }
    if (group->generation != snapshot_generation() || group->dispatch != g_dispatch_gen ||
        snapshot_diff(&group->plan, 0)) return 0;
    group->complete = 1; group->failed = 0;
    return 1;
}
static int timer_visible(uint32_t window, unsigned wanted, uint32_t sp)
{
    if (!window) return 1;
    if (window > UINT32_MAX - 0xdc || !void_vm_readable(window, 4) ||
        !timer_outside_stack(window + 0xd8, 4, sp) || !void_vm_readable(window + 0xd8, 4)) return 0;
#if defined(VOID_ANDROID_APP)
    if (!void_vm_snapshot_safe(window + 0xd8)) return 0;
#endif
    uint32_t table = MEM32(window);
    if (table > UINT32_MAX - 0x14c || !timer_outside_stack(table + 0x148, 4, sp) ||
        !void_vm_readable(table + 0x148, 4) || MEM32(table + 0x148) != 0x006c889du) return 0;
#if defined(VOID_ANDROID_APP)
    if (!void_vm_snapshot_safe(table + 0x148)) return 0;
#endif
    return (MEM32(window + 0xd8) & 1u) == wanted;
}
#endif
void s2_window_clock_enter(void)
{
#ifdef VOID_HAS_CASTAWAY
    window_snapshots *pool = active_games[0].snapshots;
    if (!pool) return;
    timer_phase *phase = &pool->timer;
    s2_window_state *state = &s2_cs_window_state;
    phase->inside = 0;
    if (!state->clock_mode) {
        const char *mode = getenv("PORT_WINDOW_CLOCK_BATCH");
        state->clock_mode = mode && !strcmp(mode, "off") ? -1 : mode && !strcmp(mode, "verify") ? 2 : 1;
    }
    if (state->clock_mode < 1) { timer_abort(pool, state, 0); return; }
    uint32_t sp = g_esp, actor = g_ebx, index = g_edi;
    if (state->clock_mode < 1 || !state->fast_enabled || state->snapshot_mode < 1 ||
        g_cur_func != 0x005fe7e9u || sp < 8192 || sp > UINT32_MAX - 64 ||
        index >= TIMER_KEYS || g_ebp >= TIMER_KEYS || g_ecx != actor ||
        !void_vm_readable(sp, 20) || MEM32(sp) != RECOMP_RETADDR ||
        MEM32(sp + 8) != TIMER_FIRST_ID + index || MEM32(sp + 16) != 0 ||
        MEM8(sp + 12) != (index <= g_ebp) ||
        !timer_outside_stack(actor, 12, sp) || !void_vm_readable(actor, 12)) {
        ++state->clock_reject[0]; timer_abort(pool, state, 0); return;
    }
    uint32_t root = MEM32(sp + 4), table = MEM32(actor);
    if (MEM32(actor + 8) != root || table > UINT32_MAX - 0x40 ||
        !timer_outside_stack(table + 0x3c, 4, sp) || !void_vm_readable(table + 0x3c, 4) ||
        MEM32(table + 0x3c) != 0x00e5d705u || !timer_methods_valid()) {
        ++state->clock_reject[1]; timer_abort(pool, state, 0); return;
    }
#if defined(VOID_ANDROID_APP)
    if (!void_vm_snapshot_safe(actor) || !void_vm_snapshot_safe(actor + 8) ||
        !void_vm_snapshot_safe(table + 0x3c)) { timer_abort(pool, state, 0); return; }
#endif
    ++state->clock_reject[7];
    /* A changed edge count marks a cooperative yield boundary. Revalidate
     * the entire group before resuming at any later timer ID. */
    int continuing = index && phase->active && phase->index == index && phase->expected == g_backedges &&
        phase->clock_index == g_ebp && phase->group->root == root && phase->group->helper_sp == sp &&
        phase->group->actor == actor && phase->group->dispatch == g_dispatch_gen &&
        phase->group->generation == snapshot_generation();
    if (!continuing) {
        phase->active = 0;
        timer_group *group = NULL;
        for (unsigned i = 0; i < TIMER_GROUPS; ++i) {
            timer_group *candidate = &pool->timers[i];
            if (candidate->root == root && candidate->helper_sp == sp && candidate->actor == actor) { group = candidate; break; }
        }
        if (!group) {
            if (index) return;
            group = &pool->timers[0];
            for (unsigned i = 0; i < TIMER_GROUPS; ++i) {
                if (!pool->timers[i].root) { group = &pool->timers[i]; break; }
                if (pool->timers[i].age < group->age) group = &pool->timers[i];
            }
            group->complete = group->failed = 0;
            group->root = root; group->helper_sp = sp; group->actor = actor;
        }
        uint64_t generation = snapshot_generation();
        if (group->generation != generation || group->dispatch != g_dispatch_gen) group->complete = group->failed = 0;
        if (group->complete && (snapshot_diff(&group->plan, 0) || generation != snapshot_generation())) {
            group->complete = 0; group->failed = 1; group->failed_frame = state->frame; return;
        }
        if (!group->complete) {
            if (index || (group->failed && state->frame - group->failed_frame < 8)) return;
            if (!timer_build_group(pool, group, sp)) {
                group->failed = 1; group->failed_frame = state->frame; ++state->clock_reject[4]; return;
            }
            ++state->clock_counts[2];
        }
        /* A search that may yield keeps its ordinary path. The next helper
         * revalidates the full union before sharing a new read-only segment. */
        if (recomp_yield_hook && (g_backedges >= RECOMP_YIELD_EVERY ||
            group->entries[index].edges > RECOMP_YIELD_EVERY - 1 - g_backedges)) { ++state->clock_reject[2]; return; }
        for (unsigned i = 0; i < TIMER_KEYS; ++i)
            if (!timer_visible(group->entries[i].result, i <= g_ebp, sp)) { ++state->clock_reject[3]; return; }
        int replay = 1;
        ++state->clock_counts[1];
        group->age = ++pool->clock;
        phase->group = group; phase->clock_index = g_ebp; phase->replay = replay;
        phase->index = index; phase->expected = g_backedges; phase->active = 1;
    }
    phase->inside = 1; phase->captured = 0;
#endif
}
void s2_window_clock_leave(void)
{
#ifdef VOID_HAS_CASTAWAY
    window_snapshots *pool = active_games[0].snapshots;
    if (!pool || !pool->timer.inside) return;
    timer_phase *phase = &pool->timer;
    s2_window_state *state = &s2_cs_window_state;
    if (!phase->active || !phase->captured || g_backedges != phase->after_search ||
        g_esp != phase->group->helper_sp + 4 || g_ebp != phase->clock_index ||
        g_ebx != phase->group->actor || g_edi != phase->index) {
        timer_abort(pool, state, 1); return;
    }
    phase->inside = 0; phase->expected = g_backedges + 1;
    if (++phase->index == TIMER_KEYS) phase->active = 0;
#endif
}
static int timer_search_matches(window_snapshots *pool, const s2_window_binding *binding, const probe *p)
{
    timer_phase *phase = &pool->timer;
    return !binding->base_frame && phase->active && phase->inside && phase->index < TIMER_KEYS &&
           g_cur_func == 0x006cc0a6u && g_esp == phase->group->helper_sp - 16 &&
           g_ebp == phase->group->helper_sp - 4 && g_ecx == phase->group->root &&
           p->key == TIMER_FIRST_ID + phase->index && g_backedges == phase->expected &&
           phase->group->generation == snapshot_generation() && phase->group->dispatch == g_dispatch_gen;
}
static int timer_search_try(window_snapshots *pool, const s2_window_binding *binding, s2_window_state *state, probe *p)
{
    if (!pool->timer.inside || !pool->timer.replay || state->clock_mode != 1) return 0;
    if (!timer_search_matches(pool, binding, p)) { timer_abort(pool, state, 0); return 0; }
    timer_result *entry = &pool->timer.group->entries[pool->timer.index];
    if (entry->edges > p->budget) { timer_abort(pool, state, 0); return 0; }
    p->result = entry->result; p->root_id = entry->root_id; p->nodes = entry->nodes; p->edges = entry->edges;
    p->final_ecx = entry->final_ecx; p->final_getter = entry->final_getter;
    pool->timer.after_search = g_backedges + p->edges; pool->timer.captured = 1;
    ++state->clock_counts[0];
    if (!state->clock_reported) {
        state->clock_reported = 1;
        void_log("[native] cs timer group active root=%08x dependencies=%u", pool->timer.group->root, pool->timer.group->plan.used);
    }
    return 1;
}
static void timer_search_observe(window_snapshots *pool, const s2_window_binding *binding,
                                 s2_window_state *state, const probe *p, const window_snapshot *slot)
{
    (void)slot;
    if (!pool || !pool->timer.inside) return;
    if (!timer_search_matches(pool, binding, p)) { timer_abort(pool, state, 0); return; }
    timer_phase *phase = &pool->timer;
    timer_group *group = phase->group;
    timer_result actual = {p->result,p->root_id,p->final_ecx,p->final_getter,p->nodes,p->edges};
    if (phase->replay) {
        timer_result *entry = &group->entries[phase->index];
        if (actual.result != entry->result || actual.root_id != entry->root_id || actual.nodes != entry->nodes ||
            actual.edges != entry->edges || actual.final_ecx != entry->final_ecx || actual.final_getter != entry->final_getter) {
            void_log("[native] cs timer group MISMATCH root=%08x id=%08x", group->root,p->key);
            ++state->clock_counts[3]; state->clock_mode = -1; timer_abort(pool,state,0); return;
        }
    }

    phase->after_search = g_backedges + p->edges; phase->captured = 1;
}

static enum fast_status try_fast_impl(const s2_window_binding *binding, unsigned *nodes, s2_window_state *state)
{
    /* The adjustor tail calls are resolved independently by the lift. */
    recomp_func_t method;
#define REQUIRE_BINDING(va, fn) do { RECOMP_RESOLVE_CACHED(va, method); \
    if (method != fn) return FAST_METHOD; } while (0)
    REQUIRE_BINDING(binding->entry, binding->search_fn);
    REQUIRE_BINDING(binding->getter, binding->getter_fn);
    REQUIRE_BINDING(binding->thunk, binding->thunk_fn);
    REQUIRE_BINDING(binding->adjust, binding->adjust_fn);
    if (binding->pin) { REQUIRE_BINDING(binding->pin, binding->pin_fn); }
#undef REQUIRE_BINDING
    unsigned stack_bytes = binding->frame_stride * FAST_LEVELS + 16;
    if (g_esp < stack_bytes || (g_esp & 3) || g_esp > UINT32_MAX - 8 ||
        !void_vm_writable(g_esp - stack_bytes, stack_bytes) ||
        !void_vm_readable(g_esp, 8)) return FAST_MEMORY;
    probe p = {0};
    p.binding = binding;
    p.stack_bytes = stack_bytes;
    p.nodes = p.edges = p.links = p.result = p.root_id = 0;
    p.writable_page = p.vtable = 0;
    p.stack_lo = g_esp - stack_bytes;
    p.key = MEM32(g_esp + 4);
    p.budget = !recomp_yield_hook ? UINT32_MAX :
               g_backedges < RECOMP_YIELD_EVERY ? RECOMP_YIELD_EVERY - 1 - g_backedges : 0;
    window_snapshots *pool = NULL;
    window_snapshot *slot = NULL;
    uint64_t generation = 0;
    int replay = 0;
    int verify = state && (state->snapshot_mode == 2 || state->clock_mode == 2);
    if (state && state->snapshot_mode > 0 && SNAPSHOT_VM_AVAILABLE) {
        /* One pool per thread, shared by editions; binding is part of the key. */
        pool = active_games[0].snapshots;
        if (!pool) {
            pool = snapshot_pool_alloc();
            active_games[0].snapshots = pool;
            if (!pool) state->snapshot_mode = -1;
        }
        if (pool) {
            generation = snapshot_generation();
            if (timer_search_try(pool, binding, state, &p)) {
                ++state->snapshot_counts[0];
                goto fast_return;
            }
            for (unsigned i = 0; i < SNAPSHOT_SLOTS; ++i) {
                window_snapshot *candidate = &pool->slots[i];
                if (candidate->binding == binding && candidate->root == g_ecx &&
                    candidate->key == p.key && candidate->esp == g_esp) {
                    slot = candidate;
                    break;
                }
            }
            if (slot) {
                if (slot->generation != generation || slot->edges > p.budget)
                    ++state->snapshot_counts[2];
                else if (snapshot_diff(slot, state->snapshot_mode == 3)) ++state->snapshot_counts[1];
                else if (generation != snapshot_generation()) ++state->snapshot_counts[2];
                else {
                    replay = 1;
                    ++state->snapshot_counts[0];
                    slot->age = ++pool->clock;
                    p.result = slot->result; p.root_id = slot->root_id;
                    p.nodes = slot->nodes; p.edges = slot->edges;
                    p.final_ecx = slot->final_ecx; p.final_getter = slot->final_getter;
                }
            }
            if (!replay || verify) p.recording = pool->recording;
        }
    }
    if (!replay || verify) {
        if (replay) {
            p.result = p.root_id = p.nodes = p.edges = 0;
        }
        enum fast_status status = probe_window(&p, 0, g_ecx);
        if (status == FAST_OK) {
            /* Record postlude reads too. Their pointers have already passed the
             * probe's accessibility/method checks. */
            uint32_t vt = probe_read(&p, p.result ? p.result : g_ecx);
            p.final_getter = probe_read(&p, vt + 0x138);
            p.final_ecx = binding->base_frame ? probe_read(&p, g_ecx + 0x54) : g_ecx;
        }
        if (replay && (status != FAST_OK || p.result != slot->result ||
            p.root_id != slot->root_id || p.nodes != slot->nodes || p.edges != slot->edges ||
            p.final_ecx != slot->final_ecx || p.final_getter != slot->final_getter)) {
            void_log("[native] %s window snapshot MISMATCH root=%08x key=%08x esp=%08x status=%u result=%08x/%08x nodes=%u/%u edges=%u/%u",
                     binding->edition, g_ecx, p.key, g_esp, status, p.result, slot->result,
                     p.nodes, slot->nodes, p.edges, slot->edges);
        }
        /* Discard stale entries even when the new probe aborts. */
        if (slot) slot->binding = NULL;
        if (status != FAST_OK) return status;
        if (pool && p.recording && generation == snapshot_generation()) {
            if (!slot) {
                slot = &pool->slots[0];
                for (unsigned i = 0; i < SNAPSHOT_SLOTS; ++i) {
                    if (!pool->slots[i].binding) { slot = &pool->slots[i]; break; }
                    if (pool->slots[i].age < slot->age) slot = &pool->slots[i];
                }
            }
            slot->binding = binding; slot->root = g_ecx; slot->key = p.key; slot->esp = g_esp;
            slot->result = p.result; slot->root_id = p.root_id;
            slot->nodes = p.nodes; slot->edges = p.edges;
            slot->final_ecx = p.final_ecx; slot->final_getter = p.final_getter;
            slot->generation = generation; slot->age = ++pool->clock; slot->used = p.reads;
            memcpy(slot->words, pool->recording, p.reads * sizeof *slot->words);
            ++state->snapshot_counts[3];
        }
    }
    timer_search_observe(pool, binding, state, &p, slot);
fast_return:
    if (pool && !__atomic_exchange_n(&state->snapshot_reported, 1u, __ATOMIC_RELAXED))
        void_log("[native] %s window snapshot active", binding->edition);
    int child = p.result && p.result != g_ecx;
    g_flag_k = child && binding->base_frame ? FK_TEST : FK_CMP;
    g_flag_a = child ? p.result : p.root_id;
    g_flag_b = child ? (binding->base_frame ? p.result : 0) : p.key;
    g_flag_cf = g_flag_a < g_flag_b;
    g_eax = p.result;
    /* Preserve the final indirect-call record used by host dispatch diagnostics.
     * The adjustor chain ends with the binding's second adjustor ITAIL. */
    RECOMP_ICALL_RECORD(binding->getter);
    if (p.final_getter == binding->thunk)
        g_icall_from[(g_icall_trace_idx - 1) & (ICALL_TRACE_SIZE - 1)] = binding->adjust;
    g_ecx = p.final_ecx;
    g_esp += 8;
    g_backedges += p.edges;
    g_cur_func = RECOMP_CALLER_VA;
    *nodes = p.nodes;
    return FAST_OK;
}

static enum fast_status try_fast(const s2_window_binding *binding, unsigned *nodes)
{
    return try_fast_impl(binding, nodes, NULL);
}

void s2_window_search(const s2_window_binding *binding, s2_window_state *state)
{
    if (!state->count_mode) {
        const char *mode = getenv("PORT_WINDOW_COUNTS");
        if (!mode && !binding->base_frame) mode = getenv("PORT_CS_WINCACHE");
        state->count_mode = mode && (!strcmp(mode, "counts") || !strcmp(mode, "1")) ? 1 : -1;
        mode = getenv("PORT_WINDOW_FASTWALK");
        if (!mode && !binding->base_frame) mode = getenv("PORT_CS_FASTWALK");
        state->fast_enabled = !mode || strcmp(mode, "off");
        mode = getenv("PORT_WINDOW_SNAPSHOT");
        state->snapshot_mode = mode && !strcmp(mode, "off") ? -1 :
                               mode && !strcmp(mode, "verify") ? 2 :
                               mode && !strcmp(mode, "scalar") ? 3 : 1;
    }
    int opaque = MEM32(g_esp) != RECOMP_RETADDR;
    if (!opaque) native_active(binding, &state->reported, "window ID search");
    if (!state->fast_enabled && state->count_mode < 0) {
        if (opaque) binding->fallback();
        else window_walk(binding, NULL);
        return;
    }
    __typeof__(active_games[0]) *active = &active_games[binding->base_frame];
    uint32_t root = g_ecx, id = MEM32(g_esp + 4);
    /* A guest exception can unwind a host call. A later entry at or above
     * the old stack position begins a new observation. */
    int outer = !active->sp || g_esp >= active->sp;
    if (outer && !opaque && state->fast_enabled) {
        unsigned nodes;
        enum fast_status status = state->snapshot_mode > 0 ?
                                  try_fast_impl(binding, &nodes, state) : try_fast(binding, &nodes);
        if (state->count_mode == 1) ++state->histogram[status];
        if (status == FAST_OK) {
            native_active(binding, &state->fast_reported, "window fast walk");
            if (state->count_mode == 1) {
                active->count = (visits){.nodes = nodes};
                record_search(binding, state, active->count, root, id, 0);
            }
            active->sp = 0;
            return;
        }
    }
    if (outer) { active->sp = g_esp; active->count = (visits){0}; }
    if (opaque) { ++active->count.nodes; binding->fallback(); }
    else window_walk(binding, state->count_mode == 1 ? &active->count : NULL);
    if (outer) {
        if (state->count_mode == 1) record_search(binding, state, active->count, root, id, opaque);
        active->sp = 0;
    }
}
