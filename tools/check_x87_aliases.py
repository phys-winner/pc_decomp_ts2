"""Decode Castaway's x87 register-store aliases without changing data operands."""
from liftlib import BoundedDisassembler
from tools.pe.pe_analyze import Section


def decode(code):
    section = Section('.text', 0, len(code), 0, len(code), 0x60000020)
    decoder = BoundedDisassembler(code, 0x400000, [section])
    decoder._windows = 0
    decoder._start = 0x400000
    return list(decoder.disassemble_at(0x400000, len(code)))


def main():
    for opcode in range(0xD0, 0xE0):
        raw = bytes((0xDF, opcode))
        instructions = decode(b'\x90' + raw + b'\xC3')
        assert [i.mnemonic for i in instructions] == ['nop', 'fstp', 'ret']
        assert instructions[1].op_str == f'st({opcode & 7})'
        assert instructions[1].bytes == raw
        assert instructions[2].address == 0x400003
    instructions = decode(bytes.fromhex('B8 DF DC 00 00 DF DC C3'))
    assert [i.mnemonic for i in instructions] == ['mov', 'fstp', 'ret']
    assert instructions[0].bytes == bytes.fromhex('B8 DF DC 00 00')
    assert instructions[1].address == 0x400005
    assert [i.mnemonic for i in decode(bytes.fromhex('90 DF'))] == ['nop']
    assert decode(bytes.fromhex('DF FF C3')) == []
    print('PASS: 16 x87 aliases, byte preservation, immediates and truncated/invalid instructions')


if __name__ == '__main__':
    main()
