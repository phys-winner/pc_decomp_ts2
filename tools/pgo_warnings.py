"""What clang says about a profile when one translation unit is compiled with it.

A source override may not make the profile fit worse than the same unit without it. The number itself
belongs to the profile and to hooks of other functions in the unit, so the checks compare the two builds
and print it. A profile that fits no function of the unit proves nothing and fails.
"""
import re

OUT_OF_DATE = re.compile(r'warning: profile data may be out of date: of (\d+) functions?, (\d+) (?:has|have) mismatched data '
                         r'that will be ignored \[-Wprofile-instr-out-of-date\]\n')
UNTRAINED = re.compile(r'warning: no profile data available for file "[^"\n]*" \[-Wprofile-instr-unprofiled\]\n')


def mismatches(stderr):
    """(functions whose profile record is ignored, the unit is not in the profile); any other diagnostic fails."""
    rest = re.sub(r'\d+ warnings? generated\.\n', '', stderr)
    stale, untrained = OUT_OF_DATE.search(rest), UNTRAINED.search(rest)
    rest = UNTRAINED.sub('', OUT_OF_DATE.sub('', rest))
    assert not rest.strip(), rest
    assert not stale or int(stale[2]) < int(stale[1]), f'the profile is out of date for the whole unit: {stale[0]}'
    return int(stale[2]) if stale else 0, bool(untrained)


def used(profile, found):
    """What a check may claim about the profile of a compile whose diagnostics are found."""
    return f'with production PGO ({found[0]} stale profile records)' if profile.is_file() else 'without profile'
