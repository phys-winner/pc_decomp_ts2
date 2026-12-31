#!/usr/bin/env python3
"""Summarize raw s16le stereo PCM captures: frames, bursts, clipping, L==R, dominant tones.

    python -X utf8 -B tools/analyze_pcm.py capture.pcm [--rate 48000] [--expect-freq 1000]
    python -X utf8 -B tools/check_analyze_pcm.py   (synthetic fixtures, offline)

Independent implementation of the capture-analysis idea for the audio
investigation (origin: pc_decomp_ts2's analyze_pcm, adopted behaviour corrected;
see THIRD_PARTY_NOTICES.md). Corrections over that concept:
  * Sample positions are preserved: silence is never stripped before the
    spectral scan, so burst start/end seconds and the dominant frequency refer
    to the capture timeline (and to a synchronized video track, if any).
  * Activity is detected on either channel; the spectrum window uses the more
    active channel of the first burst.
  * Pure silence reports no dominant frequency instead of a scan artifact.
  * Input is streamed in bounded chunks, so long captures do not expand in
    Python memory, and the spectrum window is bounded as well.
  * Non-positive or absurd sample rates are rejected; a WAV container is
    rejected with a hint (only headerless PCM is analyzed); a trailing
    partial frame is rejected. Burst totals are exact; only the first 1024
    burst positions are stored (bursts_omitted reports the remainder).

The tool does not measure video skew: without synchronized video timing in the
file it can only report the PCM timeline itself.
"""
from __future__ import annotations

import argparse
import json
import math
import struct
import sys
from pathlib import Path

BYTES_PER_FRAME = 4                  # s16le stereo
DEFAULT_RATE = 48000
CHUNK_FRAMES = 1 << 16               # bounded reads: ~256 KiB per chunk
SPECTRUM_FRAMES = 4096               # bounded analysis window at the first burst
MAX_BURSTS = 1024                   # bounded result storage; total stays exact
MIN_WINDOW = 64
DEFAULT_GAP_MS = 10                  # silence that ends a burst
CLIP_LEVEL = 32767


def burst_gap_frames(rate: int, gap_ms: float) -> int:
    return max(1, int(rate * gap_ms / 1000.0))


def goertzel_power(samples, rate: int, freq: float) -> float:
    k = len(samples) * freq / rate
    omega = 2.0 * math.pi * k / len(samples)
    coeff = 2.0 * math.cos(omega)
    q1 = q2 = 0.0
    for s in samples:
        q0 = coeff * q1 - q2 + s
        q2 = q1
        q1 = q0
    return q1 * q1 + q2 * q2 - q1 * q2 * coeff


def dominant_freq(window_l, window_r, rate: int, threshold: int,
                  freq_min: float, freq_max: float) -> float | None:
    """Scan the fixed window at its capture position; use the more active channel."""
    active_l = sum(1 for v in window_l if abs(v) > threshold)
    active_r = sum(1 for v in window_r if abs(v) > threshold)
    samples = window_l if active_l >= active_r else window_r
    if len(samples) < MIN_WINDOW or max(active_l, active_r) == 0:
        return None
    coarse_step = max(1.0, (freq_max - freq_min) / 400.0)
    best_freq, best_pow = 0.0, -1.0
    steps = [coarse_step, 1.0, 0.25]
    for step in steps:
        lo = max(freq_min, best_freq - 5.0 * step) if best_pow > 0 else freq_min
        hi = min(freq_max, best_freq + 5.0 * step) if best_pow > 0 else freq_max
        f = lo
        while f <= hi:
            p = goertzel_power(samples, rate, f)
            if p > best_pow:
                best_pow, best_freq = p, f
            f += step
    return round(best_freq, 2)


