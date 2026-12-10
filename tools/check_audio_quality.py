"""Check both games' defaults and shared native cubic parity with original x86."""
from audio_probe import compile_probe, CLANG
from check_audio_streaming import snd_harness, FLAGS

body = r'''
static void open_quality(uint8_t quality, uint32_t start) {
    MEM8(SND_CONFIG + 0x1Cu) = quality;
    MEM8(SND_SNAPSHOT + 0x1Cu) = quality;
    MEM8(SND_QUALITY_APPLIED) = quality;
    MEM8(SND_CHANNELS) = 2;
    MEM8(SND_VOICES) = 60;
    MEM16(SND_RATE_MIN) = 11025;
    MEM16(SND_RATE_MAX) = 48000;
    g_esp = 0xA1F00000u;
    MEM32(g_esp) = 0xA0001234u;
    MEM32(g_esp + 4) = 0;
    MEM32(g_esp + 8) = start;
    sub_A00E9C68();
    assert(g_esp == 0xA1F00004u && g_eax == 0);
}
int main(void) {
    const uint8_t values[] = {0, 24, 25, 26, 49, 50, 75, 100};
    for (unsigned i = 0; i < sizeof values; ++i) {
        open_quality(values[i], 1);
        const char *cubic = getenv("PORT_OPTION_AUDIO_CUBIC");
        uint8_t expected = values[i] == 25 && cubic && cubic[0] == '1' ? 100 : values[i];
        assert(MEM8(SND_CONFIG + 0x1Cu) == expected);
        assert(MEM8(SND_SNAPSHOT + 0x1Cu) == expected);
        assert(MEM8(SND_QUALITY_APPLIED) == expected);
        assert(MEM16(SND_RATE) == 48000 && MEM8(SND_CHANNELS) == 2);
    }
    const char *cubic = getenv("PORT_OPTION_AUDIO_CUBIC");
    open_quality(25, 0);
    uint8_t expected = cubic && cubic[0] == '1' ? 100 : 25;
    assert(MEM8(SND_CONFIG + 0x1Cu) == expected);
    assert(MEM8(SND_SNAPSHOT + 0x1Cu) == expected);
    assert(MEM8(SND_QUALITY_APPLIED) == expected);
    puts("PASS shared interpolation: port-option default, applied/snapshot state, explicit alternatives preserved, mixer/no-mixer opens");
    return 0;
}
'''
for castaway in (False, True):
    game = 'castaway' if castaway else 'base'
    compile_probe(f'snd-{game}-quality', snd_harness(body, castaway=castaway), {},
                  compiler_override=CLANG, extra_flags=FLAGS)


# Compare the native SIMD replacement with the original scalar kernel, including
# fractional starts, non-unit rates, short tails and phase/cdecl preservation.
import random
import struct
import pefile
from unicorn import Uc, UC_ARCH_X86, UC_MODE_32
from unicorn import x86_const as X
from audio_probe import ROOT

rng = random.Random(3513)
values = [rng.randrange(-262144, 262144) / 8.0 for _ in range(320)]
values[15:21] = [-32768.0, 32767.0, -32768.0, 32767.0, 0.0, 32767.0]
source_bytes = struct.pack('<320f', *values)
cases = [(0, 0, 0, 30106), (1, 0, 0, 30106), (3, 0, 0xFFFF, 30106),
         (4, 2, 0x7000, 30106), (19, 0, 0, 43691), (33, 3, 0xABCD, 60211),
         (64, 0, 0x1234, 114688), (17, 0, 0x8000, 65536), (9, 0, 0x4321, 1)]
