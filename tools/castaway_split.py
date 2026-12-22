"""Opt-in Castaway root selection; extraction/updates belong to native_graph."""
import json
from pathlib import Path
import native_graph


def add_arguments(parser):
    parser.add_argument('--split-castaway', action='store_true',
                        help='Legacy-only libsims2 + CS-only libsimscs via the native graph (default off)')
    for abi in ('arm64', 'arm32'):
        parser.add_argument('--castaway-library-' + abi, type=Path,
                            help='Existing isolated libsimscs.so for --split-castaway')


def libraries(args, abis, root, parser):
    explicit = {abi: getattr(args, 'castaway_library_' + abi) for abi in abis}
    any_explicit = args.castaway_library_arm64 or args.castaway_library_arm32
    if any_explicit and not args.split_castaway:
        parser.error('--castaway-library-* requires --split-castaway')
    if not args.split_castaway:
        return {}
    if args.no_castaway or args.java_only or args.push_lib:
        parser.error('--split-castaway cannot be mixed with --no-castaway, --java-only or --push-lib')
    if any_explicit and not all(explicit.values()):
        parser.error('Provide a Castaway library for every requested ABI')
    return {abi: (explicit[abi] or root / 'build' / (abi + '-castaway') / 'libsimscs.so').resolve()
            for abi in abis}


def validate(path, abi, edition):
    path = Path(path)
    expected = 'libsimscs.so' if edition == 'castaway' else 'libsims2.so'
    if path.name != expected:
        raise ValueError(f'{edition}: expected root filename {expected}')
    native_graph.elf_info(path, abi)
    receipt = json.loads(path.with_name(path.name + '.edition.json').read_text(encoding='utf-8'))
    modules = ['ijl15', 'castaway'] if edition == 'castaway' else ['sims2', 'ijl15']
    if (receipt.get('format') != 1 or receipt.get('edition') != edition or receipt.get('abi') != abi
            or receipt.get('modules') != modules or receipt.get('sha256') != native_graph.sha(path)):
        raise ValueError(f'{edition}: root does not match its edition build receipt')
