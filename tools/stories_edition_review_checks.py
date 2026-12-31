"""Second-review adversarial fixtures, using only private temporary trees and no device."""
import argparse
from contextlib import redirect_stderr
import io
import json
import lzma
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
from unittest.mock import patch
import zipfile

import build_game_apk as build
import stories_editions as stories
from check_touch import JDK, method
from verify_stories_edition_apk import validate_chunks, activity_details


def run():
    tree = '''E: manifest
  E: application
    E: activity
      A: android:name(0x1)=".PetStoriesActivity"
      E: meta-data
        A: android:name(0x1)="android.app.lib_name"
        A: android:value(0x1)="untrusted-public"
    E: activity
      A: android:name(0x1)=".PetStoriesNativeActivity"
      E: meta-data
        A: android:name(0x1)="android.app.lib_name"
        A: android:value(0x1)="simsps"
'''
    declared = activity_details(tree)
    assert declared['org.sims2.port.PetStoriesNativeActivity']['meta-data'] == [{'name':'android.app.lib_name','value':'simsps'}]
    assert declared['org.sims2.port.PetStoriesActivity']['meta-data'][0]['value'] == 'untrusted-public'
    raw = json.loads((build.ROOT / 'android/port.json').read_text(encoding='utf-8'))
    forbidden = ('castaway', '카스타웨이', '캐스타웨이', '卡斯塔威', 'カスタウェイ', 'คาสตาวาย', 'bezludnej wyspy')
    for edition, record in raw['storiesEditions'].items():
        name = 'Pet Stories' if edition == 'petstories' else 'Life Stories'
        for folder in record['folders']:
            for field in ('title', 'hint'):
                assert set(folder[field]) == set(raw['app']['languages'])
                for locale, text in folder[field].items():
                    assert name in text and not any(word in text.lower() for word in forbidden), (edition, locale, text)
    with tempfile.TemporaryDirectory(prefix='stories-review-') as temporary:
        root = Path(temporary)
        source = root / 'input'; source.mkdir(); sentinel = source / 'data'; sentinel.write_bytes(b'preserve')
        parser = argparse.ArgumentParser()
        for candidate in (source, source / 'nested', root):
            with redirect_stderr(io.StringIO()):
                try:
                    stories.owned_workspace(candidate, [source], parser)
                    raise AssertionError('overlapping workspace accepted')
                except SystemExit as error:
                    assert error.code == 2
            assert sentinel.read_bytes() == b'preserve'
        parent = root / 'output'; parent.mkdir(); own_data = parent / 'player-data'; own_data.write_bytes(b'preserve')
        work, marker, identity = stories.owned_workspace(parent, [source], parser)
        assert work.parent == parent and own_data.read_bytes() == b'preserve'
        assert stories.owned_workspace(parent, [source], parser)[0] == work
        marker.unlink()
        with redirect_stderr(io.StringIO()):
            try:
                stories.owned_workspace(parent, [source], parser)
                raise AssertionError('unowned existing workspace accepted')
            except SystemExit as error:
                assert error.code == 2
        assert own_data.read_bytes() == b'preserve'
        runtime = root / 'runtime.zip'
        with zipfile.ZipFile(runtime, 'w') as archive:
            archive.writestr('file', b'good')
        good = runtime.read_bytes()
        for at, value in ((8, 99), (6, 1)):
            bad = bytearray(good)
            struct.pack_into('<H', bad, at, value)
            central = bad.index(b'PK\x01\x02')
            struct.pack_into('<H', bad, central + (10 if at == 8 else 8), value)
            assert not stories.reuse_runtime(runtime, bytes(bad))
            assert runtime.read_bytes() == good
        with patch.object(stories.os, 'replace', side_effect=OSError('injected short write')):
            assert not stories.reuse_runtime(runtime, good)
        assert runtime.read_bytes() == good and not list(root.glob('runtime.zip.*.tmp'))
        chunks = [b'a' * 16, b'b' * 7]
        streams = [lzma.compress(data, check=lzma.CHECK_CRC32) for data in chunks]
        sizes = list(map(len, streams)); packed = root / 'engine.xz'; decoded = root / 'engine.so'
        packed.write_bytes(b''.join(streams)); validate_chunks(packed, decoded, 23, 16, sizes)
        assert decoded.read_bytes() == b''.join(chunks)
        cases = [(23, 0, sizes), (23, 16, [sum(sizes)]), (23, 16, [sizes[0] + 4, sizes[1] - 4]),
                 (24, 16, sizes), (23, 1 << 32, sizes), (257, 1, [1] * 257), (23, 16, [0, sum(sizes)])]
        for total, chunk, table in cases:
            try:
                validate_chunks(packed, decoded, total, chunk, table)
                raise AssertionError('invalid native index accepted')
            except (AssertionError, subprocess.CalledProcessError) as error:
                assert str(error) != 'invalid native index accepted'
        # A decoder accepts XZ stream padding; unpack.c requires in_pos == in_size.
        packed.write_bytes(streams[0] + b'\0' * 4 + streams[1])
        try:
            validate_chunks(packed, decoded, 23, 16, [sizes[0] + 4, sizes[1]])
            raise AssertionError('indexed stream padding accepted')
        except AssertionError as error:
            assert str(error) != 'indexed stream padding accepted'
    print('PASS 21-locale edition names, protected/unowned workspaces, encrypted/unsupported/failed cache replay and exact per-chunk decoder geometry')
    owner_liveness()
    input_preflight()


