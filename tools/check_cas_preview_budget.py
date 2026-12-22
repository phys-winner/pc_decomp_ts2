"""The production CAS budget wrapper against the original loop's control flow."""
from pathlib import Path
import struct

from audio_probe import CLANG, compile_probe


def check_original_loop(root):
    """Execute the exe's budget/CMOVE/back-edge, stubbing resource work only."""
    import pefile
    from unicorn import Uc, UC_ARCH_X86, UC_MODE_32, UC_HOOK_CODE
    from unicorn import x86_const as x86

    pe = pefile.PE(str(root / 'original/Sims2EP9.exe'))
    image = pe.get_memory_mapped_image()
    image_base = pe.OPTIONAL_HEADER.ImageBase
    assert image_base == 0xA0000000
    signatures = {0xA0758980: b'\x83\x65\x44\x00',
                  0xA0758DBF: b'\xe8', 0xA0758E14: b'\x0f\x82'}
    for address, expected in signatures.items():
        assert image[address-image_base:address-image_base+len(expected)] == expected
    for cap, kinds, expected in (
        (0, (0, 0, 1, 0, 1, 1), (0, 0, 6)),
        (1, (0, 0, 1, 0, 1, 1), (1, 2, 3)),
        (2, (0, 0, 1, 0, 1, 1), (2, 3, 1)),
        (0xffffffff, (0, 0, 1, 0, 1, 1), (3, 3, 0)),
        (1, (0, 0, 0, 0), (0, 4, 0)),
    ):
        uc = Uc(UC_ARCH_X86, UC_MODE_32)
        uc.mem_map(image_base, (len(image)+4095) & ~4095)
        uc.mem_write(image_base, image)
        uc.mem_map(0x20000000, 0x20000)
        owner, frame, stack, head = 0x20001000, 0x20008000, 0x20006000, 0x20002000

        def write32(address, value):
            uc.mem_write(address, struct.pack('<I', value))

        def read32(address):
            return struct.unpack('<I', uc.mem_read(address, 4))[0]

        write32(owner+0x20, head)
        write32(head, head)
        write32(owner+0x24, len(kinds))
        write32(owner+0x64, cap)
        uc.reg_write(x86.UC_X86_REG_EBX, owner)
        uc.reg_write(x86.UC_X86_REG_EBP, frame)
        uc.reg_write(x86.UC_X86_REG_ESP, stack)
        seen = []

        def hook(machine, address, size, data):
            if address in (0xA0758E1A, 0xA0758E36):
                machine.emu_stop()
            elif address == 0xA075899F:
                # Resource acquisition/rendering is outside this control-flow oracle.
                # The exe still increments its own processed counter via CMOVE.
                kind = kinds[len(seen)]
                seen.append(kind)
                machine.mem_write(frame+0x5F, bytes([kind]))
                machine.reg_write(x86.UC_X86_REG_EDI, 0)
                machine.reg_write(x86.UC_X86_REG_ESI, 0)
                machine.reg_write(x86.UC_X86_REG_EIP, 0xA0758DA8)
            elif address == 0xA0758DBF:
                # Original list removal is thiscall ret4; every head leaves the queue.
                write32(owner+0x24, read32(owner+0x24)-1)
                machine.reg_write(x86.UC_X86_REG_ESP, machine.reg_read(x86.UC_X86_REG_ESP)+4)
                machine.reg_write(x86.UC_X86_REG_EIP, 0xA0758DC4)
            elif address == 0xA0758E09:
                # Destroy the empty per-item temporary, no arguments.
                machine.reg_write(x86.UC_X86_REG_EIP, 0xA0758E0E)

        uc.hook_add(UC_HOOK_CODE, hook)
        uc.emu_start(0xA0758980, 0xA0758E36, count=10000)
        actual = sum(seen), len(seen)-sum(seen), read32(owner+0x24)
        assert actual == expected, (cap, kinds, actual, expected)
        assert read32(owner+0x64) == cap
    print('PASS original x86 CAS budget: unsigned cap, CMOVE count, rejected heads, back-edge')

