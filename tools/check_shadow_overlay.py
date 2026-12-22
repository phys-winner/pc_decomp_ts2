"""Exercise P5 overlay generation, original/mod precedence and APK cache updates."""
import hashlib
import os
from pathlib import Path
import subprocess
import struct
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def admission():
    from build_shadow_fix import native_overlay_ready
    marker = b'[shadow-overlay] keeping edited, missing or unsupported original Materials.package\0'
    with tempfile.TemporaryDirectory(prefix='s2-shadow-elf-') as name:
        path = Path(name) / 'engine.so'
        for arm32 in (False, True):
            data = bytearray(256 + len(marker))
            data[:6] = b'\x7fELF' + bytes((1 if arm32 else 2, 1))
            offset, width = (52, 32) if arm32 else (64, 56)
            struct.pack_into('<I' if arm32 else '<Q', data, 28 if arm32 else 32, offset)
            struct.pack_into('<HH', data, 42 if arm32 else 54, width, 1)
            struct.pack_into('<I', data, offset, 1)
            struct.pack_into('<I', data, offset + (24 if arm32 else 4), 4)
            struct.pack_into('<I' if arm32 else '<Q', data, offset + (4 if arm32 else 8), 256)
            struct.pack_into('<I' if arm32 else '<Q', data, offset + (16 if arm32 else 32), len(marker))
            data[256:] = marker
            path.write_bytes(data)
            assert native_overlay_ready(path)
            struct.pack_into('<I', data, offset + (24 if arm32 else 4), 6)
            path.write_bytes(data)
            assert not native_overlay_ready(path)
            struct.pack_into('<I', data, offset + (24 if arm32 else 4), 4)
            struct.pack_into('<I' if arm32 else '<Q', data, offset + (16 if arm32 else 32), 0)
            path.write_bytes(data)
            assert not native_overlay_ready(path)
            path.write_bytes(data[:20])
            assert not native_overlay_ready(path)
    print('PASS ARM64/ARMv7 native admission: mapped read-only guard required; writable/debug-only/truncated markers rejected')


def native():
    text = (ROOT / 'android/host/files.c').read_text()
    helper = text[text.index('static int shadow_overlay_matches('):text.index('static void scan_overlay(')]
    prelude = r'''
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <string.h>
#include <strings.h>
#include <dirent.h>
#include <errno.h>
static char game_root[1024];
typedef struct { uint64_t size; } zm_entry;
static zm_entry entry;
static unsigned char *zip_data;
static void void_log(const char *format, ...) {(void)format;}
static const zm_entry *s2_zip_find(const char *path) {(void)path;return zip_data ? &entry : NULL;}
static long long s2_zip_read(const zm_entry *z,void *out,size_t count,uint64_t at) {
    if(at>z->size || count>z->size-at)return -1;
    memcpy(out,zip_data+at,count);return (long long)count;
}
'''
    main = r'''
int main(int argc,char **argv) {
    if(argc!=5)return 2;
    snprintf(game_root,sizeof game_root,"%s",argv[1]);
    if(strcmp(argv[3],"-")) {
        FILE *f=fopen(argv[3],"rb");if(!f)return 3;
        fseek(f,0,SEEK_END);entry.size=ftell(f);rewind(f);
        zip_data=malloc(entry.size+1);if(fread(zip_data,1,entry.size,f)!=entry.size)return 4;fclose(f);
    }
    int actual=shadow_overlay_matches(argv[2]),expected=atoi(argv[4]);
    if(actual!=expected){fprintf(stderr,"guard=%d expected=%d\n",actual,expected);return 1;}
    return 0;
}
'''
    with tempfile.TemporaryDirectory(prefix='s2-shadow-native-') as name:
        root = Path(name)
        source, exe = root / 'check.c', root / 'check'
        source.write_text(prelude + helper + main)
        subprocess.run(['cc', '-std=gnu11', '-O2', '-Wall', '-Wextra', '-Werror', str(source), '-o', str(exe)], check=True)
        game = root / 'game'
        original = game / 'tSdAtA/rEs/mAtErIaLs/MATERIALS.PACKAGE'
        original.parent.mkdir(parents=True)
        overlay = root / 'overlay/Materials.package'
        overlay.parent.mkdir()
        overlay.write_bytes(b'corrected')
        guard = overlay.with_name('.Materials.package.source')
        stock = bytes(range(256)) * 129 + b'end'
        guard.write_bytes(stock)
        def check(value, zip_path='-'):
            subprocess.run([str(exe), str(game), str(overlay), str(zip_path), str(value)], check=True)
        original.write_bytes(stock)
        check(1)  # Actual production case-insensitive folder resolution.
        for modified in (stock[:-1], stock + b'mod', b'x' + stock[1:]):
            original.write_bytes(modified)
            check(0)
        original.rename(root / 'saved-original')
        check(0)
        zipped = root / 'mounted-zip-content'
        zipped.write_bytes(stock)
        check(1, zipped)
        zipped.write_bytes(b'mod' + stock[3:])
        check(0, zipped)
        guard.write_bytes(b'')
        check(0, zipped)
        guard.rename(root / 'saved-guard')
        check(1)  # Other unguarded overlays retain their original contract.
    print('PASS production shadow guard: folder/case/ZIP, modified/truncated/extended/missing originals, empty guard')


