"""Castaway neighborhood-load failure uses the shared Base exit, with CS field offsets."""
from pathlib import Path

import build_android as build

ROOT = build.ROOT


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
    assert 'static const struct s2_hood_fail hood_fail_cs = {\n    0x14, 0x2C, 0x34, 0x20, 0, 0x012B53A0u, 0x38\n};' in host
    # Castaway case 6 never reads the result byte (+0x2C); only a null hood (+0x34) is fatal there.
    # Exiting on result 0 turned normal location loads into "file damaged" (0.5-dev, item 6).
    wrapper = host[host.index('void sub_00E82C71(void)'):]
    wrapper = wrapper[:wrapper.index('\n}') + 2].replace('\r', '')
    assert 'MEM32(self + hood_fail_cs.step_off) == 6 &&\n        !MEM32(self + hood_fail_cs.hood_off))\n        neighborhood_load_exit(self, &hood_fail_cs);' in wrapper, wrapper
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
