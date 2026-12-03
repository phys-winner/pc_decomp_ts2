/* The original thumbnail generators draw using the guest scene. Start them
 * from the owning game's message pump after the window has had a frame to
 * show its empty thumbnail slot. */
#include "host.h"
#include <stdint.h>
#include <stdlib.h>

enum { FAMILY_THUMBNAIL, LOT_THUMBNAIL };
typedef struct {
    uint32_t owner, key, bitmap, posted_frame;
    unsigned kind;
} preview_job;

static preview_job *jobs;
static unsigned job_count, job_cap;
static uint32_t submitted_frame, processed_frame, active_owner;
static uint32_t cas_budget_frame;
static unsigned cas_budget_seen;

#ifndef S2_PREVIEW_REALLOC
#define S2_PREVIEW_REALLOC realloc
#endif

int void_is_main_guest_thread(void);

static uint32_t preview_key_offset(unsigned kind)
{
    return kind == FAMILY_THUMBNAIL ? 4 : 36;
}

static void remove_preview(unsigned index)
{
    --job_count;
    memmove(&jobs[index], &jobs[index + 1], (job_count - index) * sizeof jobs[0]);
}

static int grow_preview_queue(void)
{
    if (job_count < job_cap) return 1;
    if (job_cap > (unsigned)-1 / 2) return 0;
    unsigned next = job_cap ? job_cap * 2 : 64;
    size_t bytes = (size_t)next * sizeof(preview_job);
    if (bytes / sizeof(preview_job) != next) return 0;
    preview_job *grown = S2_PREVIEW_REALLOC(jobs, bytes);
    if (!grown) return 0;
    jobs = grown;
    job_cap = next;
    return 1;
}

static int queue_preview(uint32_t owner, unsigned kind)
{
    if (!void_is_main_guest_thread() || owner == active_owner) return 0;
    uint32_t expected = kind == FAMILY_THUMBNAIL ? 0xA0DDB040u : 0xA0DDB444u;
    if (!void_vm_readable(owner, 40) || MEM32(owner) != expected) return 0;
    uint32_t bitmap = MEM32(owner + 20);
    if (!void_vm_readable(bitmap, 8)) return 0;
    uint32_t table = MEM32(bitmap);
    if (table != 0xA0E54460u && table != 0xA0DE3220u) return 0;

    uint32_t key = MEM32(owner + preview_key_offset(kind));
    unsigned index = 0;
    while (index < job_count && jobs[index].owner != owner) ++index;
    if (index == job_count && !grow_preview_queue()) return 0;
    if (index < job_count && jobs[index].key == key && jobs[index].bitmap == bitmap) return 1;

    void_regs saved;
    void_regs_save(&saved);
    if (index == job_count) {
        void_call_guest_this(0xA0146A55u, owner, 0, NULL); /* Secondary interface AddRef */
        ++job_count;
    }
    /* Slot +0x10 is SetImage. Leave the previous bitmap in place until replay. */
    jobs[index] = (preview_job){owner, key, bitmap, submitted_frame, kind};
    void_regs_load(&saved);
    return 1;
}

void s2_defer_family_preview(void)
{
    if (queue_preview(g_edi, FAMILY_THUMBNAIL)) {
        g_eax = 0;
        g_esp += 24; /* Return address, ID, width, height, image IID and output */
    } else {
        void_resolve(MEM32(g_esi + 24))();
    }
}

void sub_A07444D5(void);
void s2_defer_lot_preview(void)
{
    if (queue_preview(g_ebx, LOT_THUMBNAIL)) {
        g_eax = 0;
        g_esp += 4; /* cdecl: the caller removes the arguments */
    } else {
        sub_A07444D5();
    }
}

static void cancel_preview(uint32_t owner)
{
    for (unsigned index = 0; index < job_count; ++index) {
        if (jobs[index].owner != owner) continue;
        remove_preview(index);
        void_regs saved;
        void_regs_save(&saved);
        void_call_guest_this(0xA05BDFC7u, owner, 0, NULL);
        void_regs_load(&saved);
        return;
    }
}

