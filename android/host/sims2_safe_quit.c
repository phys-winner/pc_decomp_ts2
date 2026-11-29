#include "host.h"
#include <stdatomic.h>

/* Guest message slots and vtable verified in Sims2EP9.exe (base A0000000). */
enum { MSG_VT = 0xA0DA4064u, SAVE = 0xACFD5984u, LOT_RESULT = 0x2D0D20ADu,
       HOOD_RESULT = 0xED51D9B3u, REQUEST = 0x53515131u, LOT_DONE = 0x53515132u };
static atomic_uint generation;
void sub_A0C2F1E8(void);

static uint32_t method(uint32_t self, unsigned slot, int count, const uint32_t *args)
{
    return void_call_guest_this(MEM32(MEM32(self) + slot), self, count, args);
}

static uint32_t message(uint32_t type)
{
    uint32_t size = 0x2c;
    uint32_t m = void_call_guest(0xA01C03B7u, 1, &size, 0);
    if (m) {
        m = void_call_guest_this(0xA01C033Du, m, 0, NULL);
        method(m, 4, 0, NULL);
        method(m, 0x14, 1, &type);
    }
    return m;
}

static int is_message(uint32_t m, uint32_t type)
{
    return m && MEM32(m) == MSG_VT && MEM32(m + 0xc) == type;
}

void s2_lot_quit_dialog(void)
{
    uint32_t input = MEM32(g_esp + 4), out = MEM32(g_esp + 8);
    uint32_t serial = ++generation;
    sub_A0C2F1E8(); /* original thiscall incl. ret 8 */
    if (!(g_eax & 255) || (input & 0x201) != 0x201 || (MEM32(out) & 0x1800) != 0x1800)
        return;

    uint32_t result = g_eax, zero = 0, flags = MEM32(out) & ~0x1801u;
    uint32_t marker = message(REQUEST), save = message(SAVE);
    uint32_t server = void_call_guest(0xA09C5A89u, 0, NULL, 0);
    if (marker && save && server) {
        method(marker, 0x54, 1, &flags);
        method(marker, 0x6c, 1, &serial);
        method(save, 0x2c, 1, &zero);
        method(save, 0x40, 1, &zero);
        method(save, 0x84, 1, &marker); /* retained like the game's own continuation */
        uint32_t args[] = {save, 0};
        method(server, 0x10, 2, args);
        void_log("[safe-quit] posted normal Save %u", serial);
    } else {
        void_log("[safe-quit] could not queue Save; remaining in lot");
    }
    if (save) method(save, 8, 0, NULL);
    if (marker) method(marker, 8, 0, NULL);
    g_eax = result & ~255u; /* cancellation unwind in caller; no quit transition yet */
}

void s2_lot_write_path_finished(uint32_t lot_controller)
{
    uint32_t marker = MEM32(lot_controller + 0x18);
    if (is_message(marker, REQUEST))
        MEM32(marker + 0xc) = LOT_DONE;
}

void s2_normal_save_finished(void)
{
    /* Called as an additional zero-argument lifted call at A0C360DB. */
    g_esp += 4;
    uint32_t marker = MEM32(g_ebp + 0xc);
    if (!is_message(marker, LOT_DONE)) return;
    uint32_t hood = MEM32(g_ebp + 0x70), lot = MEM32(g_ebp + 0x44);
    uint32_t manager = g_edi - 4, serial = MEM32(marker + 0x1c);
    if (!is_message(hood, HOOD_RESULT) || !is_message(lot, LOT_RESULT) ||
        MEM32(hood + 0x24) != lot || MEM32(lot + 0x24) != marker ||
        MEM32(hood + 0x14) != 1 || MEM32(lot + 0x14) != 1 ||
        MEM32(lot + 0x18) != 1 || MEM32(manager + 0x14) != 0x0BEA28C2u ||
        !atomic_compare_exchange_strong(&generation, &serial, serial + 1)) return;
    uint32_t flags = MEM32(marker + 0x18);
    void_log("[safe-quit] normal Save %u complete; resuming quit", serial);
    void_call_guest_this(0xA0C3BE33u, manager, 1, &flags);
}
