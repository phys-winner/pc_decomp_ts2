"""Common-code cache contracts versus independently checked root certificates."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import build_android as build
import share_lifted_build as sharing
import share_lifted as generator


class CommonInputs(unittest.TestCase):
    def test_only_host_link_glue_is_ignored_in_builder_projection(self):
        import share_lifted_build as sharing
        before="NATIVE_OVERRIDES=('sub_12345678',)\ndef guest_transform(data):\n return data.replace('A','B')\ndef main():\n for source in sources:\n  source=castaway_resolver_source(source)\n  flags=COMMON+['-O2']\n objects=compiled()\n link+=shader_support.link_flags(support_library)\n shader_support.receipt(sys.modules[__name__],output,support_library)\n"
        after=before.replace("  flags=", "  if args.shared_support and shader_support.owns(source, sys.modules[__name__]):\n   continue\n  flags=").replace(' link+=',' objects,host_library=shader_support.prepare_host_link(sys.modules[__name__],args.abi,objects,support_library,args.jobs)\n link+=').replace('link_flags(support_library)','link_flags(support_library,host_library)').replace('output,support_library)','output,support_library,host_library)')
        self.assertTrue(sharing.same_shared_builder(before,after))
        for changed in (after.replace('sub_12345678','sub_87654321'),after.replace("'-O2'","'-Os'"),after.replace("replace('A','B')","replace('A','C')"),after.replace('args.jobs)','args.jobs+1)')):
            self.assertFalse(sharing.same_shared_builder(before,changed))

    def test_completed_cohort_reuses_unexecuted_lifter_but_rejects_code_and_binary_drift(self):
        with tempfile.TemporaryDirectory(dir=sharing.ROOT/'build/gen114/size') as temporary:
            store=Path(temporary);prior=store/'generations/old';prior.mkdir(parents=True)
            binary=prior/'verified.so';binary.write_bytes(b'verified code')
            rows=[dict(path='generated/guest.c',sha256='C'),dict(path='android/runtime/state.h',sha256='ABI'),
                  dict(path='tools/liftlib.py',sha256='old lifter'),dict(path='tools/share_lifted_build.py',sha256='old cache')]
            for abi in ('arm32','arm64'):
                (prior/('ready-'+abi+'.json')).write_text(json.dumps(dict(fingerprint='old',artifacts={str(binary):sharing.sha(binary)})))
            (prior/'production-inputs.json').write_text(json.dumps(dict(fingerprint='old',files=rows,config={})))
            current=[dict(row) for row in rows];current[2]['sha256']='new unexecuted lifter';current[3]['sha256']='new cache'
            with patch.object(sharing,'STORE',store),patch.object(sharing,'inputs',return_value=('new',current,{})):
                self.assertEqual(sharing.generation()[:2],(prior,'old'))
                for index in (0,1):
                    old=current[index]['sha256'];current[index]['sha256']='changed compiled input'
                    self.assertEqual(sharing.generation()[1],'new');current[index]['sha256']=old
                binary.write_bytes(b'changed binary')
                self.assertEqual(sharing.generation()[1],'new')

    @unittest.skipUnless(build.CLANG.is_file() and all((sharing.ROOT/folder/'report.json').is_file()
        for folder,_ in generator.MODULES.values()),'requires lifted-edition input manifests and pinned compiler')
    def test_validation_edits_keep_common_but_code_roles_and_policy_invalidate(self):
        project=sharing.ROOT
        with patch.dict(os.environ,{'RECOMP_SHARE_ARM32_MODE':'identity','RECOMP_DENSITY_DISP':'0'}):
            records=sharing.inputs()[1]
        guest=next(row['path'] for row in records if row['path'].startswith('generated/sims2-x86/') and row['path'].endswith('.c'))
        with tempfile.TemporaryDirectory(dir=project/'build/gen114/size') as temporary:
            root=Path(temporary)
            for record in records:
                path=root/record['path'];path.parent.mkdir(parents=True,exist_ok=True)
                if path.name=='report.json':path.write_bytes((project/record['path']).read_bytes())
                else:path.write_bytes(b'original input')
            original_sha=sharing.sha
            def digest(path):
                if Path(path)==build.CLANG:return 'pinned compiler'
                return original_sha(path)
            with patch.object(sharing,'ROOT',root),patch.object(sharing,'sha',side_effect=digest),patch.dict(os.environ,
                    {'RECOMP_SHARE_ARM32_MODE':'identity','RECOMP_DENSITY':'1','RECOMP_DENSITY_DISP':'0','RECOMP_DENSITY_COLD_ADDR':'0'}):
                before=sharing.inputs()[0]
                (root/'tools/ep9_rebase.py').write_bytes(b'new root native validation')
                (root/'build/gen114/rebase/code-proof.json').write_bytes(b'new joined root certificate')
                self.assertEqual(before,sharing.inputs()[0])
                for name in ('build/gen114/rebase/unchanged-constants.json',
                        'tools/ep9_rebase_lex.py','tools/ep9_rebase_transform.py',
                        'tools/ep9_rebase_runtime.py','android/runtime/ep9_rebase/addresses.h',
                        guest):
                    path=root/name;old=path.read_bytes();path.write_bytes(old+b'changed')
                    self.assertNotEqual(before,sharing.inputs()[0],name)
                    path.write_bytes(old)
                    self.assertEqual(before,sharing.inputs()[0],name)


if __name__=='__main__':unittest.main()
