"""Import/config resolution of tools/build_android.py must not depend on LOCALAPPDATA.

    python -X utf8 -B tools/check_build_ndk_default.py

The module is imported once per environment in isolated interpreters:
ANDROID_NDK set/unset crossed with LOCALAPPDATA set/unset. Windows resolution
(NDK under %LOCALAPPDATA%/Android/Sdk) stays byte-identical; with neither
variable the default falls back to ~/AppData/Local instead of raising KeyError.
The Windows-x86_64/clang.exe toolchain routing itself is unchanged and not
claimed to support non-Windows builds.
"""
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PROBE = r'''
import json, sys
sys.path.insert(0, sys.argv[1] + '/tools')
import build_android as B
print(json.dumps({"ndk": str(B.NDK), "clang": str(B.CLANG)}))
'''
NDK_VERSION = '27.2.12479018'


def resolve(env_extra):
    env = {k: v for k, v in os.environ.items() if k not in ('ANDROID_NDK', 'LOCALAPPDATA')}
    env.update(env_extra)
    result = subprocess.run([sys.executable, '-X', 'utf8', '-B', '-c', PROBE, str(ROOT)],
                            capture_output=True, text=True, env=env)
    if result.returncode:
        raise SystemExit(f'import failed under {env_extra}:\n{result.stderr}')
    import json
    return json.loads(result.stdout)


def main():
    local = os.environ.get('LOCALAPPDATA') or str(Path.home() / 'AppData' / 'Local')
    fake_ndk = str(ROOT / 'build/test/fake-ndk')
    cases = {
        'ANDROID_NDK set wins': ({'ANDROID_NDK': fake_ndk, 'LOCALAPPDATA': local}, fake_ndk),
        'ANDROID_NDK set, LOCALAPPDATA unset': ({'ANDROID_NDK': fake_ndk}, fake_ndk),
        'LOCALAPPDATA default (Windows unchanged)': ({'LOCALAPPDATA': local},
                                                     str(Path(local) / 'Android/Sdk/ndk' / NDK_VERSION)),
        'neither set falls back to home': ({}, str(Path.home() / 'AppData/Local/Android/Sdk/ndk' / NDK_VERSION)),
    }
    for name, (env, want) in cases.items():
        got = resolve(env)['ndk']
        if got != want:
            raise SystemExit(f'FAIL {name}: NDK={got} want {want}')
        print(f'PASS {name}: {got}')
    clang = resolve({'LOCALAPPDATA': local})['clang']
    want_clang = str(Path(local) / 'Android/Sdk/ndk' / NDK_VERSION / 'toolchains/llvm/prebuilt/windows-x86_64/bin/clang.exe')
    if clang != want_clang:
        raise SystemExit(f'FAIL Windows clang routing changed: {clang}')
    print('PASS windows-x86_64 clang.exe routing unchanged')
    print('PASS build_android.py imports without LOCALAPPDATA/ANDROID_NDK')


if __name__ == '__main__':
    main()
