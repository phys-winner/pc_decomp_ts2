"""Per-body register transfers. No callee summaries, ABI assumptions or file state.

Proof: forward union of local definitions since IN/OUT selects OUT stores. Backward
union of reads (including those stores), with only definite full assignments as
kills, selects IN loads. A clean omitted store equals G; an omitted load cannot be
read before a full assignment. Unknown helpers read/dirty everything. x87 is always
transferred. See check_register_sync.py and test_register_sync.py for executable checks.
"""
import hashlib
import json
import mmap
import os
import re
import struct
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path

GPRS = ('eax', 'ecx', 'edx', 'ebx', 'esp', 'esi', 'edi', 'ebp')
NAMES = (*GPRS, *(f'xmm{i}' for i in range(8)), '_flag_k', '_flag_a', '_flag_b', '_cf', 'stp')
BITS = {n: 1 << i for i, n in enumerate(NAMES)}
ALL = (1 << len(NAMES)) - 1
FLAGS = sum(BITS[n] for n in NAMES[16:20])
REGS = ALL ^ FLAGS
STP = BITS['stp']
ESP = BITS['esp']
COMMENT = re.compile(r'/\*.*?\*/|//[^\n]*', re.S)
FUNCTION = re.compile(rb'^void (sub_\w+)\(void\) \{\r?$', re.M)
END = re.compile(rb'\n\}\r?\n')
TRACK = re.compile(r'\b(?:l_)?(?:eax|ecx|edx|ebx|esp|esi|edi|ebp)\b|\b(?:_flag_k|_flag_a|_flag_b|_cf)\b|\b(?:_xmm|l_xmm)\b(?:\[([0-7])\])?|\b(?:_st|g_st|l_stp|_fp_top|fp_push|fp_pop|fp_xch|fp_push_i64)\b')
IDENT = re.compile(r'\b[A-Za-z_]\w*\b')
CALL = re.compile(r'\b([A-Za-z_]\w*)\s*\(')
STRING = re.compile(r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'')
ADDRESS = re.compile(r'&\s*(?:\(\s*)*((?:l_)?(?:eax|ecx|edx|ebx|esp|esi|edi|ebp)|_flag_[kab]|_cf|(?:_xmm|l_xmm))\b')
# Audited against android/runtime/recomp_types.h. These access tracked locals only
# through explicit arguments: memory/address, scalar conditions/flags, SSE and MMX.
# No wildcard acceptance of helper names. Stack/partial-register macros below have
# explicit effects. x87 helpers remain opaque and its pointer is always transferred.
PURE = set('''ADDR GVA GPTR LO8 HI8 LO16 SET_LO8 SET_HI8 SET_LO16
MEM8 MEM16 MEM32 MEM64 MEMF MEMD MEM8_DENSITY MEM16_DENSITY MEM32_DENSITY
MEM64_DENSITY MEMF_DENSITY MEMD_DENSITY MEMSET32 MEMSET16
CMP_EQ CMP_NE CMP_B CMP_BE CMP_A CMP_AE CMP_L CMP_LE CMP_G CMP_GE CMP_S CMP_NS
CMP_O CMP_NO CMP_P CMP_NP TEST_Z TEST_NZ TEST_S TEST_NS TEST_G TEST_LE BT_CF
FK_NARROW FK_KIND FK_SHIFT FPU_CMP SSE_COMI ROL32 ROR32 BSWAP32
recomp_cond recomp_cond_cf recomp_carry recomp_parity8 recomp_flags_pack
recomp_eflags recomp_flags_adc recomp_flags_sbb recomp_eflags_setcf RECOMP_PF
recomp_restore_ac_id xmm_ld xmm_st sse_f32 sse_u32 sse_f64 sse_u64 sse_cvt_i32
sse_minf sse_maxf sse_mind sse_maxd sse_cmp_pred
MM_W MM_D MM_PUT_W MM_PUT_D MM_B MM_UB MM_UW MM_PUT_B mmx_clamp mmx_sat16
mmx_paddw mmx_psubw mmx_paddd mmx_psubd mmx_paddsw mmx_psubsw mmx_pmulhw
mmx_pmullw mmx_pmaddwd mmx_punpcklwd mmx_punpckhwd mmx_punpcklbw mmx_punpckhbw
mmx_punpckldq mmx_punpckhdq mmx_psllq mmx_psrlq mmx_psllw mmx_psrlw mmx_psraw
mmx_pslld mmx_psrld mmx_psrad mmx_packssdw mmx_packuswb mmx_pcmpeqw mmx_pcmpgtw
mmx_pcmpeqd mmx_pcmpgtd mmx_paddb mmx_psubb mmx_paddsb mmx_psubsb mmx_paddusb
mmx_psubusb mmx_pcmpeqb mmx_pcmpgtb mmx_packsswb
PUSH32 PUSH16 POP32 POP32_VAL POP16_VAL PUSHAD POPAD
sizeof uint8_t uint16_t uint32_t uint64_t int8_t int16_t int32_t int64_t
uintptr_t intptr_t float double int unsigned signed char short long void
__builtin_bswap32 __builtin_bswap64 __builtin_expect'''.split())
WORDS = PURE | set('const volatile static xmm_t if else return goto switch case default for break _xmm l_xmm _st _mm _fpu_cw _fpu_cmp _fp_top FS_BASE GS_BASE ES_BASE NULL INFINITY NAN'.split()) | set(NAMES)
WORDS |= {'l_' + n for n in GPRS}
WORDS.add('RECOMP_RETADDR')
# Audited value identifiers, deliberately opaque rather than pure: x87 shadow,
# machine/segment aliases in recomp_types.h and build-inserted extender flags.
# Keeping their old ALL use/def treatment avoids claiming anything about hooks.
OPAQUE_VALUES = set('''g_st_i64 g_mxcsr g_stp g_xmm g_esp g_st
_seg_cs _seg_ds _seg_es _seg_ss _seg_fs _seg_gs s2_extender_flags
S2_EXTENDER_PINK S2_EXTENDER_SIMANTICS S2_EXTENDER_OCEAN S2_EXTENDER_POOL
S2_EXTENDER_OUTDOOR'''.split())
RUNTIME = Path(__file__).resolve().parents[1] / 'android/runtime/recomp_types.h'
WORDS |= set(re.findall(r'\b(?:FK|CC)_\w+', RUNTIME.read_text(encoding='utf-8')))
FIELDS = set('u8 i8 u16 i16 u32 i32 u64 i64 f32 f64'.split())
DIRECT = {'RECOMP_CALL', 'HT_DIRECT'}
INDIRECT = {'RECOMP_ICALL', 'RECOMP_ICALL_RETURN', 'HT_IMPORT'}
TAIL = {'RECOMP_ITAIL', 'RECOMP_RET_JUMP', 'PETSTORIES_ITAIL_RAW', 'LIFESTORIES_ITAIL_RAW'}


class Refused(ValueError):
    pass


def mode():
    value = os.environ.get('RECOMP_REG_SYNC', '0')
    if value not in ('0', '1', 'check', 'poison'):
        raise ValueError('RECOMP_REG_SYNC must be 0, 1, check or poison')
    return value


_FROZEN_HOT = {}


def hot_manifest(root=None):
    root = Path(root or RUNTIME.parents[2]).resolve()
    import stories_pgo_transfer
    directory = stories_pgo_transfer.directory(root)
    paths = {'B': root / 'build/pgo/hot-functions.txt', 'CS': directory / 'castaway.hot.txt',
             'PS': directory / 'petstories.hot.txt', 'LS': directory / 'lifestories.hot.txt'}
    for edition in ('PS','LS'):
        choice = os.environ.get('STORIES_PGO_' + edition, os.environ.get('STORIES_PGO', '')).strip()
        if choice not in ('', '0', 'off', 'generate'):
            paths[edition] = Path(choice).resolve().with_suffix('.hot.txt')
    rows = {}
    for ed, path in paths.items():
        data = path.read_bytes() if path.is_file() else None
        rows[ed] = {'path': path.relative_to(root).as_posix() if path.is_relative_to(root) else str(path),
                    'sha256': hashlib.sha256(data).hexdigest() if data is not None else None,
                    'names': sorted(set(data.decode('utf-8').split())) if data is not None else None}
    return rows


