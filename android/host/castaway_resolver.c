/* Bounded static lift of the observed SimsCS resolver, not an x86 decoder. */
#ifdef VOID_HAS_CASTAWAY
#define RECOMP_GENERATED_CODE
#define RECOMP_LOCAL_REGS
#include "recomp_types.h"

static _Noreturn void castaway_divide_fault(uint32_t pc);
#include "../../generated/castaway-resolver/blocks.inc"

/* Don't apply the lifter's register aliases to host structure declarations. */
#undef eax
#undef ecx
#undef edx
#undef ebx
#undef esp
#undef ebp
#undef esi
#undef edi
#include "host.h"

static _Noreturn void castaway_divide_fault(uint32_t pc)
{
    void_lift_trap(pc, "Castaway resolver x86 divide error");
    abort();
}

struct castaway_call {
    struct castaway_call *prev;
    uint32_t ret_pc, call_sp;
    bool resumed;
};
static _Thread_local struct castaway_call *active_call;

/* These six guest VAs are replaced by C-return SND drivers. A plain .text
 * range check cannot distinguish them from computed-RET lifted bodies. */
#define CASTAWAY_C_RETURN_OVERRIDES(X) \
    X(01070E5C) X(01071024) X(01070C5C) X(01070CC2) X(01071217) X(010714E7)
#define DECLARE_C_RETURN(va) void sub_##va(void);
CASTAWAY_C_RETURN_OVERRIDES(DECLARE_C_RETURN)
#undef DECLARE_C_RETURN

static bool castaway_c_return_override(uint32_t pc)
{
    switch (pc) {
#define CHECK_C_RETURN(va) case 0x##va##u: return recomp_lookup(pc) == sub_##va;
    CASTAWAY_C_RETURN_OVERRIDES(CHECK_C_RETURN)
#undef CHECK_C_RETURN
    default: return false;
    }
}

void void_castaway_reset_thread(void) { active_call = NULL; }

static bool castaway_popped_return(uint32_t call_sp)
{
    /* A near RET can pop its return word and up to imm16 bytes. */
    return g_esp >= call_sp && g_esp - call_sp - 4u <= UINT16_MAX;
}

static void castaway_run(uint32_t pc);
void s2_cs_options_bind(void) __attribute__((weak));

static __attribute__((noinline)) void castaway_enter(uint32_t pc)
{
    struct castaway_call *call = active_call;
    if (call && call->ret_pc == pc && castaway_popped_return(call->call_sp)) {
        /* The guest RET already popped its word. Let the lifted C frames
         * finish their normal epilogues before running the continuation. */
        call->resumed = true;
        return;
    }
    castaway_run(pc);
}

/* Direct calls in ordinary lifted .text must use the same verified graph as
 * indirect dispatch when their destination belongs to the protected image. */
void void_castaway_enter_static(uint32_t pc) { castaway_enter(pc); }

int void_castaway_protected(uint32_t pc)
{
    /* These ordinary .text return entries must not bypass the CPS loop via
     * a cached native symbol or a direct compiled reference. */
    switch (pc) {
#define CASTAWAY_NATIVE_ENTRY(va) case 0x##va##u: return 1;
#define CASTAWAY_NATIVE_LOOP_BLOCK(va)
#include "../../generated/castaway-resolver/native_routes.inc"
#undef CASTAWAY_NATIVE_ENTRY
#undef CASTAWAY_NATIVE_LOOP_BLOCK
    default: break;
    }
    return pc >= CASTAWAY_IMAGE_LO && pc < CASTAWAY_IMAGE_HI &&
        !(pc >= CASTAWAY_TEXT_LO && pc < CASTAWAY_TEXT_HI);
}

static bool castaway_native_loop_block(uint32_t pc)
{
    /* Ordinary native loops already run without the protection-code budget.
     * Preserve that contract only for the source-verified blocks moved here;
     * unrelated .text/protected loops retain their existing guard. */
    switch (pc) {
#define CASTAWAY_NATIVE_ENTRY(va)
#define CASTAWAY_NATIVE_LOOP_BLOCK(va) case 0x##va##u: return true;
#include "../../generated/castaway-resolver/native_routes.inc"
#undef CASTAWAY_NATIVE_ENTRY
#undef CASTAWAY_NATIVE_LOOP_BLOCK
    default: return false;
    }
}

/* The dispatch caches keep the function pointer, not just the guest VA. */
#define CASTAWAY_ENTRY(va) static void entry_##va(void) { castaway_enter(0x##va##u); }
#include "../../generated/castaway-resolver/entries.inc"
#undef CASTAWAY_ENTRY

