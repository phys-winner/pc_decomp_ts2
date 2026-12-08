"""Compatibility entrypoint for the Castaway window differential."""
from pathlib import Path
import subprocess
import sys
if __name__ == '__main__':
    raise SystemExit(subprocess.call([sys.executable, '-B', str(Path(__file__).with_name('check_window_search.py')),
                                    '--game', 'castaway', *sys.argv[1:]]))