def input_preflight():
    with tempfile.TemporaryDirectory(prefix='stories-preflight-') as temporary:
        root = Path(temporary)
        manifest = root / 'android/app/AndroidManifest.xml'
        manifest.parent.mkdir(parents=True)
        manifest.write_bytes((build.ROOT / 'android/app/AndroidManifest.xml').read_bytes())
        key = root / 'build/android/debug.keystore'; key.parent.mkdir(parents=True); key.write_bytes(b'preserve key')
        for abi, klass, machine in (('arm64', 2, 183), ('arm32', 1, 40)):
            path = root / ('build/'+abi+'/libsims2.so'); path.parent.mkdir(parents=True)
            header = bytearray(20); header[:6] = b'\x7fELF'+bytes((klass,1)); struct.pack_into('<HH',header,16,3,machine); path.write_bytes(header)
        data = root/'build/data-area/game'; launcher = root/'build/launcher-area/sources'
        for path in (data, launcher, root/'original', root/'pub'):
            path.mkdir(parents=True); (path/'sentinel').write_bytes(b'preserve input')
        candidates = [data, data/'nested', data.parent, launcher, launcher/'nested', launcher.parent,
                      root/'build/arm64', root/'build/arm64/nested', root/'build/arm32', root/'build/arm32/nested',
                      root/'original', root/'pub']
        for candidate in candidates:
            with patch.object(build, 'ROOT', root), patch.object(build, 'OUT', root/'build/apk'), \
                    patch.dict(os.environ, {'S2_GAME_DATA':str(data),'PORT_LAUNCHER':str(launcher)}), \
                    patch.object(sys, 'argv', ['build_game_apk.py','--abi','both','--skip-native','--work-dir',str(candidate)]), \
                    patch.object(build.shutil, 'rmtree', side_effect=AssertionError('input preflight reached cleanup')), \
                    redirect_stderr(io.StringIO()) as errors:
                try:
                    build.main(); raise AssertionError('overlapping CLI work dir accepted')
                except SystemExit as error:
                    assert error.code == 2, errors.getvalue()
            assert (data/'sentinel').read_bytes() == (launcher/'sentinel').read_bytes() == b'preserve input'
            assert key.read_bytes() == b'preserve key'
        assert not list(root.rglob('.sims2-apk-work'))
    print('PASS actual CLI rejects 12 data/launcher/engine/original/pub overlaps before scratch creation or deletion')


def owner_liveness():
    source = (build.ROOT / 'android/launcher/android/src/port/launcher/Launch.java').read_text(encoding='utf-8')
    code = method(source, '    public static boolean storiesOwnerAlive(')
    fixture = '''package port.launcher;
import java.io.*;
class Context {}
class State {static File folder(Context c){return new File(System.getProperty("stories.root"));}}
class Launch {
 static Launch storiesLive;static class Distribution {String id;}
 Distribution distribution;java.nio.channels.FileLock storiesOwnerLock;
 __METHOD__
}
public class OwnerLockCheck {
 public static void main(String[] args)throws Exception{
  if(args[0].equals("hold")){
   try(RandomAccessFile f=new RandomAccessFile(new File(State.folder(null),"stories-petstories.owner"),"rw");
       java.nio.channels.FileLock lock=f.getChannel().lock()){
    System.out.println("ready");System.out.flush();System.in.read();
   }
  }else assert Launch.storiesOwnerAlive(new Context(),"petstories")==Boolean.parseBoolean(args[0]);
 }
}
'''.replace('__METHOD__', code)
    with tempfile.TemporaryDirectory(prefix='stories-owner-') as temporary:
        root = Path(temporary); java = root / 'OwnerLockCheck.java'; java.write_text(fixture, encoding='utf-8')
        subprocess.run([str(JDK/'bin/javac.exe'), '--release', '8', '-d', str(root), str(java)], check=True)
        command = [str(JDK/'bin/java.exe'), '-ea', '-Dstories.root='+str(root), '-cp', str(root), 'port.launcher.OwnerLockCheck']
        subprocess.run(command+['false'], check=True)
        process = subprocess.Popen(command+['hold'], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        try:
            assert process.stdout.readline().strip() == 'ready'
            subprocess.run(command+['true'], check=True)
            process.kill(); process.wait(timeout=10)
            subprocess.run(command+['false'], check=True)
        finally:
            if process.poll() is None: process.kill(); process.wait(timeout=10)
            process.stdin.close(); process.stdout.close()
    print('PASS actual owner capability across processes: idle false, held true, process death false')
