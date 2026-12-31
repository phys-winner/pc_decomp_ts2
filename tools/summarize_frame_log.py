"""Summarize existing GLES window statistics without inventing frame percentiles.

python tools/summarize_frame_log.py baseline.log candidate.log --start-frame 6000
Only whole logged windows inside the requested frame range are included.
Query/upload windows are retained independently; their boundaries differ from GL.

Optional performance/pressure export over the same logs (idea from the iOS
port's five-second perf logger; see THIRD_PARTY_NOTICES.md; offline export of
existing counters, no runtime polling):

python tools/summarize_frame_log.py session.sims2.log --export-csv session.csv

One row per recorded item: kind=tick rows come from [iostat] reporter lines
(sec: logged elapsed seconds since the reporter's session start, including
silent ticks; main_cpu: the interval's main-thread CPU seconds), kind=mem rows
from [mem] lines joined only to a tick with the same elapsed time (rss/swap: the process's
VmRSS/VmSwap; guest committed/resident: the guest address window; heap
footprint/peak: the guest Win32 heaps; host malloc: the host allocator's live
bytes; gpu_*: the renderer's GL object bookkeeping), kind=frame rows from [gl]
windows (fps, frames_first/last, wall_ms). [gl] windows carry no timestamps,
so their sec stays empty; the Android engine does not log available memory or
thermal state, so none are fabricated. Legacy records without elapsed time
have empty sec and unjoined memory rows. A restarted engine starts a new session.
"""
import argparse
import json
from pathlib import Path
import re
import tempfile

NUMBER = r'[-+0-9.eE]+'
FRAME = re.compile(
    r'\[gl\] frame (?P<frame>\d+): (?P<fps>' + NUMBER + r') fps; per frame '
    r'(?P<wall_ms>' + NUMBER + r') ms wall, (?P<cpu_ms>' + NUMBER + r') ms cpu'
    r'(?:, (?P<render_ms>' + NUMBER + r') ms render \((?P<rt_wait_ms>' + NUMBER +
    r') ms waited, (?P<syncs>' + NUMBER + r') syncs\))?, '
    r'(?P<machine_wait_ms>' + NUMBER + r') ms machine wait, (?P<draws>' + NUMBER +
    r') draws, (?P<swap_ms>' + NUMBER + r') ms swap; cadence max (?P<cadence_max_ns>\d+) ns, '
    r'over90 (?P<over90>\d+)/(?P<frames>\d+)(?:; gpu (?P<gpu_ms>' + NUMBER + r') ms)?')
QUERY = re.compile(
    r'\[rt\] queries per frame: (' + NUMBER + r') occlusion, (' + NUMBER +
    r') event, (' + NUMBER + r') pending; (' + NUMBER + r') handed over, (' + NUMBER +
    r') cached, (' + NUMBER + r') answered unasked; (' + NUMBER + r') ms asleep')
BUFFER = re.compile(r'\[d3d9\] buffers: (' + NUMBER + r') uploads, (' + NUMBER +
                    r') KB per frame \((' + NUMBER + r') KB outside the written ranges in full uploads\)')
OUTLIER = re.compile(
    r'\[gl-frame\] frame (?P<frame>\d+) mono (?P<mono_ns>\d+) cadence (?P<cadence_ns>\d+) '
    r'gamecpu (?P<cpu_ns>\d+) rendercpu (?P<render_ns>\d+) machinewait (?P<machine_wait_ns>\d+) '
    r'queuewait (?P<rt_wait_ns>\d+) syncs (?P<syncs>\d+) swap (?P<swap_ns>\d+) draws (?P<draws>\d+)')
RESOURCE_MODE = re.compile(r'\[resource-skip\] (?P<mode>on|off) rows (?P<rows>\d+) '
                           r'batches (?P<batches>\d+) dispatch (?P<dispatch>.*)')
IOSTAT = re.compile(r'\[iostat\] (?P<interval>' + NUMBER + r') s main cpu (?P<main_cpu>' + NUMBER + r') \|')
ELAPSED = re.compile(r'\belapsed (?P<seconds>' + NUMBER + r') s\b')
SESSION_START = re.compile(r'\[void\] The Sims 2 .* host:')
MEM = re.compile(r'\[mem\] rss (?P<rss>' + NUMBER + r') MB swap (?P<swap>' + NUMBER + r') MB \| '
                 r'guest committed (?P<guest_committed>' + NUMBER + r') resident (?P<guest_resident>' + NUMBER +
                 r') heaps \d+ footprint (?P<heap_footprint>' + NUMBER + r') peak (?P<heap_peak>' + NUMBER + r') MB '
                 r'\(freed pages returned [-+0-9.eE]+ MB\) guest live [-+0-9.eE]+ MB blocks \d+ \| '
                 r'host malloc (?P<host_malloc>' + NUMBER + r') MB \| '
                 r'gl textures \d+ (?P<gpu_texture>' + NUMBER + r') MB surfaces \d+ (?P<gpu_surface>' + NUMBER +
                 r') MB buffers \d+ (?P<gpu_buffer>' + NUMBER + r') MB')


