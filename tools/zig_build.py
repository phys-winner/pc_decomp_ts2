"""Memory-conscious host Zig builds; run() otherwise behaves like subprocess.run.

ZIG_JOBS_MAX controls machine-wide cooperating compile slots (default: 1).
Locks live in the host temporary directory and are released by the OS on exit.
Explicit -g flags or debug_info=True retain debug info; other Zig builds use -g0.
zig cc defines NDEBUG by itself from -O1 up, unlike clang and gcc. C asserts are the
point of these fixtures, so NDEBUG is undefined unless the command names it.
"""
from contextlib import contextmanager
import errno
import os
import re
from pathlib import Path
import subprocess
import tempfile
import time


@contextmanager
def compile_slot():
    jobs = int(os.environ.get("ZIG_JOBS_MAX", "1"))
    if jobs < 1:
        raise ValueError("ZIG_JOBS_MAX must be a positive integer")
    while True:
        for slot in range(jobs):
            path = Path(tempfile.gettempdir()) / f"sims2-host-zig-{slot}.lock"
            fd = os.open(path, os.O_CREAT | os.O_RDWR, 0o600)
            acquired = False
            try:
                if os.name == "nt":
                    import msvcrt
                    # Lock a byte beyond EOF: no initialization race or truncation.
                    msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                acquired = True
            except OSError as exc:
                if exc.errno not in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
                    raise
            finally:
                if not acquired:
                    os.close(fd)
            if acquired:
                try:
                    yield
                finally:
                    # Closing releases the lock, including on exceptions.
                    os.close(fd)
                return
        time.sleep(0.2)


def run(args, *popenargs, debug_info=None, **kwargs):
    """Run a command, serializing Zig cc and disabling implicit debug info.

    Non-Zig commands pass through unchanged, so configurable --cc callers can
    use this helper with clang/gcc too. Existing subprocess.run kwargs work.
    """
    is_zig = (not isinstance(args, (str, bytes)) and len(args) >= 2
              and Path(args[0]).name.lower() in ("zig", "zig.exe")
              and args[1] == "cc")
    if not is_zig:
        return subprocess.run(args, *popenargs, **kwargs)
    command = list(args)
    if not any(re.match(r"^-[DU]NDEBUG(?:=|$)", str(flag)) for flag in command[2:]):
        command.insert(2, "-UNDEBUG")
    explicit_debug = any(re.match(
        r"^-g(?:$|[0-9]|gdb|dwarf|codeview|line-tables-only|line-directives-only|modules|full|used)",
        str(flag)) for flag in command[2:])
    if debug_info is False or (debug_info is None and not explicit_debug):
        command.append("-g0")
    elif debug_info is True and not explicit_debug:
        command.append("-g")
    with compile_slot():
        return subprocess.run(command, *popenargs, **kwargs)
