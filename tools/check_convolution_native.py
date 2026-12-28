"""Legacy fixed-point row convolution: original x86 and native ARM64/ARMv7."""
from pathlib import Path
import io,json,random,struct,subprocess,sys
import pefile
from elftools.elf.elffile import ELFFile
from unicorn import Uc,UC_ARCH_ARM,UC_ARCH_ARM64,UC_ARCH_X86,UC_MODE_ARM,UC_MODE_32,UC_HOOK_CODE
from unicorn import arm_const as R,arm64_const as A,x86_const as X
ROOT=Path(__file__).resolve().parents[1];OUT=ROOT/'build/test/convolution-native'
OUT.mkdir(parents=True,exist_ok=True)
sys.path.insert(0,str(ROOT/'tools'))
import build_android as B
candidate=Path(sys.argv[1]) if len(sys.argv)>1 else ROOT/'android/host/sims2_pixels.c'
SP,INP,WEIGHTS,DST,STOP=0x2a0000,0x20000,0x40000,0x100000,0x60000000
regs=[getattr(X,'UC_X86_REG_'+r) for r in ('EAX','ECX','EDX','ESP','EBX','ESI','EDI','EBP')]
rng=random.Random(0xA07445B1)
pe=pefile.PE('generated/input/Sims2EP9.exe',fast_load=True);image=pe.get_memory_mapped_image();imagebase=pe.OPTIONAL_HEADER.ImageBase
text=Path('generated/sims2-x86/sims2_A0740000.c').read_text(encoding='utf-8')
a=text.index('void sub_A07445B1(void) {');b=text.index('\n}\n',a)+3
h=text.index('void sub_A0742783(void) {');he=text.index('\n}\n',h)+3
(OUT/'convolve-row-reference.c').write_text('#define RECOMP_GENERATED_CODE\n#include "recomp_types.h"\n'+text[h:he]+'\n'+text[a:b].replace('sub_A07445B1(void)','reference(void)',1),encoding='utf-8')
(OUT/'convolve-row-probe.c').write_text('''#include "host.h"
recomp_machine_t g_m;
uint32_t s2_arm32_image_delta;
uint64_t g_mm[8];
void (*recomp_yield_hook)(void);
unsigned fallbacks;
uint32_t g_icall_trace[ICALL_TRACE_SIZE], g_icall_from[ICALL_TRACE_SIZE], g_icall_trace_idx;
recomp_func_t void_resolve(uint32_t va) { (void)va; __builtin_trap(); }
void void_log(const char *fmt,...) {}
int void_vm_readable(uint32_t p,uint32_t n) { return !n || ((p>=0x10000 && (uint64_t)p+n<=0x300000) || (p==0xA0DF63D8 && n==8)); }
int void_vm_writable(uint32_t p,uint32_t n) { return p>=0x10000 && (uint64_t)p+n<=0x300000; }
void reference(void);
/* The runtime dispatcher pushes RECOMP_RETADDR before lifted code runs; the
 * body's final ret pops it and dispatches anything else. These harnesses
 * call the body directly, so install the dummy on the guest stack here. */
static void run_lifted(void (*body)(void)) {
    uint32_t sp = g_esp;
    uint32_t saved = MEM32(sp);
    MEM32(sp) = RECOMP_RETADDR;
    body();
    MEM32(sp) = saved;
}
void sub_A07445B1_lifted(void) { ++fallbacks; run_lifted(reference); }
'''+f'#include "{candidate.resolve().as_posix()}"\n'+'''
uint32_t check(uint32_t mode) {
    if(mode==2)run_lifted(reference);else if(mode==1)return convolve_row();else sub_A07445B1();
    return recomp_eflags(g_flag_k,g_flag_a,g_flag_b,g_flag_cf,1);
}
''',encoding='utf-8')
x86=Uc(UC_ARCH_X86,UC_MODE_32);x86.mem_map(imagebase,(len(image)+0xffff)&~0xffff);x86.mem_write(imagebase,image)
x86.mem_map(0x10000,0x2f0000);x86.mem_map(STOP,4096)
results={}
for abi in ('arm64','arm32'):
    folder=OUT/('convolve-row-'+abi);folder.mkdir(exist_ok=True);binary=folder/'probe.elf'
    target='aarch64-linux-android30' if abi=='arm64' else 'armv7a-linux-androideabi30'
    flags=['-mno-outline-atomics'] if abi=='arm64' else ['-mthumb','-mfpu=neon','-mfloat-abi=softfp']
    subprocess.run([str(B.CLANG),'--target='+target,'-O2','-fno-builtin',*flags,'-ffunction-sections','-fdata-sections',
        '-fno-stack-protector','-nostdlib','-Iandroid/runtime','-Iandroid/host','-Wl,--gc-sections,-e,check',
        str(OUT/'convolve-row-probe.c'),str(OUT/'convolve-row-reference.c'),'-o',str(binary)],check=True)
    elf=ELFFile(io.BytesIO(binary.read_bytes()));syms={s.name:s['st_value'] for s in elf.get_section_by_name('.symtab').iter_symbols()}
    uc=Uc(UC_ARCH_ARM64 if abi=='arm64' else UC_ARCH_ARM,UC_MODE_ARM)
    base,guest,stack=0x10000000,(0x2000000000 if abi=='arm64' else 0),0x50000000
    uc.mem_map(base,0x200000);uc.mem_map(stack,0x10000);uc.mem_map(STOP,4096);uc.mem_map(guest+0x10000,0x2f0000)
    uc.mem_map(guest+imagebase,(len(image)+0xffff)&~0xffff);uc.mem_write(guest+imagebase,image)
    for seg in elf.iter_segments():
        if seg['p_type']=='PT_LOAD':uc.mem_write(base+seg['p_vaddr'],seg.data())
    rel=elf.get_section_by_name('.rela.dyn' if abi=='arm64' else '.rel.dyn')
    if rel:
        for r in rel.iter_relocations():
            assert r['r_info_type']==(1027 if abi=='arm64' else 23)
            at=base+r['r_offset'];add=r['r_addend'] if abi=='arm64' else int.from_bytes(uc.mem_read(at,4),'little')
            uc.mem_write(at,struct.pack('<Q' if abi=='arm64' else '<I',base+add))
    if abi=='arm64':arg0,spreg,lr,pc=A.UC_ARM64_REG_X0,A.UC_ARM64_REG_SP,A.UC_ARM64_REG_LR,A.UC_ARM64_REG_PC
    else:
        arg0,spreg,lr,pc=R.UC_ARM_REG_R0,R.UC_ARM_REG_SP,R.UC_ARM_REG_LR,R.UC_ARM_REG_PC
        uc.reg_write(R.UC_ARM_REG_C1_C0_2,uc.reg_read(R.UC_ARM_REG_C1_C0_2)|0xf00000);uc.reg_write(R.UC_ARM_REG_FPEXC,0x40000000)
    cases=0;pairs=0;rows=0;operations=[]
    def call(mode):
        uc.reg_write(arg0,mode);uc.reg_write(spreg,stack+0xf000);uc.reg_write(lr,STOP)
        uc.emu_start(base+syms['check'],STOP,count=10000000);assert uc.reg_read(pc)==STOP
        return uc.reg_read(arg0)
    for case in range(600):
        n=rng.choice([2,4,6,8,16,32,64]);count=rng.choice([1,2,7,16,32,64,256])
        width=rng.choice([1,2,4,8,16,64,256,512])
        position=rng.randrange(-128,512)*65536+rng.randrange(65536)
        step=rng.randrange(-4*65536,4*65536) if case%10 else 0x7fffab12
        if case<2:
            n=8;count=256;width=1024 if case==0 else 64;position=0 if case==0 else -32*65536;step=65536
        initial=[rng.getrandbits(32) for _ in range(8)];initial[3]=SP
        mm=[rng.getrandbits(64) for _ in range(8)]
        payload=rng.randbytes(width*4+4);weights=rng.randbytes(16*n*2);temporary=rng.randbytes(n*4+4)
        scratch=rng.randbytes(64)+struct.pack('<10I',STOP,DST,INP,count,width,WEIGHTS,n,position&0xffffffff,step&0xffffffff,0x80000)+rng.randbytes(16)
        output=rng.randbytes(count*4+64)
        for target_uc,offset in ((x86,0),(uc,guest)):
            target_uc.mem_write(INP+offset,payload);target_uc.mem_write(WEIGHTS+offset,weights)
            target_uc.mem_write(0x80000+offset,temporary)
            target_uc.mem_write(DST-32+offset,output);target_uc.mem_write(SP-64+offset,scratch)
        for r,v in zip(regs,initial):x86.reg_write(r,v)
        x86.reg_write(X.UC_X86_REG_EFLAGS,0x202)
        for i,v in enumerate(mm):x86.reg_write(getattr(X,'UC_X86_REG_FP'+str(i)),(v,0xffff))
        x86.emu_start(0xA07445B1,STOP,count=10000000);assert x86.reg_read(X.UC_X86_REG_EIP)==STOP
        machine=bytearray(240);struct.pack_into('<8I',machine,0,*initial)
        uc.mem_write(base+syms['g_m'],bytes(machine));uc.mem_write(base+syms['g_mm'],struct.pack('<8Q',*mm))
        counts={'native':0,'lifted':0}
        def count_native(u,a,s,d):counts['native']+=1
        def count_lifted(u,a,s,d):counts['lifted']+=1
        fpsr_reg=A.UC_ARM64_REG_FPSR if abi=='arm64' else R.UC_ARM_REG_FPSCR
        uc.reg_write(fpsr_reg,0)
        uc.mem_write(base+syms['fallbacks'],bytes(4))
        if case<2:uc.ctl_remove_cache(base,base+0x200000)
        hook=uc.hook_add(UC_HOOK_CODE,count_native) if case<2 else None
        flags=call(0)
        if hook:uc.hook_del(hook)
        native_fpsr=uc.reg_read(fpsr_reg)
        assert int.from_bytes(uc.mem_read(base+syms['fallbacks'],4),'little')==0
        actual_gpr=struct.unpack('<8I',uc.mem_read(base+syms['g_m'],32));expected_gpr=tuple(x86.reg_read(r) for r in regs)
        assert actual_gpr==expected_gpr,(abi,case,n,count,width,'GPR',actual_gpr,expected_gpr)
        assert not (flags^x86.reg_read(X.UC_X86_REG_EFLAGS))&0x8d5,(abi,case,n,'flags')
        for at,size in ((INP,len(payload)),(WEIGHTS,len(weights)),(0x80000,len(temporary)),(DST-32,len(output)),(SP-64,len(scratch))):
            aa=bytes(uc.mem_read(guest+at,size));xx=bytearray(x86.mem_read(at,size))
            if at==SP-64:
                # The existing lift uses RECOMP_RETADDR for direct guest calls.
                assert int.from_bytes(xx[20:24],'little')==0xA074465D
                xx[20:24]=struct.pack('<I',0xdead0000)
            if aa!=xx:
                k=next(i for i in range(size) if aa[i]!=xx[i])
                raise AssertionError((abi,case,n,count,width,'memory',hex(at+k),aa[max(0,k-4):k+8].hex(),xx[max(0,k-4):k+8].hex()))
        actual_mm=struct.unpack('<8Q',uc.mem_read(base+syms['g_mm'],64))
        expected_mm=tuple(x86.reg_read(getattr(X,'UC_X86_REG_FP'+str(i)))[0] for i in range(8))
        assert actual_mm==expected_mm,(abi,case,n,'MMX',actual_mm,expected_mm)
        native_backedges=int.from_bytes(uc.mem_read(base+syms['g_m']+52,4),'little')
        native_regions={at:bytes(uc.mem_read(guest+at,size)) for at,size in
            ((INP,len(payload)),(WEIGHTS,len(weights)),(0x80000,len(temporary)),(DST-32,len(output)),(SP-64,len(scratch)))}
        for at,data in ((INP,payload),(WEIGHTS,weights),(0x80000,temporary),(DST-32,output),(SP-64,scratch)):
            uc.mem_write(guest+at,data)
        uc.mem_write(base+syms['g_m'],bytes(machine));uc.mem_write(base+syms['g_mm'],struct.pack('<8Q',*mm))
        uc.reg_write(fpsr_reg,0)
        if case<2:uc.ctl_remove_cache(base,base+0x200000)
        hook=uc.hook_add(UC_HOOK_CODE,count_lifted) if case<2 else None
        call(2)
        if hook:uc.hook_del(hook)
        assert uc.reg_read(fpsr_reg)==native_fpsr,(abi,case,n,'host FP status',native_fpsr,uc.reg_read(fpsr_reg))
        assert struct.unpack('<8Q',uc.mem_read(base+syms['g_mm'],64))==actual_mm,(abi,case,n,'lifted MMX')
        assert int.from_bytes(uc.mem_read(base+syms['g_m']+52,4),'little')==native_backedges,(abi,case,'backedges')
        assert struct.unpack('<8I',uc.mem_read(base+syms['g_m'],32))==actual_gpr,(abi,case,'lifted GPR')
        assert not (uc.reg_read(arg0)^flags)&0x8d5,(abi,case,'lifted flags')
        for at,data in native_regions.items():assert bytes(uc.mem_read(guest+at,len(data)))==data,(abi,case,'lifted memory',hex(at))
        if case<2:operations.append({'clamped':case==1,'taps':n,'pixels':count,'instructions':counts})
        cases+=1;pairs+=n//2*count;rows+=count
    # Rejected fast paths must leave the complete guest state untouched.
    guard_cases=[(12,0),(12,4097),(16,0),(16,65537),(24,0),(24,1),(24,65),
                 (4,DST+1),(8,INP+1),(20,WEIGHTS+2),(36,0x80001),
                 (4,INP),(36,DST),(20,SP+4),(4,0xffffffff),('sp',SP+1),('yield',65535)]
    for field,value in guard_cases:
        for at,data in ((INP,payload),(WEIGHTS,weights),(0x80000,temporary),(DST-32,output),(SP-64,scratch)):
            uc.mem_write(guest+at,data)
        uc.mem_write(base+syms['g_m'],bytes(machine))
        uc.mem_write(base+syms['g_mm'],struct.pack('<8Q',*mm))
        uc.mem_write(base+syms['recomp_yield_hook'],bytes(8 if abi=='arm64' else 4))
        if field=='sp':uc.mem_write(base+syms['g_m']+12,struct.pack('<I',value))
        elif field=='yield':
            uc.mem_write(base+syms['g_m']+52,struct.pack('<I',value))
            uc.mem_write(base+syms['recomp_yield_hook'],struct.pack('<Q' if abi=='arm64' else '<I',STOP))
        else:uc.mem_write(guest+SP+field,struct.pack('<I',value))
        saved_machine=bytes(uc.mem_read(base+syms['g_m'],240))
        saved_mm=bytes(uc.mem_read(base+syms['g_mm'],64))
        regions={at:bytes(uc.mem_read(guest+at,size)) for at,size in
            ((INP,len(payload)),(WEIGHTS,len(weights)),(0x80000,len(temporary)),(DST-32,len(output)),(SP-64,len(scratch)))}
        assert call(1)==0,(abi,field,value,'guard accepted')
        assert bytes(uc.mem_read(base+syms['g_m'],240))==saved_machine,(abi,field,value,'machine mutation')
        assert bytes(uc.mem_read(base+syms['g_mm'],64))==saved_mm,(abi,field,value,'MMX mutation')
        for at,data in regions.items():assert bytes(uc.mem_read(guest+at,len(data)))==data,(abi,field,value,'guest mutation',hex(at))
    results[abi]={'original_x86_and_lifted_cases':cases,'tap_pairs':pairs,'output_pixels':rows,
        'guard_rejections':len(guard_cases),'operations':operations}
    print(abi,results[abi],flush=True)
(OUT/'convolve-row-proof.json').write_text(json.dumps(results,indent=2)+'\n',encoding='utf-8')
