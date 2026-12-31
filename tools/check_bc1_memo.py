"""Check nonadjacent BC1 reuse, hash collisions and the full exact cache key.

Runs the unchanged BC1 native/lifted oracle first, then compares cache hits
with the actual uncached native encoder, including host FP control/status.
No device or production build is needed.
"""
from pathlib import Path
import json, random, runpy, struct, sys

ROOT=Path(__file__).resolve().parents[1]
sys.argv=[str(ROOT/'tools/check_bc1_native.py'),'1000']
m=runpy.run_path(sys.argv[0])
arm,base,symbols,elf=m['arm'],m['base'],m['symbols'],m['elf']
A,run=m['A'],m['run']
sizes={s.name:s['st_size'] for s in elf.get_section_by_name('.symtab').iter_symbols()}
regs=[0x12345678+i for i in range(6)]
fill=bytes(0x800)
lum=bytes(arm.mem_read(m['guest']+0xA10583C0,12))
inv=bytes(arm.mem_read(m['guest']+0xA10583D0,12))
rng=random.Random(0xBC116C)

def count(name):return struct.unpack('<Q',arm.mem_read(base+symbols[name],8))[0]
def invalidate():
    for name in ('bc1_last','bc1_memo'):
        arm.mem_write(base+symbols[name],bytes(sizes[name]))
def call(px,key=0,dither=0,control=0,status=0):
    arm.reg_write(A.UC_ARM64_REG_FPCR,control)
    arm.reg_write(A.UC_ARM64_REG_FPSR,status)
    out=run(0,px,key,dither,regs,0x27F,fill)
    out['host_fpcr']=arm.reg_read(A.UC_ARM64_REG_FPCR)
    out['host_fpsr']=arm.reg_read(A.UC_ARM64_REG_FPSR)
    out['ecx_edx']=bytes(arm.mem_read(base+symbols['g_m']+4,8))
    out['flags']=bytes(arm.mem_read(base+symbols['returned_flags'],4))
    return out
def slot(px):
    h=[0xCBF29CE484222325,0x84222325CBF29CE4,0x9E3779B97F4A7C15,0xD6E8FEB86659FD93]
    for i,word in enumerate(struct.unpack('<32Q',px)):
        h[i&3]=((h[i&3]^word)*0x100000001B3)&((1<<64)-1)
    value=h[0]^h[1]^h[2]^h[3]
    for shift in (32,16,8):value^=value>>shift
    return value&255

