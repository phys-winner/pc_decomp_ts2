"""Default-off density transforms on build copies; generated bodies stay intact."""
import os
import re

def fingerprint():
    import hashlib
    from pathlib import Path
    return [hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            os.environ.get('RECOMP_DENSITY', '0'),
            os.environ.get('RECOMP_DENSITY_DISP', '0'),
            os.environ.get('RECOMP_DENSITY_COLD_ADDR', '0')]

def transform(text, *, arm32_identity=False):
    if os.environ.get('RECOMP_DENSITY') != '1':
        return text
    if arm32_identity:
        # A CS-only root has no EP9 image. Use the same ADDR lowering as PS/LS,
        # after the runtime header, on build copies only. Keeping the common
        # header unchanged also preserves non-density object-cache identity.
        include = re.search(rb'^#include [<\"][^>\"\n]+[>\"]\r?$', text, re.M)
        if include is None:
            raise ValueError('Identity source has no runtime include')
        guard = (b'\n#if defined(__arm__) && !defined(__aarch64__)\n'
                 b'#undef ADDR\n#define ADDR(va) ((uintptr_t)(uint32_t)(va))\n#endif\n')
        text = text[:include.end()] + guard + text[include.end():]
    pattern = rb'\bMEM(8|16|32|64|F|D)\((eax|ecx|edx|ebx|esp|esi|edi|ebp) ([+-]) (0x[0-9A-Fa-f]+|[0-9]+)\)'
    def replace(m):
        if int(m[4], 0) >= 65536:
            return m[0]
        return b'MEM'+m[1]+b'_DENSITY('+m[2]+b', '+m[3]+m[4]+b')'
    # Instruction comments are documentary, never transform them.
    # Optional: faster ARM64 field loads, but measured packed text grows versus
    # the cache-only candidate. Keep packaging's winning default reproducible.
    if os.environ.get('RECOMP_DENSITY_DISP') == '1':
        text = re.sub(rb'/\*.*?\*/|'+pattern, lambda m: m[0] if m[0].startswith(b'/*') else replace(m), text, flags=re.S)
    if (os.environ.get('RECOMP_DENSITY_COLD_ADDR', '0') == '1' and
            re.search(rb'^void sub_A[0-9A-F]{7}(?:_lifted)?\(void\) \{', text, re.M)):
        from pathlib import Path
        profile=Path(__file__).resolve().parents[1]/'build/pgo/hot-functions.txt'
        if not profile.is_file():return text
        hot=set(profile.read_bytes().split())
        if not hot:return text
        # A cold neighbour can change inlining/register allocation in a hot
        # function. Keep the entire TU unchanged when any entry is profile-hot.
        definitions=re.findall(rb'\b(sub_[0-9A-F]{8})(?:_lifted)?\(void\) \{',text)
        if any(name in hot or name+b'_lifted' in hot for name in definitions):return text
        def prefix(m):
            name=m[1]
            if int(name[4:],16)<0xA0000000 or name in hot:return m[0]
            guard=b'#if defined(__arm__) && !defined(__aarch64__)\n#undef ADDR\n#define ADDR(va) '
            return guard+b'recomp_density_addr_cold((uint32_t)(va))\n#endif\n'+m[0]+b'\n'+guard+b's2_arm32_addr((uint32_t)(va))\n#endif\n'
        text=re.sub(rb'^void (sub_[0-9A-F]{8})(?:_lifted)?\(void\) \{.*?^\}',prefix,text,flags=re.M|re.S)
    return text
