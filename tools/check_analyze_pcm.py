#!/usr/bin/env python3
"""Offline fixtures for tools/analyze_pcm.py (no device, no game assets).

    python -X utf8 -B tools/check_analyze_pcm.py

Synthetic s16le stereo captures cover: silence, identical stereo and
right-channel-only bursts, zero-crossing tones (sine and square), clipped
samples, a trailing half-frame, a long capture (streamed, bounded memory), a
timestamped burst at known positions (the "A/V" alignment role: reported times
must match the capture timeline) and rejection of invalid rates and WAV input.
"""
from __future__ import annotations

import json
import math
import struct
import subprocess
import sys
import tempfile
from pathlib import Path
from analyze_pcm import MAX_BURSTS

TOOLS = Path(__file__).resolve().parent
SCRIPT = TOOLS / 'analyze_pcm.py'
RATE = 48000
FAILURES: list[str] = []


def write_pcm(path: Path, frames) -> None:
    path.write_bytes(b''.join(struct.pack('<hh', l, r) for l, r in frames))


def run(pcm: Path, *extra: str) -> tuple[int, dict, str]:
    proc = subprocess.run([sys.executable, '-X', 'utf8', '-B', str(SCRIPT), str(pcm), *extra],
                          capture_output=True, text=True)
    return proc.returncode, json.loads(proc.stdout) if proc.stdout else {}, proc.stderr


def sine(freq: float, seconds: float, amp: int = 8000, phase: float = 0.0):
    n = int(RATE * seconds)
    return [round(amp * math.sin(2 * math.pi * freq * i / RATE + phase)) for i in range(n)]


def check(name: str, condition: bool, detail: str = '') -> None:
    print(f'{"PASS" if condition else "FAIL"} {name}{": " + detail if detail and not condition else ""}')
    if not condition:
        FAILURES.append(name)