def session_lines(text):
    """Number launches from zero, including logs starting partway through a launch."""
    last_frame, segment = None, 0
    started = False
    for line_number, line in enumerate(text.splitlines(), 1):
        if SESSION_START.search(line):
            if started:
                segment += 1
            started, last_frame = True, None
        window, sample = FRAME.search(line), OUTLIER.search(line)
        observed = window or sample
        if observed:
            frame = int(observed['frame'])
            if last_frame is not None and frame < last_frame:
                segment += 1
            last_frame, started = frame, True
        elif not started and (IOSTAT.search(line) or MEM.search(line)):
            started = True
        yield line_number, line, segment, window, sample


def parse(text):
    windows, resources = [], []
    last_frame, previous = None, 0
    for line_number, line, segment, match, _ in session_lines(text):
        if segment != previous:
            last_frame, previous = None, segment
        if match:
            fields = match.groupdict()
            item = {key: (None if value is None else int(value) if key in
                    ('frame', 'cadence_max_ns', 'over90', 'frames') else float(value))
                    for key, value in fields.items()}
            last_frame = item['frame']
            item.update(segment=segment, line=line_number,
                        first_frame=item['frame'] - item['frames'] + 1)
            windows.append(item)
            continue
        match = QUERY.search(line)
        if match:
            keys = ('occlusion', 'event', 'pending', 'recorded', 'cached', 'answered_idle', 'sleep_ms')
            resources.append(dict(kind='queries', line=line_number, segment=segment,
                                  after_frame=last_frame, **dict(zip(keys, map(float, match.groups())))))
        match = BUFFER.search(line)
        if match:
            keys = ('uploads', 'kb', 'spare_kb')
            resources.append(dict(kind='uploads', line=line_number, segment=segment,
                                  after_frame=last_frame, **dict(zip(keys, map(float, match.groups())))))
    return windows, resources


def parse_outliers(text):
    outliers, modes = [], []
    last_frame, previous, mode = None, 0, None
    for line_number, line, segment, window, sample in session_lines(text):
        if segment != previous:
            last_frame, previous, mode = None, segment, None
        observed = window or sample
        if observed:
            last_frame = int(observed['frame'])
        if sample:
            item = {key: int(value) for key, value in sample.groupdict().items()}
            item.update(line=line_number, segment=segment, resource_skip=mode)
            outliers.append(item)
        selected = RESOURCE_MODE.search(line)
        if selected:
            mode = selected['mode']
            modes.append(dict(line=line_number, segment=segment, after_frame=last_frame,
                              mode=mode, rows=int(selected['rows']), batches=int(selected['batches']),
                              dispatch=selected['dispatch']))
    return outliers, modes