def frozen_hot(root=None):
    rows = hot_manifest(root)
    key = (str(Path(root or RUNTIME.parents[2]).resolve()), tuple(os.environ.get(n, '') for n in ('STORIES_PGO','STORIES_PGO_PS','STORIES_PGO_LS')))
    if key in _FROZEN_HOT and _FROZEN_HOT[key] != rows:
        raise ValueError('Hot lists changed during this build; restart from frozen inputs')
    _FROZEN_HOT[key] = rows
    return rows


def hot_names(edition, root=None):
    names = frozen_hot(root)[edition]['names']
    return frozenset(names) if names is not None else None


def fingerprint(root=None):
    hot = frozen_hot(root)
    return [mode(), hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            hashlib.sha256(RUNTIME.read_bytes()).hexdigest(),
            hashlib.sha256(json.dumps(hot, sort_keys=True).encode()).hexdigest()]


def module_written(path, abi, edition, expected):
    if fingerprint() != expected:
        raise ValueError('Register-sync inputs changed during module build; rebuild')
    path = Path(path)
    row = {'fingerprint': expected, 'abi': abi, 'edition': edition,
           'sha256': hashlib.sha256(path.read_bytes()).hexdigest()}
    path.with_name(path.name + '.register-sync.json').write_text(json.dumps(row, indent=1) + '\n', encoding='utf-8')


def validate_module(path, abi, edition):
    path = Path(path); stamp = path.with_name(path.name + '.register-sync.json')
    if not stamp.is_file():
        raise ValueError('Missing register-sync module receipt; rebuild: ' + str(path))
    row = json.loads(stamp.read_text(encoding='utf-8'))
    if (row.get('fingerprint') != fingerprint() or row.get('abi') != abi or row.get('edition') != edition
            or row.get('sha256') != hashlib.sha256(path.read_bytes()).hexdigest()):
        raise ValueError('Stale register-sync module receipt; rebuild: ' + str(path))


def assert_unshared(hot, shared):
    names = {n.decode() if isinstance(n, bytes) else n for n in hot}
    names |= {n + '_lifted' for n in names}
    overlap = names & set(shared)
    if overlap:
        raise ValueError('Register-sync hot bodies defined in or redirected to sharing: ' + ', '.join(sorted(overlap)))


def compile_flags():
    return ['-DRECOMP_REG_SYNC=' + str(('0', '1', 'check', 'poison').index(mode()))]


def uses(s):
    bits = 0
    for m in TRACK.finditer(s):
        token = m[0]
        if m[1] is not None:
            bits |= BITS['xmm' + m[1]]
        elif token in ('_xmm', 'l_xmm'):
            bits |= sum(BITS['xmm' + str(i)] for i in range(8))
        elif token in BITS:
            bits |= BITS[token]
        elif token.startswith('l_') and token[2:] in BITS:
            bits |= BITS[token[2:]]
        else:
            bits |= STP
    return bits


def balanced(s, start):
    """Closing delimiter, honoring string literals. Never infer control from regex misses."""
    pairs = {'(': ')', '[': ']', '{': '}'}
    stack, quote, escape = [], None, False
    for i in range(start, len(s)):
        c = s[i]
        if quote:
            if escape:
                escape = False
            elif c == '\\':
                escape = True
            elif c == quote:
                quote = None
        elif c in '\"\'':
            quote = c
        elif c in pairs:
            stack.append(pairs[c])
        elif c in ')]}':
            if not stack or stack.pop() != c:
                raise Refused('unbalanced delimiters')
            if not stack:
                return i
    raise Refused('unbalanced delimiters')


def arguments(s):
    out, start, i = [], 0, 0
    while i < len(s):
        if s[i] in '([{':
            i = balanced(s, i)
        elif s[i] == ',':
            out.append(s[start:i].strip()); start = i + 1
        i += 1
    return out + [s[start:].strip()]


@dataclass
class Node:
    use: int = 0
    define: int = 0
    kill: int = 0
    kind: str = 'plain'
    mask: int = 0
    start: int = 0
    end: int = 0
    text: str = ''
    successors: list = field(default_factory=list)
    dirty: int = 0
    live: int = 0
    selected: int = 0


