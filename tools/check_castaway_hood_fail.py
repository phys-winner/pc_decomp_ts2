"""Castaway neighborhood-load failure uses the shared Base exit, with CS field offsets."""
from pathlib import Path

import build_android as build
import audio_probe
import pefile

ROOT = build.ROOT


def loading(host):
    device = (ROOT / 'android/host/d3d9_device.c').read_text(encoding='utf-8')
    assert 'a.loading = s2_is_castaway() ? s2_cs_loading() : !!(s2_touch_context() & S2_TOUCH_LOADING);' in device
    # Setup, message ID, dispatch, step and AL=false exits, deleting destructors.
    pe = pefile.PE(str(ROOT / 'original/SimsCS.exe'), fast_load=True)
    for address, code in {
        0xE83C1B: 'e853eaffff', 0xE826DC: '897e14', 0xE82721: '6823090d8d',
        0xE83B34: '3d23090d8d7417', 0xE83B55: 'e827feffff', 0xE83992: 'e8daf2ffff84c00f84cc000000',
        0xE83354: 'c645ea00', 0xE8390A: 'c645ea00', 0xE83924: '8a45ea', 0xE8275E: 'e84dfeffff',
        0xE852B2: 'e88aecffff', 0xE83FFA: '895e14', 0xE84040: '68ef59fd2c',
        0xE85151: '3def59fd2c0f846d010000', 0xE852CC: 'e82afcffff', 0xE84F0C: 'e886f1ffff84c06a2c0f84c7000000',
        0xE84E74: 'c645f300', 0xE84E8E: '8a45f3', 0xE8407E: 'e8c1fcffff',
    }.items():
        expected = bytes.fromhex(code)
        assert pe.get_data(address - pe.OPTIONAL_HEADER.ImageBase, len(expected)) == expected, hex(address)
    for va in ('E82673', 'E825B0', 'E82C71', 'E83F41', 'E83D44', 'E84097'):
        assert 'sub_00' + va in build.NATIVE_OVERRIDES
    production = host[host.index('struct s2_hood_fail {'):host.index('static const struct s2_hood_fail hood_fail_base')]
    production += host[host.index('static const struct s2_hood_fail hood_fail_cs'):host.index('void void_process_exit(')]
    production += host[host.index('static _Atomic uint32_t cs_hood_loader'):host.index('void sub_A0C46C58_lifted')]
    harness = r"""
#include <stdint.h>
#include <stdatomic.h>
#include <assert.h>
#include <stdio.h>
#define VOID_HAS_CASTAWAY
static uint32_t g_eax,g_ecx,mem[256];
#define MEM32(p) mem[(p)/4]
#define MEM8(p) ((unsigned char*)mem)[p]
static int void_vm_readable(uint32_t p,uint32_t n){return p&&p+n<=sizeof mem;}
#define void_log(...) ((void)0)
static int exits;
struct s2_hood_fail;
static void neighborhood_load_exit(uint32_t self,const struct s2_hood_fail *game);
""" + production + r"""
static void neighborhood_load_exit(uint32_t self,const struct s2_hood_fail *game){
 assert(self==g_ecx&&game==&hood_fail_cs&&!s2_cs_loading());++exits;
}
void sub_00E82673_lifted(void){assert(s2_cs_loading());}
void sub_00E83F41_lifted(void){assert(s2_cs_loading());}
void sub_00E825B0_lifted(void){}
void sub_00E83D44_lifted(void){}
void sub_00E82C71_lifted(void){assert(s2_cs_loading());g_ecx=0;}
void sub_00E84097_lifted(void){assert(s2_cs_loading());g_ecx=0;}
int main(void){
 assert(!s2_cs_loading());
 g_ecx=100;sub_00E82673();MEM32(100+0x14)=6;MEM32(100+0x34)=8;
 g_eax=1;sub_00E82C71();assert(!exits&&s2_cs_loading());
 g_ecx=100;g_eax=256;sub_00E82C71();assert(!exits&&!s2_cs_loading());
 g_ecx=100;sub_00E82673();MEM32(100+0x34)=0;sub_00E82C71();assert(exits==1&&!s2_cs_loading());
 sub_00E82673();g_ecx=200;sub_00E82673();g_ecx=100;sub_00E825B0();assert(s2_cs_loading());
 g_ecx=300;sub_00E83F41();g_ecx=200;sub_00E825B0();assert(s2_cs_loading());
 g_ecx=300;g_eax=1;sub_00E84097();assert(s2_cs_loading());
 g_ecx=300;g_eax=256;sub_00E84097();assert(!s2_cs_loading());
 g_ecx=300;sub_00E83F41();sub_00E83D44();assert(!s2_cs_loading());
 puts("PASS CS loading picture: original PE, both controllers, finish/failure, overlap and teardown");return 0;
}
"""
    audio_probe.compile_probe('cs-loading', harness, {}, ['/experimental:c11atomics'])


