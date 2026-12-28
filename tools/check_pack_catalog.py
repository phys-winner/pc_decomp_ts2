"""Read-only Sims 2 catalogue metadata audit; never modifies game packages.

Counts are static catalogue candidates, not an assertion of in-game visibility:
master/single OBJD, a linked CTSS, and buy room/function or build sort flags.
Run with --game-root DIR --output FILE. Supports Legacy Base/EP*/SP* and the
older descriptive installation folder names. See report notes for limitations.
"""
import argparse
from collections import Counter
import json
from pathlib import Path
import struct

from dbpf import qfs_decompress

OBJD, CTSS = 0x4F424A44, 0x43545353


def check_host():
    from audio_probe import compile_probe
    from build_android import ROOT
    import pefile
    image = pefile.PE(str(ROOT / 'original/Sims2EP9.exe')).get_memory_mapped_image()
    # Original object catalogue/selector/definition vtable slots and raw getter.
    for table, slot, target in ((0xE91B4C, 0x30, 0xA0C0F2B2),
                                (0xDCD1A4, 0x10, 0xA0230120),
                                (0xDC2D00, 0x10, 0xA041B690),
                                (0xDC3B30, 0x10, 0xA041B690)):
        assert struct.unpack_from('<I', image, table + slot)[0] == target
    assert image[0x41B6A3:0x41B6A8] == bytes.fromhex('0f bf 44 41 04')
    source = (ROOT / 'android/host/sims2_pack_catalog.c').read_text(encoding='utf-8')
    harness = r'''
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#define S_ISDIR(mode) (((mode)&_S_IFDIR)!=0)
static unsigned char memory[0x5000];
static uint32_t g_esp,g_ecx,g_eax;
static unsigned calls, missing_ep3, not_directory_ep3;
static void void_log(const char *format,...){(void)format;}
static const char *void_root_dir(void){return "fixture/game";}
static int dircache_stat(const char *path,struct stat *st){
 st->st_mode=(unsigned short)((not_directory_ep3 && strstr(path,"/EP3/"))?_S_IFREG:_S_IFDIR);
 return missing_ep3 && strstr(path,"/EP3/")?-1:0;
}
static int void_vm_readable(uint32_t a,uint32_t n){return a>=0x1000 && a<=sizeof memory && n<=sizeof memory-a;}
#define MEM32(a) (*(uint32_t *)(memory+(uint32_t)(a)))
#define MEM16(a) (*(uint16_t *)(memory+(uint32_t)(a)))
void sub_A0614501_lifted(void){g_eax=1;}
void sub_A0C0F2B2_lifted(void){++calls;g_eax=0xABCDEF01u;g_esp+=8;}
'''
    harness += source.replace('#include "host.h"', '')
    harness += r'''
static void setup(uint32_t required){
 memset(memory,0,sizeof memory);calls=0;g_ecx=0x1000;g_esp=0x4000;g_eax=0xABCDEF77u;
 MEM32(0x1000)=0xA0E91B4Cu;MEM32(0x2000)=0xA0DCD1A4u;
 MEM32(0x2060)=0x3000;MEM32(0x3000)=0xA0DC2D00u;
 MEM32(0x3084)=required;MEM32(0x4004)=0x2000;
}
static void outcome(int hidden){
 sub_A0C0F2B2();assert(g_esp==0x4008);assert(g_ecx==0x1000);
 assert(calls==(unsigned)!hidden);assert(g_eax==(hidden?0xABCDEF00u:0xABCDEF01u));
}
int main(void){
 const char *names[]={"EP1","EP2","EP3","SP1","SP2","EP4","EP5","SP4","SP5","EP6","SP6","EP7","SP7","EP8"};
 const uint32_t bits[]={2,4,8,16,32,64,128,256,512,1024,2048,8192,16384,65536};
 char key[64];_putenv_s("PORT_DISTRIBUTION","");
 for(unsigned i=0;i<14;++i){snprintf(key,sizeof key,"PORT_OPTION_PACK_%s",names[i]);_putenv_s(key,"");}
 for(unsigned i=0;i<14;++i){
  snprintf(key,sizeof key,"PORT_OPTION_PACK_%s",names[i]);
  setup(bits[i]);outcome(0);_putenv_s(key,"0");setup(bits[i]);outcome(1);
  setup(bits[i]|1);outcome(0);setup(bits[i]|0x20000);outcome(0);
  _putenv_s(key,"1");setup(bits[i]);outcome(0);_putenv_s(key,"");
 }
 missing_ep3=1;setup(8);outcome(1);setup(1);outcome(0);missing_ep3=0;
 not_directory_ep3=1;setup(8);outcome(1);not_directory_ep3=0;
 _putenv_s("PORT_OPTION_PACK_EP3","0");
 setup(8|65536);outcome(0); /* OFB or AL elevator: either pack supplies it. */
 _putenv_s("PORT_OPTION_PACK_EP8","0");setup(8|65536);outcome(1);
 setup(0);outcome(0);setup(1);outcome(0);setup(0x20000);outcome(0);
 setup(0x1000);outcome(0);setup(0x80000000u);outcome(0);
 setup(8);MEM32(0x3000)=0xA0DC3B30u;outcome(1);
 setup(8);MEM32(0x3000)=0x1234;outcome(0);
 setup(8);MEM32(0x2060)=0x4FFC;outcome(0);
 setup(8);MEM32(0x2060)=0;outcome(0);
 setup(8);MEM32(0x2000)=0x1234;outcome(0);
 setup(8);MEM32(0x1000)=0x1234;outcome(0);
 _putenv_s("PORT_DISTRIBUTION","castaway");setup(8);outcome(0);
 puts("pack catalogue production C: 14 pack toggles, alternative requirements, mandatory/unknown flags, pointer/RTTI guards, Castaway, ABI return PASS");return 0;
}
'''
    compile_probe('pack-catalog', harness, {
        'sims2_packs.h': (ROOT / 'android/host/sims2_packs.h').read_text(encoding='utf-8'),
        'sims2_edition.h': (ROOT / 'android/host/sims2_edition.h').read_text(encoding='utf-8'),
        'edition_binding.h': (ROOT / 'android/host/edition_binding.h').read_text(encoding='utf-8'),
        'dircache.h': '',
        'strings.h': '#define strcasecmp _stricmp\n'}, extra_flags=('/I.',))