class Body:
    def __init__(self, text, available=ALL):
        self.text, self.available = text, available
        self.nodes, self.labels, self.jumps = [], {}, []
        self.pending, self.switch = [], None
        self.switch_default = False
        self.locals = set()
        self.opaque_locals = set()
        self.parse()
        self.solve()

    def add(self, **kw):
        i = len(self.nodes)
        self.nodes.append(Node(**kw))
        for p in self.pending:
            self.nodes[p].successors.append(i)
        self.pending = [i]
        return i

    def effect(self, s):
        plain = STRING.sub(' ', s)
        if re.search(r'[^A-Za-z0-9_\s()+*/%&|^~!<>=?:.,;{}\[\]\-]', plain):
            raise Refused('unsupported statement token')
        aliases = set(NAMES[16:20])
        aliases |= {n for n in GPRS if self.available & BITS[n]}
        aliases |= {'l_' + n for n in GPRS if self.available & BITS[n]}
        if self.available & STP: aliases |= {'l_stp', 'g_st', '_st'}
        if any(self.available & BITS['xmm' + str(i)] for i in range(8)): aliases |= {'_xmm', 'l_xmm'}
        # A declaration with a register's macro-expanded name would create a
        # second C object; a single-variable dataflow model cannot merge it.
        declaration = re.match(r'^([A-Za-z_]\w*)[\w\s*]*?\b([A-Za-z_]\w*)\s*(?=[=,\[]|$)', plain)
        if declaration and declaration[1] not in aliases:
            tracked_names = set(GPRS) | {'l_' + n for n in GPRS} | set(NAMES[16:20]) | {'_xmm', 'l_xmm', 'l_stp', '_st', 'g_st'}
            for part in arguments(plain[declaration.start(2):]):
                declared = re.match(r'^[\s*]*(?:(?:const|volatile|restrict|__restrict__?)\s+)*([A-Za-z_]\w*)', part)
                if declared and declared[1] in tracked_names:
                    raise Refused('register local is shadowed')
                if declared and declared[1] in PURE:
                    raise Refused('whitelisted helper is shadowed')
        # Caller-local addresses must not escape to an opaque helper or alias.
        # These direct calls discard their result and do not retain pointers:
        # libc byte copies/sets and instruction_math.h's explicit integer outputs.
        direct = re.fullmatch(r'(\w+)\((.*)\)', plain.strip(), re.S)
        noescape = direct and direct[1] in {'memcpy', 'memmove', 'memset', 'lift32_divide', 'lift32_imul'}
        for address in ADDRESS.finditer(plain):
            prefix = plain[:address.start()].rstrip()
            if prefix.endswith('&'): continue  # logical AND, not address-of
            previous = prefix[-1:]
            unary = not previous or previous not in ')]}' and not (previous.isalnum() or previous == '_')
            if previous == ')':
                depth, opening = 0, len(prefix) - 1
                for opening in range(len(prefix)-1, -1, -1):
                    if prefix[opening] == ')': depth += 1
                    elif prefix[opening] == '(':
                        depth -= 1
                        if not depth: break
                before = prefix[:opening].rstrip()[-1:]
                group = prefix[opening+1:-1].strip()
                # A call result followed by & is binary. A type cast followed
                # by & takes an address; unknown typedef casts fail closed too.
                cast = re.fullmatch(r'[A-Za-z_]\w*(?:\s+\w+)*(?:\s*\*)*', group)
                known_value = group in aliases
                unary = not (before and (before.isalnum() or before in '_]')) and bool(cast) and not known_value
            if unary and not noescape: raise Refused('address of register local may escape')
        if re.search(r'\b(?:_xmm|l_xmm)\b(?!\s*\[)', plain) and not noescape:
            raise Refused('register array may escape')
        # Explicit local declarations extend the identifier whitelist, never helper calls.
        for m in re.finditer(r'\b(?:uint\d+_t|int\d+_t|xmm_t|float|double|int|unsigned|uintptr_t)\s+\**\s*(\w+)', s):
            self.locals.add(m[1])
        # Comma declarators in the known generated temporary blocks are locals
        # too. Retain the previous conservative ALL effects for these names.
        for m in re.finditer(r'\b(?:uint\d+_t|int\d+_t|xmm_t|float|double|int|unsigned|uintptr_t)\s+([^;{}]+)', plain):
            for part in arguments(m[1]):
                declared = re.match(r'^\s*\**\s*([A-Za-z_]\w*)', part)
                if declared and declared[1] not in self.locals:
                    self.opaque_locals.add(declared[1])
        clean = re.sub(r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'|\b0x[\da-fA-F]+[uUlL]*\b|\b\d+(?:\.\d*)?(?:[eE][+-]?\d+)?[uUlLfF]*\b', ' ', s)
        ids = set(IDENT.findall(clean))
        permitted = WORDS | FIELDS | self.locals
        calls = set(CALL.findall(clean))
        unknown = ids - permitted - calls - OPAQUE_VALUES - self.opaque_locals
        if unknown:
            raise Refused('unrecognized value identifier: ' + ', '.join(sorted(unknown)))
        if calls - PURE or ids & (OPAQUE_VALUES | self.opaque_locals):
            return self.available, self.available, 0
        u, d, k = uses(s), 0, 0
        # One statement grammar. Assignment tokens are indivisible: ==, <= and
        # >= are reads. Only a sole top-level assignment can kill a full local.
        write = re.compile(r'<<=|>>=|[+*/%&|^\-]=|(?<![=!<>])=(?!=)|\+\+|--|\bSET_(?:LO8|HI8|LO16)\s*(?=\()')
        writes = list(write.finditer(plain))
        top = []
        depth = 0
        for token in re.finditer(r'<<=|>>=|==|!=|<=|>=|[+*/%&|^\-]=|=|[()\[\]{},]', plain):
            value = token[0]
            if value in ('(', '[', '{'): depth += 1
            elif value in (')', ']', '}'): depth -= 1
            elif depth == 0: top.append((value, token.start(), token.end()))
        assignments = [(v, a, b) for v, a, b in top if v.endswith('=') and v not in ('==', '!=', '<=', '>=')]
        reg = r'(?:(?:l_)?(?:eax|ecx|edx|ebx|esp|esi|edi|ebp)|_flag_[kab]|_cf|(?:_xmm|l_xmm)\[[0-7]\])'
        lane = reg + r'(?:\.(?:u8|i8|u16|i16|u32|i32|u64|i64|f32|f64)\[[^]\n]+\])?'
        declaration_lhs = r'(?:const\s+)?(?:uint\d+_t|int\d+_t|xmm_t|float|double|int|unsigned|uintptr_t)\s+\**\s*[A-Za-z_]\w*'
        if len(writes) == 1 and len(assignments) == 1 and not any(v == ',' for v, _, _ in top):
            op, a, b = assignments[0]
            lhs, rhs = plain[:a].strip(), plain[b:].strip()
            if not rhs: raise Refused('missing assignment expression')
            if re.fullmatch(lane, lhs):
                d = uses(lhs)
                if op == '=' and re.fullmatch(reg, lhs):
                    k = d; u = uses(rhs)
            elif (re.fullmatch(r'MEM(?:8|16|32|64|F|D)(?:_DENSITY)?\(.*\)', lhs, re.S)
                  or re.fullmatch(declaration_lhs, lhs)
                  or lhs in self.locals or lhs in ('_itail_tgt', '_df', '_fpu_cw', '_fpu_cmp')
                  or re.fullmatch(r'\*\((?:double|float|uint\d+_t|int\d+_t)\*\)ADDR\(.*\)', lhs, re.S)
                  or (re.fullmatch(r'([A-Za-z_]\w*)\.(?:u8|i8|u16|i16|u32|i32|u64|i64|f32|f64)\[[^]]+\]', lhs)
                      and lhs.split('.')[0] in self.locals)):
                pass  # memory/local temporary assignment; RHS has no hidden write
            elif re.fullmatch(r'(?:_st|_mm)\[[^]\n]+\]', lhs):
                # Explicit runtime x87/MMX element stores. The x87 pointer is
                # always transferred; an element write never kills its value.
                d = uses(lhs)
            else:
                raise Refused('unsupported assignment left side')
        elif writes:
            setter = re.fullmatch(r'SET_(?:LO8|HI8|LO16)\s*\((.*)\)', plain, re.S)
            if len(writes) == 1 and setter:
                args = arguments(setter[1])
                if len(args) != 2 or not re.fullmatch(reg, args[0]):
                    raise Refused('unsupported setter target')
                d = uses(args[0])
            else:
                # Any expression containing another write (including a comma,
                # nested shift assignment, ++/-- or a nested setter) is opaque
                # to kills. Every named local may be read AND written.
                d = u
        elif re.search(r'[;{}]', plain) and not re.match(r'(?:for|while)\b', plain):
            raise Refused('unsupported statement text')
        for m in re.finditer(r'\b(PUSH32|PUSH16|POP32_VAL|POP16_VAL|POP32)\s*\(', s):
            args = arguments(s[m.end():balanced(s, m.end() - 1)])
            d |= uses(args[0]); u |= uses(args[0])
            if m[1] == 'POP32':
                d |= uses(args[1])
                if re.fullmatch(r'(?:l_)?(?:eax|ecx|edx|ebx|esp|esi|edi|ebp)', args[1]):
                    k |= uses(args[1]); u &= ~uses(args[1])
                    u |= uses(args[0])
        if re.search(r'\bPUSHAD\s*\(', s):
            u |= sum(BITS[n] for n in GPRS); d |= ESP
        if re.search(r'\bPOPAD\s*\(', s):
            u |= ESP; d |= sum(BITS[n] for n in GPRS)
            k |= d & ~ESP
        if uses(s) & STP:
            u |= STP; d |= STP
        return u & self.available, d & self.available, k & self.available

    def simple(self, s, offset):
        if not s:
            return
        if re.search(r'\b\w*(?:setjmp|longjmp)\w*\b|\b(?:asm|__asm__|__asm|__attribute__|_Generic)\b|&&\s*\w+|\(\s*\{', s, re.I):
            raise Refused('nonlocal control, label value or statement expression')
        m = re.fullmatch(r'(\w+)\((.*)\)', s, re.S)
        name, args = (m[1], m[2]) if m else ('', '')
        if re.search(r'\bRECOMP_(?:REGS|FLAGS)_(?:IN|OUT)\b', s) and name not in (
                'RECOMP_REGS_OUT', 'RECOMP_REGS_IN', 'RECOMP_FLAGS_OUT', 'RECOMP_FLAGS_IN'):
            raise Refused('conditional or nested sync')
        span = dict(start=offset, end=offset + len(s), text=s)
        if name in ('RECOMP_REGS_OUT', 'RECOMP_FLAGS_OUT', 'RECOMP_REGS_IN', 'RECOMP_FLAGS_IN'):
            mask = self.available & (FLAGS if 'FLAGS' in name else REGS)
            self.add(kind='out' if name.endswith('OUT') else 'in', mask=mask, **span)
        elif name == 'RECOMP_ENTER':
            self.add(kind='in-full', mask=FLAGS & self.available, **span)
        elif name in DIRECT | INDIRECT:
            parts = arguments(args)
            if name in DIRECT and not re.fullmatch(r'\w+', parts[0]):
                raise Refused('nonliteral direct call')
            # CALL pushes before OUT; IN is registers only. FLAGS_IN stays where
            # the input text put it. Every possible callee reads/writes ALL G.
            u, d = uses(args), 0
            if name in INDIRECT:
                # Target expressions run BEFORE OUT. A hook nested in the
                # target may change G while L is still the old local state.
                u, d, _ = self.effect(args)
            self.add(use=(u | ESP) & self.available, define=(d | ESP) & self.available)
            self.add(kind='out', mask=self.available, **span)
            self.add(define=self.available, text='callee')
            self.add(kind='in', mask=self.available & REGS, text='call-in', start=offset, end=offset + len(s))
        elif name in TAIL or name in ('RECOMP_BACKEDGE', 'CPUID'):
            # Keep their hidden conditional/control transfers byte-for-byte full.
            # They can read everything and leave L/G unequal (flags are not IN).
            self.add(use=self.available, define=self.available, **span)
        elif name == 'RECOMP_EH_ENTER':
            # The runtime reloads registers, but not A/B/CF, on longjmp. Those
            # nonvolatile flag locals can also be indeterminate in C. Preserve
            # the entire original function until that protocol has a proof.
            raise Refused('EH nonlocal landing pad: full body retained')
        elif s.startswith('goto '):
            label = s[5:].strip()
            if not re.fullmatch(r'\w+', label):
                raise Refused('computed goto')
            self.jumps.append((self.add(**span), label)); self.pending = []
        elif s == 'return':
            self.add(**span); self.pending = []
        elif re.search(r'\b(?:goto|return|switch|break|continue|while|do|else)\b', s):
            raise Refused('unrecognized control statement')
        else:
            u, d, k = self.effect(s)
            self.add(use=u, define=d, kill=k, **span)

    def sequence(self, s, offset=0, conditional=False):
        i = 0
        while i < len(s):
            if s[i].isspace() or s[i] == ';':
                i += 1; continue
            if s.startswith('if', i) and re.match(r'if\s*\(', s[i:]):
                begin = s.index('(', i); end = balanced(s, begin)
                cu, cd, _ = self.effect(s[begin+1:end])
                cond = self.add(use=cu, define=cd, text=s[begin+1:end])
                rest = end + 1
                while rest < len(s) and s[rest].isspace(): rest += 1
                if rest == len(s): raise Refused('multiline conditional')
                stop = balanced(s, rest) + 1 if s[rest] == '{' else self.statement_end(s, rest)
                self.sequence(s[rest:stop], offset + rest, True)
                yes = self.pending[:]
                i = stop
                while i < len(s) and (s[i].isspace() or s[i] == ';'): i += 1
                if re.match(r'else\b', s[i:]):
                    rest = i + 4
                    while rest < len(s) and s[rest].isspace(): rest += 1
                    if rest == len(s): raise Refused('multiline else')
                    stop = balanced(s, rest) + 1 if s[rest] == '{' else self.statement_end(s, rest)
                    self.pending = [cond]
                    self.sequence(s[rest:stop], offset + rest, True)
                    self.pending += yes; i = stop
                else:
                    self.pending = yes + [cond]
                continue
            if s[i] == '{':
                stop = balanced(s, i)
                self.sequence(s[i+1:stop], offset+i+1, conditional); i = stop+1; continue
            stop = self.statement_end(s, i)
            part = s[i:stop].strip().rstrip(';').rstrip()
            if re.search(r'\b(?:for|while|do)\b', part):
                # Only lifter lane loops: fixed four iterations, no transfers,
                # labels, calls or exits; the block is conservatively use+def.
                lane = re.match(r'for \(int _k = 0; _k < 4; _k\+\+\)', part)
                rep = re.match(r'while \(ecx\) \{', part)
                rotate = re.match(r'for \(uint32_t _i=0;_i<_rn;_i\+\+\)', part)
                if not (lane or rep or rotate) or re.search(r'\b(?:RECOMP_\w*|goto|return|continue)\b', part):
                    raise Refused('unrecognized loop')
                u, d, _ = self.effect(part)
                self.add(use=u, define=d)
            else:
                if conditional and re.search(r'\bRECOMP_(?:REGS|FLAGS)_(?:IN|OUT)\b|\b(?:RECOMP_CALL|RECOMP_ICALL(?:_RETURN)?|HT_DIRECT|HT_IMPORT)\b', part):
                    raise Refused('conditional sync')
                self.simple(part, offset + i)
            i = stop

    @staticmethod
    def statement_end(s, i):
        while i < len(s):
            if s[i] in '([{':
                i = balanced(s, i)
            elif s[i] == ';':
                return i + 1
            elif s[i] in ')]}':
                raise Refused('unbalanced delimiters')
            i += 1
        return i

    def parse(self):
        code = COMMENT.sub(lambda m: re.sub(r'[^\r\n]', ' ', m[0]), self.text)
        plain = STRING.sub(' ', code)
        if re.search(r'\b\w*(?:setjmp|longjmp)\w*\b|\b(?:asm|__asm__|__asm|__attribute__|_Generic|typedef|enum|_Atomic|typeof|__typeof__|__auto_type)\b|\(\s*\{', plain, re.I):
            raise Refused('nonlocal or unsupported expression anywhere in body')
        if re.search(r'\b(?:void|int|unsigned|signed|char|short|long|float|double|_Bool|uintptr_t|intptr_t|uint\d+_t|int\d+_t|xmm_t)\s*\(\s*\*', plain):
            raise Refused('unsupported function pointer declarator or cast')
        labels = set(re.findall(r'^\s*(\w+)\s*:', plain, re.M))
        if labels.intersection(re.findall(r'&&\s*(\w+)\b', plain)):
            raise Refused('label used as a value')
        if any(name.startswith('__builtin_') and name not in PURE for name in CALL.findall(plain)):
            raise Refused('unknown compiler intrinsic')
        opening = re.match(r'\s*void sub_\w+\(void\)\s*\{', code)
        if not opening or balanced(code, opening.end() - 1) != len(code.rstrip()) - 1:
            raise Refused('unbalanced function frame')
        started = False
        offset = 0
        rows = iter(code.splitlines(keepends=True))
        for raw in rows:
            s = raw.strip(); begin = offset + len(raw) - len(raw.lstrip()); offset += len(raw)
            # Explicit generated ADC/SBB/IMUL/rotate temporary blocks may span
            # lines. Accept only these named templates, with no transfer/exit.
            if s.startswith('{ ') and s.count('{') > s.count('}'):
                if not re.match(r'\{ uint32_t _(?:sa|aa|ov|rv)\b', s):
                    raise Refused('unrecognized multiline block')
                group = raw
                for _ in range(12):
                    if group.count('{') == group.count('}'): break
                    try: row = next(rows)
                    except StopIteration: raise Refused('unbalanced temporary block')
                    group += row; offset += len(row)
                if group.count('{') != group.count('}') or re.search(r'\b(?:RECOMP_\w*|goto|return|setjmp)\b', group):
                    raise Refused('unbalanced or transferring temporary block')
                s = group.strip()
            if not s or s.startswith('void sub_') or s == '}':
                if s == '}' and self.switch is not None:
                    if not self.switch_default or self.pending: raise Refused('nonterminal jump-table default')
                    self.switch = None
                continue
            if s.startswith('#'): raise Refused('preprocessor in body')
            if not started:
                if 'RECOMP_ENTER(' not in s:
                    # The verified localize_registers prologue only initializes
                    # locals; no executable code is silently skipped.
                    if re.fullmatch(r'RECOMP_REGS_LOCALS|uint32_t _cf = 0;|int _df = 1;|uint32_t _flag_k = FK_NONE;|uint32_t _flag_a = 0, _flag_b = 0;|uint32_t _itail_tgt = 0;|double \*l_stp = g_stp;|xmm_t l_xmm\[8\];(?: l_xmm\[([0-7])\] = g_xmm\[\1\];)*', s):
                        self.locals |= {'_cf', '_df', '_flag_k', '_flag_a', '_flag_b', '_itail_tgt', 'l_xmm', 'l_stp'}
                        continue
                    raise Refused('unexpected prologue')
                if not re.fullmatch(r'RECOMP_ENTER\(0x[0-9A-Fa-f]+u?\);', s):
                    raise Refused('conditional or nonliteral entry')
                started = True
            label = re.match(r'((?!default\b)\w+):\s*', s)
            if label:
                self.labels[label[1]] = self.add()
                begin += label.end(); s = s[label.end():]
            if re.fullmatch(r'switch\s*\(\s*_itail_tgt\s*\)\s*\{', s):
                if self.switch is not None: raise Refused('nested switch')
                self.switch = self.add(); self.switch_default = False; self.pending = []; continue
            case = re.match(r'(?:case\s+0x[\da-fA-F]+[uU]?|default):\s*', s)
            if case:
                if self.switch is None: raise Refused('case outside jump table')
                if self.switch_default: raise Refused('case after default')
                self.pending.append(self.switch)
                begin += case.end(); s = s[case.end():]
                self.switch_default = case[0].startswith('default:')
                if not self.switch_default and not re.fullmatch(r'goto\s+\w+;', s):
                    raise Refused('non-goto jump-table case')
            self.sequence(s, begin)
        if not started or self.switch is not None: raise Refused('missing entry or unclosed switch')
        for node, label in self.jumps:
            if label not in self.labels: raise Refused('unknown label ' + label)
            self.nodes[node].successors.append(self.labels[label])

    def solve(self):
        # Reachability is essential: dead textual fallthrough is not an edge.
        self.reachable = set(); work = [0] if self.nodes else []
        while work:
            i = work.pop()
            if i in self.reachable: continue
            self.reachable.add(i); work.extend(self.nodes[i].successors)
        predecessors = [[] for _ in self.nodes]
        for i in self.reachable:
            for j in self.nodes[i].successors: predecessors[j].append(i)
        work, queued = deque(sorted(self.reachable)), set(self.reachable)
        after = [0] * len(self.nodes)
        while work:
            i = work.popleft(); queued.discard(i); n = self.nodes[i]
            d = 0
            for p in predecessors[i]: d |= after[p]
            n.dirty = d
            value = (d & ~n.mask) if n.kind in ('out', 'in', 'in-full') else d | n.define
            if value != after[i]:
                after[i] = value
                for j in n.successors:
                    if j not in queued: work.append(j); queued.add(j)
        for n in self.nodes:
            if n.kind == 'out': n.selected = n.dirty & n.mask | (n.mask & STP)
        work, queued = list(sorted(self.reachable)), set(self.reachable)
        while work:
            i = work.pop(); queued.discard(i); n = self.nodes[i]
            live = 0
            for j in n.successors: live |= self.nodes[j].live
            if n.kind in ('in', 'in-full'):
                n.selected = (live & n.mask) | (n.mask & STP)
                value = live & ~n.mask
            else:
                value = (live & ~n.kill) | n.use | (n.selected if n.kind == 'out' else 0)
            if n.live != value:
                n.live = value
                for j in predecessors[i]:
                    if j not in queued: work.append(j); queued.add(j)