def main():
    lifted = (ROOT / 'generated/castaway-x86/castaway_00E80000.c').read_text(encoding='utf-8')
    start = lifted.index('void sub_00E82C71(void) {')
    end = lifted.index('\nvoid sub_00E83981(void) {', start)
    body = lifted[start:end]
    for needle in (
        'eax = MEM32(ebx + 0x14); /* 0x00E82CB9:',
        '/* cmp eax, 0x13u */ /* 0x00E82CBC:',
        'PUSH32(esp, 0xF05F6B5Au); /* 0x00E832E2:',
        'PUSH32(esp, 0xF05F6B60u); /* 0x00E832E7:',
        'MEM8(ebx + 0x2C) = (uint8_t)(LO8(eax)); /* 0x00E83307:',
        'ecx = ebx + 0x34; /* 0x00E83335:',
        'MEM32(ebx + 0x14) = 6; /* 0x00E8333D:',
        'MEM8(ebx + 0x2C) = (uint8_t)(0); /* 0x00E83349:',
        'MEM32(ebx + 0x14) = 0x14u; /* 0x00E8334D:',
        'case 0x00E8335Du: goto L_00E8335D;',
    ):
        assert needle in body, needle
    # Step 6 is the seventh jump-table slot, the same index Base treats as the failed hood.
    cases = [line.strip() for line in body.splitlines() if line.strip().startswith('case 0x')]
    assert cases[6] == 'case 0x00E8335Du: goto L_00E8335D;', cases[:8]

    host = (ROOT / 'android/host/sims2_settings.c').read_text(encoding='utf-8')
    loading(host)
    assert 'static const struct s2_hood_fail hood_fail_cs = {\n    0x14, 0x2C, 0x34, 0x20, 0, 0x012B53A0u, 0x38\n};' in host
    # Castaway case 6 never reads the result byte (+0x2C); only a null hood (+0x34) is fatal there.
    # Exiting on result 0 turned normal location loads into "file damaged" (0.5-dev, item 6).
    wrapper = host[host.index('void sub_00E82C71(void)'):]
    wrapper = wrapper[:wrapper.index('\n}') + 2].replace('\r', '')
    assert 'MEM32(self + hood_fail_cs.step_off) == 6 &&\n        !MEM32(self + hood_fail_cs.hood_off)) {\n        cs_loader_done(&cs_hood_loader, self);\n        neighborhood_load_exit(self, &hood_fail_cs);' in wrapper, wrapper
    exit_test = wrapper[:wrapper.index('neighborhood_load_exit(self, &hood_fail_cs);')]
    assert 'result_off' not in exit_test and 'neighborhood_load_failed(self, &hood_fail_cs)' not in wrapper, wrapper
    assert 'sub_00E82C71' in build.NATIVE_OVERRIDES

    # Save-and-quit OK is confirmed in lifted C and intentionally not a Base safe_quit_sites rewrite.
    dialog = (ROOT / 'generated/castaway-x86/castaway_004F8000.c').read_text(encoding='utf-8')
    assert '/* cmp eax, 0x5301814Cu */ /* 0x004FB57E:' in dialog
    assert 'PUSH32(esp, 0xBEEF4952u); /* 0x004FB5B6:' in dialog
    handler = (ROOT / 'generated/castaway-x86/castaway_00538000.c').read_text(encoding='utf-8')
    assert '/* cmp eax, 0xBEEF4952u */ /* 0x0053B447:' in handler
    assert 'PUSH32(esp, 0xACFD5984u); /* 0x0053B626:' in handler
    assert 'sub_004FB367' not in ''.join(build.NATIVE_OVERRIDES)
    print('PASS castaway neighborhood failure binding')


if __name__ == '__main__':
    main()
