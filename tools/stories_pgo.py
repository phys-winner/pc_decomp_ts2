"""Profile-guided optimisation of the Pet Stories and Life Stories lifted modules.

Legacy and Castaway take build/pgo/legacy.profdata in build_android.py. The Stories have
their own profiles, build/pgo/petstories.profdata and build/pgo/lifestories.profdata, used when present.
STORIES_PGO=off builds without a profile, STORIES_PGO=generate builds an instrumented module (write
it with the script command 'profile'), any other value names a .profdata file.
STORIES_PGO_PS / STORIES_PGO_LS override the choice per edition, so a sharing
generation can freeze two different custom profiles and their adjacent hot lists.
"""
import os
from pathlib import Path

NAMES = {'PS': 'petstories', 'LS': 'lifestories'}


def profile(build, edition):
    """The .profdata file of this build, 'generate', or None."""
    choice = os.environ.get('STORIES_PGO_' + edition, os.environ.get('STORIES_PGO', '')).strip()
    if choice in ('off', '0'):
        return None
    if choice == 'generate':
        return choice
    if choice:
        path = Path(choice).resolve()
        if not path.is_file():
            raise SystemExit(f'STORIES_PGO names a missing profile: {path}')
        return path
    import stories_pgo_transfer
    path = stories_pgo_transfer.directory(build.ROOT) / (NAMES[edition] + '.profdata')
    return path if path.is_file() else None


def compile_flags(build, edition):
    path = profile(build, edition)
    if path is None:
        return []
    if path == 'generate':
        return ['-fprofile-instr-generate']
    # The digest joins the flags, so objects follow a new profile.
    flags = ['-fprofile-instr-use=' + path.as_posix(), '-DVOID_PGO_PROFILE_' + build.sha_file(path)[:16]]
    if build.TARGET.startswith('aarch64'):
        flags.append('-fsplit-machine-functions')             # as in build_android.py
    listing = path.with_suffix('.hot.txt')
    if listing.is_file():
        flags.append('-DVOID_PGO_HOT_' + build.sha_file(listing)[:16])
    return flags


def verify(build, edition, jobs, out, workers):
    """Fails when the profile no longer matches the lifted code (pgo_profile.py)."""
    path = profile(build, edition)
    if path not in (None, 'generate'):
        import pgo_profile
        pgo_profile.verify(build.CLANG, build.TOOLCHAIN / 'bin/llvm-profdata.exe', path, jobs, build.ROOT,
                           out / 'pgo-profile.json', workers, edition=edition)


def link_flags(build, edition):
    return ['-fprofile-instr-generate'] if profile(build, edition) == 'generate' else []


def hot_functions(build, edition):
    """Names that keep -O2 (tools/make_hot_functions.py), or None: no cold marking."""
    if profile(build, edition) == 'generate':
        return None
    import register_sync
    return register_sync.hot_names(edition, build.ROOT)
