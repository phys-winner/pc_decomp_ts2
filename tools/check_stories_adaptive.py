"""Adaptive interface of Pet Stories / Life Stories: every guest address in stories_features.c is proved from the original files.

Each entry must be the ONLY masked machine-code match of the Castaway function it was ported from (only operands that
hold image addresses or branch targets are masked). The root SetArea slot, the Hand tool's input slot and the material
listener's vtable are read from the original images. A direct branch to a hooked entry fails the check, because the
runtime hook covers indirect calls only.
"""
import re, struct
from pathlib import Path
import capstone

ROOT = Path(__file__).resolve().parent.parent
CS = dict(mouse=0x708CC1, game=0x592668, tool=0x5DC506, town=0x5D1482, scene=0x593C11, area0=0x6CA9FB, area1=0x6D53FE,
          init=0xF3F740)
LISTENER = 0xF402B0   # called by the message handler (event), which itself has look-alikes
KEYS = ('mouse', 'game', 'tool', 'town', 'scene', 'area0', 'area1', 'event', 'base', 'init', 'table', 'slot',
        'vertices', 'indices', 'lot', 'record')
VT = {'PS': (0x1153788, 0x1155548), 'LS': (0x10A3240, 0x10A5048)}   # root_vt / concrete_root_vt of controls_binding.c
md = capstone.Cs(capstone.CS_ARCH_X86, capstone.CS_MODE_32); md.detail = True


class Image:
    def __init__(self, name):
        self.b = b = (ROOT / f'original/Sims{name}.exe').read_bytes()
        pe = struct.unpack_from('<I', b, 0x3C)[0]; n = struct.unpack_from('<H', b, pe + 6)[0]
        s = pe + 24 + struct.unpack_from('<H', b, pe + 20)[0]
        self.sec = [struct.unpack_from('<IIII', b, s + 40 * i + 8) for i in range(n)]
    def va(self, off): return next((0x400000 + v + off - ro for _, v, rs, ro in self.sec if ro <= off < ro + rs), 0)
    def off(self, a): return next(ro + a - 0x400000 - v for _, v, rs, ro in self.sec if v <= a - 0x400000 < v + rs)
    def dw(self, a): return struct.unpack_from('<I', self.b, self.off(a))[0]


def pattern(img, a, most):
    out, far, o = b'', a, img.off(a)
    for i in md.disasm(img.b[o:o + most], a):
        raw = bytes(i.bytes); mask = set()
        for f, size in ((i.disp_offset, i.disp_size), (i.imm_offset, i.imm_size)):
            if f and size == 4:
                value = struct.unpack_from('<I', raw, f)[0]
                if i.mnemonic == 'call' or i.mnemonic[0] == 'j' or 0x401000 <= value < 0x1800000: mask |= set(range(f, f + 4))
        if i.mnemonic[0] == 'j' and i.operands[0].type == capstone.x86.X86_OP_IMM and a <= i.operands[0].imm < a + 0x3000:
            far = max(far, i.operands[0].imm)
        out += b''.join(b'.' if k in mask else re.escape(bytes([c])) for k, c in enumerate(raw))
        if i.mnemonic.startswith('ret') and i.address + i.size > far: break
    return re.compile(out, re.S)