def summarize(text, first=None, last=None):
    all_windows, resources = parse(text)
    outliers, modes = parse_outliers(text)
    outliers = [item for item in outliers if (first is None or item['frame'] >= first) and
                (last is None or item['frame'] <= last)]
    windows = [w for w in all_windows if w['frames'] and
               (first is None or w['first_frame'] >= first) and
               (last is None or w['frame'] <= last)]
    frames = sum(w['frames'] for w in windows)
    means = {}
    for key in ('wall_ms', 'cpu_ms', 'render_ms', 'rt_wait_ms', 'syncs',
                'machine_wait_ms', 'draws', 'swap_ms', 'gpu_ms'):
        observed = [w for w in windows if w[key] is not None]
        count = sum(w['frames'] for w in observed)
        means[key] = sum(w[key] * w['frames'] for w in observed) / count if count else None
    elapsed_ms = sum(w['wall_ms'] * w['frames'] for w in windows)
    selected_lines = [w['line'] for w in windows]
    if selected_lines:
        # Context only: resource records have different, unlogged frame boundaries.
        previous_lines = [w['line'] for w in all_windows if w['line'] < min(selected_lines)]
        low = max(previous_lines, default=0)
        resources = [r for r in resources if low < r['line'] <= max(selected_lines)]
    else:
        resources = []
    return {
        'window_count': len(windows), 'covered_frames': frames,
        'estimated_wall_seconds': elapsed_ms / 1000,
        'weighted_fps': frames * 1000 / elapsed_ms if elapsed_ms else None,
        'means_per_frame': means,
        'max_observed_cadence_ms': max((w['cadence_max_ns'] / 1e6 for w in windows), default=None),
        'over_90hz_budget_count': sum(w['over90'] for w in windows),
        'over_90hz_budget_fraction': sum(w['over90'] for w in windows) / frames if frames else None,
        'windows': windows, 'resource_context': resources,
        'qa_over_50ms_count': len(outliers),
        'qa_over_50ms_max': max((item['cadence_ns'] / 1e6 for item in outliers), default=None),
        'qa_outliers': outliers, 'resource_skip_boundaries': modes,
        'limits': [
            'Window averages are weighted by reported cadence counts; printed values are rounded.',
            'Regular windows do not provide individual durations or p95/p99.',
            'QA gl-frame samples contain only cadences above 50 ms; their absence does not prove the QA logger was enabled.',
            'QA monotonic timestamps and CPU/render/wait deltas are nanoseconds, counts are integers; gl-frame timing spans the preceding frame.',
            'over90 means above 11.111 ms, not a general long-frame threshold.',
            'Main and render CPU overlap; do not add them to infer frame wall time.',
            'rt_wait_ms is the game thread waiting for the render queue, including frame pacing.',
            'Query/upload records have independent boundaries and are context, not same-frame attribution.',
            'Upload bytes/calls do not measure GL upload stalls; readbacks are only within total syncs.',
            'GPU timer values must be validated by the renderer/device, not inferred valid by this parser.'
        ]
    }


MEM_KEYS = ('rss_mb', 'swap_mb', 'guest_committed_mb', 'guest_resident_mb',
            'heap_footprint_mb', 'heap_peak_mb', 'host_malloc_mb',
            'gpu_texture_mb', 'gpu_surface_mb', 'gpu_buffer_mb')
CSV_COLUMNS = ('log', 'session', 'sec', 'kind', 'main_cpu', *MEM_KEYS,
               'fps', 'frames_first', 'frames_last', 'wall_ms')


def parse_pressure(text):
    """Use explicit reporter elapsed time; legacy intervals omit silent ticks.
    Join memory only with a matching timestamp in the same session, since a
    memory sample may follow a silent tick. Otherwise retain a separate row."""
    rows = []
    for line_number, line, segment, _, _ in session_lines(text):
        elapsed = ELAPSED.search(line)
        seconds = float(elapsed['seconds']) if elapsed else ''
        tick = IOSTAT.search(line)
        if tick:
            row = dict(kind='tick', session=segment, sec=seconds, line=line_number,
                       main_cpu=float(tick['main_cpu']))
            row.update({key: '' for key in MEM_KEYS})
            rows.append(row)
            continue
        sample = MEM.search(line)
        if sample:
            fields = {key + '_mb': float(value) for key, value in sample.groupdict().items()}
            if (seconds != '' and rows and rows[-1]['kind'] == 'tick'
                    and rows[-1]['session'] == segment and rows[-1]['sec'] == seconds):
                rows[-1].update(fields)          # the sample belongs to the tick above it
            else:
                row = dict(kind='mem', session=segment, sec=seconds, main_cpu='', line=line_number)
                row.update({key: '' for key in MEM_KEYS})
                row.update(fields)
                rows.append(row)
    return rows


def export_csv(logs, path):
    """Combine frame windows and pressure rows of every log into one CSV."""
    lines = [','.join(CSV_COLUMNS)]
    for name, text in logs.items():
        pressure = parse_pressure(text)
        frames = [dict(kind='frame', session=item['segment'], sec='', main_cpu='', line=item['line'],
                       fps=item['fps'], frames_first=item['first_frame'],
                       frames_last=item['frame'], wall_ms=item['wall_ms'])
                  for item in parse(text)[0]]
        rows = sorted(frames + pressure, key=lambda row: row.get('line', 0))
        for row in rows:
            fields = [name]
            for column in CSV_COLUMNS[1:]:
                value = row.get(column, '')
                fields.append(value if isinstance(value, str) else
                              (f'{value:g}' if isinstance(value, float) else str(value)))
            lines.append(','.join(fields))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    return len(lines) - 1


