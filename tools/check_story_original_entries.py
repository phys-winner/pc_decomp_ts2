"""Direct generated calls and virtual calls enter identical shared native hooks."""
from pathlib import Path
import json,sys
import audio_probe
root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root/'tools'));import share_lifted
native=(root/'android/host/stories_originals.c').read_text();native='\n'.join(l for l in native.splitlines() if not l.startswith('#include "'))
header=(root/'android/host/stories_originals.h').read_text()
rows={'PS':([0xDDE930,0xDE6903,0x40FB80,0x4C4DA8,0x4C066E,0x60C570,0x4C305F],[0,0,2,1,1,1,1]),'LS':([0xD6D659,0xD7623F,0x40F7DB,0x4B822B,0x4B3D6B,0x5DE998,0x4B6562],[0,0,2,1,1,1,1]),'CS':([0x4CF42D,0x4CAA1E,0x4CD4F2],[1,1,1])}
audio_probe.ROOT=root/'build/gen114/parityport/out/host-fixtures'
report=[]
for edition,(addresses,counts) in rows.items():
    macro={'PS':'VOID_PETSTORIES','LS':'VOID_LIFESTORIES','CS':'VOID_HAS_CASTAWAY'}[edition]
    prefix=r'''#include <assert.h>
#include <stdint.h>
#include <stdio.h>
typedef void (*void_fn)(void);
static void_fn void_dispatch_find(uint32_t);
static unsigned g_esp,g_eax,called,observed,current;static void_fn installed;
'''
    definitions=''.join(f'void sub_{v:08X}_lifted(void){{++called;g_esp+={4*(argc+1)};g_eax={i+40};}}\n' for i,(v,argc) in enumerate(zip(addresses,counts)))
    pointers=','.join(f'sub_{v:08X}' for v in addresses)
    vals=','.join(f'0x{v:X}' for v in addresses)
    pops=','.join(str(4*(argc+1)) for argc in counts)
    after=f"static void_fn entries[]={{{pointers}}};static const uint32_t addresses[]={{{vals}}},pops[]={{{pops}}};\n"
    after+=r'''static void_fn void_dispatch_find(uint32_t va){for(unsigned n=0;n<sizeof entries/sizeof *entries;++n)if(addresses[n]==va)return n==current&&installed?installed:entries[n];return 0;}
static void hook(void){++observed;s2_original_find(addresses[current])();}
int main(void){for(current=0;current<sizeof entries/sizeof *entries;++current){
 installed=0;g_esp=100;called=observed=0;entries[current]();assert(called==1&&!observed&&g_esp==100+pops[current]&&g_eax==current+40);
 installed=hook;g_esp=100;entries[current]();assert(called==2&&observed==1&&g_esp==100+pops[current]&&g_eax==current+40);
 g_esp=100;void_dispatch_find(addresses[current])();assert(called==3&&observed==2&&g_esp==100+pops[current]&&g_eax==current+40);
 }puts("PASS actual native entry veneers: direct+virtual hooks, original fallback and exact guest return frame");return 0;}
'''
    audio_probe.compile_probe('entries-'+edition,prefix+header+definitions+native+after,{},compiler_override=audio_probe.CLANG,extra_flags=['/clang:--target=x86_64-pc-windows-msvc',f'/D{macro}'])
    if edition in ('PS','LS'):
        found=share_lifted.scan_native(root,edition,None);targets=share_lifted.native_targets(root,edition)
        assert set(addresses)<=found and set(addresses)<=targets
        folder=root/'generated'/('petstories' if edition=='PS' else 'lifestories');directory=folder/(('petstories' if edition=='PS' else 'lifestories')+'-x86')
    else:
        import build_android as build
        assert set('sub_%08X'%v for v in addresses)<=set(build.NATIVE_OVERRIDES)
        directory=root/'generated/castaway-x86'
    counts={v:dict(direct_calls=0,definitions=0) for v in addresses}
    for path in directory.glob('*.c'):
        data=path.read_bytes()
        for v in addresses:
            counts[v]['direct_calls']+=data.count(f'RECOMP_CALL(sub_{v:08X})'.encode())
            definition=f'void sub_{v:08X}(void) {{'.encode();counts[v]['definitions']+=data.count(definition)
    assert all(row['definitions']==1 for row in counts.values()),counts
    report.append(dict(edition=edition,originals={hex(v):row for v,row in counts.items()},sharing='native override targets excluded from selected shared classes; shared callers retain native function pointer'))
    print(edition,counts,flush=True)
(root/'build/gen114/parityport/original-entry-coverage.json').write_text(json.dumps(report,indent=2)+'\n')
