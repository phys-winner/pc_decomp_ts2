"""Legacy D3DX packed-color rows: original x86, native ARM64/ARMv7 and lifted C."""
from pathlib import Path
import io, json, random, struct, subprocess, sys
import pefile
from elftools.elf.elffile import ELFFile
from unicorn import Uc, UC_ARCH_ARM, UC_ARCH_ARM64, UC_ARCH_X86, UC_MODE_ARM, UC_MODE_32, UC_HOOK_CODE
from unicorn import arm_const as R, arm64_const as A, x86_const as X
ROOT=Path(__file__).resolve().parents[1];OUT=ROOT/'build/test/pixels-native'
OUT.mkdir(parents=True,exist_ok=True)
sys.path.insert(0,str(ROOT/'tools'))
import build_android as B
candidate=Path(sys.argv[1]) if len(sys.argv)>1 else ROOT/'android/host/sims2_pixels.c'
SP,OBJ,INP,DST,STOP=0x2A0000,0x11000,0x20000,0x100000,0x60000000
regs=[getattr(X,'UC_X86_REG_'+r) for r in ('EAX','ECX','EDX','ESP','EBX','ESI','EDI','EBP')]
rng=random.Random(0xA003F972)
pe=pefile.PE('generated/input/Sims2EP9.exe',fast_load=True);image=pe.get_memory_mapped_image();imagebase=pe.OPTIONAL_HEADER.ImageBase
text=Path('generated/sims2-x86/sims2_A0038000.c').read_text(encoding='utf-8')
bodies=[]
for n in ('A003F972','A003FA24'):
    begin=text.index('void sub_'+n+'(void) {');end=text.index('\n}\n',begin)+3
    bodies.append(text[begin:end].replace('sub_'+n+'(void)','reference_'+n+'(void)',1))
(OUT/'pixels-reference.c').write_text('#define RECOMP_GENERATED_CODE\n#include "recomp_types.h"\n'
    'void sub_A0038C9E(void),sub_A0038F0B(void);\n'+'\n'.join(bodies),encoding='utf-8')
