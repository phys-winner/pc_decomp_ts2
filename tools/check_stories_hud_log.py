"""PS/LS HUD visibility flips must be logged once per flip, outside any limiter (build/gen114/hudlog/RESULT.md).

Device row P7 proves "no action icons during cutscenes" from `[stories-cutscene] <ed> original HUD visible=0|1`.
In render round 8 the `visible=1` line was missing in two of three PS runs: the only sampler ran inside the action
icon paint hook, so a flip while no icon painted was never seen. android/host/stories_features.c now samples the flag
in hud_sample(), from the icon hook and once per outermost UI paint (sub_006CA77E). This check fails if
  - the log line is not emitted exactly once in the file, inside hud_sample(), guarded only by a change test against
    hud_last (no counter / static budget / modulo / time gate in front of it),
  - the line text changes (device scripts and relplan/rd.py match `stories-cutscene` and `HUD visible=`),
  - the outermost sub_006CA77E hook stops calling hud_sample() when drawing_depth returns to 0, or calls it only
    from the action icon path,
  - void_log (android/host/log_queue.inc) gains a rate limiter or suppression,
  - the icon hook stops using hud_visible() or hud_visible() stops delegating to hud_sample().

    python tools/check_stories_hud_log.py
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "android/host/stories_features.c"
LOGQ = ROOT / "android/host/log_queue.inc"
RD = ROOT / "build/gen114/relplan/rd.py"
failures = []


def fail(message):
    failures.append(message)
    print("FAIL", message)


def ok(message):
    print("ok  ", message)


def function_body(text, name):
    match = re.search(r"^(?:static\s+)?[\w\s\*]+?\b" + re.escape(name) + r"\s*\([^)]*\)\s*\n?\{", text, re.M)
    if not match:
        return None
    depth, index = 0, match.end() - 1
    for index in range(match.end() - 1, len(text)):
        if text[index] == "{":
            depth += 1
        elif text[index] == "}":
            depth -= 1
            if depth == 0:
                return text[match.end():index]
    return None


def main():
    text = SRC.read_text(encoding="utf-8").replace("\r\n", "\n")
    code = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    code = re.sub(r"//[^\n]*", "", code)
    logs = [m for m in re.finditer(r'void_log\(\s*"[^"]*HUD visible=', code)]
    if len(logs) != 1:
        fail("expected exactly one HUD visible log call, found %d" % len(logs))
        return
    ok("one HUD visible log call")
    line = code[logs[0].start():code.index(";", logs[0].start())]
    if '"[stories-cutscene] %s original HUD visible=%d game=%08X controls=%08X id=%08X"' not in line:
        fail("log text changed: " + line[:160])
    else:
        ok("log text unchanged")
    sample = function_body(code, "hud_sample")
    if sample is None or "HUD visible=" not in sample:
        fail("the log call is not inside hud_sample()")
        return
    ok("log call lives in hud_sample()")
    before = sample[:sample.rindex("void_log(", 0, sample.index("HUD visible="))]
    guard = re.search(r"if\s*\(\s*hud_last\s*!=\s*visible\s*\)\s*\{\s*hud_last\s*=\s*visible\s*;\s*$", before)
    if not guard:
        fail("log must sit directly under `if(hud_last!=visible) { hud_last=visible;`")
    else:
        ok("log guarded by the change test only")
    tail = before[:guard.start()] if guard else before
    if re.search(r"\+\+|notes|budget|%\s*\d|clock_gettime|rate|limit|count", tail[tail.rfind("visible="):]):
        fail("a counter/limiter/time gate sits between the visible computation and the flip log")
    if not re.search(r"static\s+int\s+hud_last\s*=\s*-1\s*;", code):
        fail("hud_last must be a file-level static int starting at -1 (first sample is a flip)")
    else:
        ok("hud_last starts at -1")
    visible = function_body(code, "hud_visible")
    if visible is None or "hud_sample(" not in visible:
        fail("hud_visible() must delegate to hud_sample()")
    else:
        ok("hud_visible() delegates to hud_sample()")
    outer = function_body(code, "sub_006CA77E")
    if outer is None:
        fail("sub_006CA77E hook missing")
    else:
        after = outer[outer.index("--drawing_depth"):] if "--drawing_depth" in outer else ""
        depth0 = re.search(r"if\s*\(\s*!drawing_depth\s*\)\s*\{(.*)", after, re.S)
        if not depth0 or "hud_sample(" not in depth0.group(1) or "g_ecx" not in outer.split("ORIGINAL")[0]:
            fail("outermost sub_006CA77E must sample the HUD (window saved from g_ecx before ORIGINAL, call under !drawing_depth)")
        else:
            ok("outermost UI paint samples the HUD independent of icons")
    icon = function_body(code, "sub_006CA0FB")
    if icon is None or "hud_visible(" not in icon:
        fail("action icon hook must keep using hud_visible()")
    else:
        ok("action icon hook uses hud_visible()")
    queue = LOGQ.read_text(encoding="utf-8")
    vlog = function_body(queue, "log_va") or ""
    wrapper = function_body(queue, "void_log") or ""
    if re.search(r"rate|limit|suppress|throttle|drop_dup|repeat", vlog + wrapper, re.I):
        fail("void_log gained a rate limiter or suppression")
    else:
        ok("void_log has no limiter")
    if RD.is_file() and "stories-(movie|display|startup|cutscene|loading)" not in RD.read_text(encoding="utf-8"):
        fail("relplan/rd.py no longer watches stories-cutscene lines")


main()
if failures:
    print("FAILED (%d)" % len(failures))
    sys.exit(1)
print("PASS")