# Second implementation: independent lexer, effects, control-flow and path proof.
# No Body/uses/balanced/arguments calls; emitted assignments determine the masks.
class _Audit:
    token = re.compile(r'/\*.*?\*/|//[^\n]*|"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'|'
                       r'[A-Za-z_]\w*|0[xX][\da-fA-F]+[uUlL]*|\d+(?:\.\d*)?[uUlLfF]*|'
                       r'<<=|>>=|==|!=|<=|>=|\+\+|--|[-+*/%&|^]=|&&|\|\||<<|>>|[^\s]', re.S)
    # Pure runtime expressions; no setter, stack or x87 helper is on this list.
    readers = set('''ADDR GVA GPTR LO8 HI8 LO16 MEM8 MEM16 MEM32 MEM64 MEMF MEMD
    MEM8_DENSITY MEM16_DENSITY MEM32_DENSITY MEM64_DENSITY MEMF_DENSITY MEMD_DENSITY
    MEMSET32 MEMSET16 CMP_EQ CMP_NE CMP_B CMP_BE CMP_A CMP_AE CMP_L CMP_LE CMP_G
    CMP_GE CMP_S CMP_NS CMP_O CMP_NO CMP_P CMP_NP TEST_Z TEST_NZ TEST_S TEST_NS
    TEST_G TEST_LE BT_CF FK_NARROW FK_KIND FK_SHIFT FPU_CMP SSE_COMI ROL32 ROR32
    BSWAP32 recomp_cond recomp_cond_cf recomp_carry recomp_parity8 recomp_flags_pack
    recomp_eflags recomp_flags_adc recomp_flags_sbb recomp_eflags_setcf RECOMP_PF
    recomp_restore_ac_id xmm_ld xmm_st sse_f32 sse_u32 sse_f64 sse_u64 sse_cvt_i32
    sse_minf sse_maxf sse_mind sse_maxd sse_cmp_pred MM_W MM_D MM_PUT_W MM_PUT_D
    MM_B MM_UB MM_UW MM_PUT_B mmx_clamp mmx_sat16 mmx_paddw mmx_psubw mmx_paddd
    mmx_psubd mmx_paddsw mmx_psubsw mmx_pmulhw mmx_pmullw mmx_pmaddwd
    mmx_punpcklwd mmx_punpckhwd mmx_punpcklbw mmx_punpckhbw mmx_punpckldq
    mmx_punpckhdq mmx_psllq mmx_psrlq mmx_psllw mmx_psrlw mmx_psraw mmx_pslld
    mmx_psrld mmx_psrad mmx_packssdw mmx_packuswb mmx_pcmpeqw mmx_pcmpgtw
    mmx_pcmpeqd mmx_pcmpgtd mmx_paddb mmx_psubb mmx_paddsb mmx_psubsb mmx_paddusb
    mmx_psubusb mmx_pcmpeqb mmx_pcmpgtb mmx_packsswb sizeof uint8_t uint16_t
    uint32_t uint64_t int8_t int16_t int32_t int64_t uintptr_t intptr_t float
    double int unsigned signed char short long void __builtin_bswap32
    __builtin_bswap64 __builtin_expect'''.split())
    registers = ('eax','ecx','edx','ebx','esp','esi','edi','ebp',
                 'xmm0','xmm1','xmm2','xmm3','xmm4','xmm5','xmm6','xmm7',
                 '_flag_k','_flag_a','_flag_b','_cf','stp')
    assignments = {'=','+=','-=','*=','/=','%=','&=','|=','^=','<<=','>>='}
    setters = {'SET_LO8','SET_HI8','SET_LO16'}
    stack = {'PUSH32','PUSH16','POP32','POP32_VAL','POP16_VAL','PUSHAD','POPAD'}

    def __init__(self, source, available, replacements):
        self.t=[(m[0],m.start(),m.end()) for m in self.token.finditer(source) if not m[0].startswith(('/*','//'))]
        self.av,self.replacements=available,replacements
        self.nodes,self.labels,self.jumps,self.pending=[],{},[],[]
        self.seen=set()
        types={'uint8_t','uint16_t','uint32_t','uint64_t','int8_t','int16_t','int32_t','int64_t','float','double','int','unsigned','uintptr_t','xmm_t'}
        self.temps={'_itail_tgt','_df','_fpu_cw','_fpu_cmp'}
        for a,b in zip(self.t,self.t[1:]):
            if a[0] in types and re.fullmatch(r'[A-Za-z_]\w*',b[0]): self.temps.add(b[0])
        entry=next((i for i,t in enumerate(self.t) if t[0]=='RECOMP_ENTER'),None)
        if entry is None: raise Refused('verifier: missing entry')
        # Entry equality is justified independently, rather than trusting the
        # first parser to have excluded executable prologue code.
        prefix = [t[0] for t in self.t[:entry]]
        if len(prefix)<6 or prefix[:1]!=['void'] or prefix[2:6]!=['(','void',')','{']:
            raise Refused('verifier: function frame')
        head=' '.join(prefix[6:]).replace('RECOMP_REGS_LOCALS','')
        initial = re.compile(r'(?:uint32_t (?:_cf = 0|_flag_k = FK_NONE|_flag_a = 0 , _flag_b = 0|_itail_tgt = 0)|int _df = 1|double \* l_stp = g_stp|xmm_t l_xmm \[ 8 \]|l_xmm \[ ([0-7]) \] = g_xmm \[ \1 \])')
        for declaration in head.split(';'):
            if declaration.strip() and not initial.fullmatch(declaration.strip()):
                raise Refused('verifier: executable or unknown prologue')
        self.i=entry; self.sequence(False)
        for n,label in self.jumps:
            if label not in self.labels: raise Refused('verifier: missing label')
            self.nodes[n]['next'].append(self.labels[label])
        if self.seen!=set(replacements): raise Refused('verifier: unmatched rewritten sync')
        self.prove()

    def names(self,ts):
        out=0
        for i,t in enumerate(ts):
            name=t[0]
            if name.startswith('l_'): name=name[2:]
            if name in self.registers: out|=1<<self.registers.index(name)
            elif name in ('_xmm','xmm'):
                lane=ts[i+2][0] if i+3<len(ts) and ts[i+1][0]=='[' and ts[i+3][0]==']' else ''
                out|=1<<(8+int(lane)) if lane in tuple('01234567') else 0xff00
            elif name in ('_st','g_st','stp','_fp_top','fp_push','fp_pop','fp_xch','fp_push_i64'): out|=1<<20
        return out & self.av

    def effect(self,ts):
        vs=[t[0] for t in ts]; u=self.names(ts)
        calls={a for a,b in zip(vs,vs[1:]) if b=='(' and re.fullmatch(r'[A-Za-z_]\w*',a)}
        if calls-self.readers-self.setters-self.stack: return self.av,self.av,0
        if any(v.startswith(('g_','_seg_','S2_EXTENDER_')) or v=='s2_extender_flags' for v in vs): return self.av,self.av,0
        writes=[i for i,v in enumerate(vs) if v in self.assignments or v in ('++','--') or v in self.setters]
        d=k=0
        if writes:
            at=writes[0]
            if len(writes)==1 and vs[at] in self.assignments:
                lhs,rhs=ts[:at],ts[at+1:]; lv=''.join(v[0] for v in lhs)
                full=re.fullmatch(r'(?:l_)?(?:eax|ecx|edx|ebx|esp|esi|edi|ebp)|_flag_[kab]|_cf|(?:l_xmm|_xmm)\[[0-7]\]',lv)
                supported=full or re.fullmatch(r'(?:l_xmm|_xmm)\[[0-7]\]\.\w+\[[^]]+\]',lv)
                depth=0; topcomma=False
                for v in vs[at+1:]:
                    depth+=(v in ('(','['))-(v in (')',']'))
                    if v==',' and depth==0: topcomma=True
                if supported and not topcomma:
                    d=self.names(lhs)
                    if full and vs[at]=='=': k=d; u=self.names(rhs)
                elif vs and vs[0] in ('_st','_mm') and vs[1:2]==['[']:
                    d = self.names(lhs)
                elif vs and (vs[0].startswith('MEM') or (vs[0] in self.temps and not self.names(lhs)) or (vs[0]=='*' and 'ADDR' in vs[:at]) or vs[0] in ('uint8_t','uint16_t','uint32_t','uint64_t','int8_t','int16_t','int32_t','int64_t','xmm_t','float','double','int','unsigned','uintptr_t','const')):
                    depth=0
                    for v in vs[:at]: depth+=(v in ('(','['))-(v in (')',']'))
                    if depth or ',' in vs[:at] or topcomma: d=u
                else: d=u
            elif len(writes)==1 and vs[0] in self.setters and vs[-1]==')':
                d=self.names(ts[2:vs.index(',')])
            else: d=u
        for i,v in enumerate(vs):
            if v in ('PUSH32','PUSH16','POP32','POP32_VAL','POP16_VAL'):
                sp=self.names(ts[i+2:i+3]); u|=sp; d|=sp
                if v=='POP32':
                    if vs[i+3:i+4]!=[',']: return self.av,self.av,0
                    target=self.names(ts[i+4:i+5]); d|=target
                    if vs[i+5:i+6]==[')']: k|=target; u&=~target; u|=sp
            elif v=='PUSHAD': u|=self.av&255; d|=self.av&16
            elif v=='POPAD': u|=self.av&16; d|=self.av&255; k|=self.av&239
        if u&(1<<20): d|=1<<20
        return u,d,k

    def add(self,u=0,d=0,k=0,kind='',mask=0,selected=0):
        n=len(self.nodes); self.nodes.append(dict(u=u,d=d,k=k,kind=kind,mask=mask,selected=selected,next=[]))
        for p in self.pending: self.nodes[p]['next'].append(n)
        self.pending=[n]; return n

    def group(self,opening='(',closing=')'):
        if self.t[self.i][0]!=opening: raise Refused('verifier: delimiter')
        self.i+=1; start=self.i; depth=1
        while self.i<len(self.t):
            v=self.t[self.i][0]; depth+=(v==opening)-(v==closing)
            if depth==0:
                result=self.t[start:self.i]; self.i+=1; return result
            self.i+=1
        raise Refused('verifier: unclosed group')

    def sequence(self,block):
        while self.i<len(self.t):
            if self.t[self.i][0]=='}': self.i+=1; return
            self.statement()
        if block: raise Refused('verifier: unclosed block')

    def statement(self):
        v=self.t[self.i][0]
        if v==';': self.i+=1; return
        if v=='{': self.i+=1; self.sequence(True); return
        if self.i+1<len(self.t) and self.t[self.i+1][0]==':':
            self.labels[v]=self.add(); self.i+=2; return
        if v=='if':
            self.i+=1; cond=self.add(*self.effect(self.group())); self.statement(); yes=self.pending[:]
            if self.i<len(self.t) and self.t[self.i][0]=='else':
                self.i+=1; self.pending=[cond]; self.statement(); self.pending+=yes
            else: self.pending=yes+[cond]
            return
        if v=='switch':
            self.i+=1; expr=self.group(); dispatch=self.add(*self.effect(expr))
            if self.t[self.i][0]!='{': raise Refused('verifier: switch')
            self.i+=1; self.pending=[]
            while self.t[self.i][0]!='}':
                if self.t[self.i][0] in ('case','default'):
                    while self.t[self.i][0]!=':': self.i+=1
                    self.i+=1; self.pending.append(dispatch)
                else: self.statement()
            self.i+=1; return
        if v in ('for','while'):
            start=self.i; self.i+=1; self.group()
            if self.t[self.i][0]=='{': self.group('{','}')
            else:
                while self.i<len(self.t) and self.t[self.i][0]!=';':
                    if self.t[self.i][0]=='(': self.group()
                    elif self.t[self.i][0]=='[': self.group('[',']')
                    else: self.i+=1
                self.i+=1
            bits=self.names(self.t[start:self.i]); self.add(bits,bits); return
        start=self.i
        while self.i<len(self.t) and self.t[self.i][0] not in (';','}'):
            if self.t[self.i][0] in ('(','['):
                op=self.t[self.i][0]; self.group(op,')' if op=='(' else ']')
            else: self.i+=1
        ts=self.t[start:self.i]
        if self.i<len(self.t) and self.t[self.i][0]==';': self.i+=1
        if not ts: raise Refused('verifier: empty statement')
        if v=='goto':
            n=self.add(); self.jumps.append((n,ts[1][0])); self.pending=[]; return
        if v=='return': self.add(); self.pending=[]; return
        if v=='RECOMP_ENTER': self.add(kind='equal',mask=self.av&0xf0000); return
        calls=('RECOMP_CALL','HT_DIRECT','RECOMP_ICALL','RECOMP_ICALL_RETURN','HT_IMPORT')
        if v in calls or v in ('RECOMP_REGS_OUT','RECOMP_FLAGS_OUT','RECOMP_REGS_IN','RECOMP_FLAGS_IN'):
            span=(ts[0][1],ts[-1][2])
            if span not in self.replacements: raise Refused('verifier: missing sync edit')
            store,load=self.transfer_masks(self.replacements[span]); self.seen.add(span)
            if v in calls:
                # Indirect targets can be arbitrary host calls before OUT.
                u,d,_=self.effect(ts[2:-1]) if v not in ('RECOMP_CALL','HT_DIRECT') else (0,0,0)
                self.add(u|(self.av&16),d|(self.av&16))
                self.add(kind='out',mask=self.av,selected=store); self.add(d=self.av)
                self.add(kind='in',mask=self.av&0x10ffff,selected=load)
            else:
                mask=self.av&(0xf0000 if 'FLAGS' in v else 0x10ffff)
                self.add(kind='out' if v.endswith('OUT') else 'in',mask=mask,selected=store if v.endswith('OUT') else load)
            return
        if v in ('RECOMP_ITAIL','RECOMP_RET_JUMP','PETSTORIES_ITAIL_RAW','LIFESTORIES_ITAIL_RAW','RECOMP_BACKEDGE','CPUID'):
            self.add(self.av,self.av); return
        self.add(*self.effect(ts))

    def transfer_masks(self,text):
        pairs = {}
        for i,name in enumerate(self.registers):
            if i<8: g,l='g_'+name,'l_'+name
            elif i<16: g,l=f'g_xmm[{i-8}]',f'l_xmm[{i-8}]'
            elif i<20: g,l='g_flag_'+('cf' if name=='_cf' else name[-1]),name
            else: g,l='g_stp','l_stp'
            pairs[g,l] = ('store',1<<i); pairs[l,g] = ('load',1<<i)
        store=load=0
        pattern = r'(?<![\w.])((?:g_|l_)\w+(?:\[[0-7]\])?|_flag_[kab]|_cf)\s*=(?!=)\s*((?:g_|l_)\w+(?:\[[0-7]\])?|_flag_[kab]|_cf)(?=\s*[,)]|\s*$)'
        for match in re.finditer(pattern,text):
            row = pairs.get((match[1],match[2]))
            if row:
                if row[0]=='store': store|=row[1]
                else: load|=row[1]
        return store&self.av,load&self.av

    def prove(self):
        reachable=set(); todo=[0]
        while todo:
            i=todo.pop()
            if i in reachable: continue
            reachable.add(i); todo+=self.nodes[i]['next']
        dirty=[0]*len(self.nodes); todo=[0]; queued={0}; sent={}
        while todo:
            i=todo.pop(); queued.discard(i); n=self.nodes[i]; value=dirty[i]
            if n['kind']=='out' and value & n['mask'] & ~n['selected']:
                raise Refused('verifier: omitted store has a possible write')
            if n['kind'] in ('in','out','equal'): value&=~n['mask']
            else: value|=n['d']
            for j in n['next']:
                dirty[j]|=value
                if sent.get((i,j),-1)!=dirty[j]:
                    sent[i,j]=dirty[j]
                    if j not in queued: todo.append(j); queued.add(j)
        # Independently solve the conservative possible-read-before-full-write
        # relation. This is equivalent to exploring every successor path, but
        # shares suffixes so large lifted bodies remain cheap to verify.
        predecessors=[[] for _ in self.nodes]
        for i in reachable:
            for j in self.nodes[i]['next']: predecessors[j].append(i)
        need=[0]*len(self.nodes); todo=list(reachable); queued=set(todo)
        while todo:
            i=todo.pop(); queued.discard(i); n=self.nodes[i]; following=0
            for j in n['next']: following|=need[j]
            if n['kind'] in ('in','equal'): value=following & ~n['mask']
            else: value=(following & ~n['k']) | n['u'] | (n['selected'] if n['kind']=='out' else 0)
            if need[i]!=value:
                need[i]=value
                for p in predecessors[i]:
                    if p not in queued: todo.append(p); queued.add(p)
        for i in reachable:
            n=self.nodes[i]
            if n['kind']=='in':
                following=0
                for j in n['next']: following|=need[j]
                if following & n['mask'] & ~n['selected']:
                    raise Refused('verifier: omitted load has a possible read')