def main() -> int:
    with tempfile.TemporaryDirectory(prefix='analyze-pcm-') as tmp:
        tmp = Path(tmp)

        # Silence: no bursts, no dominant frequency, and --expect-freq must fail.
        silence = tmp / 'silence.pcm'
        write_pcm(silence, [(0, 0)] * (RATE // 10))
        code, res, _ = run(silence)
        check('silence analyzed', code == 0 and res['frames'] == RATE // 10)
        check('silence has no bursts', res['bursts'] == [])
        check('silence has no dominant frequency', res['dominant_freq_hz'] is None)
        check('silence nonzero_pct is 0', res['nonzero_pct'] == 0.0)
        code, _, _ = run(silence, '--expect-freq', '440')
        check('silence fails --expect-freq', code != 0)

        # Identical stereo sine: one burst, L==R, zero-crossing tone identified.
        tone = tmp / 'sine440.pcm'
        samples = sine(440.0, 0.5)
        write_pcm(tone, zip(samples, samples))
        code, res, _ = run(tone, '--expect-freq', '440')
        check('stereo sine passes --expect-freq 440', code == 0)
        check('stereo sine frame count', res['frames'] == RATE // 2)
        check('stereo sine lr_identical', res['lr_identical'] is True)
        check('stereo sine max_amplitude', res['max_amplitude'] == 8000)
        check('stereo sine dominant 440+/-5', abs(res['dominant_freq_hz'] - 440.0) <= 5.0,
              str(res['dominant_freq_hz']))
        check('stereo sine one burst', len(res['bursts']) == 1)

        # Right channel only: either-channel activity, timestamps preserved.
        right = tmp / 'right-only.pcm'
        lead = [(0, 0)] * (RATE // 2)                       # 0.0-0.5 s silence
        burst = zip([0] * (RATE // 4), sine(1000.0, 0.25))  # 0.5-0.75 s right only
        tail = [(0, 0)] * (RATE // 4)                       # 0.75-1.0 s silence
        write_pcm(right, [*lead, *burst, *tail])
        code, res, _ = run(right, '--expect-freq', '1000')
        check('right-only analyzed', code == 0)
        check('right-only dominant 1000 (right channel)', abs(res['dominant_freq_hz'] - 1000.0) <= 5.0,
              str(res['dominant_freq_hz']))
        check('right-only lr not identical', res['lr_identical'] is False)
        check('right-only nonzero_pct ~25', 23.0 <= res['nonzero_pct'] <= 25.0,
              str(res['nonzero_pct']))
        check('right-only one burst', len(res['bursts']) == 1, json.dumps(res['bursts']))
        if res['bursts']:
            check('right-only burst start_s == 0.5', abs(res['bursts'][0]['start_s'] - 0.5) <= 1e-4,
                  str(res['bursts'][0]))
            check('right-only burst end_s == 0.75', abs(res['bursts'][0]['end_s'] - 0.75) <= 1e-4,
                  str(res['bursts'][0]))

        # Square wave with a silence gap: two bursts, fundamental identified.
        square = tmp / 'square440.pcm'
        period = RATE // 440
        wave = [8000 if (i % period) < period // 2 else -8000 for i in range(4800)]
        write_pcm(square, [*zip(wave, wave), *([(0, 0)] * 4800), *zip(wave, wave)])
        code, res, _ = run(square)
        check('square two bursts', code == 0 and len(res['bursts']) == 2)
        check('square dominant ~440', res['dominant_freq_hz'] is not None
              and abs(res['dominant_freq_hz'] - 440.0) <= 5.0, str(res['dominant_freq_hz']))

        # Clipped samples are counted, not treated as ordinary peaks.
        clip = tmp / 'clipped.pcm'
        write_pcm(clip, [(32767, -32768), (32767, -32768), (100, 100), (0, 0)])
        code, res, _ = run(clip)
        check('clipped counted', code == 0 and res['clipped_frames'] == 2
              and res['max_amplitude'] == 32768, json.dumps({k: res[k] for k in ('clipped_frames', 'max_amplitude')}))

        # Every possible partial stereo frame fails, including a partial-only file.
        trailing = tmp / 'trailing.pcm'
        for prefix in (b'', struct.pack('<hhhh', 1, 2, 3, 4)):
            for count in (1, 2, 3):
                trailing.write_bytes(prefix + b'\x01' * count)
                code, res, err = run(trailing)
                check(f'partial frame rejected ({len(prefix)}+{count} bytes)',
                      code != 0 and not res and f'{count} trailing byte(s)' in err
                      and 'incomplete s16le stereo frame' in err, err)

        # Alternating active/silent frames exceed the cap, with the last burst at EOF.
        many = tmp / 'many-bursts.pcm'
        total = MAX_BURSTS + 17
        many.write_bytes(struct.pack('<hhhh', 32767, -32768, 0, 0) * (total - 1)
                         + struct.pack('<hh', 32767, -32768))
        code, res, _ = run(many, '--gap-ms', '0')
        check('burst list bounded and omissions explicit', code == 0
              and len(res['bursts']) == res['burst_limit'] == MAX_BURSTS
              and res['burst_count'] == total and res['bursts_omitted'] == 17)
        check('totals beyond burst cap remain exact', res['frames'] == 2 * total - 1
              and res['clipped_frames'] == total and res['max_amplitude'] == 32768)
        check('first burst positions retained', res['bursts'][0]['start_s'] == 0
              and res['bursts'][-1]['start_s'] == round(2 * (MAX_BURSTS - 1) / RATE, 4))

        # Long capture stays fast and bounded (30 s, streamed in chunks).
        long_pcm = tmp / 'long.pcm'
        chunk = [(0, 0)] * (RATE * 5)
        burst_mid = [(0, 0)] * (RATE * 15) + list(zip(sine(500.0, 0.1), sine(500.0, 0.1)))
        with open(long_pcm, 'wb') as f:
            for _ in range(3):
                f.write(b''.join(struct.pack('<hh', l, r) for l, r in chunk))
            f.write(b''.join(struct.pack('<hh', l, r) for l, r in burst_mid))
        code, res, _ = run(long_pcm)
        check('long capture frames', code == 0 and res['frames'] == RATE * 30 + RATE // 10)
        check('long capture finds the burst', len(res['bursts']) == 1
              and abs(res['bursts'][0]['start_s'] - 30.0) <= 1e-4, json.dumps(res['bursts']))

        # Invalid rates and a WAV container are rejected.
        wave = tmp / 'container.wav'
        wave.write_bytes(b'RIFF' + struct.pack('<I', 4) + b'WAVE' + b'data' + struct.pack('<I', 0))
        proc = subprocess.run([sys.executable, '-X', 'utf8', '-B', str(SCRIPT), str(wave)],
                              capture_output=True, text=True)
        check('WAV container rejected', proc.returncode != 0 and 'WAV' in proc.stderr)
        proc = subprocess.run([sys.executable, '-X', 'utf8', '-B', str(SCRIPT), str(silence), '--rate', '0'],
                              capture_output=True, text=True)
        check('rate 0 rejected', proc.returncode != 0 and 'rate' in proc.stderr)

    if FAILURES:
        print(f'FAILED: {len(FAILURES)}: {", ".join(FAILURES)}')
        return 1
    print('PASS analyze_pcm offline fixtures')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
