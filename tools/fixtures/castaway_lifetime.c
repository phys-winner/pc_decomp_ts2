/* Production wrappers with controlled guest-call boundaries and real TLS. */
#include <assert.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#define VOID_HAS_CASTAWAY 1
typedef struct { uint32_t r[16]; } void_regs;
static void_regs machine, getter_result;
#define g_eax machine.r[0]
#define g_ecx machine.r[1]
#define g_esp machine.r[3]
static uint32_t memory[4096];
static uint32_t *word(uint32_t p) { assert(!(p & 3) && p < sizeof memory); return &memory[p/4]; }
#define MEM32(p) (*word(p))
static void void_regs_save(void_regs *p) { *p = machine; }
static void void_regs_load(const void_regs *p) { machine = *p; }
static void void_log(const char *fmt, ...) { (void)fmt; }
static _Noreturn void void_fatal(const char *fmt, ...) { (void)fmt; abort(); }
static uint32_t void_call_guest_this(uint32_t, uint32_t, int, const uint32_t *);

/* PRODUCTION */

static uint32_t returned;
static unsigned refs[3] = {1, 1, 1}, adds[3], releases[3], order[3], order_count;
static int reenter_release;
void sub_00E4AFF0_lifted(void)
{
    for (unsigned i=0; i<16; ++i) getter_result.r[i] = 0x12340000u + i;
    getter_result.r[0] = returned; getter_result.r[3] = 0x1000;
    machine = getter_result;
}
static uint32_t void_call_guest_this(uint32_t fn, uint32_t self, int n, const uint32_t *args)
{
    assert(n == 0 && !args && self >= 0x2000 && self <= 0x2200);
    unsigned i = (self-0x2000)/0x100;
    assert(self == 0x2000+i*0x100 && refs[i]);
    if (fn == 0xAA01) { ++adds[i]; ++refs[i]; }
    else {
        assert(fn == 0xAA02); ++releases[i]; --refs[i]; order[order_count++] = i;
        if (reenter_release && i == 1) {
            returned = 0x2000;
            sub_00E4AFF0();        /* teardown must not acquire another reference */
        }
    }
    memset(&machine, 0xCD, sizeof machine); g_eax = refs[i];
    return refs[i];
}

static uint32_t expected_service;
static unsigned unsubscribes, context_mode, context_depth;
void sub_0040FB70_lifted(void)
{
    assert(MEM32(g_esp+8) == expected_service);
    ++unsubscribes;
    g_esp += 12; g_eax = 0x12345678;
}
static void unsubscribe(uint32_t argument, uint32_t expected)
{
    g_esp = 0x1000; MEM32(0x1008) = argument; expected_service = expected;
    sub_0040FB70();
    assert(MEM32(0x1008) == argument && g_esp == 0x100C && g_eax == 0x12345678);
}
static void *other_thread(void *unused)
{
    (void)unused;
    unsubscribe(0, 0);             /* parent's active destructor is not this thread's */
    return NULL;
}
void sub_00E53162_lifted(void)
{
    uint32_t server = g_ecx, entry = g_esp;
    if (context_mode == 1 && !context_depth) {
        ++context_depth; g_ecx = 0x2100; sub_00E53162(); --context_depth;
    }
    if (context_mode == 2) {
        pthread_t thread; assert(!pthread_create(&thread, NULL, other_thread, NULL));
        assert(!pthread_join(thread, NULL));
    }
    unsubscribe(0, server);
    unsubscribe(0x2200, 0x2200);    /* explicit service arguments remain authoritative */
    g_esp = entry + 4;
}
int main(void)
{
    alarm(15);
    for (unsigned i=0; i<3; ++i) MEM32(0x2000+i*0x100) = 0x3000;
    MEM32(0x3004) = 0xAA01; MEM32(0x3008) = 0xAA02;
    returned = 0; sub_00E4AFF0(); assert(!memcmp(&machine, &getter_result, sizeof machine));
    returned = 0x2000;
    for (unsigned i=0; i<10000; ++i) {
        sub_00E4AFF0(); assert(!memcmp(&machine, &getter_result, sizeof machine));
    }
    returned = 0x2100; sub_00E4AFF0();
    assert(refs[0] == 2 && refs[1] == 2 && adds[0] == 1 && adds[1] == 1 && !adds[2]);
    --refs[0]; --refs[1];           /* the director's final releases precede CRT */
    assert(refs[0] == 1 && refs[1] == 1);
    void_regs before = machine; reenter_release = 1;
    void_castaway_lifetime_end();
    assert(!memcmp(&machine, &before, sizeof machine));
    assert(!refs[0] && !refs[1] && releases[0] == 1 && releases[1] == 1);
    assert(order_count == 2 && order[0] == 1 && order[1] == 0 && adds[0] == 1);
    void_castaway_lifetime_end(); assert(order_count == 2);
    returned = 0x2200; sub_00E4AFF0(); assert(refs[2] == 1 && !adds[2]);
    unsubscribe(0, 0);
    for (context_mode=0; context_mode<3; ++context_mode) {
        g_ecx = 0x2000; g_esp = 0x1100;
        sub_00E53162(); assert(g_esp == 0x1104);
        unsubscribe(0, 0);         /* context is removed after every destructor */
    }
    assert(unsubscribes == 13);
    puts("PASS Castaway lifetime: 10000 borrowed getters, one balanced owner per instance, original return registers, reverse release, teardown reentry, nested/thread-local server context, explicit arguments and consumed stack restored");
    return 0;
}
