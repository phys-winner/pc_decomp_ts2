import json
import os
from pathlib import Path
import tempfile
import subprocess
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import share_lifted as s
import share_lifted_build as production
import share_lifted_production as modes
from share_lifted_link import cut_object,dispatch_entries,dispatch_source,compile_source,fold_source
from share_elf import Object

class ProductionContracts(unittest.TestCase):
    def test_disabled_does_not_read_proof_or_touch_objects(self):
        with patch.dict(os.environ,{'RECOMP_SHARE_LIFTED':'0'}),patch.object(production,'ensure',side_effect=AssertionError('unexpected proof')):
            self.assertIsNone(production.module_ready(None,None,'B'))
            self.assertEqual(production.prepare_link(None,'arm32','B',['original.o'],Path('.')),(['original.o'],[],None))

    def test_unchanged_stamp_skips_full_proof_and_compile(self):
        with tempfile.TemporaryDirectory(dir=s.ROOT/'build/gen114/size') as temporary:
            root=Path(temporary);artifact=root/'verified';artifact.write_bytes(b'proof')
            record={'fingerprint':'generation','artifacts':{str(artifact):production.sha(artifact)}}
            (root/'ready-arm64.json').write_text(json.dumps(record))
            with patch.object(production,'generation',return_value=(root,'generation',[],{})),patch.object(s,'census',side_effect=AssertionError('reproof')),patch.object(s,'build',side_effect=AssertionError('recompile')):
                self.assertEqual(production.ensure('arm64'),record)

    def test_rebase_preserves_fixed_id_and_moves_runtime_entry(self):
        body='\n RECOMP_ENTER(0xA0001000u); eax=0xA079CE1Bu;\n'
        raw=('void sub_A0001000(void) {'+body+'}\n').encode()
        norm,bindings,values,callees=s.canonical(0xA0001000,body,0xA0000000,0xA120F000,[])
        row=dict(va=0xA0001000,norm=json.dumps(norm),bindings=json.dumps(bindings),vals=json.dumps(values),body=body)
        class Adapter:
            def transform_original(self,data,name,active):return data.replace(b'0xA0001000u',b'S2_EP9_VA(0xA0001000u)')
            def inverse(self,data):return data.replace(b'S2_EP9_VA(0xA0001000u)',b'0xA0001000u')
        with patch.object(modes,'config',return_value={'rebase_b':True}),patch.object(modes,'rebaser',return_value=Adapter()):
            result=modes.runtime_members(Path('.'),'B','fixture.c',raw,[row])[0]
        runtime=json.loads(result['runtime_vals'])
        self.assertEqual(runtime['@E:u'],0x04001000)
        self.assertIn(0xA079CE1B,runtime.values())
        self.assertEqual(s.restore_tokens(norm,bindings),s.tokens(body))

    def test_changed_cached_artifact_cannot_skip_verification(self):
        with tempfile.TemporaryDirectory(dir=s.ROOT/'build/gen114/size') as temporary:
            root=Path(temporary);artifact=root/'verified';artifact.write_bytes(b'proof')
            record={'fingerprint':'generation','artifacts':{str(artifact):production.sha(artifact)}}
            (root/'ready-arm64.json').write_text(json.dumps(record));artifact.write_bytes(b'changed')
            with patch.object(production,'generation',return_value=(root,'generation',[],{})),patch.object(production,'prove',side_effect=ValueError('verification required')):
                with self.assertRaisesRegex(ValueError,'verification required'):production.ensure('arm64')

    def test_control_header_drift_reuses_census_but_native_override_drift_does_not(self):
        with tempfile.TemporaryDirectory(dir=s.ROOT/'build/gen114/size') as temporary:
            root=Path(temporary);root.mkdir(exist_ok=True)
            rows=[dict(path='generated/fixture.c',bytes=10,sha256='source'),
                  dict(path='android/host/controls_binding.h',bytes=1,sha256='control'),
                  dict(path='android/host/petstories_audio.h',bytes=1,sha256='native')]
            (root/'manifest.json').write_text(json.dumps({'files':rows}))
            before=production.census_key(root)
            rows[1]['sha256']='new control';(root/'manifest.json').write_text(json.dumps({'files':rows}))
            self.assertEqual(before,production.census_key(root))
            rows[2]['sha256']='new override';(root/'manifest.json').write_text(json.dumps({'files':rows}))
            self.assertNotEqual(before,production.census_key(root))

    def test_scanner_cache_tracks_reachable_transform_helpers(self):
        with tempfile.TemporaryDirectory(dir=s.ROOT/'build/gen114/size') as temporary:
            root=Path(temporary);(root/'tools').mkdir();path=root/'tools/build_android.py'
            source='FLAG=7\ndef helper(text):return text+"old"\ndef override_source(text):return helper(text)\ndef main():return "link"\n'
            def stamp(text):
                path.write_text(text)
                (root/'manifest.json').write_text(json.dumps({'files':[dict(path='tools/build_android.py',bytes=path.stat().st_size,sha256=production.sha(path))]}))
            stamp(source);before=production.census_key(root)
            stamp(source.replace('"link"','"new native orchestration"'))
            self.assertEqual(before,production.census_key(root))
            stamp(source.replace('"old"','"changed transform"'))
            self.assertNotEqual(before,production.census_key(root))

    def test_identity_unpacker_is_bound_to_validated_root_and_header_hashes(self):
        with tempfile.TemporaryDirectory(dir=s.ROOT/'build/gen114/size') as temporary:
            root=Path(temporary);original=root/'original.c';original.write_bytes(b'current unpacker')
            staged=root/'private/unpack.c';staged.parent.mkdir();staged.write_bytes(original.read_bytes())
            header=staged.parent/'arm32_image.h';header.write_bytes(b'#define S2_ARM32_IMAGE_BASE 0x04000000u\n')
            engine=root/'libsims2.so';engine.write_bytes(b'fixture')
            loader=dict(source=str(staged),files={str(p):production.sha(p) for p in (staged,header)},original_source_sha256=production.sha(original))
            engine.with_name(engine.name+'.sharing.json').write_text(json.dumps({'unpacker':loader}))
            with patch.dict(os.environ,{'RECOMP_SHARE_LIFTED':'1','RECOMP_SHARE_ARM32_MODE':'identity','RECOMP_SHARE_MANIFEST':''}),patch.dict(production._PACK_ROOTS,{'arm32':engine}):
                self.assertEqual(production.unpacker_source('arm32',original),(staged,['-DRECOMP_EP9_REBASE=1']))
                self.assertEqual(production.unpacker_source('arm64',original),(original,[]))
                header.write_bytes(b'#define S2_ARM32_IMAGE_BASE 0xA0000000u\n')
                with self.assertRaisesRegex(ValueError,'source/header cohort changed'):production.unpacker_source('arm32',original)

    def test_packaging_rejects_monolithic_root_or_stale_dependency_receipt(self):
        import native_graph
        with tempfile.TemporaryDirectory(dir=s.ROOT/'build/gen114/size') as temporary:
            folder=Path(temporary);common=folder/'libsimslifted.so';common.write_bytes(b'proved common')
            roots={};fingerprint='proved'
            for abi in ('arm32','arm64'):
                path=folder/abi/'libsims2.so';path.parent.mkdir();path.write_bytes(abi.encode())
                record=dict(fingerprint=fingerprint,abi=abi,edition='B',root_sha256=production.sha(path),library=str(common),artifacts={str(common):production.sha(common)})
                path.with_name(path.name+'.sharing.json').write_text(json.dumps(record))
                deps=dict(format=1,root=path.name,root_sha256=production.sha(path),modules=[dict(name=common.name,path=str(common),sha256=production.sha(common),contract='lifted-v2:'+fingerprint)])
                path.with_name(path.name+'.dependencies.json').write_text(json.dumps(deps));roots[abi]=[path]
            with patch.dict(os.environ,{'RECOMP_SHARE_LIFTED':'1'}),patch.object(production,'generation',return_value=(None,fingerprint,None,None)),patch.object(native_graph,'elf_info',return_value={'needed':[common.name]}) as elf_info:
                production.validate_packaging(['arm32','arm64'],roots)
                elf_info.return_value={'needed':[]}
                with self.assertRaisesRegex(ValueError,'actual shared lifted DT_NEEDED'):production.validate_packaging(['arm32','arm64'],roots)
                elf_info.return_value={'needed':[common.name]}
                root=roots['arm32'][0];root.write_bytes(b'rebuilt monolithic root')
                with self.assertRaisesRegex(ValueError,'root changed'):production.validate_packaging(['arm32','arm64'],roots)
                # Even a refreshed source receipt cannot bless an old dependency
                # receipt; generic graph discovery deliberately ignores that one.
                stamp=root.with_name(root.name+'.sharing.json');row=json.loads(stamp.read_bytes());row['root_sha256']=production.sha(root);stamp.write_text(json.dumps(row))
                with self.assertRaisesRegex(ValueError,'matching lifted dependency contract'):production.validate_packaging(['arm32','arm64'],roots)

    def test_density_shared_identity_removes_window_and_keeps_hot_address_inline(self):
        with tempfile.TemporaryDirectory(dir=s.ROOT/'build/gen114/size') as temporary:
            root=Path(temporary);runtime=root/'runtime';runtime.mkdir()
            (runtime/'recomp_types.h').write_bytes(b'#define ADDR(va)     s2_arm32_addr((uint32_t)(va))\n')
            source=root/'bodies_0000.c'
            source.write_bytes(b'#include "recomp_types.h"\nvoid shs_000000(void) { MEM32(eax + 4u) = ebx; }\n')
            cfg={'arm32_mode':'identity'};receipt={'sources':[source.name]}
            with patch.object(modes,'config',return_value=cfg),patch.dict(os.environ,{'RECOMP_DENSITY':'1','RECOMP_DENSITY_DISP':'0','RECOMP_DENSITY_COLD_ADDR':'1'}):
                modes.lower(root,SimpleNamespace(output=root,abi='arm32'),receipt)
            self.assertNotIn(b's2_arm32_addr',(runtime/'recomp_types.h').read_bytes())
            self.assertNotIn(b'recomp_density_addr',source.read_bytes())
            self.assertEqual(receipt['production_contract'],cfg)

    def test_dispatch_is_direct_and_preserves_every_pc(self):
        rows=[(0x401000,'sub_00401000'),(0x401010,'native_override')]
        code,count=dispatch_source(rows,{'sub_00401000':7})
        self.assertEqual(count,1)
        self.assertIn('{0x00401000u,0}',code)
        self.assertIn('{0x00401010u,native_override}',code)
        self.assertIn('.func=shs_api.bodies[',code)
        self.assertIn('if(shs_edition_init())abort()',code)

    def test_source_fold_removes_only_selected_body_and_its_attribute(self):
        raw=b'''#include "runtime.h"
__attribute__((minsize)) void sub_00401000(void);
__attribute__((minsize))
void sub_00401000(void) {
 eax += 123;
}
__attribute__((minsize))
void sub_00401010(void) {
 sub_00401000(); eax += 456;
}
'''
        result,removed,calls=fold_source(raw,{'sub_00401000':7})
        self.assertEqual((removed,calls),(1,1))
        self.assertEqual([va for va,_,_,_ in s.definitions(result)],[0x401010])
        self.assertNotIn(b'eax += 123',result)
        self.assertNotIn(b'void sub_00401000(void);',result)
        self.assertIn(b'sub_00401000(); eax += 456;',result)
        self.assertIn(b'#define sub_00401000 (*shs_api.bodies[7])',result)
        self.assertEqual(result.count(b'__attribute__((minsize))'),1)

    def test_module_receipt_rejects_mixed_generations_and_changed_objects(self):
        with tempfile.TemporaryDirectory(dir=s.ROOT/'build/gen114/size') as temporary:
            path=Path(temporary)/'petstories-lifted.o';path.write_bytes(b'current module')
            record={'fingerprint':'current'}
            with patch.dict(os.environ,{'RECOMP_SHARE_LIFTED':'1'}),patch.dict(production._ACTIVE,{'arm64':record}),patch.object(production,'generation',return_value=(None,'current',None,None)):
                production.module_written('arm64','PS',path);production.validate_module('arm64','PS',path)
                path.write_bytes(b'changed module')
                with self.assertRaisesRegex(ValueError,'different or changed'):production.validate_module('arm64','PS',path)
                path.write_bytes(b'current module');record['fingerprint']='other'
                with self.assertRaisesRegex(ValueError,'different or changed'):production.validate_module('arm64','PS',path)

    def test_real_elf_cut_both_abis_and_incremental_stamp(self):
        import build_android as build
        for abi,target in [('arm32','armv7a-linux-androideabi26'),('arm64','aarch64-linux-android26')]:
            with self.subTest(abi=abi),tempfile.TemporaryDirectory(dir=s.ROOT/'build/gen114/size') as temporary:
                root=Path(temporary);source=root/'fixture.c';obj=root/'fixture.o'
                source.write_text('typedef unsigned u32; __attribute__((visibility("hidden"))) u32 g_m;\n'
                    'void sub_00401000(void){g_m+=1;} void sub_00401010(void){sub_00401000();g_m+=2;}\n'
                    'typedef void(*fn)(void);struct row{u32 va;fn func;};const struct row recomp_dispatch_table[]={{0x401000,sub_00401000},{0x401010,sub_00401010}};const u32 recomp_dispatch_count=2;\n')
                flags=['--target='+target,'-fPIC','-O2','-fno-inline','-ffunction-sections','-fdata-sections','-fvisibility=hidden']
                compile_source(build,source,obj,flags)
                original=obj.read_bytes();rows=dispatch_entries(original)
                self.assertEqual(rows,[(0x401000,'sub_00401000'),(0x401010,'sub_00401010')])
                result,needed,dispatch=cut_object(obj,{'sub_00401000'},root/'cut','test-generation')
                elf=Object(result.read_bytes());symbols={elf.name(name):(section,other) for _,name,info,other,section,_,_ in elf.symbols()}
                self.assertEqual(symbols['sub_00401000'][0],0)
                self.assertEqual(symbols['recomp_dispatch_table'][0],0)
                self.assertEqual(symbols['recomp_dispatch_count'][0],0)
                self.assertEqual(symbols['g_m'][1]&3,3)
                self.assertIn('sub_00401000',needed)
                self.assertEqual(obj.read_bytes(),original)
                before=result.stat().st_mtime_ns
                self.assertEqual(cut_object(obj,{'sub_00401000'},root/'cut','test-generation')[0],result)
                self.assertEqual(before,result.stat().st_mtime_ns)

    def test_strict_root_common_link_and_graph_receipt_both_abis(self):
        import build_android as build
        import native_graph
        for abi,target in [('arm32','armv7a-linux-androideabi26'),('arm64','aarch64-linux-android26')]:
            with self.subTest(abi=abi),tempfile.TemporaryDirectory(dir=s.ROOT/'build/gen114/size') as temporary:
                root=Path(temporary);folder=root/'emit';folder.mkdir();native=root/'native';native.mkdir()
                header='''#include <stdint.h>
typedef void(*shs_func_t)(void);
struct shs_api_t{uint32_t version,bodies_count,va_count,call_count,ref_count;int(*init)(const uint32_t*,const uintptr_t*,const shs_func_t*);const shs_func_t*bodies;uint64_t signature;};
extern __attribute__((visibility("default"))) const struct shs_api_t shs_api;
'''
                (folder/'shs_api.h').write_text(header)
                common=folder/'common.c';common.write_text('#include "shs_api.h"\nextern __attribute__((visibility("default"))) unsigned g_m; static void body(void){g_m+=10;} static int init(const uint32_t*a,const uintptr_t*b,const shs_func_t*c){return 0;} static const shs_func_t bodies[]={body}; const struct shs_api_t shs_api={2,1,0,0,0,init,bodies,1};\n')
                original=root/'root.c';original.write_text('unsigned g_m; void sub_00401000(void){g_m++;} void sub_00401010(void){sub_00401000();g_m+=2;} typedef void(*fn)(void); struct row{unsigned pc;fn func;};const struct row recomp_dispatch_table[]={{0x401000,sub_00401000},{0x401010,sub_00401010}};const unsigned recomp_dispatch_count=2;\n')
                binding=folder/'binding.c';binding.write_text('#include "shs_api.h"\nextern __attribute__((visibility("hidden"))) unsigned g_m;\nint shs_edition_init(void){return shs_api.init((const uint32_t*)&g_m,0,0);}\n')
                flags=['--target='+target,'-fPIC','-O2','-fno-inline','-ffunction-sections','-fdata-sections','-fvisibility=hidden','-I'+str(folder)]
                obj=compile_source(build,original,root/'root.o',flags)
                body=compile_source(build,common,native/'common.o',flags)
                compile_source(build,binding,native/'edition_CS.o',flags)
                library=native/'libsimslifted.so'
                subprocess.run([str(build.CLANG),'--target='+target,'-shared',str(body),'-Wl,-soname,libsimslifted.so','-o',str(library)],check=True,capture_output=True)
                (folder/'emission.json').write_text(json.dumps({'mapping':[{'index':0,'members':[{'ed':'CS','va':0x401000}]}]}))
                record=dict(folder=str(folder),native=str(native),generation=str(root),fingerprint='fixture',abi=abi,library=str(library),config={'arm32_mode':'identity'})
                with patch.dict(os.environ,{'RECOMP_SHARE_LIFTED':'1'}),patch.object(production,'ensure',return_value=record),patch.object(s,'native_flags',return_value=(build,flags)):
                    objects,extra,linked=production.prepare_link(build,abi,'CS',[obj],root/'engine')
                engine=root/'libsims2.so'
                subprocess.run([str(build.CLANG),'--target='+target,'-shared','-Wl,--no-undefined','-Wl,--gc-sections',*map(str,objects),*extra,'-o',str(engine)],check=True,capture_output=True)
                production.linked(engine,linked)
                deps=native_graph.dependencies(engine)
                self.assertEqual([row['name'] for row in deps],['libsimslifted.so'])
                audit=native_graph.audit_symbols([engine,library],abi,build.NDK)
                self.assertEqual(audit['unresolved'],{})
                self.assertNotIn('sub_00401000',audit['exports'][engine.name])
                self.assertIn('g_m',audit['exports'][engine.name])
                self.assertIn('shs_api',audit['exports'][library.name])
                receipt=json.loads(engine.with_name(engine.name+'.sharing.json').read_bytes())
                self.assertEqual(receipt['root_sha256'],production.sha(engine))

if __name__=='__main__':unittest.main()
