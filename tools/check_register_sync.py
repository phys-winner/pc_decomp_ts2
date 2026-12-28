"""Exact per-site masks and fail-closed parser contracts, no compiler required."""
import os
import json
import tempfile
from pathlib import Path
from unittest.mock import patch
import register_sync as R

E, C, B, S, X, K, A, F, CF = [R.BITS[n] for n in ('eax', 'ecx', 'ebx', 'esp', 'xmm1', '_flag_k', '_flag_a', '_flag_b', '_cf')]
AVAILABLE = E | C | B | S | X | R.FLAGS


def fixture(code):
    return ('void sub_1(void) {\n uint32_t _cf = 0;\n int _df = 1;\n'
            ' uint32_t _flag_k = FK_NONE;\n uint32_t _flag_a = 0, _flag_b = 0;\n'
            ' uint32_t _itail_tgt = 0;\n RECOMP_REGS_LOCALS\n RECOMP_ENTER(0x1u);\n' + code + '\n}\n')


def masks(code):
    b = R.Body(fixture(code), AVAILABLE)
    return [(n.kind, n.selected) for n in b.nodes if n.kind in ('out', 'in')]


def check(name, code, expected):
    got = masks(code)
    assert got == expected, (name, got, expected)
    R.rewrite(fixture(code), AVAILABLE)
    return code


