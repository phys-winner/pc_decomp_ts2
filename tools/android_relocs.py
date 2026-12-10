"""Dynamic relocations from a plain .rela.dyn/.rel.dyn or Android APS2 packing.

lld --pack-dyn-relocs=android stores SHT_ANDROID_RELA / SHT_ANDROID_REL
(often still named .rela.dyn / .rel.dyn). pyelftools does not iterate those.
The byte format matches llvm::object::ELFFile::android_relas.
"""
_GROUPED_BY_INFO = 1
_GROUPED_BY_OFFSET_DELTA = 2
_GROUPED_BY_ADDEND = 4
_HAS_ADDEND = 8


def _sleb128(data, index):
    result = 0
    shift = 0
    while True:
        if index >= len(data):
            raise ValueError('truncated APS2 SLEB128')
        byte = data[index]
        index += 1
        result |= (byte & 0x7f) << shift
        shift += 7
        if byte & 0x80 == 0:
            break
        if shift > 63:
            raise ValueError('APS2 SLEB128 too long')
    if shift < 64 and (byte & 0x40):
        result |= -1 << shift
    return result, index


class Relocation:
    """Item access matches elftools Relocation (r['r_offset'] and so on)."""

    __slots__ = ('r_offset', 'r_info', 'r_addend', 'r_info_type', 'r_info_sym')

    def __init__(self, r_offset, r_info, r_addend, r_info_type, r_info_sym):
        self.r_offset = r_offset
        self.r_info = r_info
        self.r_addend = r_addend
        self.r_info_type = r_info_type
        self.r_info_sym = r_info_sym

    def __getitem__(self, key):
        return getattr(self, key)


def decode_aps2(data, elfclass):
    """Yield relocation entries. r_info_type/r_info_sym match pyelftools."""
    if data[:4] != b'APS2':
        raise ValueError('APS2 magic missing')
    index = 4
    count, index = _sleb128(data, index)
    offset, index = _sleb128(data, index)
    addend = 0
    if count < 0:
        raise ValueError('negative APS2 relocation count')
    type_mask = 0xffffffff if elfclass == 64 else 0xff
    sym_shift = 32 if elfclass == 64 else 8
    produced = 0
    while produced < count:
        group_size, index = _sleb128(data, index)
        flags, index = _sleb128(data, index)
        if group_size < 0 or produced + group_size > count:
            raise ValueError('APS2 group larger than the remaining count')
        grouped_info = bool(flags & _GROUPED_BY_INFO)
        grouped_delta = bool(flags & _GROUPED_BY_OFFSET_DELTA)
        grouped_addend = bool(flags & _GROUPED_BY_ADDEND)
        has_addend = bool(flags & _HAS_ADDEND)
        group_delta = 0
        group_info = 0
        if grouped_delta:
            group_delta, index = _sleb128(data, index)
        if grouped_info:
            group_info, index = _sleb128(data, index)
        if grouped_addend and has_addend:
            delta, index = _sleb128(data, index)
            addend += delta
        if not has_addend:
            addend = 0
        for _ in range(group_size):
            if grouped_delta:
                offset += group_delta
            else:
                delta, index = _sleb128(data, index)
                offset += delta
            info = group_info
            if not grouped_info:
                info, index = _sleb128(data, index)
            if has_addend and not grouped_addend:
                delta, index = _sleb128(data, index)
                addend += delta
            info_u = info & ((1 << 64) - 1)
            yield Relocation(
                offset & ((1 << 64) - 1), info_u, addend,
                info_u & type_mask, info_u >> sym_shift)
            produced += 1


def _packed_section(elf):
    for section in elf.iter_sections():
        try:
            data = section.data()
        except Exception:
            continue
        if data[:4] == b'APS2':
            return section
    return None


def iter_dyn_relocations(elf):
    """Plain .rela.dyn/.rel.dyn entries, or the Android packed section."""
    for name in ('.rela.dyn', '.rel.dyn'):
        section = elf.get_section_by_name(name)
        if section is None:
            continue
        data = section.data()
        if data[:4] == b'APS2':
            yield from decode_aps2(data, elf.elfclass)
            return
        if hasattr(section, 'iter_relocations'):
            yield from section.iter_relocations()
            return
    packed = _packed_section(elf)
    if packed is not None:
        yield from decode_aps2(packed.data(), elf.elfclass)
        return
    raise LookupError('no .rela.dyn, .rel.dyn, or Android packed relocations')