def check_cs_loop(root):
    import pefile
    from unicorn import Uc, UC_ARCH_X86, UC_MODE_32, UC_HOOK_CODE
    from unicorn import x86_const as x86

    pe = pefile.PE(str(root / 'generated/input/SimsCS.exe'), fast_load=True)
    for cap, kinds, expected in ((0, [1], []), (1, [0, 0, 1, 1], [0, 0, 1]),
                                 (2, [1, 0, 1, 1], [1, 0, 1]), (0xffffffff, [0, 1], [0, 1]),
                                 (1, [], [])):
        uc = Uc(UC_ARCH_X86, UC_MODE_32)
        uc.mem_map(0x621000, 0x1000)
        uc.mem_write(0x621000, pe.get_data(0x621000 - pe.OPTIONAL_HEADER.ImageBase, 0x1000))
        owner, frame, head = 0x20000, 0x21000, 0x22000
        uc.mem_map(owner, 0x4000)
        def put(at, value):
            uc.mem_write(at, struct.pack('<I', value))
        put(owner + 0x4c, cap)
        put(owner + 0x18, head)
        put(head, head + 8 if kinds else head)
        put(frame - 0x1c, owner)
        uc.reg_write(x86.UC_X86_REG_EDI, owner)
        uc.reg_write(x86.UC_X86_REG_EBP, frame)
        seen = []
        def hook(machine, address, size, data):
            if address == 0x621505:
                seen.append(kinds[len(seen)])
                machine.mem_write(frame - 0xe, bytes([seen[-1]]))
                machine.reg_write(x86.UC_X86_REG_EIP, 0x621911)
            elif address == 0x621921:
                if len(seen) == len(kinds):
                    put(head, head)
                machine.reg_write(x86.UC_X86_REG_EIP, 0x621973)
        uc.hook_add(UC_HOOK_CODE, hook)
        uc.emu_start(0x6214e6, 0x62199f, count=1000)
        assert uc.reg_read(x86.UC_X86_REG_EIP) == 0x62199f and seen == expected
        assert bytes(uc.mem_read(frame - 0x2c, 4)) == struct.pack('<I', sum(seen))
    print('PASS CS original x86 CAS sentinel, counted/rejected heads and unsigned cap')


HOST = r"""
#include <stdint.h>
#include <assert.h>
#include <stdio.h>
#include <string.h>
static uint32_t mem[16384], g_ecx, g_eax, g_edi, g_ebx, g_esi, g_esp;
static uint32_t *word(uint32_t address) { return &mem[address / 4]; }
#define MEM32(a) (*word(a))
#define MEM8(a) (*(uint8_t *)word(a))
static int main_thread = 1;
static int void_is_main_guest_thread(void) { return main_thread; }
static int void_vm_readable(uint32_t a, uint32_t n) { return a && (uint64_t)a + n <= sizeof mem; }
static int void_vm_writable(uint32_t a, uint32_t n) { return a && (uint64_t)a + n <= sizeof mem; }
typedef struct { uint32_t eax, ecx, esp; } void_regs;
static void void_regs_save(void_regs *r) { *r = (void_regs){g_eax, g_ecx, g_esp}; }
static void void_regs_load(const void_regs *r) { g_eax = r->eax; g_ecx = r->ecx; g_esp = r->esp; }
static void void_log(const char *fmt, ...) { (void)fmt; }
static uint64_t void_monotonic_ns(void) { return 0; }
static uint32_t void_call_guest_this(uint32_t va, uint32_t self, int nargs, const uint32_t *args) {
 (void)va; (void)self; (void)nargs; (void)args; return 0;
}
static void (*void_resolve(uint32_t va))(void) { (void)va; return 0; }
void sub_A07444D5(void) {}
void sub_A05D8ED0_lifted(void) {}
void sub_A05DBD1C_lifted(void) {}
void sub_A072A65B_lifted(void) {}

static int expensive, preamble, rejects, reenter;
static int kinds[16], kind_n, kind_i;
void sub_A07588F7(void);

/* A0758980 zeroes [ebp+0x44]. A0758984 skips the walk when the cap is 0.
 * A07589A5 sets [ebp+0x5F]; A0758BAE clears it and skips the bitmap body.
 * A0758DAF/A0758DB2 increments only when that flag stays set. A0758DBF always
 * removes the head (dec [this+0x24]). A0758E11 loops while processed < cap. */
void sub_A07588F7_lifted(void) {
 uint32_t ebx = g_ecx;
 uint32_t saved_ebx = g_ebx, saved_esi = g_esi, saved_edi = g_edi;
 ++preamble;
 uint32_t processed = 0;
 if (MEM32(ebx + 0x64) > 0) {
  while (MEM32(ebx + 0x24) != 0) {
   int flag = 1;
   int kind = kind_i < kind_n ? kinds[kind_i] : 1;
   if (!kind) { flag = 0; ++rejects; }
   else {
    ++expensive;
    if (reenter) { reenter = 0; g_ecx = ebx; sub_A07588F7(); }
   }
   ++kind_i;
   if (flag) ++processed;
   MEM32(ebx + 0x24) -= 1;
   if (!(processed < MEM32(ebx + 0x64))) break;
  }
 }
 g_eax = (g_eax & ~0xffu) | 1u;
 g_ebx = saved_ebx; g_esi = saved_esi; g_edi = saved_edi;
 g_esp += 8;
}
"""