def main():
    call = 'RECOMP_CALL(foo);\nRECOMP_FLAGS_IN();\n'
    end = 'RECOMP_FLAGS_OUT(); RECOMP_REGS_OUT(); return;'
    check('diamond', 'if (ecx) eax = 7;\n' + call + 'eax = 9;\n' + end,
          [('out', E | S), ('in', 0), ('in', 0), ('out', 0), ('out', E)])
    check('merge OUT forces IN on clean arm', 'if (ecx) goto L_write;\n' + call +
          'goto L_join;\nL_write:\neax = 7;\nL_join:\n' + end,
          [('out', S), ('in', E), ('in', 0), ('out', 0), ('out', E)])
    check('loop', 'L_loop:\neax += 1;\n' + call + 'if (ecx) goto L_loop;\n' + end,
          [('out', E | S), ('in', E | C | S), ('in', 0), ('out', 0), ('out', 0)])
    check('partial XMM', call + '_xmm[1].u32[0] = eax;\n' + end,
          [('out', S), ('in', E | X), ('in', 0), ('out', 0), ('out', X)])
    check('flags', '_flag_k = FK_CMP; _flag_a = eax; _flag_b = ecx; _cf = 0;\n' + call +
          'MEM32(ebx) = recomp_cond(_flag_k, _flag_a, _flag_b, CC_E);\n' + end,
          [('out', S | R.FLAGS), ('in', B), ('in', K | A | F), ('out', 0), ('out', 0)])
    check('switch table', 'eax = 7;\ngoto _ljump;\nL_one:\neax = 8;\n' + end +
          '\n_ljump:\nswitch (_itail_tgt) {\ncase 0x1234: goto L_one;\ndefault: RECOMP_ITAIL(_itail_tgt); ' + end + '\n}',
          [('out', 0), ('out', E), ('out', R.FLAGS), ('out', AVAILABLE & R.REGS)])
    check('tail', 'eax = 7;\nRECOMP_FLAGS_OUT(); RECOMP_REGS_OUT(); RECOMP_ITAIL(eax); return;',
          [('out', 0), ('out', E)])
    # Exact expected landing-pad result: the complete original byte sequence,
    # including every full transfer, stays untouched.
    landing = ('#undef RECOMP_CALLER_VA\n#define RECOMP_REGS_OUT() (g_eax = l_eax)\n' +
               fixture('RECOMP_EH_ENTER();\ngoto _ljump;\n_ljump:\n' + end)).encode()
    preserved, report = R.apply(landing, {'sub_1'}, '1')
    assert preserved == landing and report['bodies'] == 0
    assert report['refused'] == [{'function': 'sub_1', 'reason': 'EH nonlocal landing pad: full body retained'}]
    check('opaque host', call + 'host_hook();\n' + end,
          [('out', S), ('in', AVAILABLE & R.REGS), ('in', R.FLAGS), ('out', R.FLAGS), ('out', AVAILABLE & R.REGS)])
    check('opaque indirect target expression', 'RECOMP_ICALL(host_target());\nRECOMP_FLAGS_IN();\nMEM32(ebx) = eax;\n' + end,
          [('out', AVAILABLE), ('in', E | B), ('in', 0), ('out', 0), ('out', 0)])
    check('conditional flag assignment', call + 'if (ecx) _cf = eax;\n' + end,
          [('out', S), ('in', C | E), ('in', CF), ('out', CF), ('out', 0)])
    check('POP32', call + 'POP32(esp, eax);\n' + end,
          [('out', S), ('in', S), ('in', 0), ('out', 0), ('out', S | E)])
    check('SET_LO8', call + 'SET_LO8(eax, ecx);\n' + end,
          [('out', S), ('in', E | C), ('in', 0), ('out', 0), ('out', E)])
    check('memory RHS assignment', call + 'MEM32(ebx) = (eax = 7);\n' + end,
          [('out', S), ('in', E | B), ('in', 0), ('out', 0), ('out', E | B)])
    check('compound RHS assignment', call + 'eax += (ecx = 7);\n' + end,
          [('out', S), ('in', E | C), ('in', 0), ('out', 0), ('out', E | C)])
    check('setter RHS assignment', call + 'SET_LO8(eax, (ecx = 7));\n' + end,
          [('out', S), ('in', E | C), ('in', 0), ('out', 0), ('out', E | C)])
    check('increment argument', call + '__builtin_bswap32(eax++);\n' + end,
          [('out', S), ('in', E), ('in', 0), ('out', 0), ('out', E)])
    check('XMM temporary', call + '{ xmm_t _s = _xmm[1]; _xmm[1].u32[0] = _s.u32[0] ^ eax; }\n' + end,
          [('out', S), ('in', X | E), ('in', 0), ('out', 0), ('out', X)])
    check('generated temporary then full assignment', call + '{ uint32_t _t = ecx; eax = _t; }\n' + end,
          [('out', S), ('in', C), ('in', 0), ('out', 0), ('out', E)])
    check('callee changes flags without FLAGS_IN', 'RECOMP_CALL(foo);\n' + end,
          [('out', S), ('in', 0), ('out', R.FLAGS), ('out', 0)])
    check('nested assignment defines both', call + 'eax = (ecx = 7);\n' + end,
          [('out', S), ('in', E | C), ('in', 0), ('out', 0), ('out', E | C)])
    check('POPAD implicit kills', call + 'POPAD();\n' + end,
          [('out', S), ('in', S), ('in', 0), ('out', 0), ('out', E | C | B | S)])
    check('PUSHAD implicit reads', call + 'PUSHAD();\n' + end,
          [('out', S), ('in', E | C | B | S), ('in', 0), ('out', 0), ('out', S)])
    check('JECXZ after call both arms kill ECX', call +
          'if (ecx == 0) goto L_zero;\nMEM32(ebx) = 7;\necx = 1;\ngoto L_end;\n'
          'L_zero:\necx = 0;\nL_end:\n' + end,
          [('out', S), ('in', C | B), ('in', 0), ('out', 0), ('out', C)])
    for expression, bits in (
            ('MEM32(ebx) = (ecx = 7)', B | C),
            ('eax += ecx, ebx = 7', E | C | B),
            ('eax = (ebx <<= 3)', E | B), ('eax = (ebx >>= 3)', E | B),
            ('ecx ? eax++ : ebx++', C | E | B),
            ('uint32_t t = _cf++', CF), ('uint32_t t = --_cf', CF),
            ('eax = (SET_LO8(ebx, ecx), 7)', E | B | C)):
        body = R.Body(fixture(expression + ';\n' + end), AVAILABLE)
        n = next(n for n in body.nodes if n.text == expression)
        assert (n.use, n.define, n.kill) == (bits, bits, 0), (expression, n)
    for lhs in ('_st[0]', '_mm[0]'):
        R.rewrite(fixture(lhs + ' = eax;\n' + end), AVAILABLE | R.STP)
    refused = {
        'statement expression': 'eax = ({ ecx = 1; ecx; });',
        'multiline if': 'if (ecx) {\neax = 0;\n}',
        'conditional sync': 'if (ecx) RECOMP_REGS_OUT();',
        'conditional indirect sync': 'if (ecx) RECOMP_ICALL_RETURN(eax, 0x1234);',
        'unknown loop': 'while (eax) eax--;',
        'label value': 'eax = &&L_target;',
        'setjmp': 'eax = setjmp(ctx);',
        'builtin setjmp': 'eax = __builtin_setjmp(ctx);',
        'conditional setjmp': 'if (setjmp(ctx)) eax = 1;',
        'conditional statement expression': 'if (({ ecx = 0; ecx; })) eax = 1;',
        'register alias': 'uint32_t *p = &eax;\n*p = 7;',
        'register alias via cast': 'uintptr_t p = (uintptr_t)&eax;',
        'opaque pointer helper': 'retain(&eax);',
        'register array escape': 'retain(_xmm);',
        'shadowed register': '{ uint32_t eax = 7; RECOMP_CALL(foo); }',
        'shadowed register in comma declaration': '{ uint32_t temporary = 0, eax = 7; }',
        'shadowed flag': '{ uint32_t _cf = 0; }',
        'shadowed enum': '{ enum { eax = 7 }; RECOMP_REGS_OUT(); }',
        'condition takes label address': 'L_target:\nif ((void*)&&L_target) eax = 1;',
        'unknown intrinsic': 'eax = __builtin_constant_p(ecx);',
        'unknown bare value': 'eax = UNKNOWN_MACRO;',
        'unknown bare control macro': 'HOST_JUMP;',
        'unknown punctuation': 'eax @ ecx;',
        'shadowed pure helper': '{ uint32_t recomp_cond = 0; }',
        'shadowed helper pointer': '{ uint32_t (*recomp_cond)(void) = host_hook; }',
        'shadowed floating helper pointer': '{ float (*sse_minf)(float, float) = 0; }',
        'inline assembly': 'asm("jmp somewhere");',
        'unbalanced': '{ eax = 1;\n',
        'unbalanced known temporary': '{ uint32_t _ov; uint64_t _r = 0;\n',
        'nested sync': 'eax ? RECOMP_REGS_OUT() : (void)0;',
        'switch without default': 'switch (_itail_tgt) {\ncase 0x1234: goto L_target;\n}\nL_target:\nreturn;',
        'prologue helper': 'eax = 1;',
        'conditional entry': '',
    }
    for name, code in refused.items():
        source = fixture(code) if name != 'prologue helper' else fixture('').replace('RECOMP_ENTER(0x1u);', 'uint32_t t = host_hook();\n RECOMP_ENTER(0x1u);')
        if name == 'conditional entry': source = source.replace('RECOMP_ENTER(0x1u);', 'if (ecx) RECOMP_ENTER(0x1u);')
        try: R.Body(source, AVAILABLE)
        except R.Refused: pass
        else: raise AssertionError('accepted ' + name)
    source = fixture(call + 'eax = 3;\n' + end)
    on, _, _ = R.rewrite(source, AVAILABLE, '1')
    checked, _, _ = R.rewrite(source, AVAILABLE, 'check')
    poisoned, _, _ = R.rewrite(source, AVAILABLE, 'poison')
    assert 'recomp_reg_sync_mismatch' in checked and '0xDEADBE' in poisoned
    assert 'l_eax = g_eax' in checked
    assert R.rewrite(source, AVAILABLE, '1')[0] == on
    located = landing.replace(b'RECOMP_EH_ENTER();', b'host_hook(__LINE__);')
    preserved, report = R.apply(located, {'sub_1'}, '1')
    assert preserved == located and report['refused'][0]['reason'].startswith('source-location')
    # Address-of guards must not mistake ordinary binary AND for an alias.
    R.Body(fixture('eax = MEM32(ebx) & ecx;\n' + end), AVAILABLE)
    R.Body(fixture('lift32_divide(&eax, &ecx, ebx, 4, 0, 0);\n' + end), AVAILABLE)
    # Independent verifier must stop bad first-parser output, including both
    # review counterexamples. These faults are injected into the first parser.
    effect = R.Body.effect
    for code, bad in (
            (call + 'if (ecx == 0) goto L_zero;\nMEM32(ebx) = 7;\necx = 1;\n'
             'L_zero:\necx = 0;\n' + end, 'ecx == 0'),
            ('MEM32(ebx) = (ecx = 7);\n' + end, 'MEM32(ebx) = (ecx = 7)')):
        def broken(self, text):
            if text == bad: return 0, 0, C if bad == 'ecx == 0' else 0
            return effect(self, text)
        with patch.object(R.Body, 'effect', broken):
            try: R.rewrite(fixture(code), AVAILABLE)
            except R.Refused as error: assert str(error).startswith('verifier:'), error
            else: raise AssertionError('independent verifier accepted parser fault: ' + bad)
    bad_prologue=fixture('').replace('RECOMP_ENTER(0x1u);', 'eax = 7; RECOMP_ENTER(0x1u);')
    try: R.verify_rewrite(bad_prologue,bad_prologue,AVAILABLE,'1',[])
    except R.Refused as error: assert str(error).startswith('verifier:'),error
    else: raise AssertionError('independent verifier skipped executable prologue')
    import common_functions as common
    assert common.host_only_decision(None, {})[0] is False
    observed = {'version':common.VERSION, 'enabled':False, 'register_sync':R.fingerprint()}
    assert common.host_only_decision(dict(observed), observed)[0] is True
    for index in range(4):
        stale = dict(observed); stale['register_sync'] = list(observed['register_sync'])
        stale['register_sync'][index] = 'old'
        assert common.host_only_decision(stale, observed)[0] is False, index
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        # Missing host-only receipt must fail even with no common helper.
        try: common.require_host_only(root, root=root, flags=[], runtime_headers=[], profile=None, generated_paths=[])
        except SystemExit: pass
        else: raise AssertionError('missing host-only receipt accepted')
        module = root / 'module.o'; module.write_bytes(b'fixture')
        try: R.validate_module(module, 'arm64', 'PS')
        except ValueError: pass
        else: raise AssertionError('missing Stories receipt accepted')
        with patch.dict(os.environ, {'RECOMP_REG_SYNC': 'poison'}):
            R.module_written(module, 'arm64', 'PS', R.fingerprint())
            R.validate_module(module, 'arm64', 'PS')
        for mode in ('0', '1', 'check'):
            with patch.dict(os.environ, {'RECOMP_REG_SYNC': mode}):
                try: R.validate_module(module, 'arm64', 'PS')
                except ValueError: pass
                else: raise AssertionError('Stories mode transition accepted: ' + mode)
        R.module_written(module, 'arm64', 'PS', R.fingerprint())
        module.write_bytes(b'changed')
        try: R.validate_module(module, 'arm64', 'PS')
        except ValueError: pass
        else: raise AssertionError('changed Stories object accepted')
        listing = root / 'build/pgo/castaway.hot.txt'; listing.parent.mkdir(parents=True)
        listing.write_text('sub_1234\n', encoding='utf-8')
        with patch.dict(os.environ, {'STORIES_PGO': ''}):
            first = R.fingerprint(root)
            assert R.hot_names('CS', root) == {'sub_1234'}
            assert R.hot_names('B', root) is None
            R.assert_unshared(R.hot_names('CS', root), {'sub_9999': 1})
            try: R.assert_unshared(R.hot_names('CS', root), {'sub_1234': 1})
            except ValueError: pass
            else: raise AssertionError('shared Castaway hot definition accepted')
            listing.write_text('sub_5678\n', encoding='utf-8')
            try: R.fingerprint(root)
            except ValueError: pass
            else: raise AssertionError('changed frozen hot list accepted')
            R._FROZEN_HOT.clear()
            assert R.fingerprint(root) != first
        profile = root / 'custom/life.profdata'; profile.parent.mkdir()
        profile.with_suffix('.hot.txt').write_text('sub_2345\n',encoding='utf-8')
        with patch.dict(os.environ, {'STORIES_PGO': str(profile)}):
            assert R.hot_names('LS', root) == {'sub_2345'}
        ps_profile = profile.with_name('pets.profdata')
        ps_profile.with_suffix('.hot.txt').write_text('sub_3456\n',encoding='utf-8')
        with patch.dict(os.environ, {'STORIES_PGO_PS':str(ps_profile), 'STORIES_PGO_LS':str(profile)}):
            assert R.hot_names('PS',root)=={'sub_3456'}
            assert R.hot_names('LS',root)=={'sub_2345'}
    # Production sharing filter must reject overlap before deleting a rewritten
    # definition or redirecting its references to shs_api.
    import share_lifted_build as sharing
    with patch.object(sharing, 'enabled', lambda: True), patch.object(sharing, 'selection', lambda *args: {'sub_12345678': 0}), patch.object(R, 'hot_names', lambda *args: {'sub_12345678'}):
        try: sharing.filter_source('arm64', 'CS', b'void sub_12345678(void) {}')
        except ValueError: pass
        else: raise AssertionError('sharing removed a hot definition')
    import test_register_sync as differential
    assert differential.statement_forms('eax == 0;') != differential.statement_forms('eax = 0;')
    assert differential.statement_forms('eax <<= 3;') != differential.statement_forms('eax >>= 3;')
    assert differential.statement_forms('eax = 7;') == differential.statement_forms('ecx = 9;')
    with tempfile.TemporaryDirectory() as temporary:
        root=Path(temporary); (root/'input').mkdir()
        code=[]
        for i,statement in enumerate(('eax <<= 3;', 'eax >>= 3;', 'if (eax == 0) eax = 1;'),1):
            code.append(fixture(statement).replace('sub_1',f'sub_{i}').replace('0x1u',f'0x{i}u'))
        (root/'input/test.c').write_text('\n'.join(code),encoding='utf-8')
        (root/'hot.txt').write_text('sub_1\nsub_2\nsub_3\n',encoding='utf-8')
        with patch.object(differential,'ROOT',root), patch.object(differential,'EDITIONS',{'fixture':('input','hot.txt')}):
            selected,stat=differential.select('fixture',1,False)
            assert len(selected)==3 and stat['rare_shape_extra_bodies']==2, stat
            assert stat['statement_forms_total']==stat['statement_forms_covered']
    assert '(active_case%6==0)?1:((active_case%6==1)?0:' in differential.RUNTIME
    assert '(c%6==0)?0:((c%6==1)?1:' in differential.RUNTIME
    R._FROZEN_HOT.clear()
    print(f'PASS: 23 exact masks, 8 write-shape regressions, {len(refused)} refusals, independent verifier faults, cache/mode/hot/sharing receipts, rare-shape selection')


if __name__ == '__main__':
    main()