def verify_rewrite(original,rewritten,available,variant,edits):
    replacements={(a,b):value for a,b,value in edits}
    if len(replacements)!=len(edits): raise Refused('verifier: duplicate sync edit')
    reconstructed=original; last=len(original)
    for (a,b),value in sorted(replacements.items(),reverse=True):
        if not 0<=a<b<=last: raise Refused('verifier: overlapping sync edits')
        reconstructed=reconstructed[:a]+value+reconstructed[b:]; last=a
    if reconstructed!=rewritten: raise Refused('verifier: non-sync text changed')
    _Audit(original,available,replacements)

def transfers(mask, available, out, variant, function, line):
    parts = []
    order = [*range(16, 20), *range(16), 20] if out else range(len(NAMES))
    for i in order:
        name = NAMES[i]
        bit = 1 << i
        if not available & bit: continue
        g, l = ('g_' + name, 'l_' + name) if i < 8 else (
            (f'g_xmm[{i-8}]', f'l_xmm[{i-8}]') if i < 16 else (
                ('g_flag_' + ('cf' if name == '_cf' else name[-1]), name) if i < 20 else ('g_stp', 'l_stp')))
        if (mask & bit) or (not out and variant == 'check'):
            parts.append(f'{g} = {l}' if out else f'{l} = {g}')
        elif out and variant == 'check':
            if 8 <= i < 16:
                eq = f'{g}.u64[0] == {l}.u64[0] && {g}.u64[1] == {l}.u64[1]'
            else: eq = f'{g} == {l}'
            parts.append(f'(({eq}) ? (void)0 : recomp_reg_sync_mismatch("{function}", {line}, {i}))')
        elif not out and variant == 'poison':
            if 8 <= i < 16:
                parts.append(f'{l}.u64[0] = {l}.u64[1] = 0x7FC0BEAD7FC0BEADull')
            elif i == 20:
                # Pointer is always reloaded; never poison into host-address UB.
                parts.append(f'{l} = {g}')
            else: parts.append(f'{l} = 0xDEADBE{i:02X}u')
    return '(' + (', '.join(parts) or '(void)0') + ')'


