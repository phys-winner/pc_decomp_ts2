"""ABI selection local to Pet Stories builders; shared build defaults stay intact."""
def configure_abi(build, abi):
    if abi not in ('arm64', 'arm32'):
        raise ValueError(abi)
    if not hasattr(build, '_petstories_arm64_flags'):
        build._petstories_arm64_flags = {name: list(getattr(build, name)) if isinstance(getattr(build, name), list) else getattr(build, name)
            for name in ('TARGET', 'COMMON', 'GENERATED_FLAGS', 'HOST_FLAGS', 'MOJO_FLAGS')}
    if abi == 'arm64':
        for name, value in build._petstories_arm64_flags.items():
            setattr(build, name, list(value) if isinstance(value, list) else value)
        return
    build.TARGET = f'armv7a-linux-androideabi{build.API}'
    build.COMMON = ['--target=' + build.TARGET, '-mthumb', '-mfpu=neon',
        '-fno-strict-aliasing', '-fwrapv', '-fvisibility=hidden', '-fPIC',
        '-ffp-contract=off', '-fno-math-errno', '-g0', '-ffunction-sections']
    build.GENERATED_FLAGS = build.COMMON + ['-O2', '-w', '-DRECOMP_GENERATED_CODE',
        '-Iandroid/runtime', '-fmax-type-align=1'] + build.DENSITY_FLAGS
    build.HOST_FLAGS = build.COMMON + ['-O2', '-std=gnu11', '-Wall',
        '-Wno-unused-function', '-Wno-unused-variable', '-D_FILE_OFFSET_BITS=64',
        '-DRECOMP_TRACE', '-Iandroid/runtime', '-Iandroid/host'] + build.density_runtime_flags('arm32')
    build.MOJO_FLAGS = build.COMMON + ['-O2', '-w', '-DMOJOSHADER_FLIP_RENDERTARGET',
        '-DMOJOSHADER_DEPTH_CLIPPING', '-DSUPPORT_PROFILE_HLSL=0', '-DSUPPORT_PROFILE_ARB1=0',
        '-DSUPPORT_PROFILE_ARB1_NV=0', '-DSUPPORT_PROFILE_METAL=0', '-DSUPPORT_PROFILE_SPIRV=0',
        '-DSUPPORT_PROFILE_GLSPIRV=0', '-DSUPPORT_PROFILE_GLSL120=0',
        '-I' + build.MOJO_DIR, '-Iandroid/runtime']

def android_abi(abi):
    return 'armeabi-v7a' if abi == 'arm32' else 'arm64-v8a'
