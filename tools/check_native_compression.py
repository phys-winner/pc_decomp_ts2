"""Small real-xz integrity/recipe fixtures; respects the gen178 resource gate."""
import hashlib
import json
import lzma
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
import lift_cache
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]


class CompressionTests(unittest.TestCase):
    def setUp(self):
        if any((ROOT/'build/gen178'/p).exists() for p in ('RAMGATE','NOCOMPILE')):
            self.skipTest('Resource gate active; no archive test')
        subprocess.run([lift_cache.bash_executable(),'build/gen178/gate.sh'],cwd=ROOT,check=True)
        if any((ROOT/'build/gen178'/p).exists() for p in ('RAMGATE','NOCOMPILE')):
            self.skipTest('Resource gate remains active')
        import build_game_apk
        self.apk=build_game_apk
        scratch=ROOT/'build/gen178/w/cache3/xz-fixtures';scratch.mkdir(parents=True,exist_ok=True)
        self.temp=tempfile.TemporaryDirectory(dir=scratch)
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.library=self.root/'fixture.so'
        self.data=(bytes(range(256))*24)[:6000]
        self.library.write_bytes(self.data)
        for context in (patch.object(self.apk,'NATIVE_XZ',self.root/'cache'),
                        patch.object(self.apk,'CHUNK',4096),patch.dict(os.environ,{'FULL_JOBS':'1'})):
            context.start();self.addCleanup(context.stop)

    def test_both_filters_and_profiles(self):
        for bcj in ('arm64','armthumb'):
            paths=[]
            for profile in ('release','fast'):
                path,digest,size,table=self.apk.compress_library(self.library,bcj,profile=profile)
                decoded=subprocess.run([self.apk.xz_tool(),'--decompress','--stdout','--threads=1'],input=path.read_bytes(),capture_output=True,check=True).stdout
                self.assertEqual(decoded,self.data)
                self.assertEqual(digest,hashlib.sha256(self.data).hexdigest())
                self.assertEqual(size,len(self.data));self.assertEqual(len(table.split(',')),2)
                paths.append(path)
            self.assertNotEqual(*paths)

    def test_tampered_table(self):
        path,_,_,table=self.apk.compress_library(self.library,'armthumb',profile='fast')
        sizes=list(map(int,table.split(',')));sizes[0]+=1;sizes[1]-=1
        path.with_suffix('.sizes').write_text(','.join(map(str,sizes)),encoding='utf-8')
        with self.assertRaises(ValueError):self.apk.compress_library(self.library,'armthumb',profile='fast')
        path.with_suffix('.verified.json').unlink()
        with self.assertRaises((ValueError,lzma.LZMAError)):
            self.apk.compress_library(self.library,'armthumb',profile='fast')

    def test_external_arm64_stream_boundaries(self):
        # On older Python/liblzma this exercises xz's stream-index verifier.
        path,_,_,table=self.apk.compress_library(self.library,'arm64',profile='fast')
        sizes=list(map(int,table.split(',')));sizes[0]+=1;sizes[1]-=1
        path.with_suffix('.sizes').write_text(','.join(map(str,sizes)),encoding='utf-8')
        path.with_suffix('.verified.json').unlink()
        with self.assertRaises((ValueError,lzma.LZMAError)):
            self.apk.compress_library(self.library,'arm64',profile='fast')

    def test_external_arm64_chunk_lengths(self):
        path,_,_,_=self.apk.compress_library(self.library,'arm64',profile='fast')
        streams=[subprocess.run([self.apk.xz_tool(),'--stdout','--arm64',
                    '--lzma2=dict=4096,lc=0,lp=2,pb=2','--check=crc32','--threads=1'],
                    input=block,capture_output=True,check=True).stdout
                 for block in (self.data[:2048],self.data[2048:])]
        path.write_bytes(b''.join(streams))
        path.with_suffix('.sizes').write_text(','.join(str(len(s)) for s in streams),encoding='utf-8')
        path.with_suffix('.verified.json').unlink()
        with self.assertRaisesRegex(ValueError,'decoded chunk length'):
            self.apk.compress_library(self.library,'arm64',profile='fast')

    def test_legacy_recipe_bootstrap(self):
        path,digest,_,_=self.apk.compress_library(self.library,'armthumb',profile='release')
        legacy=path.parent/f'{self.library.name}.{digest[:16]}.0m-lp2.xz'
        shutil.copyfile(path,legacy);shutil.copyfile(path.with_suffix('.sizes'),legacy.with_suffix('.sizes'))
        for p in (path,path.with_suffix('.sizes'),path.with_suffix('.verified.json')):p.unlink()
        with patch.object(self.apk.subprocess,'run',side_effect=AssertionError('unexpected recompression')):
            result=self.apk.compress_library(self.library,'armthumb',profile='release')
        self.assertEqual(lzma.decompress(result[0].read_bytes()),self.data)
        seal=json.loads(result[0].with_suffix('.verified.json').read_bytes())
        self.assertTrue(seal['origin'].startswith('legacy'))

    def test_unsealed_wrong_chunk_lengths(self):
        path,_,_,_=self.apk.compress_library(self.library,'armthumb',profile='fast')
        filters=[dict(id=lzma.FILTER_ARMTHUMB),dict(id=lzma.FILTER_LZMA2,dict_size=4096,lc=0,lp=2,pb=2)]
        streams=[lzma.compress(block,format=lzma.FORMAT_XZ,check=lzma.CHECK_CRC32,filters=filters)
                 for block in (self.data[:2048],self.data[2048:])]
        path.write_bytes(b''.join(streams))
        path.with_suffix('.sizes').write_text(','.join(str(len(s)) for s in streams),encoding='utf-8')
        path.with_suffix('.verified.json').unlink()
        with self.assertRaisesRegex(ValueError,'decoded chunk length'):
            self.apk.compress_library(self.library,'armthumb',profile='fast')


if __name__=='__main__':
    if any((ROOT/'build/gen178'/p).exists() for p in ('RAMGATE','NOCOMPILE')):
        raise SystemExit('BLOCKED by resource gate; archive tests not run')
    unittest.main(verbosity=2)