# Expressions in place of transfers do not add C branches or loops. These are
# exact CALL_RUN / ICALL_RETURN expansions with expression parameters replacing
# FLAGS_OUT+REGS_OUT and REGS_IN. Explicit FLAGS_IN remains in the source.
MACROS = b'''#ifndef RECOMP_SYNC_CALL
#define RECOMP_SYNC_CALL(invoke, out, in) do { \\
    uint32_t _caller = RECOMP_CALLER_VA; \\
    PUSH32(esp, RECOMP_RETADDR); \\
    out; invoke; in; g_cur_func = _caller; \\
} while(0)
#define RECOMP_SYNC_HT(target, pc, out, in) RECOMP_SYNC_CALL( \\
    __builtin_expect(void_heaptrack_enabled, 0) ? void_heaptrack_call(target, pc) : target(), out, in)
#define RECOMP_SYNC_ICALL(target_va, retaddr, out, in) do { \\
    uint32_t _va = (uint32_t)(target_va); \\
    RECOMP_ICALL_RECORD(_va); \\
    recomp_func_t _fn; RECOMP_RESOLVE_CACHED(_va, _fn); \\
    uint32_t _caller = RECOMP_CALLER_VA; \\
    PUSH32(esp, retaddr); \\
    out; _fn(); in; g_cur_func = _caller; \\
} while(0)
#endif
'''


