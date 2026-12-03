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
struct window_snapshots {
    uint64_t clock;
    snapshot_word recording[SNAPSHOT_READS];
    window_snapshot slots[SNAPSHOT_SLOTS];
};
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

typedef struct {
    const s2_window_binding *binding;
    unsigned stack_bytes;
    uint32_t counters[FAST_LEVELS];
    uint32_t writable_page, vtable;
    uint32_t stack_lo, key, result, root_id;
    unsigned nodes, links, edges, budget;
    uint32_t final_ecx, final_getter;
    snapshot_word *recording;
    unsigned reads;
} probe;

static inline uint32_t probe_read(probe *p, uint32_t address)
{
    uint32_t value = MEM32(address);
    if (p->recording) {
#if defined(VOID_ANDROID_APP)
        /* File truncation can revoke backing without changing the page map.
         * Never retain such addresses for the independent validation loads. */
        if (!void_vm_snapshot_safe(address)) {
            p->recording = NULL;
            p->reads = SNAPSHOT_READS + 1;
            return value;
        }
#endif
        if (p->reads < SNAPSHOT_READS)
            p->recording[p->reads++] = (snapshot_word){address, value};
        else { p->recording = NULL; p->reads = SNAPSHOT_READS + 1; }
    }
    return value;
}

/* No dependent guest pointer chase: each address comes from host storage.
 * Complete the reduction before branching, allowing independent guest loads. */
static uint32_t snapshot_diff(const window_snapshot *slot)
{
    uint32_t diff = 0;
    for (unsigned i = 0; i < slot->used; ++i)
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
        if (id == p->key) p->result = obj;
    }
    return FAST_OK;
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
                else if (snapshot_diff(slot)) ++state->snapshot_counts[1];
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
            if (!replay || state->snapshot_mode == 2) p.recording = pool->recording;
        }
    }
    if (!replay || state->snapshot_mode == 2) {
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
                               mode && !strcmp(mode, "verify") ? 2 : 1;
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
