"""Check Zig flag policy and cross-process slot exclusion without compiling C."""
from contextlib import nullcontext
import os
from pathlib import Path
import subprocess
import sys
import time
import tempfile
from unittest.mock import patch

import zig_build


def main():
    with patch.object(zig_build.subprocess, "run") as called, \
            patch.object(zig_build, "compile_slot", nullcontext):
        for flags, options, expected in (
                (["-O2"], {}, "-g0"),
                (["-O2", "-gz=zlib"], {}, "-g0"),
                (["-O1", "-g"], {}, "-g"),
                (["-O2", "-gcodeview"], {}, "-gcodeview"),
                (["-O2"], {"debug_info": True}, "-g"),
                (["-O2", "-g"], {"debug_info": False}, "-g0")):
            with patch.dict(os.environ, {"ZIG_JOBS_MAX": "1"}):
                zig_build.run(["zig", "cc", *flags], check=True, **options)
            command = called.call_args.args[0]
            assert command[-1] == expected, command
            assert all(flag in command for flag in flags), command
            assert command[:3] == ["zig", "cc", "-UNDEBUG"], command
            assert called.call_args.kwargs == {"check": True}
        for named in ("-DNDEBUG", "-DNDEBUG=1", "-UNDEBUG"):
            zig_build.run(["zig", "cc", "-O2", named], check=True)
            assert called.call_args.args[0] == ["zig", "cc", "-O2", named, "-g0"]
        zig_build.run(["clang", "-O2"], check=True)
        assert called.call_args.args[0] == ["clang", "-O2"]

    with tempfile.TemporaryDirectory(prefix="zig-lock-test-") as scratch:
        worker = ("import zig_build, time; "
                  "slot=zig_build.compile_slot(); slot.__enter__(); "
                  "print('locked', flush=True); time.sleep(60)")
        env = dict(os.environ, ZIG_JOBS_MAX="1", TEMP=scratch, TMP=scratch, TMPDIR=scratch)
        cwd = Path(__file__).resolve().parent
        first = subprocess.Popen([sys.executable, "-c", worker], cwd=cwd, env=env,
                                 stdout=subprocess.PIPE, text=True)
        second = None
        try:
            assert first.stdout.readline().strip() == "locked"
            second = subprocess.Popen([sys.executable, "-c",
                                       "import zig_build; "
                                       "slot=zig_build.compile_slot(); slot.__enter__()"],
                                      cwd=cwd, env=env)
            time.sleep(0.5)
            assert second.poll() is None, "second process bypassed the slot lock"
            first.terminate()
            first.wait(timeout=5)
            assert second.wait(timeout=5) == 0, "lock was not released after owner exit"
            # Two slots permit a second process while the first still owns slot 0.
            first = subprocess.Popen([sys.executable, "-c", worker], cwd=cwd, env=env,
                                     stdout=subprocess.PIPE, text=True)
            assert first.stdout.readline().strip() == "locked"
            with patch.dict(os.environ, {"ZIG_JOBS_MAX": "2"}), \
                    patch.object(zig_build.tempfile, "gettempdir", return_value=scratch):
                with zig_build.compile_slot():
                    assert first.poll() is None
        finally:
            for process in (first, second):
                if process is not None and process.poll() is None:
                    process.terminate()
                    process.wait(timeout=5)
    print("PASS: debug policy, live C asserts, unchanged compiler flags, process exclusion, crash release, two slots")


if __name__ == "__main__":
    main()
