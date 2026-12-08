"""Production EXPP translation: VS1 lane semantics, masks, aliasing and VS2 regression.
Microsoft spec: https://learn.microsoft.com/en-us/windows/win32/direct3dhlsl/expp---vs
Optional --captured accepts a local captured water vertex shader (never required).
"""
import argparse
import math
from pathlib import Path
import re
import struct
import subprocess
import build_shaderlib as shaderlib

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / 'build/tests/vs11_expp'


def shader(mask, component=3, negate=False, alias=False, version=0x0101):
    dstreg = 1 if alias else 0
    src = 0x80000001 | (component * 0x55 << 16) | (int(negate) << 24)
    words = [0xfffe0000 | version]
    length = 0 if version < 0x0200 else 0x02000000
    words += [length | 1, 0x800f0001, 0xa0e40000]
    words += [length | 1, 0x800f0000, 0xa0e40001]
    words += [length | 78, 0x80000000 | mask << 16 | dstreg, src]
    words += [length | 1, 0xc00f0000, 0x80e40000 | dstreg, 0xffff]
    return struct.pack('<%dI' % len(words), *words)


def compile_glsl(name, text):
    defaults = ''.join('#define S2R_IN_%d 0\n' % i for i in range(16))
    for kind, version, target in [('gles', '#version 310 es\n#define S2R_FOG_DEPTH 0\n', 'opengl'),
                                  ('vulkan', '#version 450\n', 'vulkan1.0')]:
        path = WORK / (name + '-' + kind + '.vert')
        path.write_text(version + (defaults if kind == 'gles' else '') + text, encoding='utf-8', newline='\n')
        result = subprocess.run([str(shaderlib.GLSLC), '-fshader-stage=vert', '--target-env=' + target,
                                 '-o', str(path.with_suffix('.spv')), str(path)], capture_output=True, text=True)
        assert result.returncode == 0, name + ' ' + kind + '\n' + result.stdout + result.stderr


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--captured', type=Path)
    args = parser.parse_args()
    WORK.mkdir(parents=True, exist_ok=True)
    meta = [(mask, mask % 4, bool(mask % 3), bool(mask % 2)) for mask in range(1, 16)]
    jobs = []
    for i, (mask, comp, neg, alias) in enumerate(meta):
        path = WORK / ('case%d.vs' % i)
        path.write_bytes(shader(mask, comp, neg, alias))
        jobs.append((0, 0, path))
    regression = WORK / 'vs20.vs'
    regression.write_bytes(shader(15, version=0x0200))
    jobs.append((0, 0, regression))
    if args.captured:
        jobs.append((0, 0, args.captured.resolve()))
    records = shaderlib.translate(shaderlib.build_tool(), jobs, 'vs11-expp')
    c = ['#include <math.h>', '#include <stdio.h>',
         'static float fract(float v) { return v-floorf(v); }',
         'static int near(float a,float b) { return fabsf(a-b)<=2e-6f*fmaxf(1.f,fabsf(b)); }',
         'int main(void) { int bad=0;']
    checks = 0
    for i, ((mask, comp, neg, alias), record) in enumerate(zip(meta, records)):
        assert 'error' not in record, record
        text = record['glsl']
        compile_glsl('case%d' % i, text)
        match = re.search(r'float expp_v = ([^;]+);\s*vs_r(\d+)(?:\.([xyzw]+))? = vec4\((.*?)\)\.([xyzw]+);', text, re.S)
        assert match, text
        expr, dest, lanes, body, rhs_lanes = match.groups()
        lanes = lanes or 'xyzw'
        assert lanes == rhs_lanes
        assert lanes == ''.join(ch for j, ch in enumerate('xyzw') if mask & (1 << j))
        # Split actual generated constructor arguments, respecting function parentheses.
        fields, at, depth = [], 0, 0
        for j, ch in enumerate(body):
            depth += (ch == '(') - (ch == ')')
            if ch == ',' and depth == 0:
                fields.append(body[at:j]); at = j + 1
        fields.append(body[at:]); assert len(fields) == 4
        for value in [-17.25, -2.0, -0.25, 0.0, 0.25, 2.75, 40.5]:
            source = [value + j for j in range(4)]
            v = source[comp] * (-1 if neg else 1)
            spec = [2**math.floor(v), v-math.floor(v), 2**v, 1.0]
            initial = source if alias else [99.0]*4
            c += ['{ struct { float x,y,z,w; } vs_r1={%s}, vs_r0={99,99,99,99};' % ','.join(map(str,source)),
                  'float expp_v = %s;' % expr, 'float out[4]={%s};' % ','.join(fields)]
            for j, ch in enumerate('xyzw'):
                if mask & (1 << j): c.append('vs_r%s.%s=out[%d];' % (dest,ch,j))
                expected = spec[j] if mask & (1 << j) else initial[j]
                c.append('if(!near(vs_r%s.%s, %.17g)) { printf("case%d lane%s failed\\n"); bad++; }' % (dest,ch,expected,i,ch))
                checks += 1
            c.append('}')
    assert 'expp_v' not in records[15]['glsl'] and 'exp2(' in records[15]['glsl']
    compile_glsl('vs20', records[15]['glsl'])
    if args.captured:
        assert 'error' not in records[-1], records[-1]
        text = records[-1]['glsl']
        assert text.count('float expp_v') >= 2, 'captured wave shader lacks legacy EXPP'
        compile_glsl('captured-water', text)
        (WORK / 'captured-water.glsl').write_text(text, encoding='utf-8')
        print('PASS captured water shader: legacy EXPP expanded; GLES and Vulkan compile')
    c += ['return bad ? 1 : 0; }']
    source = WORK / 'oracle.c'; source.write_text('\n'.join(c), encoding='utf-8', newline='\n')
    obj = WORK / 'oracle.obj'; exe = WORK / 'oracle.exe'
    env, linker = shaderlib.host_environment()
    subprocess.run([str(shaderlib.CLANG_CL), '/nologo', '/O2', '/std:c11', '/clang:--target=x86_64-pc-windows-msvc',
                    '/c', str(source), '/Fo'+str(obj)], env=env, check=True, capture_output=True)
    subprocess.run([str(linker), '/nologo', str(obj), '/OUT:'+str(exe)], env=env, check=True, capture_output=True)
    subprocess.run([str(exe)], check=True)
    print('PASS VS1 EXPP: all 15 masks, source swizzles/negation, aliased destinations, %d numerical lane checks; VS2 unchanged' % checks)


if __name__ == '__main__':
    main()