accepted=0
for n in range(200):
    # Quantized and nonquantized finite blocks, transparent and opaque.
    px=struct.pack('<64f',*[rng.random() for _ in range(64)])
    other=struct.pack('<4f',.125,.25,.5,1)*16
    if slot(px)==slot(other):other=struct.pack('<4f',.25,.5,.75,1)*16
    assert slot(px)!=slot(other)
    key,dither=n%2,(n//2)%2
    control=(n%4)<<22
    status=(0,1,16,0x9F)[n%4]
    invalidate();cold=call(px,key,dither,control,status)
    if cold['fallbacks']:continue
    call(other,key,dither,control,status)
    hits=count('bc1_memo_hits')
    warm=call(px,key,dither,control,status)
    assert count('bc1_memo_hits')==hits+1,('expected nonadjacent hit',n)
    assert warm==cold,('different cached result/state/host FP status',n)
    accepted+=1

# Same slot with unequal bytes must miss, including the less significant bits.
seen={};collision=None
for n in range(300):
    px=struct.pack('<4f',n/511,.3,.7,1)*16
    at=slot(px)
    if at in seen:collision=(seen[at],px);break
    seen[at]=px
assert collision
first,second=collision
invalidate();a=call(first);b=call(second)
hits=count('bc1_memo_hits');again=call(first)
assert count('bc1_memo_hits')==hits and again==a,'Hash collision reused a different block'

# Deliberately keep pixels identical and mutate every other key component.
px=struct.pack('<4f',.2,.4,.6,1)*16
variants=[(0,0,0,0),(1,0,0,0),(0,1,0,0),(0,0,1<<22,0),(0,0,0,1)]
for key,dither,control,status in variants:
    invalidate();reference=call(px,key,dither,control,status)
    # Force the last-block shortcut to miss while retaining the second-level table.
    arm.mem_write(base+symbols['bc1_last'],bytes(sizes['bc1_last']))
    hits=count('bc1_memo_hits')
    changed=call(px,key^2,dither,control,status)
    assert count('bc1_memo_hits')==hits,'color-key mutation did not miss'
    invalidate();assert changed==call(px,key^2,dither,control,status)
    for changed_args in ((key,dither^1,control,status),
                         (key,dither,control^(1<<22),status),
                         (key,dither,control,status^1)):
        invalidate();call(px,key,dither,control,status)
        arm.mem_write(base+symbols['bc1_last'],bytes(sizes['bc1_last']))
        hits=count('bc1_memo_hits');changed=call(px,*changed_args)
        assert count('bc1_memo_hits')==hits,('settings/FP key mutation did not miss',changed_args)
        invalidate();assert changed==call(px,*changed_args)
    for address,original in ((0xA10583C0,lum),(0xA10583D0,inv)):
        invalidate();call(px,key,dither,control,status)
        arm.mem_write(base+symbols['bc1_last'],bytes(sizes['bc1_last']))
        bits=struct.unpack_from('<I',original)[0]
        arm.mem_write(m['guest']+address,struct.pack('<I',bits+1))
        hits=count('bc1_memo_hits');changed=call(px,key,dither,control,status)
        assert count('bc1_memo_hits')==hits,'luminance mutation did not miss'
        invalidate();assert changed==call(px,key,dither,control,status)
        arm.mem_write(m['guest']+address,original)

proof={'nonadjacent_exact_hits':accepted,'deliberate_hash_collision':True,
       'cache_key_bytes_luminance_flags_fpcr_fpsr':True,'native_and_cached_host_fp_status_match':True,
       'official_oracle_blocks':1000,'note':'The existing adjacent-block shortcut is unchanged.'}
from unicorn import Uc,UC_ARCH_ARM,UC_ARCH_ARM64,UC_MODE_ARM,arm_const as R
from elftools.elf.elffile import ELFFile
import io,subprocess
folder=ROOT/'build/relay-gen35/W16c-portrait/bc1-memo-status'
folder.mkdir(parents=True,exist_ok=True)
probe=folder/'probe.c'
probe.write_text('''#include "host.h"
#include <stdint.h>
#include <string.h>
void *memcpy(void *d,const void *s,size_t n) { unsigned char *p=d;const unsigned char *q=s;for(size_t i=0;i<n;++i)p[i]=q[i];return d; }
int memcmp(const void *a,const void *b,size_t n) { const unsigned char *p=a,*q=b;for(size_t i=0;i<n;++i)if(p[i]!=q[i])return p[i]-q[i];return 0; }
'''+f'#include "{ROOT.as_posix()}/android/host/sims2_bc1_cache.h"\n'+'''
uint32_t pixels[64],light[6],block[2],copied[2];
uint64_t status_out;
uint32_t check(uint32_t mode) {
    bc1_memo_entry *entry=bc1_memo_slot((const float (*)[4])pixels);
    if(!mode) {
        bc1_memo_store(entry,(const float (*)[4])pixels,(float *)light,(uint8_t *)block,
                       2,3,void_host_fpcr(),bc1_memo_status(),status_out);
        return 0;
    }
    int same=bc1_memo_equal(entry,(const float (*)[4])pixels,(float *)light,
                             2,3,void_host_fpcr(),bc1_memo_status());
    if(same) { memcpy(copied,entry->block,8);bc1_memo_status_set(entry->status_out); }
    return same;
}
''',encoding='utf-8')
status_cases={}
for abi in ('arm64','arm32'):
    binary=folder/(abi+'.elf')
    target='aarch64-linux-android30' if abi=='arm64' else 'armv7a-linux-androideabi30'
    flags=[] if abi=='arm64' else ['-mthumb','-mfpu=neon','-mfloat-abi=softfp']
    subprocess.run([str(m['B'].CLANG),'--target='+target,'-O2','-fno-builtin',*flags,
                    '-ffunction-sections','-fdata-sections','-fno-stack-protector','-nostdlib',
                    '-Iandroid/runtime','-Iandroid/host','-Wl,--gc-sections,-e,check',
                    str(probe),'-o',str(binary)],cwd=ROOT,check=True)
    image=ELFFile(io.BytesIO(binary.read_bytes()))
    syms={s.name:s['st_value'] for s in image.get_section_by_name('.symtab').iter_symbols()}
    uc=Uc(UC_ARCH_ARM64 if abi=='arm64' else UC_ARCH_ARM,UC_MODE_ARM)
    at,stack,stop=0x10000000,0x50000000,0x60000000
    uc.mem_map(at,0x200000);uc.mem_map(stack,0x10000);uc.mem_map(stop,4096)
    for seg in image.iter_segments():
        if seg['p_type']=='PT_LOAD':uc.mem_write(at+seg['p_vaddr'],seg.data())
    reloc=image.get_section_by_name('.rela.dyn' if abi=='arm64' else '.rel.dyn')
    if reloc:
        for r in reloc.iter_relocations():
            assert r['r_info_type']==(1027 if abi=='arm64' else 23)
            place=at+r['r_offset'];add=r['r_addend'] if abi=='arm64' else int.from_bytes(uc.mem_read(place,4),'little')
            uc.mem_write(place,struct.pack('<Q' if abi=='arm64' else '<I',at+add))
    if abi=='arm64':
        arg,sp,lr,pc,status_reg=A.UC_ARM64_REG_X0,A.UC_ARM64_REG_SP,A.UC_ARM64_REG_LR,A.UC_ARM64_REG_PC,A.UC_ARM64_REG_FPSR
    else:
        arg,sp,lr,pc,status_reg=R.UC_ARM_REG_R0,R.UC_ARM_REG_SP,R.UC_ARM_REG_LR,R.UC_ARM_REG_PC,R.UC_ARM_REG_FPSCR
        uc.reg_write(R.UC_ARM_REG_C1_C0_2,uc.reg_read(R.UC_ARM_REG_C1_C0_2)|0xf00000)
        uc.reg_write(R.UC_ARM_REG_FPEXC,0x40000000)
    def invoke(mode):
        uc.reg_write(arg,mode);uc.reg_write(sp,stack+0xf000);uc.reg_write(lr,stop)
        uc.emu_start(at+syms['check'],stop,count=500000)
        assert uc.reg_read(pc)==stop,(abi,'runaway')
        return uc.reg_read(arg)
    for n in range(100):
        raw=rng.randbytes(256);light=rng.randbytes(24);encoded=rng.randbytes(8)
        control=(n%4)<<22
        incoming=(n&31)|((n&1)<<27)
        outgoing=((n+1)&31)|(((n+1)&1)<<27)
        if abi=='arm32':
            incoming|=control|((n&15)<<28)
            outgoing|=control|(((n+1)&15)<<28)
        else:uc.reg_write(A.UC_ARM64_REG_FPCR,control)
        uc.reg_write(status_reg,incoming)
        incoming=uc.reg_read(status_reg)
        uc.reg_write(status_reg,outgoing);outgoing=uc.reg_read(status_reg)
        uc.reg_write(status_reg,incoming)
        for name,value in (('pixels',raw),('light',light),('block',encoded),('status_out',struct.pack('<Q',outgoing))):
            uc.mem_write(at+syms[name],value)
        invoke(0);assert uc.reg_read(status_reg)==incoming
        assert invoke(1)==1 and uc.reg_read(status_reg)==outgoing,(abi,n,'status replay')
        assert bytes(uc.mem_read(at+syms['copied'],8))==encoded
        uc.reg_write(status_reg,incoming^1)
        assert invoke(1)==0,(abi,n,'changed status reused a block')
    status_cases[abi]=100
proof['exact_fp_status_replay_and_rejection_cases']=status_cases
out=ROOT/'build/relay-gen35/W16c-portrait/bc1-memo-proof.json'
out.write_text(json.dumps(proof,indent=2)+'\n',encoding='utf-8')
print('PASS',json.dumps(proof))