static const struct castaway_entry {
    uint32_t pc;
    uint32_t (*block)(int *df);
    recomp_func_t entry;
} entries[] = {
#define CASTAWAY_ENTRY(va) {0x##va##u, block_##va, entry_##va},
#include "../../generated/castaway-resolver/entries.inc"
#undef CASTAWAY_ENTRY
};

/* Every protected basic-block transition resolves here. A fixed immutable
 * index avoids a binary search over the entire verified graph on each edge.
 * Slots store entries[] indexes plus one; zero is the empty/miss sentinel.
 * The verified graph fits in 16 bits, halving the hot index cache footprint. */
enum { CASTAWAY_LOOKUP_BITS = 17, CASTAWAY_LOOKUP_SIZE = 1u << CASTAWAY_LOOKUP_BITS };
_Static_assert(sizeof entries / sizeof entries[0] <= CASTAWAY_LOOKUP_SIZE / 2,
               "Castaway resolver index needs more slots");
_Static_assert(sizeof entries / sizeof entries[0] <= UINT16_MAX,
               "Castaway resolver indexes need wider slots");
static uint16_t castaway_lookup_slots[CASTAWAY_LOOKUP_SIZE];

static uint32_t castaway_lookup_hash(uint32_t pc)
{
    return (pc * 2654435761u) >> (32 - CASTAWAY_LOOKUP_BITS);
}

/* The loader runs this before publishing the engine handle or invoking JNI.
 * Only host storage and relocated const entries are touched; guest memory and
 * the threading runtime need not exist yet. The table is immutable afterward. */
static __attribute__((constructor)) void castaway_lookup_init(void)
{
    for (size_t i = 0; i < sizeof entries / sizeof entries[0]; ++i) {
        uint32_t slot = castaway_lookup_hash(entries[i].pc);
        while (castaway_lookup_slots[slot]) slot = (slot + 1u) & (CASTAWAY_LOOKUP_SIZE - 1u);
        castaway_lookup_slots[slot] = (uint16_t)(i + 1u);
    }
}

static const struct castaway_entry *castaway_find(uint32_t pc)
{
    uint32_t slot = castaway_lookup_hash(pc);
    for (;;) {
        uint32_t index = castaway_lookup_slots[slot];
        if (!index) return NULL;
        if (entries[index - 1u].pc == pc) return &entries[index - 1u];
        slot = (slot + 1u) & (CASTAWAY_LOOKUP_SIZE - 1u);
    }
}


recomp_func_t void_castaway_resolve(uint32_t pc)
{
    const struct castaway_entry *entry = castaway_find(pc);
    return entry ? entry->entry : NULL;
}

/* The hot interpreter edge needs the block and its budget classification,
 * rather than the public entry trampoline. Keep those fields on the same
 * cache line as the exact PC, avoiding an index-to-entries dependent load.
 * The original entry index remains the resolver's pointer-identity API.
 * Both tables are immutable after the loader's constructors finish. */
static struct castaway_dispatch_entry {
    uint32_t pc, budget_cost;
    uint32_t (*block)(int *df);
} castaway_dispatch_slots[CASTAWAY_LOOKUP_SIZE];

static __attribute__((constructor)) void castaway_dispatch_init(void)
{
    for (size_t i = 0; i < sizeof entries / sizeof entries[0]; ++i) {
        uint32_t slot = castaway_lookup_hash(entries[i].pc);
        while (castaway_dispatch_slots[slot].pc)
            slot = (slot + 1u) & (CASTAWAY_LOOKUP_SIZE - 1u);
        castaway_dispatch_slots[slot].pc = entries[i].pc;
        castaway_dispatch_slots[slot].budget_cost = !castaway_native_loop_block(entries[i].pc);
        castaway_dispatch_slots[slot].block = entries[i].block;
    }
}

static const struct castaway_dispatch_entry *castaway_dispatch_find(uint32_t pc)
{
    uint32_t slot = castaway_lookup_hash(pc);
    for (;;) {
        const struct castaway_dispatch_entry *entry = &castaway_dispatch_slots[slot];
        if (!entry->pc) return NULL;
        if (entry->pc == pc) return entry;
        slot = (slot + 1u) & (CASTAWAY_LOOKUP_SIZE - 1u);
    }
}

/* QA comparison of an otherwise unused native-return classification.
 * Lookup is pure; only an unknown C-return continuation consumes its result. */
static int castaway_prune_returns = 1;
void void_castaway_return_pruning(int enabled) { castaway_prune_returns = enabled != 0; }

#ifndef CASTAWAY_BLOCK_BUDGET
#define CASTAWAY_BLOCK_BUDGET 30000u
#endif

