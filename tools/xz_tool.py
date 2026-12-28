"""The one place that finds XZ Utils: $XZ, the PATH, then Git for Windows (ucrt64 since Git 2.56, mingw64 before)."""
from functools import lru_cache
import os
from pathlib import Path
import shutil
import subprocess

MINIMUM = 50040002   # 5.4: the ARM64 branch filter; Python's lzma module lacks it
GIT = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Git"


def candidates():
    return [os.environ.get("XZ"), shutil.which("xz"), *(str(GIT / folder / "bin/xz.exe") for folder in ("ucrt64", "mingw64"))]


@lru_cache(maxsize=None)
def find():
    for candidate in candidates():
        if candidate and Path(candidate).is_file():
            result = subprocess.run([candidate, "--robot", "--version"], capture_output=True, text=True)
            number = next((int(line.split("=")[1]) for line in result.stdout.splitlines() if line.startswith("XZ_VERSION=")), 0)
            if result.returncode == 0 and number >= MINIMUM:
                return candidate
    raise SystemExit("xz 5.4 or newer is needed (XZ Utils; Git for Windows has one in ucrt64/bin or mingw64/bin)")
