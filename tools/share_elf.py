"""Small little-endian ELF reader for symbol/relocation-preserving transforms.

Section headers are decoded once. In particular this avoids repeated general
ELF section construction for thousands of -ffunction-sections per object.
"""
import struct

class Object:
    def __init__(self,raw):
        if raw[:4]!=b'\x7fELF' or raw[5]!=1 or raw[4] not in (1,2):raise ValueError('Expected little-endian ELF32/64')
        self.raw=raw;self.bits=32 if raw[4]==1 else 64;self.word=self.bits//8
        if self.bits==32:
            offset=struct.unpack_from('<I',raw,32)[0];stride,count=struct.unpack_from('<HH',raw,46);fmt='<10I'
        else:
            offset=struct.unpack_from('<Q',raw,40)[0];stride,count=struct.unpack_from('<HH',raw,58);fmt='<IIQQQQIIQQ'
        first=struct.unpack_from(fmt,raw,offset)
        if not count:count=first[5]
        if not stride or offset+stride*count>len(raw):raise ValueError('Invalid ELF section table')
        self.sections=[struct.unpack_from(fmt,raw,offset+i*stride) for i in range(count)]
        self.sym_index=next((i for i,sec in enumerate(self.sections) if sec[1]==2),None)
        self.symtab=self.sections[self.sym_index] if self.sym_index is not None else None
        self.extended=next((sec for sec in self.sections if sec[1]==18 and sec[6]==self.sym_index),None)
        self.strings=self.data(self.sections[self.symtab[6]]) if self.symtab else b''

    def data(self,section):
        start,size=section[4:6]
        if start+size>len(self.raw):raise ValueError('ELF section outside file')
        return self.raw[start:start+size]

    def symbols(self):
        if self.symtab is None:return
        fmt='<IIIBBH' if self.bits==32 else '<IBBHQQ'
        for index,fields in enumerate(struct.iter_unpack(fmt,self.data(self.symtab))):
            name,info,other,section,value,size=(fields[0],fields[3],fields[4],fields[5],fields[1],fields[2]) if self.bits==32 else fields
            if section==0xffff:
                if self.extended is None:raise ValueError('Missing extended symbol indices')
                section=struct.unpack_from('<I',self.raw,self.extended[4]+index*4)[0]
            yield index,name,info,other,section,value,size

    def name(self,index):
        return self.strings[index:self.strings.index(0,index)].decode('utf-8')

    def undefined_symbol(self,data,index):
        pos=self.symtab[4]+index*self.symtab[9]
        section_at,value_at,size_at=(14,4,8) if self.bits==32 else (6,8,16)
        data[pos+section_at:pos+section_at+2]=bytes(2)
        data[pos+value_at:pos+value_at+self.word]=bytes(self.word)
        data[pos+size_at:pos+size_at+self.word]=bytes(self.word)
        if self.extended is not None:
            at=self.extended[4]+index*4;data[at:at+4]=bytes(4)

    def relocations(self,section):
        if section[1] not in (4,9):return
        if section[6]!=self.sym_index:raise ValueError('Relocations use a different ELF symbol table')
        fmt=('<II' if section[1]==9 else '<IIi') if self.bits==32 else ('<QQ' if section[1]==9 else '<QQq')
        for fields in struct.iter_unpack(fmt,self.data(section)):
            yield fields[0],fields[1]>>(8 if self.bits==32 else 32)

def prune(raw,wanted,extra_dead=()):
    elf=Object(raw)
    if elf.symtab is None:return raw,set(),set()
    output=bytearray(raw);removed=set();dead=set(extra_dead);names={}
    for index,name,info,other,section,value,size in elf.symbols():
        if elf.strings[name:name+4]!=b'sub_':continue
        label=elf.name(name)
        if label not in wanted:continue
        names[index]=label
        if section and info&15==2 and info>>4:
            if section>=len(elf.sections):raise ValueError('Non-section guest function')
            removed.add(label);dead.add(section);elf.undefined_symbol(output,index)
    if not names:return raw,set(),set()
    needed=set()
    for section in elf.sections:
        if section[1] not in (4,9) or section[7] in dead:continue
        owner=elf.sections[section[7]]
        if owner[2]&0x80 and owner[6] in dead:continue
        for offset,index in elf.relocations(section):
            if index in names:needed.add(names[index])
    return bytes(output),needed,removed