def resources(path):
    """Stream only catalogue resources, avoiding whole texture packages in RAM."""
    with path.open('rb') as f:
        header = f.read(96)
        if header[:4] != b'DBPF':
            return
        count, offset, size = struct.unpack_from('<III', header, 36)
        if not count:
            return
        step = size // count
        if step not in (20, 24):
            raise ValueError(f'{path}: index stride {step}')
        f.seek(offset)
        index = f.read(size)
        for at in range(0, size, step):
            entry = struct.unpack_from('<' + 'I' * (step // 4), index, at)
            kind, group, instance = entry[:3]
            if kind not in (OBJD, CTSS):
                continue
            resource = entry[3] if step == 24 else 0
            f.seek(entry[-2])
            raw = f.read(entry[-1])
            if raw[4:6] == b'\x10\xfb':
                raw = qfs_decompress(raw)
            yield kind, group, instance, resource, raw


def object_data(group, instance, resource, raw):
    if len(raw) < 0x10A:
        raise ValueError('short OBJD')
    word = lambda field: struct.unpack_from('<H', raw, 64 + 2 * field)[0]
    return dict(group=f'{group:08X}', instance=instance, resource=resource,
                name=raw[:64].split(b'\0')[0].decode('cp1252', errors='replace'),
                guid=f'{struct.unpack_from("<I", raw, 0x5C)[0]:08X}',
                price=word(0x12), room=word(0x27), function=word(0x28),
                ctss=word(0x29), build=word(0x45), build_sub=word(0x4A),
                master=word(0x0A), tile=word(0x0B),
                required=word(0x40) | (word(0x41) << 16))


def scan_folder(folder):
    objects, strings, packages = [], set(), []
    # Avoid neighborhoods, characters, user saves and unrelated Stories modules.
    roots = [folder / 'TSData' / 'Res']
    for root in roots:
        for path in sorted(root.rglob('*.package')):
            obj, text = [], 0
            for kind, group, instance, resource, raw in resources(path):
                if kind == CTSS:
                    strings.add((f'{group:08X}', instance, resource))
                    text += 1
                else:
                    item = object_data(group, instance, resource, raw)
                    item['package'] = path.relative_to(folder).as_posix()
                    obj.append(item)
            if obj or text:
                packages.append(dict(path=path.relative_to(folder).as_posix(),
                                     objd=len(obj), ctss=text))
            objects.extend(obj)
    for item in objects:
        item['linked_ctss'] = (item['group'], item['ctss'], item['resource']) in strings
        item['candidate'] = bool(item['linked_ctss'] and item['ctss'] and
                                 (item['room'] or item['function'] or item['build']) and
                                 (not item['master'] or item['tile'] == 0xFFFF))
    candidates = [o for o in objects if o['candidate']]
    return dict(objd=len(objects), ctss=len(strings), candidates=len(candidates),
                priced_candidates=sum(o['price'] > 0 for o in candidates),
                masks=dict(sorted(Counter(f'{o["required"]:08X}' for o in candidates).items())),
                all_objd_masks=dict(sorted(Counter(f'{o["required"]:08X}' for o in objects).items())),
                packages=packages, objects=objects)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--game-root', type=Path)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    check_host()
    if not args.game_root:
        return
    if not args.output:
        parser.error('--output is required with --game-root')
    if not args.game_root.is_dir():
        parser.error('game root does not exist')
    folders = [p for p in sorted(args.game_root.iterdir()) if p.is_dir()
               and (p / 'TSData' / 'Res' / 'Objects').is_dir()
               and not any(s in p.name for s in ('Stories', 'Language', 'Uninstall'))]
    report = dict(notes=[
        'Counts are resource candidates, not runtime catalogue icon counts.',
        'Deduplicated CTSS key within folder; OBJD rows are resource definitions.',
        'No cross-pack override resolution or lot/reward/cheat/age restrictions applied.',
        'Required mask is OBJD raw words 0x40/0x41, not inferred from GUID/name.',
        'Walls/floors/fences using XOBJ/XFNC/XFLR are outside OBJD counts.'
    ], folders={})
    for folder in folders:
        data = scan_folder(folder)
        report['folders'][folder.name] = data
        print(f'{folder.name}: OBJD={data["objd"]} CTSS={data["ctss"]} candidates={data["candidates"]}', flush=True)
    if not folders:
        parser.error('no pack folders with TSData/Res/Objects')
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