CASES = r"""
static void load(uint32_t owner, uint32_t cap, uint32_t count, const int *item, int n)
{
 MEM32(owner + 0x64) = cap;
 MEM32(owner + 0x24) = count;
 kind_n = n; kind_i = 0;
 for (int i = 0; i < n; ++i) kinds[i] = item[i];
}

static void call(uint32_t owner)
{
 g_ecx = owner; g_eax = 0x11223300u; g_ebx = 0x55; g_esi = 0x66; g_edi = 0x77; g_esp = 200;
 sub_A07588F7();
}

int main(void)
{
 uint32_t owner = 0x400;
 const int mixed[] = {0, 0, 1, 0, 1, 1};
 load(owner, 0, 3, mixed, 3);
 call(owner);
 assert(expensive == 0 && rejects == 0 && MEM32(owner + 0x24) == 3);
 assert(MEM32(owner + 0x64) == 0 && g_eax == 0x11223301u && g_esp == 208 && g_ebx == 0x55);

 load(owner, 0xffffffffu, 6, mixed, 6);
 call(owner);
 assert(expensive == 1 && rejects == 2 && MEM32(owner + 0x24) == 3);
 assert(MEM32(owner + 0x64) == 0xffffffffu && preamble == 2);
 call(owner);
 assert(expensive == 1 && rejects == 2 && MEM32(owner + 0x24) == 3);
 assert(MEM32(owner + 0x64) == 0xffffffffu && g_esp == 208);

 s2_preview_frame_submitted();
 call(owner);
 assert(expensive == 2 && rejects == 3 && MEM32(owner + 0x24) == 1);
 assert(MEM32(owner + 0x64) == 0xffffffffu);
 call(owner);
 assert(expensive == 2 && MEM32(owner + 0x24) == 1);
 s2_preview_frame_submitted();
 call(owner);
 assert(expensive == 3 && rejects == 3 && MEM32(owner + 0x24) == 0);
 assert(MEM32(owner + 0x64) == 0xffffffffu);

 s2_preview_frame_submitted();
 const int draws[] = {1, 1, 1, 1};
 load(owner, 1, 4, draws, 4);
 int seen_preamble = preamble;
 call(owner);
 assert(expensive == 4 && MEM32(owner + 0x24) == 3 && MEM32(owner + 0x64) == 1);
 call(owner);
 assert(expensive == 4 && MEM32(owner + 0x24) == 3 && MEM32(owner + 0x64) == 1);

 main_thread = 0;
 load(owner, 4, 4, draws, 4);
 call(owner);
 assert(expensive == 8 && MEM32(owner + 0x24) == 0 && MEM32(owner + 0x64) == 4);
 main_thread = 1;
 load(owner, 4, 4, draws, 4);
 call(owner);
 assert(expensive == 8 && MEM32(owner + 0x24) == 4);

 s2_preview_frame_submitted();
 reenter = 1;
 load(owner, 9, 3, draws, 3);
 call(owner);
 assert(expensive == 9 && MEM32(owner + 0x24) == 2 && MEM32(owner + 0x64) == 9);
 /* cap-1, same-frame skip, off-main drain, same-frame skip, outer, nested */
 assert(preamble == seen_preamble + 6 && g_esp == 216 && g_eax == 0x11223301u);
 assert(g_esi == 0x66 && g_edi == 0x77 && g_ebx == 0x55);

 s2_preview_frame_submitted();
 const int misses[] = {0, 0, 0, 0};
 load(owner, 0xffffffffu, 4, misses, 4);
 call(owner);
 assert(expensive == 9 && rejects == 7 && MEM32(owner + 0x24) == 0);
 assert(MEM32(owner + 0x64) == 0xffffffffu && g_esp == 208);
 puts("PASS CAS preview budget: one counted item per frame, original cap restored");
 return 0;
}
"""

