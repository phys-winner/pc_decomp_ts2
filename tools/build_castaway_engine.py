"""Build libsimscs.so with the existing engine builder and all CS transforms.

Uses build_android's ABI, module compilation, renderer, cache and link pipeline;
there is no third copy of the PS/LS builder. All its options remain available.
The legacy/combined builder default is deliberately unchanged.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))


if __name__ == '__main__':
    sys.argv.insert(1, '--castaway-only')
    import build_android
    build_android.main()
