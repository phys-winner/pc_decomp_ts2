"""Regression: the backward-copy CRT table uses ECX=-7..0, not only slot0.

Checks the actual decoder/output and original x86 execution; no phone or native
object cache is touched. Castaway remains an optional source input.
"""
import hashlib,json,re,struct
from pathlib import Path
import pefile
from unicorn import Uc,UC_ARCH_X86,UC_MODE_32,UC_HOOK_CODE
from unicorn import x86_const as X
import lift_sims2 as lift
from liftlib import CheckedLifter,analyze_pe,build_iat_map,lift_body

ROOT=Path(__file__).resolve().parents[1]
TARGETS=[0x00CFF3CC,0x00CFF3D4,0x00CFF3DC,0x00CFF3E4,0x00CFF3EC,0x00CFF3F4,0x00CFF3FC,0x00CFF40F]

def main():
 mod=lift.module_spec('SimsCS');path=ROOT/mod['file']
 if not path.is_file():print('SKIP: optional original/SimsCS.exe absent');return
 raw=path.read_bytes();assert hashlib.sha256(raw).hexdigest()==mod['sha256']
 info=analyze_pe(str(path));imports=build_iat_map(info);tables=lift.load_tables(mod)
 old_tables=({},tables[1],tables[2],tables[3])
 old=lift.make_decoder(raw,info,old_tables,computed_ret=True)
 new=lift.make_decoder(raw,info,tables,computed_ret=True)
 jump=next(new.md.disasm(new.read_bytes(0x00CFF2F6,7),0x00CFF2F6,count=1))
 assert jump.mnemonic=='jmp' and jump.bytes==bytes.fromhex('ff248dc8f3cf00')
 assert old.jump_table_targets(jump)==[TARGETS[-1]], 'expected actual one-slot IDA metadata'
 assert new.jump_table_targets(jump)==TARGETS
 try:new.jump_table_targets(jump,limit=7)
 except ValueError:pass
 else:raise AssertionError('declared scan limit ignored')
 f=new.disassemble_function(0x00CFF130,imports)
 entries=json.loads((ROOT/'generated/castaway-x86/functions.json').read_bytes())
 lifter=CheckedLifter(iat_map=imports,lifted=set(entries),precise_sbb=True,precise_carry=True,computed_ret=True)
 body,_=lift_body(lifter,new,imports,f,'sub_00CFF130')
 generated=(ROOT/'generated/castaway-x86/castaway_00CF8000.c').read_text()
 actual=re.search(r'\nvoid sub_00CFF130\(void\) \{.*?\n\}',generated,re.S).group()
 assert 'void_lift_trap(' not in body
 for target in TARGETS:
  assert f'case 0x{target:08X}u: goto L_{target:08X};' in body
  assert f'case 0x{target:08X}u: goto L_{target:08X};' in actual
 assert 'MEM32(ecx * 4 + 0xCFF3C8)' in body and 'default: RECOMP_ITAIL(_itail_tgt)' in body
 pe=pefile.PE(data=raw,fast_load=True);base=pe.OPTIONAL_HEADER.ImageBase;image=pe.get_memory_mapped_image()
 assert struct.unpack('<8I',image[0xCFF3AC-base:0xCFF3CC-base])==tuple(TARGETS)
 u=Uc(UC_ARCH_X86,UC_MODE_32);u.mem_map(base,(len(image)+4095)&~4095);u.mem_write(base,image)
 u.mem_map(0x10000,0x10000);u.mem_map(0x80000,0x10000);u.mem_map(0x10000000,4096)
 visited=set();indices=set()
 def code(cpu,pc,size,_):
  if pc==0xCFF2F6:
   index=cpu.reg_read(X.UC_X86_REG_ECX);signed=index if index<0x80000000 else index-0x100000000
   assert -7<=signed<=0;indices.add(signed)
  if pc in TARGETS:visited.add(pc)
 u.hook_add(UC_HOOK_CODE,code)
 cases=0
 for count in range(0,96):
  for offset in (-40,-8,-4,-3,-1,0,1,2,3,4,8,40,256):
   for alignment in range(4):
    data=bytes((k*71+13)&255 for k in range(2048));expected=bytearray(data)
    src=512+alignment;dest=src+offset;expected[dest:dest+count]=data[src:src+count]
    u.mem_write(0x10000,data);sp=0x88000
    u.mem_write(sp,struct.pack('<4I',0x10000000,0x10000+dest,0x10000+src,count))
    u.reg_write(X.UC_X86_REG_ESP,sp);u.reg_write(X.UC_X86_REG_EFLAGS,0x202)
    u.emu_start(0xCFF130,0x10000000,count=10000)
    assert u.reg_read(X.UC_X86_REG_EIP)==0x10000000
    assert u.reg_read(X.UC_X86_REG_ESP)==sp+4 and u.reg_read(X.UC_X86_REG_EAX)==0x10000+dest
    assert not u.reg_read(X.UC_X86_REG_EFLAGS)&0x400
    assert bytes(u.mem_read(0x10000,len(data)))==expected
    cases+=1
 assert visited==set(TARGETS) and indices==set(range(-7,1)),(visited,indices)
 print(f'PASS: explicit negative table overrides partial IDA metadata; all8 native cases with live MEM lookup/default; {cases} original x86 memmove cases reach all8 slots and match overlap/alignment/return/DF semantics')

if __name__=='__main__':main()