text = (ROOT / 'android/host/stories_features.c').read_text(encoding='utf-8')
rows = re.search(r'adaptive_editions\[\]=\{(.*?)\n\};', text, re.S).group(1).strip().splitlines()
cs = Image('CS')
PS_LOT = dict(vertices=0x645FE0, indices=0x646200, lot=0xE35490, record=0xE34A10)   # read in the PS database; LS must match
SURVIVES, LOT_SLOT = 0x20, 0xC   # resource vtable: survives Reset; lot object vtable: message handler
for name, row in zip(('PS', 'LS'), rows):
    site = dict(zip(KEYS, (int(v.rstrip('u'), 16) for v in re.findall(r'0x[0-9A-F]+u?', row))))
    img = Image(name); assert len(site) == len(KEYS), row
    for key, address in CS.items():
        for most in (0x3000, 0x80):   # LS shortens some window vtables: then the first 128 bytes decide
            hits = [img.va(m.start()) for m in pattern(cs, address, most).finditer(img.b)]
            if hits: break
        assert hits == [site[key]], (name, key, [hex(h) for h in hits], hex(site[key]))
    assert {img.dw(vt + site['slot']) for vt in VT[name]} == {site['area0'], site['area1']}, name
    assert img.dw(site['table'] + 0xC) == site['event'], name
    # The handler is a short generic body: its vtable slot, its message id and both call targets identify it.
    listener = [img.va(m.start()) for m in pattern(cs, LISTENER, 0x3000).finditer(img.b)]
    o = img.off(site['event']); call = lambda k: (site['event'] + k + 5 + struct.unpack_from('<i', img.b, o + k + 1)[0]) & 0xFFFFFFFF
    assert [call(0x2B)] == listener and call(0x1B) == site['base'] and img.b[o + 0x20:o + 0x26] == bytes.fromhex('81ffbccb7cca'), name
    assert pattern(cs, 0xF40C10, 0x3000).match(img.b, o), name
    binding = (ROOT / 'android/host/controls_binding.c').read_text(encoding='utf-8')
    hand = int(re.search(name.lower() + r'_tools=\{(?:0x[0-9A-F]+,){3}0x([0-9A-F]+)', binding).group(1), 16)
    assert img.dw(hand + 0x20) == site['tool'], (name, 'Hand tool input slot', hex(img.dw(hand + 0x20)))
    code = img.b[img.sec[0][3]:img.sec[0][3] + img.sec[0][2]]
    hooked = {site[k] for k in ('mouse', 'game', 'tool', 'scene', 'event', 'vertices', 'indices', 'lot')}
    base = 0x400000 + img.sec[0][1]
    direct = [hex(base + m.start()) for m in re.finditer(b'[\xe8\xe9]', code[:-5])
              if (base + m.start() + 5 + struct.unpack_from('<i', code, m.start() + 1)[0]) & 0xFFFFFFFF in hooked]
    assert not direct, (name, direct)
    for key, address in PS_LOT.items():
        hits = [img.va(m.start()) for m in pattern(Image('PS'), address, 0x3000).finditer(img.b)]
        assert hits == [site[key]], (name, key, [hex(h) for h in hits], hex(site[key]))
    refs = lambda a: [img.va(m.start()) for m in re.finditer(re.escape(struct.pack('<I', a)), img.b)]
    for key in ('vertices', 'indices'):   # +18 "has a D3D object" tests +14, the field that the hook reads
        vts = [r - SURVIVES for r in refs(site[key])]; assert len(vts) == 4, (name, key)
        assert {img.b[img.off(img.dw(v + 0x18)):][:11] for v in vts} == {bytes.fromhex('8b511433c085d20f95c0c3')}, (name, key)
    # Every lot object's handler ends in the same listener, whose rebuild calls the recorder that the hook calls.
    lots = refs(site['lot']); assert len(lots) == {'PS': 15, 'LS': 13}[name] and all(img.va(img.off(r)) == r for r in lots), (name, len(lots))
    o = img.off(site['lot']); at = img.b.index(b'\xe8', o + 0x20, o + 0x40)
    body = site['lot'] + at - o + 5 + struct.unpack_from('<i', img.b, at + 1)[0]; o = img.off(body)
    assert body + 0xAD + 5 + struct.unpack_from('<i', img.b, o + 0xAE)[0] == site['record'], (name, hex(body))
    print(f'{name}: {len(CS)} unique entries, SetArea slot {site["slot"]:#x}, listener table {site["table"]:#x}, '
          f'Hand {hand:#x}+0x20 -> tool input, no direct branch to a hook')
print('Stories adaptive interface addresses: PASS')
