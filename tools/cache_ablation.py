"""Offline BS1 address ablation for trace.py records. No table reads or timers."""
import argparse
import csv
import random
import sys
from collections import OrderedDict
from itertools import groupby

ROWS = 160003584


def index_requests(stream):
    spans = {}
    last = None
    while True:
        start = stream.tell()
        line = stream.readline()
        if not line:
            break
        if not line.strip():
            raise ValueError(f"blank record at byte {start}")
        req = line.split(None, 1)[0].decode()
        if req != last:
            if req in spans:
                raise ValueError(f"interleaved or reused request {req}")
            spans[req] = [start, 0]
        spans[req][1] += 1
        last = req
    if not spans:
        raise ValueError("empty trace")
    return spans


def groups(stream, span, chunk):
    offset, count = span
    stream.seek(offset)
    records = (stream.readline().split() for _ in range(count))
    decode = False
    for phase, rows in groupby(records, lambda x: x[1]):
        if phase not in (b'P', b'D') or (decode and phase == b'P'):
            raise ValueError("expected contiguous P then D or a single phase")
        decode = phase == b'D'
        group = []
        for fields in rows:
            ids = tuple(map(int, fields[2:]))
            if len(ids) != 16 or min(ids) < 0 or max(ids) >= ROWS:
                raise ValueError("expected 16 valid global row IDs")
            group.append(ids)
            if decode or len(group) == chunk:
                yield group, decode
                group = []
        if group:
            yield group, decode


def simulate(stream, spans, order, arm, cap, chunk, output, seed):
    # Unlimited reference keeps a bit per row. Reset by clearing only touched bits.
    unbounded = arm in ("C4", "C5")
    bits = bytearray(ROWS // 8) if unbounded else None
    cache = OrderedDict()
    for seq, req in enumerate(order):
        if arm == "C1":
            cache.clear()
        if arm == "C4":
            bits = bytearray(ROWS // 8)
        for step, (group, decode) in enumerate(groups(stream, spans[req], chunk)):
            phase = 'decode' if decode else ('first' if step == 0 else 'next')
            missing = set()
            bins = [0] * 17
            for ids in group:
                if unbounded:
                    miss = [r for r in ids if not bits[r >> 3] & (1 << (r & 7))]
                else:
                    miss = [r for r in ids if r not in cache]
                missing.update(miss)
                bins[len(miss)] += 1
            # Same snapshot semantics as replay.py. Refill only after the group.
            if unbounded:
                for r in missing:
                    bits[r >> 3] |= 1 << (r & 7)
            elif arm != "C0":
                for ids in group:
                    for r in ids:
                        cache[r] = None
                        cache.move_to_end(r)
                        if len(cache) > cap:
                            cache.popitem(last=False)
            blocks = len({r // 32 for r in missing})
            misses = sum(i * n for i, n in enumerate(bins))
            size = 'all' if unbounded else (0 if arm == "C0" else cap)
            output.writerow([arm, seed if arm == 'C3' else '', size, chunk, seq,
                             req, phase, step, len(group), misses, len(missing),
                             blocks, *bins])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('trace')
    parser.add_argument('--chunk', type=int, default=4096)
    parser.add_argument('--cache-mb', type=int, default=128)
    parser.add_argument('--seeds', type=int, nargs='+', default=[7, 19, 41])
    args = parser.parse_args()
    if min(args.chunk, args.cache_mb) <= 0 or len(set(args.seeds)) != len(args.seeds):
        parser.error("use positive chunk and cache sizes and distinct seeds")
    writer = csv.writer(sys.stdout, lineterminator='\n')
    with open(args.trace, 'rb') as stream:
        spans = index_requests(stream)
        writer.writerow(['arm', 'seed', 'capacity_rows', 'chunk', 'order',
                         'request_id', 'phase', 'step', 'tokens', 'miss_rows',
                         'unique_miss_rows', 'unique_blocks',
                         *(f'miss{i}_tokens' for i in range(17))])
        for arm in ('C0', 'C1', 'C2', 'C3', 'C4', 'C5'):
            for seed in (args.seeds if arm == 'C3' else [None]):
                order = list(spans)
                if seed is not None:
                    random.Random(seed).shuffle(order)
                simulate(stream, spans, order, arm, args.cache_mb * 10**6 // 128,
                         args.chunk, writer, seed)


if __name__ == '__main__':
    main()
