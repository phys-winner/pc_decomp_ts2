"""Original x86 vs generated ARM64 CALL-return transformations; no device.

Run through the project's shared build lock: this compiles small fixtures.
"""
import json
from pathlib import Path
import struct
import subprocess
import tempfile

from unicorn import Uc, UC_ARCH_X86, UC_MODE_32
from unicorn import x86_const as X
import check_computed_ret as fixture
import liftlib as lib


def main():
    root = lib.ROOT / 'build/control-flow-call-frames'
    root.mkdir(exist_ok=True)
    out = Path(tempfile.mkdtemp(prefix='run-', dir=root))
    assert out.resolve().is_relative_to(root.resolve())
    entry, target, continuation = fixture.ENTRY, fixture.TARGET, fixture.CONT
    call = entry+2
    caller_return = call+5
    initial = bytes.fromhex('39c8')+b'\xe8'+struct.pack('<i', target-caller_return)
    forms = {
        'arithmetic': bytes.fromhex('810424')+struct.pack('<I', continuation-caller_return)+b'\xc3',
        'replacement': bytes.fromhex('c70424')+struct.pack('<I', continuation)+b'\xc3',
        'forwarded-arithmetic': (b'\x68'+struct.pack('<I',target+0x20)+b'\xc3').ljust(0x20,b'\xcc')+
                                bytes.fromhex('810424')+struct.pack('<I', continuation-caller_return)+b'\xc3',
    }
    regs = (X.UC_X86_REG_EAX,X.UC_X86_REG_ECX,X.UC_X86_REG_EDX,X.UC_X86_REG_ESP,
            X.UC_X86_REG_EBX,X.UC_X86_REG_ESI,X.UC_X86_REG_EDI,X.UC_X86_REG_EBP)
    cases = 0
    for form, helper in forms.items():
        directory = out/form
        directory.mkdir()
        code = initial.ljust(target-entry,b'\xcc')+helper
        code = code.ljust(continuation-entry,b'\xcc')+bytes.fromhex('40c3')
        addresses={entry,target,continuation}
        if form=='forwarded-arithmetic':addresses.add(target+0x20)
        source, dispatch = fixture.emit_fixture(directory, code, {}, fixture.CASTAWAY,
                                                addresses, boundaries=[(target,continuation)],
                                                initial_targets={target,continuation})
        for local in (False,True):
            generated = directory/('local.c' if local else 'global.c')
            text = source.read_bytes()
            generated.write_bytes(b'#define RECOMP_LOCAL_REGS\n'+fixture.build.localize_registers(text) if local else text)
            binary = generated.with_suffix('.elf')
            subprocess.run([str(fixture.build.CLANG),*fixture.build.COMMON,'-O2','-fno-builtin',
                            '-fno-stack-protector','-nostdlib','-Iandroid/runtime',
                            '-Wl,--gc-sections,-e,run_fixture,--pack-dyn-relocs=none',
                            str(lib.ROOT/'tools/fixtures/computed_ret.c'),str(generated),str(dispatch),
                            '-o',str(binary)],cwd=lib.ROOT,check=True)
            run_arm = fixture.emulate_arm(binary,False)
            for a,c in ((0,1),(7,7),(0xffffffff,0),(0x7fffffff,0xffffffff)):
                u = Uc(UC_ARCH_X86,UC_MODE_32)
                for address in (entry,fixture.STACK,fixture.STOP):u.mem_map(address,0x1000)
                u.mem_write(entry,code)
                memory = bytearray(b'\xa5'*0x1000)
                struct.pack_into('<I',memory,fixture.SP-fixture.STACK,fixture.STOP)
                u.mem_write(fixture.STACK,bytes(memory))
                bp=0x12345678
                for register,value in zip(regs,(a,c,0xcafeffff,fixture.SP,0xcafeffff,0xcafeffff,0xcafeffff,bp)):
                    u.reg_write(register,value)
                u.reg_write(X.UC_X86_REG_EFLAGS,0x202)
                u.emu_start(entry,fixture.STOP,count=100)
                actual, flags, actual_memory = run_arm(a,c,bp,bytes(memory),0)
                expected = tuple(u.reg_read(register) for register in regs)
                assert actual==expected,(form,local,a,c,actual,expected)
                assert flags==u.reg_read(X.UC_X86_REG_EFLAGS),(form,local,flags,u.reg_read(X.UC_X86_REG_EFLAGS))
                assert actual_memory==bytes(u.mem_read(fixture.STACK,0x1000)),(form,local,'stack differs')
                cases += 1
    result=dict(result='PASS',cases=cases,forms=list(forms),abis=['arm64-v8a'],register_modes=['global','localized'])
    (root/'result.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
    print('PASS',cases,'x86/ARM64 differential CALL-return cases (arithmetic/replacement, global/localized)')


if __name__=='__main__':main()
