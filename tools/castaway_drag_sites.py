"""Narrow source hooks for the pinned SimsCS native drag path.

Each edit names an original instruction, not a scan or an inferred symbol.
Keep the original RECOMP_(I)CALL and flag import together on taken edges.
"""
import re


def apply(text, filename):
    sites = {}

    def call(pc, instruction, body):
        sites[pc] = (instruction, body)

    def scoped(pc, instruction, start, end):
        call(pc, instruction, b'{ ' + start + b'\n    @CALL@\n    ' + end + b' }')

    group = filename.removeprefix('castaway_').removesuffix('.c')
    if group == '00668000':
        for pc, fn, msg in [('0066FFDB', '0066DC40', 0x200), ('0067009A', '0066E060', 0x204),
                            ('00670102', '0066E260', 0x205), ('00670060', '0066DFA0', 0x207),
                            ('006700EA', '0066E1C0', 0x208)]:
            call(pc, f'RECOMP_CALL(sub_{fn});'.encode(),
                 b'{ uint32_t _cs = s2_cs_drag_translator(%d);\n' % msg +
                 b'    if (s2_cs_drag_translate_ok(%d)) { @CALL@ } else esp += 16;\n' % msg +
                 b'    s2_cs_drag_restore(0, _cs); }')
        for pc in ('0066DCCC', '0066E0FC', '0066E2E8', '0066E03C', '0066E248'):
            scoped(pc, b'RECOMP_ICALL(MEM32(edx + 0x14));',
                   b'uint32_t _cs = s2_cs_drag_raw(MEM32(esp + 8));', b's2_cs_drag_restore(1, _cs);')
    elif group in ('00658000', '00700000', '00590000'):
        pc, instruction, cond, scope = {
            '00658000': ('0065DC65', b'RECOMP_ICALL(MEM32(edx + 0xC));',
                         b's2_cs_drag_post(edi, MEM32(esp), MEM32(edx + 0xC), &_cs)', 2),
            '00700000': ('00707736', b'RECOMP_ICALL(MEM32(eax + 0x3C));',
                         b's2_cs_drag_manager(MEM32(ebp + 8), ecx, MEM32(esp), &_cs)', 3),
            '00590000': ('005926BF', b'RECOMP_ICALL(MEM32(edx + 0x2C));',
                         b's2_cs_drag_router(esi, ecx, MEM32(esp), &_cs)', 4),
        }[group]
        call(pc, instruction, b'{ uint32_t _cs; if (' + cond + b') { @CALL@ }\n'
             b'    else { esp += 4; SET_LO8(eax, 0); } s2_cs_drag_restore(%d, _cs); }' % scope)
    elif group == '00530000':
        call('00533473', b'MEM32(esi + 0x3C) = ebx;',
             b'{ uint32_t _cs_old = MEM32(esi + 0x3C);\n    @CALL@\n'
             b'    s2_cs_controls_mode_changed(esi, _cs_old, ebx); }')
    elif group == '00708000':
        # After the real retained key-focus assignment, including away/back
        # inside one pump slice. Preserve the CALL and its flag import.
        call('00709194', b'RECOMP_CALL(sub_004E30E6);',
             b'@CALL@\n    s2_cs_text_native_changed();')
        call('00708FD2', b'RECOMP_CALL(sub_004E30E6);',
             b'@CALL@\n    s2_cs_drag_widget_capture(esi, MEM32(edi));')
        call('0070902E', b'if (CMP_EQ(_flag_a, _flag_b)) goto L_00709034;',
             b'if (s2_cs_drag_widget_release(esi, eax)) { @CALL@ }')
    elif group == '00608000':
        call('0060B16A', b'RECOMP_CALL(sub_0060AF23);',
             b'if (s2_cs_drag_append(ecx, MEM32(esp))) { @CALL@ } else esp += 4;')
        call('0060B14D', b'RECOMP_CALL(sub_00609E2C);', b's2_cs_drag_replace(ecx);\n    @CALL@')
        call('0060A726', b'RECOMP_CALL(sub_00609E40);', b'unsigned _cs_phase = s2_cs_drag_pop(ecx);\n    @CALL@')
        call('0060A738', b'RECOMP_CALL(sub_0060A36F);',
             # Route revalidation calls original map lookup: synchronize the
             # caller's localized bank, including flags, before that guest call.
             b'{ unsigned _cs_previous;\n    RECOMP_FLAGS_OUT(); RECOMP_REGS_OUT();\n'
             b'    int _cs_ok = s2_cs_drag_route(_cs_phase, ecx, esp - 4, &_cs_previous);\n'
             b'    RECOMP_REGS_IN(); RECOMP_FLAGS_IN();\n    if (_cs_ok) { @CALL@ }\n'
             b'    else { esp += 12; SET_LO8(eax, 0); }\n    s2_cs_drag_route_done(_cs_phase, _cs_previous); }')
        for pc, high in [('0060A3C9', 0), ('0060A445', 1)]:
            call(pc, b'RECOMP_ICALL(MEM32(eax + 0x20));',
                 b'if (s2_cs_drag_callback(MEM32(eax + 0x20), ecx, esp, ebp + 4, %d)) { @CALL@ }\n' % high +
                 b'    else { esp += 16; SET_LO8(eax, 0); }')
        call('0060B47B', b'RECOMP_CALL(sub_0060B11E);',
             b'if (!s2_cs_drag_router_end(ecx, edi)) { @CALL@ } else esp += 16;')
        call('0060B485', b'RECOMP_CALL(sub_0060A2D4);',
             b'if (!s2_cs_drag_no_reselect(esi)) { @CALL@ }')
    elif group == '004C0000':
        # When the old view has selected a replacement CAF, don't send the
        # old stop into it. Run the same scene cursor restore at 004C736D
        # without constructing/cleaning the camera command's temporaries.
        call('004C72E6', b'MEM32(ebp + (-0x2C)) = 0x011A56E0u;',
             b'if (s2_cs_drag_no_pick(ebx, ebp) && s2_cs_drag_skip_camera(ebx)) {\n'
             b'        ecx = MEM32(ebx + 4); eax = MEM32(ecx);\n'
             b'        PUSH32(esp, 1); PUSH32(esp, 0);\n'
             b'        RECOMP_ICALL(MEM32(eax + 0x48)); RECOMP_FLAGS_IN();\n'
             b'        goto L_004C73A8;\n    }\n    @CALL@')
        for pc, insn, before in [
            ('004C69B1', b'eax = MEM32(ecx);', b'if (s2_cs_drag_skip_camera(esi)) goto L_004C6A3C;'),
            ('004C7399', b'eax = MEM32(ebp + 0x10);',
             b'if (s2_cs_drag_no_pick(ebx, ebp)) goto L_004C73A8;'),
            ('004C72AA', b'esi = MEM32(ebx + 0x4);',
             b'if (s2_cs_drag_pan_detached(ebx, ebp)) goto CS_Drag_PanOrnament;'),
            ('004C72D2', b'PUSH32(esp, 0);', b'CS_Drag_PanOrnament:'),
            ('004C72DC', b'/* cmp MEM8(ebx + 0x28), 0 */',
             b'if (s2_cs_drag_pan_stopped(ebx, ebp)) goto L_004C73A8;'),
        ]:
            call(pc, insn, before + b'\n    @CALL@')
    if not sites:
        return text
    for pc, (instruction, body) in sites.items():
        follow = rb'\r?\n    RECOMP_FLAGS_IN\(\);' if instruction.startswith(b'RECOMP_') else b''
        pattern = rb'^    ' + re.escape(instruction) + rb' /\* 0x' + pc.encode() + rb':[^\r\n]*' + follow
        text, n = re.subn(pattern, lambda m: b'    ' + body.replace(b'@CALL@', m[0].lstrip() + b'\n    '),
                          text, flags=re.M)
        if n != 1:
            raise ValueError(f'{filename}: expected one Castaway touch site at {pc}, found {n}')
    decl = b'void s2_cs_text_native_changed(void);\n' if group == '00708000' else b''
    if group == '00530000': decl = b'void s2_cs_controls_mode_changed(uint32_t,uint32_t,uint32_t);\n'
    return b'#include "sims2_cs_drag.h"\n' + decl + text