# A check or poison engine carries this string in every rewritten file: used and retain keep it through -O2 and
# --gc-sections, the section flags keep it through strip. tools/build_game_apk.py refuses to package it.
ENGINE_MARK = b'S2-REGISTER-SYNC-DIAGNOSTIC-ENGINE '


def engine_mark(variant):
    if variant not in ('check', 'poison'): return b''
    return (b'#ifndef RECOMP_SYNC_ENGINE_MARK\n#define RECOMP_SYNC_ENGINE_MARK\n__attribute__((used, retain, section("s2_diagnostic")))\n'
            b'static const char recomp_sync_engine_mark[] = "' + ENGINE_MARK + variant.encode() + b'";\n#endif\n')


def diagnostic_engine(path):
    """Why this library must not ship (a check or poison build), or None."""
    with open(path, 'rb') as handle, mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ) as data:
        at = data.find(ENGINE_MARK)
        if at >= 0:
            return 'RECOMP_REG_SYNC=' + data[at + len(ENGINE_MARK):at + len(ENGINE_MARK) + 6].split(b'\0')[0].decode('ascii', 'replace')
        # Engines built before the mark: the check reporter's message (recomp_types.h, or the counting one), or many arm64 loads of the
        # poison constants 0xDEADBE00..14 (a measured poison engine has 119, normal engines at most 2: game constants).
        if data.find(b'register-sync mismatch') >= 0 or data.find(b'sync-check') >= 0: return 'RECOMP_REG_SYNC=check'
        poison = 0
        for match in re.finditer(rb'.{3}\x52[\xa0-\xbf]\xd5\xbb\x72', data, re.S):
            low, high = struct.unpack('<II', match[0])
            poison += match.start() % 4 == 0 and low >> 23 == 0xA5 and low & 31 == high & 31 and 0xBE00 <= low >> 5 & 0xFFFF <= 0xBE14
        return 'RECOMP_REG_SYNC=poison' if poison >= 32 else None