harness='''#include "host.h"
recomp_machine_t g_m;
uint32_t s2_arm32_image_delta;
x87_window_t g_x87;
int g_fp_bias;
uint16_t g_fpu_sw, g_fpu_tw;
unsigned g_fpu_top_bias;
void (*recomp_yield_hook)(void);
uint32_t g_enter_trace[RECOMP_ENTER_SIZE], g_enter_idx;
uint32_t g_icall_trace[ICALL_TRACE_SIZE], g_icall_from[ICALL_TRACE_SIZE], g_icall_trace_idx;
recomp_func_t void_resolve(uint32_t va) { (void)va; __builtin_trap(); }
unsigned fallbacks;
void void_log(const char *fmt,...) {}
void *memcpy(void *d,const void *s,size_t n) { char *p=d;const char *q=s;for(size_t i=0;i<n;++i)p[i]=q[i];return d; }
void *memmove(void *d,const void *s,size_t n) { char *p=d;const char *q=s;if(p<q)for(size_t i=0;i<n;++i)p[i]=q[i];else while(n){--n;p[n]=q[n];}return d; }
int void_vm_readable(uint32_t p,uint32_t n) { return !n || ((p>=0x10000 && (uint64_t)p+n<=0x300000) || (p==0xA0DB0994 && n==4)); }
int void_vm_writable(uint32_t p,uint32_t n) { return p>=0x10000 && (uint64_t)p+n<=0x300000; }
void sub_A0038C9E(void) { __builtin_trap(); }
void sub_A0038F0B(void) { __builtin_trap(); }
void reference_A003F972(void),reference_A003FA24(void);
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
void sub_A003F972_lifted(void) { ++fallbacks; run_lifted(reference_A003F972); }
void sub_A003FA24_lifted(void) { ++fallbacks; run_lifted(reference_A003FA24); }
'''+f'#include "{candidate.resolve().as_posix()}"\n'+'''
void configure(uint32_t depth) { g_stp=g_stbuf+28;g_fp_bias=depth; }
uint32_t check(uint32_t alpha,uint32_t mode) {
    if(mode==2) { run_lifted(alpha?reference_A003F972:reference_A003FA24); }
    else if(mode==1)return expand_row(alpha);
    else if(alpha)sub_A003F972();else sub_A003FA24();
    return recomp_eflags(g_flag_k,g_flag_a,g_flag_b,g_flag_cf,1);
}
'''
(OUT/'pixels-probe.c').write_text(harness,encoding='utf-8')
x86=Uc(UC_ARCH_X86,UC_MODE_32)
x86.mem_map(imagebase,(len(image)+0xffff)&~0xffff);x86.mem_write(imagebase,image)
x86.mem_map(0x10000,0x2f0000);x86.mem_map(STOP,4096)
results={}
for abi in ('arm64','arm32'):
    folder=OUT/('pixels-'+abi);folder.mkdir(exist_ok=True)
    binary=folder/'probe.elf'
    target='aarch64-linux-android30' if abi=='arm64' else 'armv7a-linux-androideabi30'
    flags=['-mno-outline-atomics'] if abi=='arm64' else ['-mthumb','-mfpu=neon','-mfloat-abi=softfp']
    command=[str(B.CLANG),'--target='+target,'-O2','-ffp-contract=off','-fno-builtin',*flags,
        '-ffunction-sections','-fdata-sections','-fno-stack-protector','-nostdlib','-DRECOMP_TRACE',
        '-Iandroid/runtime','-Iandroid/host','-Wl,--gc-sections,-e,check,-u,configure',
        str(OUT/'pixels-probe.c'),str(OUT/'pixels-reference.c'),'-o',str(binary)]
    subprocess.run(command,check=True)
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
    if abi=='arm64':arg0,arg1,spreg,lr,pc=A.UC_ARM64_REG_X0,A.UC_ARM64_REG_X1,A.UC_ARM64_REG_SP,A.UC_ARM64_REG_LR,A.UC_ARM64_REG_PC
    else:
        arg0,arg1,spreg,lr,pc=R.UC_ARM_REG_R0,R.UC_ARM_REG_R1,R.UC_ARM_REG_SP,R.UC_ARM_REG_LR,R.UC_ARM_REG_PC
        uc.reg_write(R.UC_ARM_REG_C1_C0_2,uc.reg_read(R.UC_ARM_REG_C1_C0_2)|0xf00000);uc.reg_write(R.UC_ARM_REG_FPEXC,0x40000000)
    def call(name,a=0,b=0):
        uc.reg_write(arg0,a);uc.reg_write(arg1,b);uc.reg_write(spreg,stack+0xf000);uc.reg_write(lr,STOP)
        uc.emu_start(base+syms[name],STOP,count=50000000)
        assert uc.reg_read(pc)==STOP,(abi,name,'runaway')
        return uc.reg_read(arg0)
    cases=0;pixels=0;rejections=0;operations=[]
    def compare(alpha,n,*,x=0,y=0,strides=(4,2048),depth=0,cw=0x37f,reject=None,out_offset=0):
        inp,out=INP,DST+out_offset
        if reject=='unaligned_in':inp+=1
        if reject=='unaligned_out':out+=1
        if reject=='alias':out=inp
        if reject=='stack':out=SP-8
        if reject=='self':out=OBJ
        initial=[rng.getrandbits(32),OBJ,rng.getrandbits(32),SP]+[rng.getrandbits(32) for _ in range(4)]
        obj=bytearray(rng.randbytes(128))
        for at,val in ((0x10,0),(0x18,0),(0x20,inp),(0x60,strides[0]),(0x64,strides[1]),(0x68,n)):
            struct.pack_into('<I',obj,at,val)
        if reject=='transform':struct.pack_into('<I',obj,0x18,1)
        if reject=='gamma':struct.pack_into('<I',obj,0x10,1)
        inat=inp+strides[0]*x+strides[1]*y
        payload=rng.randbytes(max(n*4,4));output=rng.randbytes(max(n*16,16)+64)
        scratch=rng.randbytes(32)+struct.pack('<4I',STOP,x,y,out)+rng.randbytes(32)
        for target_uc,offset in ((x86,0),(uc,guest)):
            target_uc.mem_write(out-32+offset,output);target_uc.mem_write(OBJ+offset,bytes(obj))
            target_uc.mem_write(inat+offset,payload);target_uc.mem_write(SP-32+offset,scratch)
        machine=bytearray(240);struct.pack_into('<8I',machine,0,*initial);struct.pack_into('<H',machine,72,cw)
        uc.mem_write(base+syms['g_m'],bytes(machine));uc.mem_write(base+syms['fallbacks'],bytes(4))
        uc.mem_write(base+syms['g_enter_idx'],bytes(4));uc.mem_write(base+syms['g_x87'],bytes(1024))
        uc.mem_write(base+syms['g_fpu_sw'],struct.pack('<H',0))
        uc.mem_write(base+syms['g_fpu_tw'],struct.pack('<H',0xFFFF))
        uc.mem_write(base+syms['g_fpu_top_bias'],struct.pack('<I',depth))
        uc.mem_write(base+syms['recomp_yield_hook'],bytes(8 if abi=='arm64' else 4))
        call('configure',depth)
        if reject=='yield':
            uc.mem_write(base+syms['g_m']+52,struct.pack('<I',65535))
            uc.mem_write(base+syms['recomp_yield_hook'],struct.pack('<Q' if abi=='arm64' else '<I',STOP))
        if reject:
            saved_machine=bytes(uc.mem_read(base+syms['g_m'],240))
            saved_fp=bytes(uc.mem_read(base+syms['g_x87'],1024))
            saved_mem={at:bytes(uc.mem_read(guest+at,size)) for at,size in
                ((OBJ,128),(inat,len(payload)),(out-32,len(output)),(SP-32,len(scratch)))}
            assert call('check',alpha,1)==0,(abi,reject,'accepted')
            assert bytes(uc.mem_read(base+syms['g_m'],240))==saved_machine,(abi,reject,'machine mutation')
            assert bytes(uc.mem_read(base+syms['g_x87'],1024))==saved_fp,(abi,reject,'FPU mutation')
            for at,data in saved_mem.items():assert bytes(uc.mem_read(guest+at,len(data)))==data,(abi,reject,'guest mutation',hex(at))
            return
        for r,val in zip(regs,initial):x86.reg_write(r,val)
        x86.reg_write(X.UC_X86_REG_EFLAGS,0x202);x86.reg_write(X.UC_X86_REG_FPCW,cw)
        x86.reg_write(X.UC_X86_REG_FPSW,0);x86.reg_write(X.UC_X86_REG_FPTAG,0xffff)
        x86.emu_start(0xA003F972 if alpha else 0xA003FA24,STOP,count=50000000)
        measured=n==1024 and cw==0x37f and x==2
        counts={'native':0,'lifted':0}
        def count_native(u,a,s,d):counts['native']+=1
        def count_lifted(u,a,s,d):counts['lifted']+=1
        fpsr_reg=A.UC_ARM64_REG_FPSR if abi=='arm64' else R.UC_ARM_REG_FPSCR
        uc.reg_write(fpsr_reg,0)
        if measured:uc.ctl_remove_cache(base,base+0x200000)
        hook=uc.hook_add(UC_HOOK_CODE,count_native) if measured else None
        actual_flags=call('check',alpha)
        if hook:uc.hook_del(hook)
        native_fpsr=uc.reg_read(fpsr_reg)
        assert int.from_bytes(uc.mem_read(base+syms['fallbacks'],4),'little')==0,(abi,n,'fallback')
        actual=struct.unpack('<8I',uc.mem_read(base+syms['g_m'],32));expected=tuple(x86.reg_read(r) for r in regs)
        assert actual==expected,(abi,alpha,n,'GPR',actual,expected)
        assert not (actual_flags^x86.reg_read(X.UC_X86_REG_EFLAGS))&0x8d5,(abi,alpha,n,'flags')
        for at,size in ((OBJ,128),(inat,len(payload)),(out-32,len(output)),(SP-32,len(scratch))):
            aa=bytes(uc.mem_read(guest+at,size));xx=bytes(x86.mem_read(at,size))
            if aa!=xx:
                offset=next(i for i in range(size) if aa[i]!=xx[i])
                raise AssertionError((abi,alpha,n,'memory',hex(at+offset)))
        assert int.from_bytes(uc.mem_read(base+syms['g_m']+52,4),'little')==n,(abi,'backedges')
        # Compare the complete host x87 window (including dead scratch) with the actual lifted body.
        native_fp=bytes(uc.mem_read(base+syms['g_x87'],1024))
        for at,data in ((OBJ,bytes(obj)),(inat,payload),(out-32,output),(SP-32,scratch)):
            uc.mem_write(guest+at,data)
        uc.mem_write(base+syms['g_m'],bytes(machine));uc.mem_write(base+syms['g_x87'],bytes(1024))
        uc.mem_write(base+syms['g_fpu_sw'],struct.pack('<H',0))
        uc.mem_write(base+syms['g_fpu_tw'],struct.pack('<H',0xFFFF))
        uc.mem_write(base+syms['g_fpu_top_bias'],struct.pack('<I',depth))
        call('configure',depth)
        uc.reg_write(fpsr_reg,0)
        if measured:uc.ctl_remove_cache(base,base+0x200000)
        hook=uc.hook_add(UC_HOOK_CODE,count_lifted) if measured else None
        call('check',alpha,2)
        if hook:uc.hook_del(hook)
        assert uc.reg_read(fpsr_reg)==native_fpsr,(abi,alpha,n,'host FP status')
        lifted_fp=bytes(uc.mem_read(base+syms['g_x87'],1024))
        # The lifted body's fp_pop keeps each popped value in the physical
        # register file (the g_st[8] copy): the pair leftovers at slots 27/26
        # reappear at slots 35/34. The native kernel predates that copy and
        # leaves the zeroed scratch there, so those two slots are compared
        # against the lifted leftovers instead of byte equality.
        for i in range(64):
            at=i*8
            if native_fp[at:at+8]==lifted_fp[at:at+8]:continue
            assert i in (34,35),(abi,alpha,n,'lifted x87 window slot',i)
        for i in (34,35):
            assert struct.unpack_from('<Q',lifted_fp,i*8)[0]==struct.unpack_from('<Q',lifted_fp,(i-8)*8)[0],(abi,alpha,n,'lifted x87 retention',i)
            shadow=struct.unpack_from('<q',lifted_fp,512+i*8)[0]
            assert shadow==0 or struct.unpack_from('<d',lifted_fp,i*8)[0]==float(shadow),(abi,alpha,n,'lifted x87 retention shadow',i,shadow)
        for i in range(64):
            at=512+i*8
            if native_fp[at:at+8]==lifted_fp[at:at+8]:continue
            assert i in (34,35),(abi,alpha,n,'lifted x87 shadow slot',i)
        if measured:operations.append({'alpha':alpha,'pixels':n,'instructions':counts})
    for alpha in (0,1):
        for n in (1,2,3,4,7,16,31,64,127,256,1024,4096):
            for cw in (0x7f,0x27f,0x37f):
                compare(alpha,n,cw=cw,x=2,y=3);cases+=1;pixels+=n
        for i in range(200):
            n=rng.randrange(1,257);compare(alpha,n,depth=i%7);cases+=1;pixels+=n
        for offset in (4,8,12):
            compare(alpha,64,out_offset=offset);cases+=1;pixels+=64
        for reason in ('alias','stack','self','transform','gamma','yield','unaligned_in','unaligned_out'):
            compare(alpha,4,reject=reason);rejections+=1
        compare(alpha,0,reject='zero');rejections+=1
        for cw in (0x77f,0xb7f,0xf7f,0x17f,0x37e):
            compare(alpha,4,cw=cw,reject='CW');rejections+=1
        compare(alpha,4,depth=7,reject='depth');rejections+=1
    results[abi]={'original_x86_and_lifted_cases':cases,'pixels':pixels,'guard_rejections':rejections,'operations':operations}
    print(abi,json.dumps(results[abi]),flush=True)
(OUT/'pixels-proof.json').write_text(json.dumps(results,indent=2)+'\n',encoding='utf-8')
