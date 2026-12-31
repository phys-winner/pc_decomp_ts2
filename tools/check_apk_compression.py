"""Exercise real XZ streams, cache hits and failure cleanup with bounded engine reads."""
import hashlib
import io
from pathlib import Path
import subprocess
import tempfile
from unittest.mock import patch

import build_game_apk as apk


def main():
    tool = apk.xz_tool()
    block = 16 << 10
    data = bytes(range(256)) * 129 + b'last partial ARM block!'
    with tempfile.TemporaryDirectory(prefix='s2-apk-compress-') as directory:
        root = Path(directory)
        library = root / 'engine.so'
        library.write_bytes(data)
        original_read_bytes = Path.read_bytes

        def bounded_read_bytes(path):
            assert path != library, 'whole engine read'
            return original_read_bytes(path)
        with patch.object(apk, 'CHUNK', block), patch.object(apk, 'NATIVE_XZ', root / 'cache'):
            for bcj in ('arm64', 'armthumb'):
                for low_memory in (False, True):
                    if low_memory:
                        with patch.object(Path, 'read_bytes', bounded_read_bytes):
                            result = apk.compress_library(library, bcj, low_memory=True)
                    else:
                        result = apk.compress_library(library, bcj)
                    packed, digest, size, parts = result
                    sizes = list(map(int, parts.split(',')))
                    assert size == len(data) and digest == hashlib.sha256(data).hexdigest()
                    assert len(sizes) == 3 and sum(sizes) == packed.stat().st_size
                    with packed.open('rb') as source:
                        for length in sizes:
                            stream = source.read(length)
                            assert stream.startswith(b'\xfd7zXZ\0')
                    decoded = subprocess.check_output([tool, '--decompress', '--stdout', str(packed)])
                    assert decoded == data
                    # Resolving/hashing the encoder and reading its recipe stamp are
                    # cache validation; a hit must still spawn no encoder or decoder.
                    with patch.object(apk.subprocess, 'Popen', side_effect=AssertionError('cache subprocess')), \
                         patch.object(apk.subprocess, 'run', side_effect=AssertionError('cache recompressed')), \
                         patch.object(Path, 'read_bytes', bounded_read_bytes):
                        assert apk.compress_library(library, bcj, low_memory=low_memory) == result

            changed = root / 'changed.so'
            changed.write_bytes(data)
            original_open = Path.open
            reads = 0

            def changing_open(path, *args, **kwargs):
                nonlocal reads
                if path == changed and args and args[0] == 'rb':
                    reads += 1
                    return io.BytesIO(data if reads == 1 else b'X' + data[1:])
                return original_open(path, *args, **kwargs)

            with patch.object(Path, 'open', changing_open):
                try:
                    apk.compress_library(changed, low_memory=True)
                except RuntimeError as error:
                    assert 'changed while compressing' in str(error)
                else:
                    raise AssertionError('changed source published')
            assert not list((root / 'cache').glob('changed.so.*'))
            try:
                apk.compress_library(library, 'not-a-filter', low_memory=True)
            except (BrokenPipeError, subprocess.CalledProcessError):
                pass
            else:
                raise AssertionError('failed compressor accepted')
            assert not list((root / 'cache/not-a-filter').glob('*'))
    print('PASS XZ: both BCJ filters, three independent streams, exact bytes, streaming/cache reads, changed-source refusal, failed-child cleanup')


if __name__ == '__main__':
    main()