def rewrite(text, available, variant='1', function='fixture'):
    original = text
    body = Body(text, available)
    edits, counts = [], {'stores_before': 0, 'stores_after': 0, 'loads_before': 0, 'loads_after': 0, 'out_sites': 0, 'in_sites': 0}
    for i, n in enumerate(body.nodes):
        if n.kind == 'in-full' and n.text.startswith('RECOMP_ENTER('):
            counts['loads_before'] += n.mask.bit_count(); counts['loads_after'] += n.mask.bit_count(); counts['in_sites'] += 1
        macro = re.match(r'(\w+)\(', n.text)
        if n.kind == 'plain' and macro and macro[1] in TAIL | {'RECOMP_BACKEDGE', 'CPUID', 'RECOMP_EH_ENTER'}:
            name = macro[1]
            store = available if name in TAIL else (0 if name == 'RECOMP_EH_ENTER' else available & REGS)
            load = available & REGS
            counts['stores_before'] += store.bit_count(); counts['stores_after'] += store.bit_count()
            counts['loads_before'] += load.bit_count(); counts['loads_after'] += load.bit_count()
            counts['out_sites'] += (2 if name in TAIL else int(bool(store)))
            counts['in_sites'] += 1
        if n.kind not in ('out', 'in') or n.text == 'call-in': continue
        out = n.kind == 'out'
        line = text.count('\n', 0, n.start) + 1
        value = transfers(n.selected, n.mask, out, variant, function, line)
        counts[('stores' if out else 'loads') + '_before'] += n.mask.bit_count()
        counts[('stores' if out else 'loads') + '_after'] += n.selected.bit_count()
        counts['out_sites' if out else 'in_sites'] += 1
        m = re.fullmatch(r'(\w+)\((.*)\)', n.text, re.S)
        if m and m[1] in DIRECT | INDIRECT:
            counts['out_sites'] += 1  # FLAGS_OUT and REGS_OUT in the call macro
            args = arguments(m[2]); back = body.nodes[i+2]
            incoming = transfers(back.selected, back.mask, False, variant, function, line)
            counts['loads_before'] += back.mask.bit_count(); counts['loads_after'] += back.selected.bit_count(); counts['in_sites'] += 1
            if m[1] == 'RECOMP_CALL': value = f'RECOMP_SYNC_CALL({args[0]}(), {value}, {incoming})'
            elif m[1] == 'HT_DIRECT': value = f'RECOMP_SYNC_HT({args[0]}, {args[1]}, {value}, {incoming})'
            else:
                ret = args[1] if m[1] == 'RECOMP_ICALL_RETURN' else (f'(void_heaptrack_enabled ? ({args[1]}) : RECOMP_RETADDR)' if m[1] == 'HT_IMPORT' else 'RECOMP_RETADDR')
                value = f'RECOMP_SYNC_ICALL({args[0]}, {ret}, {value}, {incoming})'
        edits.append((n.start, n.end, value))
    for a, b, value in sorted(edits, reverse=True): text = text[:a] + value + text[b:]
    verify_rewrite(original, text, available, variant, edits)
    return text, body, counts


def bodies(text):
    last = 0
    for m in FUNCTION.finditer(text):
        end = END.search(text, m.end())
        if not end or m.start() < last: raise Refused('malformed function boundaries')
        last = end.end()
        yield m[1], m.start(), last


def available_from_header(header):
    gpr = re.search(rb'^#define RECOMP_REGS_OUT\(\) (.*)$', header, re.M)
    if not gpr: raise Refused('not localized')
    available = FLAGS
    for n in GPRS:
        if ('g_' + n + ' = l_' + n).encode() in gpr[1]: available |= BITS[n]
    for n in re.findall(rb'g_xmm\[([0-7])\] = l_xmm', header): available |= BITS['xmm' + n.decode()]
    if b'#define RECOMP_X87_OUT() (g_stp = l_stp)' in header: available |= STP
    return available


def apply(text, hot, variant=None):
    variant = variant or mode()
    if variant == '0': return text, {'bodies': 0, 'refused': [], 'counts': {}}
    chosen = {n.encode() if isinstance(n, str) else n for n in hot}
    chosen |= {n + b'_lifted' for n in chosen}
    # Prefixing macro definitions changes source locations; an unchanged source
    # file must retain its original compiler path as well when these are values.
    lexical = STRING.sub(' ', COMMENT.sub(' ', text.decode('utf-8')))
    if re.search(r'\b__(?:LINE|FILE|COUNTER|BASE_FILE|INCLUDE_LEVEL|TIMESTAMP)__\b', lexical):
        refused = [{'function': n.decode(), 'reason': 'source-location values: full file retained'}
                   for n, _, _ in bodies(text) if n in chosen]
        return text, {'bodies': 0, 'refused': refused, 'counts': {}}
    result, pos, done, refused, counts = [], 0, 0, [], {}
    for name, a, b in bodies(text):
        if name not in chosen: continue
        try:
            header = text[text.rfind(b'#undef RECOMP_CALLER_VA', 0, a):a]
            available = available_from_header(header)
            new, _, stat = rewrite(text[a:b].decode('utf-8'), available, variant, name.decode())
        except Refused as e:
            refused.append({'function': name.decode(), 'reason': str(e)}); continue
        for k, v in stat.items(): counts[k] = counts.get(k, 0) + v
        result += [text[pos:a], new.encode('utf-8')]; pos, done = b, done + 1
    output = engine_mark(variant) + MACROS + b''.join(result + [text[pos:]]) if done else text
    return output, {'bodies': done, 'refused': refused, 'counts': counts}


def prune(files, hot, work, variant=None, log=print):
    """Independent per-file/body staging, receipt includes every refusal and reason."""
    variant = variant or mode()
    if variant == '0': return {}
    work = Path(work); work.mkdir(parents=True, exist_ok=True)
    result, report = {}, {'mode': variant, 'fingerprint': fingerprint(), 'bodies': 0, 'refused': [], 'counts': {}, 'files': {}}
    chosen = sorted(n.decode() if isinstance(n, bytes) else n for n in hot)
    tool = fingerprint()
    for source in sorted(map(Path, files)):
        data = source.read_bytes()
        output = work / source.parent.name / source.name
        receipt = output.with_suffix('.sync.json')
        key = hashlib.sha256(data + json.dumps([tool, variant, chosen], sort_keys=True).encode()).hexdigest()
        old = json.loads(receipt.read_text(encoding='utf-8')) if receipt.is_file() else {}
        if old.get('key') == key and output.is_file() and hashlib.sha256(output.read_bytes()).hexdigest() == old.get('sha256'):
            stat = old['report']
        else:
            new, stat = apply(data, chosen, variant)
            output.parent.mkdir(parents=True, exist_ok=True)
            if not output.is_file() or output.read_bytes() != new: output.write_bytes(new)
            receipt.write_text(json.dumps({'key': key, 'sha256': hashlib.sha256(new).hexdigest(), 'report': stat}, indent=1) + '\n', encoding='utf-8')
        if stat['bodies']: result[source] = output
        report['bodies'] += stat['bodies']; report['refused'] += stat['refused']
        for k, v in stat['counts'].items(): report['counts'][k] = report['counts'].get(k, 0) + v
        report['files'][str(source)] = stat
    refused, total = len(report['refused']), report['bodies'] + len(report['refused'])
    (work / 'register-sync.json').write_text(json.dumps(report, indent=1) + '\n', encoding='utf-8')
    log(f'[register-sync] {report["bodies"]} hot bodies; refused {refused}/{total}; {work / "register-sync.json"}', flush=True)
    if total and refused / total > .03: raise ValueError('register-sync parser refused more than 3% of hot bodies (see receipt)')
    return result


def prune_jobs(jobs, full, hot, work, finish, fingerprint):
    rewritten = prune(full.values(), hot, Path(work) / 'full')
    rows = []
    for source, obj, options, digest in jobs:
        changed = rewritten.get(full.get(source))
        if changed is not None:
            data = finish(changed.read_bytes())
            source = Path(work) / 'staged' / changed.parent.name / changed.name
            source.parent.mkdir(parents=True, exist_ok=True)
            if not source.is_file() or source.read_bytes() != data: source.write_bytes(data)
            digest = fingerprint(source, options)
        rows.append((source, obj, options, digest))
    return rows
