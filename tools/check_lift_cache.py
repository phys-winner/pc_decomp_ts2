"""Small cache integrity/transaction fixtures. No compiler, game or network."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
import hashlib
import sys

import lift_cache as c
import object_reuse as objects
import build_identity


class CacheTests(unittest.TestCase):
    def setUp(self):
        scratch = c.ROOT/'build/test/lift-cache'
        if os.environ.get('LIFT_CACHE_TEST_DIR'):
            scratch = c.build_output(Path(os.environ['LIFT_CACHE_TEST_DIR']).absolute())
        scratch.mkdir(parents=True, exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=scratch)
        self.root = Path(self.temp.name)
        self.source = self.root/'source'; self.source.mkdir()
        self.cache = self.root/'cache'
        self.serial = 0

    def tearDown(self):
        self.temp.cleanup()

    def publish(self):
        self.serial += 1
        (self.source/'file.c').write_text('fixture '+str(self.serial), encoding='utf-8')
        return c.publish(self.cache, self.source, {'file.c':{'seed'}},
            dict(original_root=str(self.source), generations=['a'*64]), floor=0)

    def test_roundtrip(self):
        identity = self.publish()
        self.assertEqual(c.verify(self.cache)['verified_blobs'], 1)
        dest = self.root/'private'
        c.import_cache(self.cache,identity,dest,'a'*64,floor=0)
        self.assertEqual((dest/'file.c').read_bytes(),(self.source/'file.c').read_bytes())
        self.assertEqual(c.verify_private(self.cache,identity,dest)['verified_private_files'],1)
        with self.assertRaises(ValueError):
            c.import_cache(self.cache,identity,dest,floor=0)
        (dest/'file.c').write_bytes(b'tampered private copy')
        with self.assertRaises(ValueError):c.verify_private(self.cache,identity,dest)

    def test_donor_unlink_keeps_blob_and_private_import(self):
        source=self.source/'large';source.write_bytes(b'fixture payload'*8192)
        digest=c.sha(source);stats={}
        identity=c.publish(self.cache,self.source,{'large':{'seed'}},
            dict(original_root=str(self.source),generations=['a'*64]),floor=0,
            donor_root=self.source,stats=stats)
        target=c.blob(self.cache,digest)
        self.assertEqual(source.stat().st_ino,target.stat().st_ino)
        self.assertEqual(stats['linked_files'],1)
        source.unlink()
        self.assertEqual(c.sha(target),digest)
        c.verify(self.cache,identity)
        dest=self.root/'private'
        c.import_cache(self.cache,identity,dest,floor=0)
        self.assertNotEqual(target.stat().st_ino,(dest/'large').stat().st_ino)
        (dest/'large').write_bytes(b'private mutation')
        self.assertEqual(c.sha(target),digest)

    @unittest.skipUnless(os.name=='nt','NTFS multiple-name census')
    def test_live_alias_copied_donor_only_alias_linked(self):
        source=self.source/'large';source.write_bytes(b'large fixture'*8192)
        alias=self.root/'live';os.link(source,alias)
        identity=c.publish(self.cache,self.source,{'large':{'seed'}},
            dict(original_root=str(self.source),generations=['a'*64]),floor=0,donor_root=self.source)
        target=c.blob(self.cache,c.sha(source))
        self.assertNotEqual(target.stat().st_ino,source.stat().st_ino)
        alias.write_bytes(b'changed live')
        c.verify(self.cache,identity)
        alias.unlink();source.unlink()
        source.write_bytes(b'other fixture'*8192)
        os.link(source,self.source/'other-donor-name')
        identity=c.publish(self.cache,self.source,{'large':{'seed'}},
            dict(original_root=str(self.source),generations=['a'*64]),floor=0,donor_root=self.source)
        self.assertEqual(c.blob(self.cache,c.sha(source)).stat().st_ino,source.stat().st_ino)

    def test_tampered(self):
        identity = self.publish()
        row = c.read_manifest(self.cache,identity)[0]['files'][0]
        c.blob(self.cache,row['sha256']).write_bytes(b'tampered')
        with self.assertRaises(ValueError): c.verify(self.cache)
        with self.assertRaises(ValueError): c.import_cache(self.cache,identity,self.root/'dest',floor=0)

    def test_missing(self):
        identity = self.publish()
        row = c.read_manifest(self.cache,identity)[0]['files'][0]
        c.blob(self.cache,row['sha256']).unlink()
        with self.assertRaises(FileNotFoundError): c.verify(self.cache)

    def test_wrong_fingerprint(self):
        identity = self.publish()
        with self.assertRaises(ValueError): c.read_manifest(self.cache,identity,'b'*64)
        with self.assertRaises(ValueError): c.import_cache(self.cache,identity,self.root/'wrong','b'*64,floor=0)

    def test_private_cli_selection(self):
        identity = self.publish()
        def cli(action, dest, *args):
            return subprocess.run([sys.executable, '-X', 'utf8', '-B', c.__file__, action,
                '--cache', str(self.cache), '--cohort', identity, '--root', str(dest),
                '--min-free-gib', '0', *args], capture_output=True, text=True, encoding='utf-8')
        dest = self.root/'private'
        for action in ('import', 'verify'):
            result = cli(action, dest, '--fingerprint', 'a'*64, '--roles', 'seed')
            self.assertEqual(result.returncode, 0, result.stderr)
            for flag, value, reason in (('--fingerprint', 'b'*64, 'Wrong generation'),
                                        ('--fingerprint', '', 'Wrong generation'),
                                        ('--roles', 'seeeed', 'Unknown cache role'),
                                        ('--roles', 'seed,seeeed', 'Unknown cache role'),
                                        ('--roles', 'baseline', 'No files selected'),
                                        ('--roles', '', 'Unknown cache role')):
                with self.subTest(action=action, flag=flag, value=value):
                    target = dest if action == 'verify' else self.root/('bad-'+value)
                    result = cli(action, target, flag, value)
                    self.assertNotEqual(result.returncode, 0, result.stdout)
                    self.assertIn(reason, result.stderr)
                    if action == 'import':
                        self.assertFalse(target.exists())
        (dest/'file.c').write_bytes(b'changed')
        self.assertIn('Changed private import', cli('verify', dest, '--roles', 'seed').stderr)

    def test_frozen_provenance(self):
        (self.source/'file.c').write_bytes(b'changed source')
        with self.assertRaises(ValueError):
            c.publish(self.cache,self.source,{'file.c':{'seed'}},
                dict(original_root=str(self.source),generations=['a'*64],expected_files={'file.c':'0'*64}),floor=0)
        self.assertEqual(c.cohorts(self.cache),[])

    def test_interrupted_publication(self):
        self.publish()
        pending = self.cache/'cohorts/.pending-test'; pending.mkdir()
        (pending/'manifest.json').write_text('{}',encoding='utf-8')
        self.assertEqual(len(c.cohorts(self.cache)),1)
        # A visible cohort without COMPLETE must fail closed.
        visible = self.cache/'cohorts'/('f'*24); pending.rename(visible)
        with self.assertRaises(FileNotFoundError): c.cohorts(self.cache)

    def test_junction_refused(self):
        target = self.root/'outside'; target.mkdir()
        (target/'secret').write_bytes(b'outside')
        link = self.source/'junction'
        if os.name == 'nt':
            subprocess.run(['cmd','/c','mklink','/J',str(link),str(target)],
                           stdout=subprocess.DEVNULL,check=True)
        else: link.symlink_to(target,target_is_directory=True)
        try:
            with self.assertRaises(ValueError): list(c.walk(self.source))
        finally:
            if os.name == 'nt': link.rmdir()
            else: link.unlink()
        self.assertEqual((target/'secret').read_bytes(),b'outside')

    def test_selected_generation_export_refuses_junction(self):
        # Exercise the production selector, not only the generic tree walker.
        root=self.source;prod=root/c.PRODUCTION;gen=prod/'generations'/('a'*24)
        for directory in (gen,prod/'roots/arm64/legacy',prod/'support',prod/'native-xz',root/'build/gen114/rebase'):
            directory.mkdir(parents=True,exist_ok=True)
        c.atomic_json(root/'BUILD_COMPLETE.json',dict(source_files={},external_files={},ndk_files={}))
        c.atomic_json(root/'SNAPSHOT.json',{})
        c.atomic_json(root/'build/capture-commit.json',dict(commit='fixture'))
        for abi in ('arm32','arm64'):
            for edition,code,name in (('legacy','B','libsims2.so'),('castaway','CS','libsimscs.so'),
                ('petstories-petstories','PS','libsimsps.so'),('lifestories','LS','libsimsls.so')):
                library=prod/'roots'/abi/edition/name
                library.parent.mkdir(parents=True,exist_ok=True);library.write_bytes(b'engine fixture')
                c.atomic_json(library.with_name(name+'.sharing.json'),dict(fingerprint='a'*64,abi=abi,edition=code,root_sha256=c.sha(library)))
        c.atomic_json(gen/'production-inputs.json',dict(fingerprint='a'*64))
        artifact=gen/'artifact';artifact.write_bytes(b'verified')
        for abi in ('arm32','arm64'):
            c.atomic_json(gen/('ready-'+abi+'.json'),dict(fingerprint='a'*64,abi=abi,artifacts={str(artifact):c.sha(artifact)}))
        apk=prod/'integration.apk';apk.write_bytes(b'APK fixture')
        complete=json.loads((root/'BUILD_COMPLETE.json').read_bytes());complete['apk_sha256']=c.sha(apk)
        c.atomic_json(root/'BUILD_COMPLETE.json',complete)
        for name in ('pipeline-result.json','package-command.json','package-verification.json'):
            c.atomic_json(prod/name,{})
        selected,meta=c.selection(root)
        self.assertEqual(meta['generations'],['a'*64])
        self.assertIn(artifact.relative_to(root).as_posix(),selected)
        link=gen/'junction'
        if os.name=='nt':subprocess.run(['cmd','/c','mklink','/J',str(link),str(self.root)],stdout=subprocess.DEVNULL,check=True)
        else:link.symlink_to(self.root,target_is_directory=True)
        try:
            with self.assertRaises(ValueError):c.selection(root)
        finally:
            if os.name=='nt':link.rmdir()
            else:link.unlink()

    def test_prune_retains_two_and_leases(self):
        ids = [self.publish() for _ in range(4)]
        foreign=c.blob(self.cache,'0'*64);foreign.parent.mkdir(parents=True,exist_ok=True)
        foreign.write_bytes(b'unknown data: must be left alone')
        c.lease(self.cache,ids[0],'active')
        with self.assertRaises(ValueError):c.lease(self.cache,ids[1],'active')
        result = c.prune(self.cache,2)
        self.assertEqual(set(result['kept']),{ids[0],ids[2],ids[3]})
        self.assertEqual({x['cohort'] for x in c.cohorts(self.cache)},set(result['kept']))
        c.verify(self.cache)
        c.release(self.cache,'active'); c.prune(self.cache,2)
        self.assertEqual({x['cohort'] for x in c.cohorts(self.cache)},{ids[2],ids[3]})
        self.assertTrue(foreign.is_file())

    def test_path_escape(self):
        for name in ('../outside','C:/outside','a/../b','a\\b','/root','a.','CON.txt'):
            with self.assertRaises(ValueError): c.safe_relative(name)

    def test_portable_recipe(self):
        old=self.root/'old'; new=self.root/'new'
        for root in (old,new):
            (root/'build').mkdir(parents=True)
            (root/'source.c').write_bytes(b'int example;\n')
            c.atomic_json(root/'SNAPSHOT.json',dict(ndk_files={}))
        context=hashlib.sha256(json.dumps({},sort_keys=True).encode()).hexdigest()
        c.atomic_json(new/'build/lift-cache-import.json',dict(original_root=str(old),ndk_files_sha256=context))
        def recipe(root):return ['source-sha','headers-sha','compiler-sha',['-O2','-I'+str(root/'include')]]
        a=objects.fingerprint(recipe(old),old); b=objects.fingerprint(recipe(new),new)
        self.assertEqual(a,b)
        b=objects.compile_key(b,new/'source.c',recipe(new)[3],new)
        legacy=hashlib.sha256(json.dumps(recipe(old)).encode()).hexdigest()
        self.assertTrue(objects.matches(legacy,b,new/'source.c',new))
        changed=recipe(new);changed[1]='changed-header'
        self.assertFalse(objects.matches(legacy,objects.fingerprint(changed,new),new/'source.c',new))
        c.atomic_json(new/'SNAPSHOT.json',dict(ndk_files={'header.h':'changed'}))
        self.assertNotEqual(a,objects.fingerprint(recipe(new),new))
        self.assertFalse(objects.matches(legacy,objects.fingerprint(recipe(new),new),new/'source.c',new))
        (new/'source.c').write_bytes(b'const char *name=__FILE__;\n')
        self.assertNotEqual(objects.compile_key(b,new/'source.c',[],new),b)
        (new/'source.c').write_bytes(b'int fixture;\n')
        self.assertFalse(objects.path_independent(new/'source.c',new,['-g']))
        self.assertFalse(objects.path_independent(new/'source.c',new,['-fcoverage-mapping']))
        self.assertFalse(objects.path_independent(new/'source.c',new,['-funique-internal-linkage-names']))
        self.assertFalse(objects.path_independent(new/'source.c',new,['-fsanitize=undefined']))
        (new/'source.c').write_bytes(b'#include CONFIG_HEADER\n')
        self.assertFalse(objects.path_independent(new/'source.c',new))

    def test_manifest_identity(self):
        root=self.root/'identity'; (root/'android/app').mkdir(parents=True)
        (root/'android/app/AndroidManifest.xml').write_text(
            '<manifest xmlns:android="http://schemas.android.com/apk/res/android" android:versionCode="28" android:versionName="0.7.1-dev"/>',encoding='utf-8')
        (root/'build').mkdir();c.atomic_json(root/'build/capture-commit.json',dict(commit='fixture-dirty'))
        result=build_identity.check(root,28,'0.7.1-dev')
        self.assertEqual(result['commit'],'fixture-dirty')
        import types
        launcher=types.SimpleNamespace(git_commit=lambda folder:'wrong-parent-checkout')
        original=launcher.git_commit
        launcher.prepare=lambda *args:launcher.git_commit(root)
        self.assertEqual(build_identity.prepare_launcher(launcher,root),'fixture-dirty')
        self.assertIs(launcher.git_commit,original)
        with self.assertRaises(ValueError):build_identity.check(root,27)
        frozen=root/'frozen.json'
        c.atomic_json(frozen,dict(identity=result,files=build_identity.source_manifest(root)))
        build_identity.verify_frozen(root,frozen)
        (root/'android/app/new.c').write_bytes(b'late source')
        with self.assertRaises(ValueError):build_identity.verify_frozen(root,frozen)

    def test_exact_object_copy_and_tamper(self):
        root=self.root/'project';directory=root/'build/old';(directory/'obj').mkdir(parents=True)
        source=directory/'obj/fixture.o';source.write_bytes(b'object bytes')
        c.atomic_json(directory/'objects.json',{'source.c':dict(fingerprint='old-key',object_sha256=c.sha(source))})
        index=objects.ObjectReuse(root,[directory])
        dest=root/'build/new/fixture.o'
        fp=objects.Fingerprint('portable-key',['old-key'])
        self.assertFalse(index.copy(fp,dest))
        (root/'source.c').write_bytes(b'int fixture;')
        fp=objects.compile_key(fp,root/'source.c',[],root)
        self.assertTrue(index.copy(fp,dest))
        self.assertEqual(dest.read_bytes(),source.read_bytes())
        source.write_bytes(b'changed after indexing')
        self.assertFalse(index.copy('old-key',dest))
        with self.assertRaises(ValueError):objects.ObjectReuse(root,[self.root])

    def test_legacy_hit_promotes_portable_key(self):
        # Execute the real compile_one cache-hit path without a compiler or
        # importing a builder's live project configuration.
        import ast
        tree=ast.parse((c.ROOT/'tools/build_android.py').read_bytes())
        function=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='compile_one')
        namespace=dict(ROOT=self.source,object_reuse=objects,sha_file=c.sha)
        exec(compile(ast.Module(body=[function],type_ignores=[]),'compile_one fixture','exec'),namespace)
        source=self.source/'file.c';source.write_bytes(b'int fixture;')
        obj=self.source/'file.o';obj.write_bytes(b'old verified object')
        entry=dict(fingerprint='old-key',object_sha256=c.sha(obj))
        result=namespace['compile_one'](source,obj,[],objects.Fingerprint('portable-key',['old-key']),{'file.c':entry})
        self.assertEqual(result[1],'reused')
        self.assertEqual(result[3]['fingerprint'],'portable-key')
        self.assertEqual(entry['fingerprint'],'old-key')

    def test_nested_release_paths(self):
        live=self.root/'live'; nested=live/'build/snap/w';nested.mkdir(parents=True)
        (nested/'sentinel').write_text('private',encoding='utf-8')
        code="import sys;from pathlib import Path;sys.path.insert(0,sys.argv[1]);import release_paths;r=Path(sys.argv[2]);l=Path(sys.argv[3]);release_paths.install(r,l);assert (r/'sentinel').read_text()=='private';assert (l/'sentinel').read_text()=='private'"
        subprocess.run([sys.executable,'-I','-B','-c',code,str(c.ROOT/'build/gen114/integ'),str(nested),str(live)],check=True)


if __name__ == '__main__':
    unittest.main(verbosity=2)
