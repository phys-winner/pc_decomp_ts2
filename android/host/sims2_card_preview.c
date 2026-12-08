/* The lot card's family bitmap request is separate from the family-bin
 * setters. Keep its two original interfaces alive until the owning pump has
 * an idle frame, then publish through the original bitmap-window SetImage. */
#include "host.h"

int void_is_main_guest_thread(void);
int s2_preview_card_visible(uint32_t owner);
void s2_preview_idle_callback(void (*callback)(void));

typedef struct {
    uint32_t owner, manager, target, target_table, args[4];
} card_preview_job;

static card_preview_job card_job;
static _Thread_local uint32_t card_owner;

static void release_card_job(const card_preview_job *job)
{
    void_call_guest_this(MEM32(job->target_table + 8), job->target, 0, NULL);
    void_call_guest_this(0xA060BAF7u, job->manager, 0, NULL);
}

void s2_card_preview_cancel(uint32_t owner)
{
    if (!void_is_main_guest_thread() || !card_job.owner || card_job.owner != owner) return;
    card_preview_job job = card_job;
    card_job = (card_preview_job){0};
    s2_preview_idle_callback(NULL);
    void_regs saved;
    void_regs_save(&saved);
    release_card_job(&job);
    void_regs_load(&saved);
}

static void complete_card_preview(void)
{
    card_preview_job job = card_job;
    card_job = (card_preview_job){0};
    if (!job.owner) return;
    if (s2_preview_card_visible(job.owner) && g_esp >= 4 && void_vm_writable(g_esp - 4, 4)) {
        uint32_t slot = g_esp - 4, args[5];
        for (unsigned i = 0; i < 4; ++i) args[i] = job.args[i];
        args[4] = slot;
        /* This output word belongs to this invocation's guest stack, never
         * to the stack frame which originally requested the image. */
        g_esp = slot;
        MEM32(slot) = 0;
        uint64_t start = void_monotonic_ns();
        uint32_t ok = void_call_guest_this(0xA07269D9u, job.manager, 5, args);
        uint32_t image = MEM32(slot);
        if ((ok & 0xFF) && image && s2_preview_card_visible(job.owner))
            void_call_guest_this(MEM32(job.target_table + 16), job.target, 1, &image);
        if (image) void_call_guest_this(MEM32(MEM32(image) + 8), image, 0, NULL);
        void_log("[card-preview] key=%08X mono=%llu elapsed_us=%llu result=%u",
            job.args[0], (unsigned long long)start,
            (unsigned long long)((void_monotonic_ns() - start) / 1000), ok & 0xFF);
    }
    release_card_job(&job);
}

void sub_A07B4096_lifted(void);
void sub_A07B4096(void)
{
    if (!void_is_main_guest_thread()) {
        sub_A07B4096_lifted();
        return;
    }
    uint32_t previous = card_owner;
    card_owner = g_ecx;
    s2_card_preview_cancel(card_owner);
    uint64_t start = void_monotonic_ns();
    sub_A07B4096_lifted();
    uint64_t elapsed = void_monotonic_ns() - start;
    if (card_job.owner == card_owner || elapsed >= 12000000ull)
        void_log("[card-preview-return] owner=%08X mono=%llu elapsed_us=%llu queued=%u",
            card_owner, (unsigned long long)start, (unsigned long long)(elapsed / 1000),
            card_job.owner == card_owner);
    card_owner = previous;
}

/* Only A07B44F5 is redirected here. Its five arguments are scalar family ID,
 * width, height, image IID, and a caller-stack output pointer. The bitmap
 * window interface is the caller's live local at EBP-20h. */
void s2_defer_card_family_preview(void)
{
    uint32_t sp = g_esp, manager = g_ecx;
    if (!void_is_main_guest_thread() || !card_owner || card_job.owner ||
        !s2_preview_card_visible(card_owner) || !void_vm_readable(sp, 24) ||
        !void_vm_readable(manager, 4) || MEM32(manager) != 0xA0DF3858u ||
        !void_vm_readable(g_ebp - 0x20, 4)) goto synchronous;
    uint32_t target = MEM32(g_ebp - 0x20);
    if (!void_vm_readable(target, 4)) goto synchronous;
    uint32_t table = MEM32(target);
    if (!void_vm_readable(table, 20) || MEM32(sp + 16) != 0x20732180u ||
        !void_vm_writable(MEM32(sp + 20), 4) ||
        !MEM32(sp + 8) || MEM32(sp + 8) > 2048 ||
        !MEM32(sp + 12) || MEM32(sp + 12) > 2048) goto synchronous;
    /* Original bitmap-window interfaces: retain their AddRef, Release and
     * SetImage slots, as the synchronous caller does. */
    if (table != 0xA0E54460u && table != 0xA0DE3220u) goto synchronous;
    card_preview_job job = {card_owner, manager, target, table, {0}};
    for (unsigned i = 0; i < 4; ++i) job.args[i] = MEM32(sp + 4 + 4 * i);
    void_regs saved;
    void_regs_save(&saved);
    void_call_guest_this(0xA0146A55u, manager, 0, NULL);
    void_call_guest_this(MEM32(table + 4), target, 0, NULL);
    uint32_t empty = 0;
    void_call_guest_this(MEM32(table + 16), target, 1, &empty);
    card_job = job;
    s2_preview_idle_callback(complete_card_preview);
    void_log("[card-preview-queued] owner=%08X key=%08X mono=%llu",
        job.owner, job.args[0], (unsigned long long)void_monotonic_ns());
    void_regs_load(&saved);
    g_eax = 0;
    g_esp = sp + 24;
    return;
synchronous:
    void_resolve(MEM32(g_esi + 24))();
}