void sub_A05D8ED0_lifted(void);
void sub_A05D8ED0(void)
{
    cancel_preview(g_ecx + 8);
    sub_A05D8ED0_lifted();
}

void sub_A05DBD1C_lifted(void);
void sub_A05DBD1C(void)
{
    cancel_preview(g_ecx + 8);
    sub_A05DBD1C_lifted();
}

void s2_preview_frame_submitted(void)
{
    if (void_is_main_guest_thread()) ++submitted_frame;
}

void s2_preview_tick(void)
{
    if (!void_is_main_guest_thread()) return;
    if (!job_count || active_owner || submitted_frame == processed_frame ||
        submitted_frame == jobs[0].posted_frame) return;

    preview_job job = jobs[0];
    remove_preview(0);
    processed_frame = submitted_frame;
    active_owner = job.owner;
    void_regs saved;
    void_regs_save(&saved);
    if (MEM32(job.owner + 12) && MEM32(job.owner + 20) == job.bitmap &&
        MEM32(job.owner + preview_key_offset(job.kind)) == job.key) {
        uint64_t start = void_monotonic_ns();
        if (job.kind == FAMILY_THUMBNAIL) {
            void_call_guest_this(0xA05D8015u, job.owner, 1, &job.key);
        } else {
            void_call_guest_this(0xA05DA671u, job.owner, 0, NULL);
        }
        double ms = (void_monotonic_ns() - start) / 1e6;
        if (ms >= 12) void_log("[preview] %s took %.1f ms", job.kind == FAMILY_THUMBNAIL ? "family" : "lot", ms);
    }
    void_call_guest_this(0xA05BDFC7u, job.owner, 0, NULL);
    void_regs_load(&saved);
    active_owner = 0;
}

/* Original CAS update drains every pending head while processed < this+0x64.
 * The constructor sets that cap to 0xFFFFFFFF. Clamp it for this call only. */
void sub_A07588F7_lifted(void);
void sub_A07588F7(void)
{
    uint32_t owner = g_ecx;
    int clamp = void_is_main_guest_thread() && owner && void_vm_readable(owner, 0x68);
    uint32_t saved = 0;
    if (clamp) {
        saved = MEM32(owner + 0x64);
        uint32_t pending = MEM32(owner + 0x24);
        unsigned allow = !cas_budget_seen || cas_budget_frame != submitted_frame;
        if (saved != 0 && pending != 0) {
            uint32_t cap = allow ? 1u : 0u;
            if (allow) {
                cas_budget_frame = submitted_frame;
                cas_budget_seen = 1;
            }
            if (saved > cap) MEM32(owner + 0x64) = cap;
        }
    }
    sub_A07588F7_lifted();
    if (clamp) MEM32(owner + 0x64) = saved;
}

#ifdef VOID_HAS_CASTAWAY
#include "sims2_cs_native_trace.h"

void sub_0062145A_lifted(void);
void sub_0062145A(void)
{
    static unsigned hits;
    uint32_t owner = g_ecx;
    if (!void_is_main_guest_thread() || !void_vm_readable(owner, 0x50) ||
        MEM32(g_esp) != RECOMP_RETADDR) goto original;
    uint32_t head = MEM32(owner + 0x18);
    if (!void_vm_readable(head, 4)) goto original;
    uint32_t saved = MEM32(owner + 0x4C);
    if (!saved) goto original;
    /* Preamble callbacks can populate an initially empty list. Defer those
     * new heads without reserving the frame for this owner. */
    unsigned allow = MEM32(head) != head && (!cas_budget_seen || cas_budget_frame != submitted_frame);
    if (allow) {
        cas_budget_seen = 1;
        cas_budget_frame = submitted_frame;
        cs_native_active(&hits, "cas preview budget");
    }
    MEM32(owner + 0x4C) = allow ? 1u : 0u;
    sub_0062145A_lifted();
    MEM32(owner + 0x4C) = saved;
    return;
original:
    sub_0062145A_lifted();
}
#endif
