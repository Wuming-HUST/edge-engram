"""Join one planned run to reader observations. All durations are microseconds."""
import argparse
import csv
import math
import sys
from pathlib import Path

DATA = Path(__file__).resolve().parents[1] / 'data'
KEY = 'trace_id request_id phase step chunk group_id scenario arm'.split()
WINDOW = 'window_low_us window_us window_high_us'.split()
STAGES = 'pre_enqueue_us reader_us post_reader_us'.split()


def columns(name):
    return (DATA / (name + '.csv')).read_text().strip().split(',')


def read(path, schema):
    with open(path, newline='', encoding='utf-8-sig') as f:
        reader = csv.DictReader(f)
        if reader.fieldnames != columns(schema):
            raise ValueError(f'{path}: use the exact data/{schema}.csv header')
        for row in reader:
            if None in row or None in row.values():
                raise ValueError(f'{path}: invalid width at {reader.line_num}')
            if any(not row[k].strip() for k in KEY + ['group_digest']):
                raise ValueError(f'{path}: empty key or digest at {reader.line_num}')
            yield tuple(row[k] for k in KEY), row


def number(value):
    x = float(value)
    if not math.isfinite(x) or x < 0:
        raise ValueError(f'invalid duration {value}')
    return x


def calculate(row):
    lo, mid, hi = (number(row[k]) for k in WINDOW)
    if not lo <= mid <= hi:
        raise ValueError('unordered window')
    if row['status'] != 'ok':
        row['decision'] = 'failed'
        return
    if not row['source'].strip():
        raise ValueError('missing evidence source')
    for k in STAGES:
        if row[k]:
            number(row[k])
    if row['mode'] == 'serial':
        if row['ready_relative_us']:
            raise ValueError('serial requires F,L,X only')
        ready = number(math.fsum(number(row[k]) for k in STAGES))
    elif row['mode'] == 'event':
        ready = number(row['ready_relative_us'])
    else:
        raise ValueError('mode must be serial or event')
    row['ready_relative_us'] = ready
    row['exposed_us'] = max(0., ready - mid)
    row['exposed_low_us'] = max(0., ready - hi)
    row['exposed_high_us'] = max(0., ready - lo)
    row['decision'] = ('late' if ready > hi else
                       'on_time' if ready <= lo else 'uncertain')


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('windows')
    p.add_argument('ready')
    args = p.parse_args()
    planned = {}
    for key, row in read(args.windows, 'windows'):
        if key in planned:
            raise ValueError(f'duplicate plan {key}')
        planned[key] = row
    if not planned:
        raise ValueError('empty plan')
    for key, obs in read(args.ready, 'ready'):
        if key not in planned or 'status' in planned[key]:
            raise ValueError(f'unplanned or duplicate observation {key}')
        if obs['group_digest'] != planned[key]['group_digest']:
            raise ValueError(f'group content changed {key}')
        if not obs['status'].strip():
            raise ValueError(f'empty status {key}')
        planned[key].update(obs)
    failures = 0
    for key, row in planned.items():
        row.setdefault('status', 'missing')
        try:
            calculate(row)
        except (ValueError, OverflowError) as err:
            raise ValueError(f'{key}: {err}') from err
        failures += row['decision'] == 'failed'
    fields = columns('join') + ['group_digest', 'mode', 'exposed_low_us',
                                'exposed_high_us', 'decision']
    writer = csv.DictWriter(sys.stdout, fieldnames=fields, lineterminator='\n')
    writer.writeheader()
    writer.writerows(planned.values())
    if failures:
        print(f'{failures}/{len(planned)} groups failed or missing', file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main())