static pthread_mutex_t castaway_budget_warning_lock = PTHREAD_MUTEX_INITIALIZER;
static uint32_t castaway_budget_warned_pcs[16];
static unsigned castaway_budget_warning_count;

static void castaway_warn_budget(uint32_t pc)
{
    pthread_mutex_lock(&castaway_budget_warning_lock);
    for (unsigned i = 0; i < castaway_budget_warning_count; ++i) {
        if (castaway_budget_warned_pcs[i] == pc) {
            pthread_mutex_unlock(&castaway_budget_warning_lock);
            return;
        }
    }
    if (castaway_budget_warning_count < sizeof castaway_budget_warned_pcs /
                                        sizeof castaway_budget_warned_pcs[0]) {
        castaway_budget_warned_pcs[castaway_budget_warning_count++] = pc;
        void_log("[castaway] resolver run exceeded %u blocks at %08X (continuing)",
                 CASTAWAY_BLOCK_BUDGET, pc);
    }
    pthread_mutex_unlock(&castaway_budget_warning_lock);
}

static void castaway_run(uint32_t pc)
{
    /* As for ordinary lifted functions, entry through the host ABI starts
     * with DF clear. Actual x86 transfers within this invocation share DF. */
    int df = 1;
    uint32_t budget = CASTAWAY_BLOCK_BUDGET;
    while (pc != RECOMP_RETADDR) {
        struct castaway_call *pending = active_call;
        if (pending && pending->ret_pc == pc && castaway_popped_return(pending->call_sp)) {
            /* A native tail may reenter through an interior CPS epilogue.
             * Its RET must unwind that native C frame before the caller runs. */
            pending->resumed = true;
            return;
        }
        /* Source-verified radio-controller SetWindow (11A8FA0). Supply the
         * native display inventory before the original parser binds values;
         * retain this entry's protected control flow and computed RET. */
        if (pc == 0x00501017u && s2_cs_options_bind) s2_cs_options_bind();
        const struct castaway_dispatch_entry *entry = castaway_dispatch_find(pc);
        if (entry) {
            if (entry->budget_cost && !budget) {
                /* The budget diagnoses long protected runs; it must not kill legal code. */
                castaway_warn_budget(pc);
                budget = CASTAWAY_BLOCK_BUDGET;
            }
            if (entry->budget_cost) --budget;
            pc = entry->block(&df);
            continue;
        }

        bool c_override = castaway_c_return_override(pc);
        bool native = !c_override && pc >= CASTAWAY_TEXT_LO && pc < CASTAWAY_TEXT_HI && recomp_lookup(pc);
        bool outside = pc < CASTAWAY_IMAGE_LO || pc >= CASTAWAY_IMAGE_HI;
        bool c_return = c_override || (outside && (recomp_lookup_import(pc) || recomp_lookup(pc)));
        uint32_t call_sp = g_esp;
        uint32_t ret_pc = (native || c_return) && void_vm_readable(call_sp, 4) ? MEM32(call_sp) : 0;
        bool known_return = ret_pc && ret_pc != RECOMP_RETADDR && castaway_find(ret_pc);
        bool native_return = (!castaway_prune_returns || (c_return && !known_return)) &&
                             ret_pc >= CASTAWAY_TEXT_LO && ret_pc < CASTAWAY_TEXT_HI && recomp_lookup(ret_pc);
        if (!native && !c_return) {
            /* Never dispatch guessed lifts in uncovered protection code. */
            void_unresolved_target(pc);
            return;
        }
        if (c_return && !known_return && !native_return && ret_pc != RECOMP_RETADDR) {
            /* The import exists; the missing code is its guest continuation. */
            void_unresolved_target(ret_pc);
            return;
        }
        if (df != 1) {
            void_lift_trap(pc, "Castaway resolver transfer with non-ABI direction flag");
            return;
        }
        RECOMP_ICALL_RECORD(pc);
        recomp_func_t fn = void_resolve(pc);
        if (!known_return && !(c_return && native_return)) {
            fn();
            return;
        }

        /* Only SimsCS .text dispatches a computed RET. Imports and the
         * Legacy support library pop their arguments and return to C. */
        struct castaway_call call = {active_call, native ? ret_pc : 0, call_sp, false};
        active_call = &call;
        fn();
        bool live = active_call == &call;
        if (live) active_call = call.prev;  /* A nonlocal exit may have cleared the entire chain. */
        if (native) {
            if (!live || !call.resumed) return;
        } else if (!live || !castaway_popped_return(call_sp)) {
            /* A C-return handoff cannot recover its guest continuation after a reset. */
            void_lift_trap(pc, "Castaway resolver lost C-return continuation or invalid stack cleanup");
            return;
        }
        pc = ret_pc;
    }
}
#endif
