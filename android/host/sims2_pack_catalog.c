/* EP9 keeps earlier packs' OBJD definitions in its mandatory objects.package.
 * Filter catalogue registration only; retain definitions and placed objects.
 * Sims2EP9.exe 7b65c2e8: cTSCatalog::AddObject at A0C0F2B2 receives a
 * cTSObjectSelector. selector+60 is its cEdithObjectDefinition; A041B690
 * reads raw word n at definition+4+2*n. Words 40/41 are Valid EP Flags.
 * Multiple bits are alternatives (e.g. the OFB/AL elevators), not AND.
 */
#include "host.h"
#include "sims2_packs.h"
#include "dircache.h"
#include <sys/stat.h>

static uint32_t catalog_disabled_packs(void)
{
    static const struct { const char *folder; uint32_t bit; } packs[] = {
        {"EP1", 0x00002u}, {"EP2", 0x00004u}, {"EP3", 0x00008u},
        {"SP1", 0x00010u}, {"SP2", 0x00020u}, {"EP4", 0x00040u},
        {"EP5", 0x00080u}, {"SP4", 0x00100u}, {"SP5", 0x00200u},
        {"EP6", 0x00400u}, {"SP6", 0x00800u}, {"EP7", 0x02000u},
        {"SP7", 0x04000u}, {"EP8", 0x10000u}
    };
    uint32_t mask = 0;
    for (unsigned i = 0; i < sizeof packs / sizeof packs[0]; ++i) {
        /* Match main.c:pack_present. An absent pack has no visible checkbox,
         * but its inherited definitions still exist in EP9. */
        char path[1200];
        struct stat st;
        snprintf(path, sizeof path, "%s/%s/TSData", void_root_dir(), packs[i].folder);
        if (!pack_enabled(packs[i].folder) || dircache_stat(path, &st) || !S_ISDIR(st.st_mode))
            mask |= packs[i].bit;
    }
    return mask;
}

static int catalog_pack_hidden(uint32_t catalog, uint32_t selector)
{
    if (s2_is_castaway()) return 0;
    uint32_t disabled = catalog_disabled_packs();
    if (!disabled || !void_vm_readable(catalog, 4) ||
        MEM32(catalog) != 0xA0E91B4Cu || !void_vm_readable(selector, 0x64) ||
        MEM32(selector) != 0xA0DCD1A4u) return 0;
    uint32_t definition = MEM32(selector + 0x60);
    if (!void_vm_readable(definition, 0x88)) return 0;
    uint32_t vtable = MEM32(definition);
    if (vtable != 0xA0DC2D00u && vtable != 0xA0DC3B30u) return 0;
    uint32_t required = MEM16(definition + 0x84) |
        ((uint32_t)MEM16(definition + 0x86) << 16);
    return required && !(required & ~disabled);
}

void sub_A0C0F2B2_lifted(void);
void sub_A0C0F2B2(void)
{
    static unsigned rejected;
    if (void_vm_readable(g_esp, 8) &&
        catalog_pack_hidden(g_ecx, MEM32(g_esp + 4))) {
        uint32_t selector = MEM32(g_esp + 4), definition = MEM32(selector + 0x60);
        if (++rejected <= 16)
            void_log("[packs-catalog] hide required=%08X disabled=%08X selector=%08X",
                MEM32(definition + 0x84), catalog_disabled_packs(), selector);
        /* Original rejection returns false in AL, callee pops selector. */
        g_eax &= 0xFFFFFF00u;
        g_esp += 8;
        return;
    }
    sub_A0C0F2B2_lifted();
}