def self_test():
    template = ('[gl] frame {frame}: 50.0 fps; per frame {wall} ms wall, 3.0 ms cpu'
                '{render}, 1.0 ms machine wait, 100 draws, 2.0 ms swap; cadence max '
                '{maximum} ns, over90 {over}/{frames}{gpu}\n')
    a = template.format(frame=100, wall=20, render=', 4.0 ms render (5.0 ms waited, 2.0 syncs)',
                        maximum=30000000, over=100, frames=100, gpu='; gpu 6.0 ms')
    b = template.format(frame=300, wall=10, render='', maximum=25000000, over=10, frames=200, gpu='')
    report = summarize(a + b)
    assert report['covered_frames'] == 300 and report['estimated_wall_seconds'] == 4
    assert report['weighted_fps'] == 75 and report['max_observed_cadence_ms'] == 30
    assert report['means_per_frame']['wall_ms'] == 40 / 3
    assert report['means_per_frame']['render_ms'] == 4 and report['means_per_frame']['gpu_ms'] == 6
    assert summarize(a + b, first=101)['window_count'] == 1
    assert summarize(a + b, last=200)['covered_frames'] == 100
    assert parse(a + b + a)[0][-1]['segment'] == 1
    assert summarize('')['weighted_fps'] is None
    event = ('[resource-skip] off rows 128 batches 4 dispatch native wrapper\n'
             '[gl-frame] frame 201 mono 9000000000 cadence 70000000 gamecpu 61000000 '
             'rendercpu 5000000 machinewait 1000000 queuewait 2000000 syncs 0 swap 3000000 draws 400\n')
    result = summarize(a + event + b)
    assert result['qa_over_50ms_count'] == 1 and result['qa_over_50ms_max'] == 70
    assert result['qa_outliers'][0]['resource_skip'] == 'off'
    assert result['qa_outliers'][0]['mono_ns'] == 9000000000
    assert result['resource_skip_boundaries'][0]['rows'] == 128
    assert summarize(a + event, last=200)['qa_over_50ms_count'] == 0
    assert parse_outliers(a + event + a + event)[0][-1]['segment'] == 1
    print('PASS frame-log summary: weighted windows, optional fields, filters, restarts, QA outliers and mode boundaries')

    # Pressure rows: accumulated tick seconds, mem joined to its tick, sessions, missing samples.
    session = (a
               + '[iostat] 2.0 s main cpu 0.31 | elapsed 2.000 s;\n[mem] rss 900 MB swap 10 MB | guest committed 800 resident 700 heaps 3 footprint 400 peak 500 MB '
                 '(freed pages returned 100 MB) guest live 90.5 MB blocks 1234 | host malloc 200 MB | '
                 'gl textures 12 30 MB surfaces 3 40 MB buffers 7 5 MB programs 99 gles_programs 1 gles_stages 1 '
                 'samplers 2/3/4/5 (links 9 1.00 s, compiles 8 0.50 s; binaries loaded 1, missed 2, stored 3.0 MB) | elapsed 2.000 s\n'
               + '[iostat] 2.0 s main cpu 0.30 | elapsed 4.000 s;\n'
               + '[iostat] 2.5 s main cpu 0.29 | elapsed 6.500 s;\n[mem] rss 950 MB swap 12 MB | guest committed 800 resident 750 heaps 3 footprint 410 peak 500 MB '
                 '(freed pages returned 100 MB) guest live 91.0 MB blocks 1235 | host malloc 210 MB | '
                 'gl textures 12 31 MB surfaces 3 41 MB buffers 7 6 MB rt_shaders 1 gles_programs 1 gles_stages 1 '
                 'samplers 2/3/4/5 (links 9 1.00 s, compiles 8 0.50 s; binaries loaded 1, missed 2, stored 3.0 MB) | elapsed 6.500 s\n')
    banner = '[void] The Sims 2 ARM64 host: game=G data=D images=I\n'
    restarted = banner + session + b + banner + '[iostat] 1.0 s main cpu 0.05 | elapsed 1.000 s;\n' + b
    rows = parse_pressure(restarted)
    ticks = [row for row in rows if row['kind'] == 'tick']
    assert [row['sec'] for row in ticks] == [2.0, 4.0, 6.5, 1.0], [row['sec'] for row in ticks]
    assert ticks[0]['session'] == 0 and ticks[3]['session'] == 1
    assert ticks[0]['rss_mb'] == 900 and ticks[1]['rss_mb'] == '' and ticks[2]['rss_mb'] == 950
    assert ticks[0]['gpu_texture_mb'] == 30 and ticks[2]['gpu_surface_mb'] == 41
    assert ticks[1]['main_cpu'] == 0.30
    mem = next(line for line in session.splitlines(True) if line.startswith('[mem]'))
    # Three 2 s ticks: logged, silent (with memory), logged. No extra iostat line.
    silent = ('[iostat] 2.0 s main cpu 0.31 | elapsed 2.000 s;\n'
              + mem.replace('elapsed 2.000', 'elapsed 4.000')
              + '[iostat] 2.0 s main cpu 0.29 | elapsed 6.000 s;\n'
              + mem.replace('elapsed 2.000', 'elapsed 6.000'))
    silent_rows = parse_pressure(silent)
    assert [row['sec'] for row in silent_rows] == [2.0, 4.0, 6.0]
    assert silent_rows[0]['rss_mb'] == '' and silent_rows[1]['kind'] == 'mem'
    assert silent_rows[2]['kind'] == 'tick' and silent_rows[2]['rss_mb'] == 900
    legacy = re.sub(r' elapsed ' + NUMBER + r' s;?', '', silent)
    legacy_rows = parse_pressure(legacy)
    assert len(legacy_rows) == 4 and all(row['sec'] == '' for row in legacy_rows)
    assert all(row['rss_mb'] == '' for row in legacy_rows if row['kind'] == 'tick')
    # Equal timestamps across a restart must not join to the previous session.
    split = parse_pressure(silent.splitlines(True)[0] + banner + mem)
    assert len(split) == 2 and split[1]['kind'] == 'mem' and split[1]['session'] == 1
    with tempfile.TemporaryDirectory() as tmp:
        log = Path(tmp) / 'session.sims2.log'
        log.write_text(restarted, encoding='utf-8')
        csv_path = Path(tmp) / 'out.csv'
        import subprocess
        import sys
        result = subprocess.run([sys.executable, '-B', __file__, str(log), '--export-csv', str(csv_path)],
                                check=True, capture_output=True, text=True)
        lines = csv_path.read_text(encoding='utf-8').splitlines()
        assert result.stdout.splitlines()[0].endswith(f': {len(lines) - 1} rows')
        assert lines[0].split(',') == list(CSV_COLUMNS)
        body = [line.split(',') for line in lines[1:]]
        kinds = [row[3] for row in body]
        assert kinds == ['frame', 'tick', 'tick', 'tick', 'frame', 'tick', 'frame'], kinds
        assert [row[1] for row in body] == ['0'] * 5 + ['1', '1']
        frame_row, tick_row = body[0], body[1]
        assert frame_row[2] == '' and frame_row[4] == '' and frame_row[5] == ''      # no timestamps on gl windows
        assert frame_row[15:19] == ['50', '1', '100', '20']                          # fps, first, last, wall_ms
        assert tick_row[2] == '2' and tick_row[4] == '0.31'                          # sec, main_cpu
        assert tick_row[5:7] == ['900', '10'] and tick_row[9] == '400' and tick_row[12] == '30'
        assert body[2][5] == ''                                                      # tick without a mem sample
        assert body[5][1] == '1' and body[5][2] == '1'                               # restarted session, reset sec
        export_csv({'silent': silent}, csv_path)
        body = [line.split(',') for line in csv_path.read_text(encoding='utf-8').splitlines()[1:]]
        assert [row[2:4] for row in body] == [['2', 'tick'], ['4', 'mem'], ['6', 'tick']]
        assert body[0][5] == '' and body[1][5] == body[2][5] == '900'
    print('PASS pressure export: silent ticks, exact memory timestamps, legacy unknown times, sessions, CSV columns')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('logs', nargs='*', type=Path)
    parser.add_argument('--start-frame', type=int)
    parser.add_argument('--end-frame', type=int)
    parser.add_argument('--output', type=Path)
    parser.add_argument('--export-csv', type=Path, help='one CSV of frame windows and pressure rows for all logs')
    parser.add_argument('--self-test', action='store_true')
    args = parser.parse_args()
    if args.self_test:
        self_test()
        return
    if not args.logs:
        parser.error('provide at least one engine log or --self-test')
    texts = {str(p): p.read_text(encoding='utf-8', errors='replace') for p in args.logs}
    if args.export_csv:
        rows = export_csv(texts, args.export_csv)
        print(f'{args.export_csv}: {rows} rows')
    result = {str(p): summarize(texts[p], args.start_frame, args.end_frame) for p in texts}
    payload = json.dumps(result, indent=2) + '\n'
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(payload, encoding='utf-8')
    else:
        print(payload, end='')


if __name__ == '__main__':
    main()
