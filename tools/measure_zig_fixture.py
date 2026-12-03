"""Sequential resolver compile RSS measurements (requires optional psutil).

Uses existing generated sources; never regenerates the router. Each variant
compiles and runs the full resolver check, including the original PE oracle.
"""
import argparse
import json
import sys
import threading
import time

import psutil
import check_castaway_resolver as resolver
import zig_build


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--variant", choices=("O2-debug", "O2-g0", "O1-g0"), required=True)
    args = parser.parse_args()
    original = zig_build.run
    measurements = []

    def measured(command, *pos, **kwargs):
        stop = threading.Event()
        peak = [0]
        parent = psutil.Process()

        def sample():
            while not stop.is_set():
                total = 0
                for process in parent.children(recursive=True):
                    try:
                        total += process.memory_info().rss
                    except (psutil.NoSuchProcess, psutil.AccessDenied):
                        pass
                peak[0] = max(peak[0], total)
                stop.wait(0.2)

        thread = threading.Thread(target=sample, daemon=True)
        thread.start()
        started = time.monotonic()
        try:
            return original(command, *pos, debug_info=args.variant.endswith("debug"), **kwargs)
        finally:
            elapsed = time.monotonic() - started
            stop.set()
            thread.join()
            measurements.append(dict(variant=args.variant, peak_MiB=round(peak[0] / 2**20, 1),
                                     compile_seconds=round(elapsed, 2)))

    zig_build.run = measured
    sys.argv = [sys.argv[0], "--no-generate", "--fixture-opt",
                "1" if args.variant.startswith("O1") else "2"]
    result = "FAIL"
    try:
        resolver.main()
        result = "PASS" if measurements else "SKIP"
    finally:
        for row in measurements:
            row["check"] = result
            print(json.dumps(row), flush=True)


if __name__ == "__main__":
    main()