def analyze(path: Path, rate: int, threshold: int = 0, gap_ms: float = DEFAULT_GAP_MS,
            freq_min: float = 20.0, freq_max: float = 2000.0) -> dict:
    size = path.stat().st_size
    trailing = size % BYTES_PER_FRAME
    if trailing:
        raise ValueError(f'{path}: {trailing} trailing byte(s) form an incomplete '
                         f's16le stereo frame (requires {BYTES_PER_FRAME} bytes)')
    frames = nonzero = clipped = 0
    max_amp = 0
    identical = True
    gap = burst_gap_frames(rate, gap_ms)
    bursts = []
    burst_count = 0

    def finish_burst():
        nonlocal burst_count
        burst_count += 1
        if len(bursts) < MAX_BURSTS:
            bursts.append({'start_s': round(burst_start / rate, 4),
                           'end_s': round(last_active / rate, 4)})

    in_burst = False
    burst_start = last_active = 0
    first_burst = -1                 # window position: SPECTRUM_FRAMES frames from here
    silent_run = 0
    window_l: list[int] = []
    window_r: list[int] = []
    with open(path, 'rb') as f:
        while True:
            data = f.read(CHUNK_FRAMES * BYTES_PER_FRAME)
            if not data:
                break
            usable = len(data) - (len(data) % BYTES_PER_FRAME)
            for i, (l, r) in enumerate(struct.iter_unpack('<hh', data[:usable])):
                index = frames + i
                loud = abs(l) > threshold or abs(r) > threshold
                if loud:
                    nonzero += 1
                    silent_run = 0
                    if not in_burst:
                        in_burst = True
                        burst_start = index
                        if first_burst < 0:
                            first_burst = index
                    last_active = index
                else:
                    if in_burst:
                        silent_run += 1
                        if silent_run >= gap:
                            finish_burst()
                            in_burst = False
                amp = max(abs(l), abs(r))
                if amp > max_amp:
                    max_amp = amp
                if amp >= CLIP_LEVEL:
                    clipped += 1
                if identical and l != r:
                    identical = False
                if first_burst >= 0 and index - first_burst < SPECTRUM_FRAMES:
                    window_l.append(l)
                    window_r.append(r)
            frames += usable // BYTES_PER_FRAME
    if in_burst:
        finish_burst()
    freq = dominant_freq(window_l, window_r, rate, threshold, freq_min, freq_max) \
        if nonzero else None
    return {
        'path': str(path),
        'rate': rate,
        'frames': frames,
        'duration_s': round(frames / rate, 4) if rate else 0.0,
        'nonzero_pct': round(100.0 * nonzero / frames, 2) if frames else 0.0,
        'max_amplitude': max_amp,
        'clipped_frames': clipped,
        'lr_identical': identical,
        'bursts': bursts,
        'burst_count': burst_count,
        'burst_limit': MAX_BURSTS,
        'bursts_omitted': burst_count - len(bursts),
        'dominant_freq_hz': freq,
        'trailing_bytes': trailing,
    }


def check_rate(rate: int) -> None:
    if rate <= 0 or rate > 768000:
        raise SystemExit(f'invalid sample rate {rate}: pass a positive rate up to 768000 Hz')


def check_container(path: Path) -> None:
    with open(path, 'rb') as f:
        head = f.read(12)
    if len(head) >= 12 and head[:4] == b'RIFF' and head[8:12] == b'WAVE':
        raise SystemExit(f'{path} looks like a WAV container; extract raw s16le PCM first')


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('pcm', type=Path, help='raw s16le stereo PCM file')
    parser.add_argument('--rate', type=int, default=DEFAULT_RATE)
    parser.add_argument('--threshold', type=int, default=0,
                        help='samples with |v| <= threshold count as silence (default 0)')
    parser.add_argument('--gap-ms', type=float, default=DEFAULT_GAP_MS,
                        help='silence that ends a burst (default 10 ms)')
    parser.add_argument('--freq-min', type=float, default=20.0)
    parser.add_argument('--freq-max', type=float, default=2000.0)
    parser.add_argument('--expect-freq', type=float, default=None,
                        help='fail if the dominant frequency differs by more than --tol')
    parser.add_argument('--tol', type=float, default=5.0)
    args = parser.parse_args(argv)

    check_rate(args.rate)
    if not args.pcm.is_file():
        raise SystemExit(f'{args.pcm}: no such file')
    check_container(args.pcm)
    try:
        result = analyze(args.pcm, args.rate, args.threshold, args.gap_ms,
                         args.freq_min, args.freq_max)
    except ValueError as exc:
        print(f'error: {exc}', file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2))
    if args.expect_freq is not None:
        freq = result['dominant_freq_hz']
        if freq is None or abs(freq - args.expect_freq) > args.tol:
            print(f'FAIL: dominant_freq_hz={freq} outside {args.expect_freq} +/- {args.tol}',
                  file=sys.stderr)
            return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
