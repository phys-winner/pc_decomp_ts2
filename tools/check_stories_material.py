"""Compare both material kernels with all three original x86 images on synthetic scopes and token buffers."""
import random
import struct
from pathlib import Path

import pefile
import unicorn
from unicorn.x86_const import (UC_X86_REG_EAX, UC_X86_REG_ECX, UC_X86_REG_EDX,
                               UC_X86_REG_ESP, UC_X86_REG_EFLAGS)

import audio_probe
import map_stories_kernels

ROOT = Path(__file__).resolve().parents[1]
BASE = 0x3000000
SP = BASE + 61000
SELF = BASE + 32
TEXT = BASE + 96
POOL = BASE + 224
VECTOR = BASE + 352
OPTIONS = BASE + 512
ENTRIES = {"PS": (0xC441B0, 0xC7B3D0, 0x11A93F0), "LS": (0xBD53D0, 0xC0F4B0, 0x10F46D8),
           "CS": (0xCAF050, 0xCEC210, 0x1223720)}


def words(*v):
    return struct.pack("<%dI" % len(v), *v)


def original(edition):
    with pefile.PE(str(ROOT / "original" / f"Sims{edition}.exe"), fast_load=True) as pe:
        data, start = pe.get_memory_mapped_image(), pe.OPTIONAL_HEADER.ImageBase
    m = unicorn.Uc(unicorn.UC_ARCH_X86, unicorn.UC_MODE_32)
    m.mem_map(start, (len(data) + 4095) & ~4095)
    m.mem_write(start, data)
    m.mem_map(BASE, 65536)
    m.mem_map(0, 4096)
    m.mem_write(0, words(0xababab))
    return m


def cases():
    rng = random.Random(4600)
    for i in range(256):
        data = bytearray(704)
        data[:4] = words(0xababab)
        key = rng.randbytes(1 + i % 15)
        data[96:96 + len(key)] = key
        data[32 + 44] = 1
        data[52:60] = words(POOL, POOL + 28)
        # One of seven buckets contains a wrong length, a wrong key, then a hit.
        total = 0
        for c in key:
            x = (total + (c if c < 128 else c - 256)) & 0xffffffff
            total = x + (x < total)
        slot = 224 + 4 * (total % 7)
        data[slot:slot + 4] = words(VECTOR)
        data[352:400] = (words(VECTOR + 16, TEXT, 25, 7) +
                         words(VECTOR + 32 if i % 3 else 0, OPTIONS, len(key), 3) +
                         words(0, TEXT, len(key), 0x98765432 if i % 5 else 0))
        data[512] = key[0] ^ 1
        yield 0, bytes(data), words(BASE, TEXT, len(key), 0)

        data = bytearray(704)
        data[:4] = words(0xababab)
        data[32:80] = words(123, POOL, POOL + 128, 0, 9, 0xface2323, VECTOR,
                            VECTOR + 16, VECTOR + 128, OPTIONS, OPTIONS, OPTIONS + 160)
        text = b"".join(rng.choice((b" ", b"\r\n", b"\t", b"   ")) + rng.choice(
            (b"A", b"var", b"some-Name", b"4.5", b"z")) for _ in range(1 + i % 12))
        text = (text if i % 2 else text.lstrip()) + b"\t " * (i % 3)
        if i % 9 == 0:
            text = b"abc" + bytes(x for x in range(33, 127) if x not in (34, 40, 41))
        if i % 9 == 1:
            text = b"x" * 127
        if i % 9 == 2:
            text = b"xyz " * 30
        data[96:96 + len(text)] = text
        yield 1, bytes(data), words(BASE, TEXT, i % 4, i >> 1 & 3)


def reference(edition, machine, op, data, frame):
    machine.mem_write(BASE, data)
    machine.mem_write(SP, frame)
    machine.reg_write(UC_X86_REG_ECX, SELF)
    machine.reg_write(UC_X86_REG_ESP, SP)
    machine.emu_start(ENTRIES[edition][op], BASE, count=100000)
    regs = [machine.reg_read(r) for r in (UC_X86_REG_EAX, UC_X86_REG_ECX, UC_X86_REG_EDX, UC_X86_REG_ESP)]
    assert regs[-1] == SP + (16 if op else 12)
    flags = machine.reg_read(UC_X86_REG_EFLAGS)
    assert flags & 1 == 0
    zf = flags >> 6 & 1
    return words(*regs, zf) + machine.mem_read(BASE, len(data)) + machine.mem_read(SP, 16)


