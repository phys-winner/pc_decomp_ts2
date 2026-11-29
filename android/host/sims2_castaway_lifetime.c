/* Castaway's message server releases its subscribers after the director has
 * removed its registry entry (00406B69 -> 00BD6511 -> 00E53162). A subscriber's
 * last Release can run its destructor, which calls 0040FB70 with service=0:
 * the registry lookup then fails, although the server itself is still alive.
 * Supply that live server through 0040FB70's existing explicit-service argument.
 * All unsubscribe, reference-release and destruction work remains original. */
#include "host.h"
#ifdef VOID_HAS_CASTAWAY

/* Destruction can call guest callbacks and yield the machine. Another guest
 * thread must not borrow this context; nested destruction restores its caller. */
static __thread uint32_t destroying_message_server;

/* E4AFF0 returns a borrowed allocator. Original static containers cache it
 * (e.g. 014341B4), but the director releases the service before their CRT
 * destructors run. Own one reference per returned instance until CRT and
 * module detach have completed, then balance every reference normally. */
typedef struct allocator_ref {
    uint32_t object;
    struct allocator_ref *next;
} allocator_ref;
static allocator_ref *allocators;
static int allocators_closing;

void sub_00E4AFF0_lifted(void);
void sub_00E4AFF0(void)
{
    sub_00E4AFF0_lifted();
    uint32_t object = g_eax;
    if (!object || allocators_closing) return;
    for (allocator_ref *p = allocators; p; p = p->next)
        if (p->object == object) return;
    allocator_ref *p = malloc(sizeof *p);
    if (!p) void_fatal("cannot retain Castaway allocator");
    p->object = object; p->next = allocators; allocators = p;
    void_regs saved;
    void_regs_save(&saved);
    void_call_guest_this(MEM32(MEM32(object) + 4u), object, 0, NULL);
    void_log("[cs-lifetime] retained allocator %08X", object);
    void_regs_load(&saved);
}

void void_castaway_lifetime_end(void)
{
    allocators_closing = 1;
    void_regs saved;
    void_regs_save(&saved);
    while (allocators) {
        allocator_ref *p = allocators;
        uint32_t object = p->object;
        allocators = p->next;
        free(p);
        uint32_t refs = void_call_guest_this(MEM32(MEM32(object) + 8u), object, 0, NULL);
        void_log("[cs-lifetime] released allocator %08X (references %u)", object, refs);
    }
    void_regs_load(&saved);
}

void sub_00E53162_lifted(void);
void sub_00E53162(void)
{
    uint32_t previous = destroying_message_server;
    destroying_message_server = g_ecx;
    sub_00E53162_lifted();
    destroying_message_server = previous;
}

void sub_0040FB70_lifted(void);
void sub_0040FB70(void)
{
    uint32_t slot = g_esp + 8u, server = destroying_message_server;
    if (!server || MEM32(slot)) {
        sub_0040FB70_lifted();
        return;
    }
    /* QI(652294C7) returns the server's primary interface at the same this
     * address (00E51C9C). The enclosing destructor owns it until it returns. */
    MEM32(slot) = server;
    sub_0040FB70_lifted();
    MEM32(slot) = 0;
}
#endif