def packages():
    import dbpf
    from build_shadow_fix import SHADOW_KEY, material_source, write_overlay
    import stories_editions
    with tempfile.TemporaryDirectory(prefix='s2-shadow-overlay-') as name:
        root = Path(name)
        for edition in ('castaway', 'petstories', 'lifestories'):
            source = material_source(edition)
            before = source.read_bytes()
            output = root / edition / 'TSData/Res/Materials/Materials.package'
            result = write_overlay(source, output)
            assert result and result[1].read_bytes() == before
            package = dbpf.Package(output)
            entry = next(e for e in package.entries if package.key(e) == SHADOW_KEY)
            assert b'colorScalar (0, 0, 0, 0.4)' in package.read(entry)
            digest = hashlib.sha256(output.read_bytes()).digest()
            write_overlay(source, output)
            assert hashlib.sha256(output.read_bytes()).digest() == digest
            assert source.read_bytes() == before
        for edition in ('petstories', 'lifestories'):
            files = list(stories_editions.runtime_files(ROOT, {edition: {}}))
            names = [name for _, name in files]
            assert f'{edition}/TSData/Res/Materials/Materials.package' in names
            assert f'{edition}/TSData/Res/Materials/.Materials.package.source' in names
            assert not any('Downloads' in name or name.startswith('overlay/') for name in names)
        import build_overlay
        cs_output = root / 'castaway-defaults'
        targets = build_overlay.write_castaway_defaults(material_source('castaway').parents[3], cs_output)
        material = cs_output / 'TSData/Res/Materials/Materials.package'
        assert material in targets and material.with_name('.Materials.package.source') in targets
        assert material.with_name('.Materials.package.source').read_bytes() == material_source('castaway').read_bytes()
        assert all(path.is_relative_to(cs_output) for path in targets)
        source = material_source('petstories')
        package = dbpf.Package(source)
        entry = next(e for e in package.entries if package.key(e) == SHADOW_KEY)
        custom = root / 'custom.package'
        dbpf.write_package(custom, [(SHADOW_KEY, package.read(entry) + b'\n# player modification\n', False)])
        assert write_overlay(custom, root / 'custom-output/Materials.package') is None
        assert not (root / 'custom-output/Materials.package').exists()
    print('PASS CS/PS/LS built-in full overlays, exact source guards, refresh, original preservation and custom-resource refusal')


def installer():
    import check_game_assets
    extra = r'''
  File downloads=new File(files.getParentFile(),"player/Downloads");downloads.mkdirs();
  File mod=new File(downloads,"shadow.package");Files.write(mod.toPath(),"player-mod".getBytes("UTF-8"));
  assets.version=new String(new char[64]).replace('\0','d');
  assets.zip=archive("castaway/TSData/Res/Materials/Materials.package","test8-unpacked");
  GameAssets.prepare(assets,files);
  assets.version=new String(new char[64]).replace('\0','e');
  assets.zip=archive("castaway/TSData/Res/Materials/Materials.package","corrected",
    "castaway/TSData/Res/Materials/.Materials.package.source","original",
    "petstories/TSData/Res/Materials/Materials.package","corrected",
    "petstories/TSData/Res/Materials/.Materials.package.source","original",
    "lifestories/TSData/Res/Materials/Materials.package","corrected",
    "lifestories/TSData/Res/Materials/.Materials.package.source","original");
  GameAssets.prepare(assets,files);
  File fresh=new File(files.getParentFile(),"fresh");fresh.mkdirs();GameAssets.prepare(assets,fresh);
  for(File destination:new File[]{root,new File(fresh,"runtime")}){
   for(String edition:new String[]{"castaway","petstories","lifestories"}){
    File folder=new File(destination,edition+"/TSData/Res/Materials");
    assert new String(Files.readAllBytes(new File(folder,"Materials.package").toPath()),"UTF-8").equals("corrected");
    assert new String(Files.readAllBytes(new File(folder,".Materials.package.source").toPath()),"UTF-8").equals("original");
   }
  }
  int opened=assets.opened;GameAssets.prepare(assets,files);assert assets.opened==opened;
  assert new String(Files.readAllBytes(mod.toPath()),"UTF-8").equals("player-mod");
'''
    check_game_assets.CHECK = check_game_assets.CHECK.replace('  System.out.println(', extra + '  System.out.println(', 1)
    check_game_assets.main()
    print('PASS actual Java installer: fresh CS/PS/LS materials, test8-style unpacked-cache refresh, cached launch, Downloads untouched')


def main():
    if '--native-only' in sys.argv:
        native()
        return
    admission()
    packages()
    installer()
    if os.name == 'nt':
        path = Path(__file__).resolve().as_posix()
        linux = '/mnt/' + path[0].lower() + path[2:]
        subprocess.run(['wsl', '-e', 'python3', linux, '--native-only'], check=True)
    else:
        native()


if __name__ == '__main__':
    main()