HARNESS = r'''
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define BASE 0x3000000u
#define RECOMP_RETADDR BASE
#define GPTR(p) ((void *)(mem + ((p) - BASE)))
#define MEM32(p) (*(uint32_t *)GPTR(p))
#define MEM8(p) (*(uint8_t *)GPTR(p))
#define ARG(i) MEM32(g_esp + 4 + 4*(i))
#define FK_NARROW(k,n) (k)
enum { FK_ADD, FK_TEST };
static uint8_t mem[65536];
static uint32_t g_esp, g_eax, g_ecx, g_edx, g_fs_base = BASE, g_flag_k, g_flag_a, g_flag_b, g_flag_cf;
static unsigned fallback;
static int void_vm_readable(uint32_t p, uint32_t n) { return p >= BASE && n <= 65536 && p-BASE <= 65536-n; }
#define void_vm_writable void_vm_readable
static int cs_crt_may_yield(uint32_t n) { (void)n; return 0; }
static void cs_native_active(unsigned *p,const char *s) { (void)s; *p = 1; }
void sub_00CAF050_lifted(void) { ++fallback; }
void sub_00CEC210_lifted(void) { ++fallback; }
'''
MAIN = r'''
static void decode(unsigned char *dst, const char *src, size_t size) {
    for (size_t i = 0; i < size; ++i) {
        char hex[3] = {src[i*2], src[i*2+1], 0};
        dst[i] = (unsigned char)strtol(hex,NULL,16);
    }
}
int main(void) {
    for (unsigned i = 0; i < sizeof cases / sizeof *cases; ++i) {
        uint32_t expected[185];
        g_esp = BASE + 61000; g_ecx = BASE + 32;
        decode(mem, cases[i], 704);
        decode(mem+61000, cases[i]+1408, 16);
        decode((unsigned char *)expected, cases[i]+1440, sizeof expected);
        if (i & 1) sub_00CEC210(); else sub_00CAF050();
        uint32_t zf = g_flag_k == FK_ADD ? g_flag_a + g_flag_b == 0 : !(g_flag_a & g_flag_b);
        if (fallback || g_eax != expected[0] || g_ecx != expected[1] || g_edx != expected[2] ||
            g_esp != expected[3] || zf != expected[4] || g_flag_cf ||
            memcmp(mem, expected+5, 704) || memcmp(mem+61000,expected+181,16)) {
            fprintf(stderr, "case %u unexpected return, registers, flags or writes\n",i);
            return 1;
        }
    }
    g_esp = BASE + 61000; g_ecx = BASE + 32; ARG(0) = BASE + 96;
    strcpy(GPTR(ARG(0)), "cmd -option"); sub_00CEC210();
    strcpy(GPTR(ARG(0)), "cmd (nested)"); sub_00CEC210();
    strcpy(GPTR(ARG(0)), "cmd"); MEM32(g_ecx+32) = BASE+352; sub_00CEC210();
    MEM8(g_ecx+44) = 0; ARG(1) = 2; sub_00CAF050();
    MEM32(g_esp) = 0; sub_00CAF050(); sub_00CEC210();
    if (fallback != 6) return 2;
    puts("PASS material lookups, tokens and fallback");
    return 0;
}
'''


def main():
    machines = {e: original(e) for e in ENTRIES}
    for e, (_, _, table) in ENTRIES.items():
        assert [i for i, c in enumerate(machines[e].mem_read(table, 256)) if c & 1] == [9, 10, 13, 32]
        if e != "CS":
            for src, dst in zip(ENTRIES["CS"][:2], ENTRIES[e][:2]):
                assert f"#define sub_{src:08X} sub_{dst:08X}\n" in map_stories_kernels.section(e)
    vectors = []
    for op, data, frame in cases():
        results = {reference(e, machine, op, data, frame) for e, machine in machines.items()}
        assert len(results) == 1
        vectors.append('"' + (data + frame + results.pop()).hex() + '"')
    crt = (ROOT / "android/host/crt_native.c").read_text(encoding="utf-8")
    span = crt[crt.index("static int cs_crt_span"):crt.index("static int cs_crt_may_yield")]
    kernel = (ROOT / "android/host/stories_material.h").read_text(encoding="utf-8").replace("#pragma once", "")
    fixture = HARNESS + span + kernel + '\nstatic const char *cases[] = {\n' + ',\n'.join(vectors) + '\n};\n' + MAIN
    audio_probe.compile_probe("stories-material", fixture, {}, compiler_override=audio_probe.CLANG,
                              extra_flags=("/clang:--target=x86_64-pc-windows-msvc", "/O2"))


if __name__ == "__main__":
    main()