if __name__ == "__main__":
    root = Path(__file__).parents[1]
    check_original_loop(root)
    original = root.joinpath("android/host/sims2_previews.c").read_text(encoding="utf-8")
    source = original.split('#include "host.h"', 1)[1]
    from preview_budget_fixture import insert
    source=insert(source)
    assert "sub_A07588F7_lifted" in source and "MEM32(owner + 0x64) = saved" in source
    builder = root.joinpath("tools/build_android.py").read_text(encoding="utf-8")
    assert builder.count('"sub_A07588F7"') == 1
    assert '"sub_A07588FB"' not in builder
    generated = root.joinpath("generated/sims2-x86/sims2_A0758000.c").read_text(encoding="utf-8")
    for site in (
        "0xA0758984: cmp dword ptr [ebx + 0x64], 0",
        "0xA0758DB2: cmove eax, ecx",
        "0xA0758DBF: call 0xa075970c",
        "0xA0758E11: cmp eax, dword ptr [ebx + 0x64]",
        "0xA0758E14: jb 0xa0758995",
    ):
        assert generated.count(site) == 2  # entry A07588F7 and the unhooked overlap A07588FB
    assert "call 0xa07588fb" not in generated.lower()
    compile_probe("cas-preview-budget", HOST + source + CASES, {})

    check_cs_loop(root)
    cs_host = HOST.split('static int expensive')[0] + r"""
#define VOID_HAS_CASTAWAY 1
#define RECOMP_RETADDR 0xdead0000u
void sub_A07588F7_lifted(void) {}
static uint32_t seen, nested;
static int recurse, enqueue;
void sub_0062145A(void);
void sub_0062145A_lifted(void) {
 if (enqueue) {
  uint32_t head = MEM32(g_ecx + 0x18);
  MEM32(head) = head + 8;
  enqueue = 0;
 }
 seen = MEM32(g_ecx + 0x4c);
 if (recurse) {
  recurse = 0;
  sub_0062145A();
  nested = seen;
  seen = MEM32(g_ecx + 0x4c);
 }
 g_esp += 8;
}
"""
    cs_cases = r"""
int main(void) {
 const uint32_t owner = 0x400, head = 0x800;
 g_ecx = owner; (void)g_esi; (void)g_ebx;
 MEM32(owner + 0x4c) = 9;
 MEM32(owner + 0x18) = head;
 MEM32(head) = head;
 g_esp = 64;
 for (unsigned i = 64; i < 256; i += 8) MEM32(i) = RECOMP_RETADDR;
 enqueue = 1; sub_0062145A(); assert(seen == 0 && MEM32(head) == head + 8);
 MEM32(owner + 0x18) = 0xffffffffu;
 sub_0062145A(); assert(seen == 9);
 MEM32(owner + 0x18) = head;
 MEM32(head) = head + 8;
 recurse = 1;
 sub_0062145A(); assert(seen == 1 && nested == 0 && MEM32(owner + 0x4c) == 9);
 sub_0062145A(); assert(seen == 0);
 s2_preview_frame_submitted();
 main_thread = 0; sub_0062145A(); assert(seen == 9);
 main_thread = 1; MEM32(g_esp) = 0; sub_0062145A(); assert(seen == 9);
 MEM32(owner + 0x4c) = 0; sub_0062145A(); assert(seen == 0);
 MEM32(owner + 0x4c) = 0xffffffffu;
 sub_0062145A(); assert(seen == 1 && MEM32(owner + 0x4c) == 0xffffffffu);
 puts("PASS CS CAS frame, empty/invalid head, reentry, saved cap and continuation");
 return 0;
}
"""
    trace = root.joinpath("android/host/sims2_cs_native_trace.h").read_text(encoding="utf-8")
    compile_probe("cs-cas-preview-budget", cs_host + source + cs_cases,
                  {"sims2_cs_native_trace.h": trace}, compiler_override=CLANG)