for castaway, exe, scalar_address in (
        (False, 'Sims2EP9.exe', 0xA00EF761), (True, 'SimsCS.exe', 0x01077581)):
    game = 'castaway' if castaway else 'base'
    pe = pefile.PE(str(ROOT / 'original' / exe))
    image = pe.get_memory_mapped_image()
    image_size = (pe.OPTIONAL_HEADER.SizeOfImage + 4095) & ~4095
    fixture = ['#include <math.h>', 'int main(void) {',
               'const float input[320] = {' + ','.join(f'{v:.3f}f' for v in values) + '};',
               'memcpy(GPTR(0xA1100000u), input, sizeof input);']
    for n, (count, position, fraction, step) in enumerate(cases):
        mu = Uc(UC_ARCH_X86, UC_MODE_32)
        mu.mem_map(pe.OPTIONAL_HEADER.ImageBase, image_size)
        mu.mem_write(pe.OPTIONAL_HEADER.ImageBase, image)
        for address in (0x20000000, 0x21000000, 0x22000000, 0x30000000, 0x40000000):
            mu.mem_map(address, 65536)
        mu.mem_write(0x20000000, source_bytes)
        mu.mem_write(0x22000000, struct.pack('<2I', position, fraction << 16))
        args = [count, 0x20000040, 0x21000000, 0x22000000, 0x22000004,
                step >> 16, (step << 16) & 0xFFFFFFFF]
        mu.mem_write(0x30008000, struct.pack('<8I', 0x40000000, *args))
        mu.reg_write(X.UC_X86_REG_ESP, 0x30008000)
        mu.reg_write(X.UC_X86_REG_FPCW, 0x027F)
        mu.emu_start(scalar_address, 0x40000000, count=50000)
        assert mu.reg_read(X.UC_X86_REG_EIP) == 0x40000000
        expected = struct.unpack('<%df' % count, mu.mem_read(0x21000000, count * 4)) if count else []
        final_position, final_fraction = struct.unpack('<2I', mu.mem_read(0x22000000, 8))
        fixture += ['{', f'const float expected[{max(1,count)}] = {{' +
                    ','.join(f'{v:.9e}f' for v in (expected or [0.0])) + '};',
                    'memset(GPTR(0xA1101FFCu), 0xCD, 272);',
                    f'MEM32(0xA1104000u) = {position}u; MEM32(0xA1104004u) = {fraction << 16}u;',
                    'g_esp = 0xA1F00000u; g_eax = 0x12345678u;',
                    f'MEM32(g_esp + 4) = {count}u;',
                    'MEM32(g_esp + 8) = 0xA1100040u; MEM32(g_esp + 12) = 0xA1102000u;',
                    'MEM32(g_esp + 16) = 0xA1104000u; MEM32(g_esp + 20) = 0xA1104004u;',
                    f'MEM32(g_esp + 24) = {step >> 16}u; MEM32(g_esp + 28) = {(step << 16) & 0xFFFFFFFF}u;',
                    'sub_A00EF830();',
                    'assert(g_eax == 0x12345678u && g_esp == 0xA1F00004u);',
                    f'assert(MEM32(0xA1104000u) == {final_position}u && MEM32(0xA1104004u) == {final_fraction}u);',
                    f'for (unsigned j = 0; j < {count}u; ++j) if(fabsf(((float *)GPTR(0xA1102000u))[j] - expected[j]) >= 0.03f) {{ printf("case {n} sample %u actual %.9g expected %.9g\\n", j, ((float *)GPTR(0xA1102000u))[j], expected[j]); return 3; }}',
                    'assert(MEM32(0xA1101FFCu) == 0xCDCDCDCDu);',
                    f'assert(MEM32(0xA1102000u + {count}u * 4u) == 0xCDCDCDCDu);', '}']
    fixture += ['assert(!memcmp(GPTR(0xA1100000u), input, sizeof input));',
                'puts("PASS shared native cubic: 9 original-x86 scalar cases, PCM float tolerance <0.03, phase/state/cdecl and buffer guards");',
                'return 0;', '}']
    compile_probe(f'snd-{game}-cubic', snd_harness('\n'.join(fixture), castaway=castaway), {},
                  compiler_override=CLANG, extra_flags=FLAGS)
