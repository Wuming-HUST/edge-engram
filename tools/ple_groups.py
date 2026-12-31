"""Build a BS1 group plan and check native reader counts independently."""
import argparse
import csv
import hashlib
import json
import struct
import sys
from collections import Counter, OrderedDict
from pathlib import Path

DATA = Path(__file__).resolve().parents[1] / 'data'
ROWS = 160003584
TOKEN = struct.Struct('<16I')


def header(name):
    return (DATA / (name + '.csv')).read_text().strip().split(',')


def records(path, schema):
    with open(path, newline='', encoding='utf-8-sig') as f:
        reader = csv.DictReader(f)
        if reader.fieldnames != header(schema):
            raise ValueError(f'{path}: expected data/{schema}.csv header')
        for row in reader:
            if None in row or None in row.values():
                raise ValueError(f'{path}: invalid width on line {reader.line_num}')
            yield row


def boundaries(path, decode_only=False):
    seen, requests = set(), set()
    trace = prev = last_step = last_phase = None
    for g in records(path, 'boundaries'):
        if not all(v.strip() for v in g.values()):
            raise ValueError(f'empty field: {g}')
        req, phase = g['request_id'], g['phase']
        trace = trace or g['trace_id']
        key = req, g['group_id']
        if g['trace_id'] != trace or key in seen or '~' in g['group_id']:
            raise ValueError(f'mixed trace or duplicate group: {key}')
        seen.add(key)
        if req != prev:
            if req in requests or phase != ('decode' if decode_only else 'first'):
                raise ValueError(f'expected contiguous BS1 request with correct initial phase: {req}')
            requests.add(req)
            last_step = -1
        elif phase not in ('next', 'decode') or (last_phase == 'decode' and phase != 'decode'):
            raise ValueError(f'bad phase sequence at {key}')
        n, step = int(g['tokens']), int(g['step'])
        if decode_only and (phase != 'decode' or step != last_step+1):
            raise ValueError('decode-only requires consecutive D groups from step 0')
        if n < 1 or step <= last_step or (phase == 'decode' and n != 1):
            raise ValueError(f'bad tokens or step at {key}')
        prev, last_step, last_phase = req, step, phase
        yield g
    if not seen:
        raise ValueError('empty boundaries')


def grouped(args):
    with open(args.trace) as stream:
        for g in boundaries(args.boundaries, getattr(args, 'decode_only', False)):
            phase = 'D' if g['phase'] == 'decode' else 'P'
            count = int(g['tokens'])
            size = args.split or count
            for start in range(0, count, size):
                part = dict(g)
                rows = []
                for _ in range(min(size, count-start)):
                    fields = stream.readline().split()
                    if len(fields) != 18 or fields[:2] != [g['request_id'], phase]:
                        raise ValueError(f'trace mismatch at {g}')
                    ids = tuple(map(int, fields[2:]))
                    if min(ids) < 0 or max(ids) >= ROWS:
                        raise ValueError(f'non-global row at {g}')
                    rows.append(ids)
                if args.split:
                    part['group_id'] += f'~{start}'
                    if start and part['phase'] == 'first':
                        part['phase'] = 'next'
                part['tokens'] = str(len(rows))
                yield part, rows
        if stream.readline():
            raise ValueError('trace has extra records')


def run(args):
    cache = OrderedDict()
    seen = bytearray(ROWS // 8)
    cap = args.cache_mb * 1000000 // 128
    prev = None
    native = records(args.actual, 'group_counts') if args.actual else None
    out = csv.DictWriter(sys.stdout, header('group_counts'), lineterminator='\n')
    out.writeheader()
    totals = Counter()
    for row, group in grouped(args):
        if args.reset and row['request_id'] != prev:
            cache.clear()
            seen = bytearray(ROWS // 8)
        prev = row['request_id']
        digest = hashlib.sha256()
        missing = set()
        misses = full = cold16 = first = 0
        for ids in group:
            digest.update(TOKEN.pack(*ids))
            absent = [r for r in ids if r not in cache]
            missing.update(absent)
            full += not absent
            cold16 += len(absent) == 16
            misses += len(absent)
        blocks = sorted({r // 32 for r in missing})
        for r in missing:
            index, mask = r >> 3, 1 << (r & 7)
            if not seen[index] & mask:
                seen[index] |= mask
                first += 1
        if cap:
            for ids in group:
                for r in ids:
                    cache[r] = None
                    cache.move_to_end(r)
                    if len(cache) > cap:
                        cache.popitem(last=False)
        counts = dict(miss_rows=misses, unique_miss_rows=len(missing),
                      first_rows=first, unique_blocks=len(blocks),
                      full_tokens=full, miss16_tokens=cold16)
        row.update(counts, group_digest=digest.hexdigest(), capacity_rows=cap,
                   reset=int(args.reset), blocks_digest=hashlib.sha256(
                       struct.pack(f'<{len(blocks)}I', *blocks)).hexdigest())
        if native is not None:
            got = next(native, {})
            diff = {k: (str(v), got.get(k)) for k, v in row.items()
                    if str(v) != got.get(k)}
            if diff:
                raise ValueError(f"first mismatch {prev}/{row['group_id']} (expected,actual) {diff}")
        totals.update(counts)
        totals.update(groups=1, tokens=len(group))
        out.writerow(row)
    if native is not None and next(native, None) is not None:
        raise ValueError('extra native rows')
    totals['app_bytes'] = totals['unique_blocks'] * 4096
    print(json.dumps(dict(totals, native_checked=native is not None)), file=sys.stderr)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('trace', help='request_id P|D and 16 ordered global rows')
    p.add_argument('boundaries', help='data/boundaries.csv format')
    p.add_argument('--split', type=int, default=0, help='subdivide groups; 0 keeps actual boundaries')
    p.add_argument('--cache-mb', required=True, type=int)
    p.add_argument('--reset', action='store_true')
    p.add_argument('--actual', help='independent native data/group_counts.csv to verify')
    args = p.parse_args()
    if min(args.split, args.cache_mb) < 0:
        p.error('negative cache or split')
    run(args)
