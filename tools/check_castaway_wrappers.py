"""Keep compiled references to protected CS code on the verified static route.

Checks the transformation and its register-localization pass without compiling
the game, changing generated sources or touching the Android object caches.
"""
import re

import build_android as build


FUNCTION = re.compile(rb'\nvoid sub_([0-9A-F]{8})\(void\) \{.*?\n\}', re.S)


def in_text(pc):
    return 0x00401000 <= pc < 0x01195000


def check(raw):
    converted = build.castaway_protection_entries(raw)
    functions = list(FUNCTION.finditer(raw))
    protected = 0
    for function in functions:
        if in_text(int(function[1], 16)) and int(function[1], 16) not in build.CASTAWAY_NATIVE_CPS:
            assert function[0] in converted, function[1]
            continue
        protected += 1
        body = (b'void sub_' + function[1] + b'(void) {\n'
                b'    void_castaway_enter_static(0x' + function[1] + b'u);\n}')
        assert converted.count(body) == 1, function[1]
    if protected:
        localized = build.localize_registers(converted)
        assert localized.count(b'void_castaway_enter_static(0x') == protected
    else:
        assert converted == raw
    return protected


def main():
    # Both fixed .text boundaries, including CRLF generated input. A rewritten
    # wrapper has no RECOMP_ENTER: localization must leave it as a C boundary.
    for pc in (0x00400FFF, 0x01195000, 0x01DB16CA):
        for newline in (b'\n', b'\r\n'):
            raw = ('\nvoid sub_%08X(void) {\n    guessed_body();\n}\n' % pc).encode()
            assert check(raw.replace(b'\n', newline)) == 1
    for pc in (0x00401000, 0x01194FFF):
        raw = ('\nvoid sub_%08X(void) {\n    original_text_body();\n}\n' % pc).encode()
        assert check(raw) == 0
    for pc in build.CASTAWAY_NATIVE_CPS:
        raw = ('\nvoid sub_%08X(void) {\n    original_loop_body();\n}\n' % pc).encode()
        assert check(raw) == 1

    sources = sorted((build.ROOT / 'generated/castaway-x86').glob('castaway_*.c'))
    if sources:
        protected = sum(check(source.read_bytes()) for source in sources)
        assert protected > 0
        print(f'PASS: {protected} protected/selected native symbols use verified CPS; other .text bodies '
              'unchanged; localized wrappers, native loop roots and .text boundaries checked')
    else:
        print('PASS: synthetic wrapper/localization boundaries; optional generated Castaway module absent')


if __name__ == '__main__':
    main()
