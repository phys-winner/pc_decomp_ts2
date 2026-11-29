"""Execute the original unary exp dispatch for every x87 status byte.

This checks the finite table bound and static coverage, not exp accuracy.
No device, original game writes or native build cache are involved.
"""
import hashlib,json,struct
from pathlib import Path
import pefile
from unicorn import Uc,UC_ARCH_X86,UC_MODE_32,UC_HOOK_CODE
from unicorn import x86_const as X

ROOT=Path(__file__).resolve().parents[1]

def main():
    spec=json.loads((ROOT/'config/Castaway.json').read_text())
    path=ROOT/spec['file']
    if not path.is_file():print('SKIP optional original/SimsCS.exe absent');return
    raw=path.read_bytes();assert hashlib.sha256(raw).hexdigest()==spec['sha256']
    pe=pefile.PE(data=raw,fast_load=True);base=pe.OPTIONAL_HEADER.ImageBase;image=pe.get_memory_mapped_image()
    code=image[0xD0D320-base:0xD0D387-base]
    assert hashlib.sha256(code).hexdigest()=='69208a7be92dd3f05749fabd3c7c12f0dc0feec1bc6bb4b9b02e8920586ad5bf'
    targets=struct.unpack('<4I',image[0x13FE43A-base:0x13FE44A-base])
    assert targets==(0xD0D121,0xD0D42D,0xD0D432,0xD0D261)
    classes=image[0x13FE46C-base:0x13FE47C-base]
    assert set(classes)=={0,4,8,12}
    graph=json.loads((ROOT/spec['resolver_graph']).read_text())
    native=set(json.loads((ROOT/'generated/castaway-x86/functions.json').read_text()))
    entries=set(graph['entries'])|set(graph.get('device_missing_continuations',[]))|set(graph.get('static_switch_entries',[]))|set(graph.get('static_return_continuations',[]))
    assert set(targets)<=native|entries
    for pc in set(targets)-native:
        encoded=bytes.fromhex(graph['sites'][str(pc)])
        assert image[pc-base:pc-base+len(encoded)]==encoded
    u=Uc(UC_ARCH_X86,UC_MODE_32);u.mem_map(base,(len(image)+4095)&~4095);u.mem_write(base,image)
    u.mem_map(0x10000,0x1000);frame=0x10800;seen=set();calls=0
    def stop(cpu,pc,size,_):
        if pc==0xD0D385:cpu.emu_stop()
    u.hook_add(UC_HOOK_CODE,stop)
    for status in range(256):
        # Dirty upper halves prove MOVSX, rather than an assumed clean EAX,
        # makes the lookup offset independent of the caller's register value.
        for dirty in (0,0xDEADBEEF):
            u.reg_write(X.UC_X86_REG_EAX,dirty);u.reg_write(X.UC_X86_REG_ECX,dirty)
            u.reg_write(X.UC_X86_REG_EBX,0x13FE46C);u.reg_write(X.UC_X86_REG_EDX,0x13FE42A)
            u.reg_write(X.UC_X86_REG_EBP,frame);u.reg_write(X.UC_X86_REG_EFLAGS,0x202)
            u.mem_write(frame-0x9F,bytes([status]));u.emu_start(0xD0D364,0xD0D387,count=32)
            assert u.reg_read(X.UC_X86_REG_EIP)==0xD0D385
            address=u.reg_read(X.UC_X86_REG_EBX)
            assert address in range(0x13FE43A,0x13FE44A,4)
            target=struct.unpack('<I',bytes(u.mem_read(address,4)))[0]
            assert target in targets;seen.add(target);calls+=1
    assert seen==set(targets)
    print(f'PASS exp dispatch: {calls} original x86 status/register cases; all four bounded targets covered by native/CPS entries; exp numerical accuracy not asserted')

if __name__=='__main__':main()
