"""C numeric-token roles shared by certified EP9 build-copy transforms."""
import re

OLD_BASE = 0xA0000000
NEW_BASE = 0x04000000
SIZE = 0x0120F000
DELTA = (NEW_BASE - OLD_BASE) & 0xFFFFFFFF
COMMENTS = re.compile(rb'/\*.*?\*/|//[^\r\n]*|"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'', re.S)
NUMBER = re.compile(rb'(?<![A-Za-z0-9_])(?:0[xX][0-9A-Fa-f]+|[0-9]+)(?:[uUlL]*)(?![A-Za-z0-9_])')
FUNCTION = re.compile(rb'^void (sub_([0-9A-F]{8}))(?:_lifted)?\(void\) \{\r?$', re.M)
PC = re.compile(rb'/\* 0x([0-9A-F]{8}): ([^\r\n]*?)\*/')
TRAP_PC = re.compile(rb'\bvoid_lift_trap\(0x([0-9A-F]{8})u,')


def sha(data):
    return hashlib.sha256(data).hexdigest()


def mask(text):
    # Offsets matter; newline preservation inside an excluded token does not.
    return COMMENTS.sub(lambda m: b' ' * len(m[0]), text)


def number(match):
    return int(match[0].rstrip(b'uUlL'), 0 if match[0].lower().startswith(b'0x') else 10)


def candidates(text):
    """Numeric tokens whose unsigned or explicitly negated value is in EP9."""
    clean = mask(text)
    for m in NUMBER.finditer(clean):
        value = number(m)
        start, end = m.span()
        spelling = text[start:end]
        if value <= 0xFFFFFFFF and OLD_BASE <= value < OLD_BASE + SIZE:
            yield start, end, value, spelling, 'unsigned'
        elif value <= 0x80000000 and OLD_BASE <= (-value & 0xFFFFFFFF) < OLD_BASE + SIZE:
            prefix = clean[max(0, start - 8):start]
            if re.search(rb'\(-\s*$', prefix):
                # Include the parenthesized unary minus, preserving exact inversion.
                minus = clean.rfind(b'(', max(0, start - 8), start)
                close = re.match(rb'\s*\)', clean[end:])
                if close:
                    yield minus, end + close.end(), (-value & 0xFFFFFFFF), text[minus:end + close.end()], 'signed-displacement'

