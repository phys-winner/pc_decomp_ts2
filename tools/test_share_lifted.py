"""Contract checks for the lifted-code sharing candidate/proof machinery."""
import unittest
import json
import tempfile
from pathlib import Path
from types import SimpleNamespace
import share_lifted as s


class SharingContracts(unittest.TestCase):
    def scan_reason(self, **hooks):
        """The sharing verdict of one Pet Stories body for a builder with the given rewrites."""
        body = b'void sub_00401000(void) {\n    /* 0x00401000: fnstcw */\n    (void)0;\n}\n'
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder)/s.MODULES["PS"][0]).mkdir(parents=True)
            (Path(folder)/s.MODULES["PS"][0]/"unit.c").write_bytes(body)
            build = SimpleNamespace(direct_jump_tables=lambda text, image: text, _shs_image=None, _shs_iat=set(), **hooks)
            image = SimpleNamespace(base=0x400000, end=0x2000000, signature=lambda va, text: ("x", 2, [], [va]))
            before = s._SCAN
            s._SCAN = (Path(folder), "PS", {0x401000}, build, image, [], set(), False)
            try:
                rows, counts = s.scan_file("unit.c")
            finally:
                s._SCAN = before
        self.assertEqual(len(rows), 1, counts)
        return rows[0][13]

    def test_control_word_rewrite_keeps_the_body_private(self):
        rewrite = lambda text: text.replace(b"(void)0;", b"MEM16(esp) = x87_control;")
        self.assertEqual(self.scan_reason(x87_control_word=rewrite), "build_time_body_transformation")
        self.assertIsNone(self.scan_reason(x87_control_word=lambda text: text))
        self.assertIsNone(self.scan_reason())  # a builder without the rewrite

    def test_cache_lock_keeps_the_body_private(self):
        modules = []
        def rewrite(text, module):
            modules.append(module)
            return text.replace(b"(void)0;", b"s2_cache_lock(esi);")
        self.assertEqual(self.scan_reason(cache_locks=rewrite), "build_time_body_transformation")
        self.assertEqual(modules, ["petstories"])

    def test_tokens_preserve_strings_and_boundaries(self):
        self.assertEqual(s.tokens('a + + b /* x */ "0x00401000 sub_00401000"'),
                         ['a','+','+','b','"0x00401000 sub_00401000"'])

    def test_preprocessing_numbers(self):
        self.assertEqual(s.tokens('0x1.fp+2 12.5e-2 0x00401000u 7ULL'),
                         ['0x1.fp+2','12.5e-2','0x00401000u','7ULL'])

    def normalize(self,va,body):
        return s.canonical(va,body,0x400000,0x2000000,[va,va+5,va+9])

    def test_addresses_and_labels_are_reversible(self):
        body='RECOMP_ENTER(0x00401000u); L_00401005: eax=0x01000000u; RECOMP_CALL(sub_00410000);'
        norm,bindings,values,callees=self.normalize(0x401000,body)
        self.assertEqual([bindings.get(t,t) for t in norm],s.tokens(body))
        self.assertEqual(callees,[0x410000])
        self.assertIn(0x401005,values.values())

    def test_different_editions_match_after_addresses(self):
        left='RECOMP_ENTER(0x00401000u); L_00401005: eax=0x01000000u; RECOMP_CALL(sub_00410000);'
        right='RECOMP_ENTER(0x00402000u); L_00402005: eax=0x01100000u; RECOMP_CALL(sub_00420000);'
        self.assertEqual(self.normalize(0x401000,left)[0],self.normalize(0x402000,right)[0])

    def test_small_constants_do_not_become_address_slots(self):
        left=self.normalize(0x401000,'eax += 4; RECOMP_ENTER(0x00401000u);')[0]
        right=self.normalize(0x402000,'eax += 8; RECOMP_ENTER(0x00402000u);')[0]
        self.assertNotEqual(left,right)

    def test_copied_target_labels_keep_graph_without_entry_distance(self):
        a='RECOMP_ENTER(0x00401000u); goto L_00502000; L_00502000: eax=1;'
        b='RECOMP_ENTER(0x00402000u); goto L_00603000; L_00603000: eax=1;'
        na,ba,*_=self.normalize(0x401000,a)
        nb,bb,*_=self.normalize(0x402000,b)
        self.assertEqual(na,nb)
        self.assertEqual(s.restore_tokens(na,ba),s.tokens(a))
        self.assertEqual(s.restore_tokens(nb,bb),s.tokens(b))

    def test_instance_indices_have_separate_slots(self):
        rows=[dict(ed=ed,va=va) for ed,vas in [('CS',[10,20,30]),('PS',[40,50]),('LS',[60])] for va in vas]
        classes=list(s.instance_classes(rows,2))
        self.assertEqual([[m['va'] for m in ms] for i,ms in classes],[[10,60,40],[20,50]])
        self.assertEqual(len({(m['ed'],m['va']) for i,ms in classes for m in ms}),5)

    def test_address_cases_are_entry_relative_integer_constants(self):
        bodies=[(0x401000,'RECOMP_ENTER(0x00401000u); switch(eax){case 0x00401005u: eax=1;break;default:break;}'),
                (0x402000,'RECOMP_ENTER(0x00402000u); switch(eax){case 0x00402005u: eax=1;break;default:break;}')]
        members=[]
        for va,body in bodies:
            norm,bindings,vals,_=self.normalize(va,body)
            members.append(dict(ed=str(va),va=va,vals=json.dumps(vals)))
        replacements={t:'shs_va[1]' for t in norm if t.startswith('@')}
        rendered=' '.join(replacements.get(t,t) for t in norm)
        result,proof=s.lower_address_cases(rendered,norm,replacements,members)
        self.assertIn('case 0x00000005u',result)
        self.assertEqual(proof[0]['method'],'entry_relative')

    def test_noncontiguous_address_cases_use_an_index(self):
        norm=['switch','(','eax',')','{','case','@A0:u',':','break',';','default',':','break',';','}',';','RECOMP_ENTER','(','@E:u',')',';']
        substitutions={'@A0:u':'shs_va[2]','@E:u':'shs_va[1]'}
        members=[dict(ed='CS',va=0x401000,vals=json.dumps({'@A0:u':0x501000,'@E:u':0x401000})),
                 dict(ed='PS',va=0x402000,vals=json.dumps({'@A0:u':0x701000,'@E:u':0x402000}))]
        result,proof=s.lower_address_cases(' '.join(substitutions.get(t,t) for t in norm),norm,substitutions,members)
        self.assertIn('case 0u',result)
        self.assertIn('shs_case_index',result)
        self.assertEqual(proof[0]['method'],'index')

    def test_known_iat_sites_bind_only_the_affected_editions(self):
        norm=['RECOMP_ITAIL','(','MEM32','(','@A0:u',')',')',';']
        subs={'@A0:u':'shs_va[9]'}
        members=[dict(ed='CS',va=0x401000,vals=json.dumps({'@A0:u':0x501000})),
                 dict(ed='PS',va=0x402000,vals=json.dumps({'@A0:u':0x601000}))]
        modes=[]
        def slot(mode):modes.append(mode);return 12
        result,proof=s.lower_iat_calls('RECOMP_ITAIL(MEM32(shs_va[9]));',norm,subs,members,{'PS':{0x601000}},slot)
        self.assertIn('SHS_ITAIL_SITE(MEM32(shs_va[9]),shs_va[12])',result)
        self.assertEqual(modes,[{'CS':0,'PS':1}])
        self.assertEqual(len(proof),1)

    def test_address_bases_prove_deltas_for_every_member(self):
        anchors=[(0x401000,0x502000,0)]
        base,delta=s.address_base((0x401025,0x502025,0),anchors,[0,1])
        self.assertEqual((base,delta),((0x401000,0x502000,0),0x25))
        base,delta=s.address_base((0x401025,0x502026,0),anchors,[0,1])
        self.assertEqual(delta,0)
        self.assertEqual(base,(0x401025,0x502026,0))

    def test_address_bases_wrap_as_guest_u32(self):
        anchors=[(0xfffffff0,0x401000)]
        base,delta=s.address_base((0x10,0x401020),anchors,[0,1])
        self.assertEqual(delta,32)

    def test_repeated_addresses_keep_alias_relationship(self):
        left=self.normalize(0x401000,'eax=0x01000000u; ecx=0x01000000u;')[0]
        right=self.normalize(0x402000,'eax=0x01100000u; ecx=0x01100004u;')[0]
        self.assertNotEqual(left,right)

    def test_integer_type_is_part_of_proof(self):
        left=self.normalize(0x401000,'eax=0x01000000;')[0]
        right=self.normalize(0x402000,'eax=0x01100000u;')[0]
        self.assertNotEqual(left,right)

    def test_literal_spelling_restores_exactly(self):
        body='eax=0x010000ABu; ecx=0x010000abu;'
        norm,bindings,*_=self.normalize(0x401000,body)
        self.assertEqual([bindings.get(t,t) for t in norm],s.tokens(body))

    def test_call_graph_refinement_splits_unequal_callees(self):
        rows=[dict(ed='CS',va=1,xhash='a',xcalls=json.dumps([2])),
              dict(ed='PS',va=3,xhash='a',xcalls=json.dumps([4])),
              dict(ed='CS',va=2,xhash='b',xcalls='[]'),
              dict(ed='PS',va=4,xhash='c',xcalls='[]')]
        labels,rounds=s.refine(rows)
        self.assertNotEqual(labels['CS',1],labels['PS',3])
        self.assertLess(len(rounds),5)

    def test_recursive_call_graph_terminates(self):
        rows=[dict(ed=ed,va=1,xhash='a',xcalls='[2]') for ed in ('CS','PS')]
        rows += [dict(ed=ed,va=2,xhash='b',xcalls='[1]') for ed in ('CS','PS')]
        labels,rounds=s.refine(rows)
        self.assertEqual(labels['CS',1],labels['PS',1])
        self.assertEqual(labels['CS',2],labels['PS',2])
        self.assertLess(len(rounds),5)

    def test_signed_hexadecimal_rebased_address(self):
        body='eax=MEM32(ecx + (-0x5FBE8AE0));'
        norm,bindings,values,_=s.canonical(0xA0410000,body,0xA0000000,0xA120F000,[0xA0410000])
        self.assertIn(0xA0417520,values.values())
        self.assertEqual(s.restore_tokens(norm,bindings),s.tokens(body))

    def test_preprocessor_lines_survive_emission(self):
        body='RECOMP_ENTER(0x00401000u);\n#ifdef FOO\neax=1;\n#endif\n'
        norm,bindings,*_=self.normalize(0x401000,body)
        substitutions={key:"shs_va[1]" for key in bindings}
        rendered=s.render_with_directives(body,norm,bindings,substitutions)
        self.assertIn('\n#ifdef FOO\n',rendered)
        self.assertIn('\n#endif\n',rendered)
        restored=s.render_with_directives(body,norm,bindings,bindings)
        self.assertEqual(s.directive_shape(restored),s.directive_shape(body))

    def test_polymorphic_callees_use_slots_without_discarding_caller(self):
        left=dict(ed='CS',va=1,xhash='same-x86',chash='same-C')
        right=dict(ed='PS',va=2,xhash='same-x86',chash='same-C')
        labels={('CS',1):10,('PS',2):20}
        self.assertEqual(s.candidate_class_key(left,labels,'slots'),s.candidate_class_key(right,labels,'slots'))
        self.assertNotEqual(s.candidate_class_key(left,labels,'strict'),s.candidate_class_key(right,labels,'strict'))

    def test_streamed_json_is_deterministic_and_failure_is_atomic(self):
        output=s.ROOT/'build/gen114/size'
        output.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(prefix='json-test-',dir=output) as temp:
            path=Path(temp)/'proof.json'
            value={'z':[1,None,True,'\u00e9'],'a':{'body':'x'*10000}}
            s.dump(path,value)
            self.assertEqual(path.read_bytes(),(json.dumps(value,indent=2,sort_keys=True)+'\n').encode())
            before=path.stat().st_mtime_ns
            s.dump(path,value)
            self.assertEqual(before,path.stat().st_mtime_ns)
            with self.assertRaises(TypeError):s.dump(path,{'broken':object()})
            self.assertEqual(json.loads(path.read_bytes()),value)
            self.assertEqual(list(path.parent.glob('*.tmp')),[])

    def test_file_batched_proof_checks_frozen_source_hash(self):
        output=s.ROOT/'build/gen114/size'
        output.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(prefix='proof-test-',dir=output) as temp:
            root=Path(temp).resolve()
            self.assertTrue(root.is_relative_to(output.resolve()))
            body='\n RECOMP_ENTER(0x00401000u); eax=0x01000000u;\n'
            data=('void sub_00401000(void) {'+body+'}\n').encode()
            path=root/s.MODULES['CS'][0]/'fixture.c'
            path.parent.mkdir(parents=True)
            path.write_bytes(data)
            norm,*_=s.canonical(0x401000,body,0x400000,0x2000000,[])
            row=dict(ed='CS',va=0x401000,file='fixture.c',start=0,finish=len(data),chash=s.sha(json.dumps(norm).encode()))
            before=s._PLAN_CONTEXT
            try:
                s._PLAN_CONTEXT=(root,{path.relative_to(root).as_posix():s.sha(data)},{'CS':(0x400000,0x2000000)})
                result=s.plan_file(('CS','fixture.c',[row]))
                self.assertEqual(len(result),1)
                self.assertEqual(json.loads(result[0]['norm']),norm)
                path.write_bytes(data+b' ')
                with self.assertRaises(ValueError):
                    s.plan_file(('CS','fixture.c',[row]))
            finally:
                s._PLAN_CONTEXT=before


if __name__=='__main__':
    unittest.main()
