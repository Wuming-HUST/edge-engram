"""Fit a static 4 KiB DDR page order on training sessions; score disjoint BS1 traces."""
import argparse
import hashlib
import json
import math
import random
import sys
from array import array
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

from ple_groups import ROWS, grouped

PAGES = ROWS // 32
GIB = 2**30


def trace(path, bounds):
    return grouped(SimpleNamespace(trace=path, boundaries=bounds, split=0))


def order(counts, seed, policy):
    # Dense ranks, ties broken by the same deterministic page permutation as control.
    n = len(counts)
    rng = random.Random(seed)
    start, stride = rng.randrange(n), rng.randrange(1, n)
    while math.gcd(stride, n) != 1:
        stride = rng.randrange(1, n)
    ranks = array('I', [0]) * n
    if ranks.itemsize != 4:
        raise ValueError('requires 32-bit unsigned int')
    offsets = {}
    if policy == 'hot':
        hist = Counter(counts)
        pos = 0
        for weight in sorted(hist, reverse=True):
            offsets[weight] = pos
            pos += hist[weight]
    p = start
    for i in range(n):
        if policy == 'hot':
            ranks[p] = offsets[counts[p]]
            offsets[counts[p]] += 1
        else:
            ranks[p] = i
        p = (p + stride) % n
    return ranks


def sweep(args, pages=PAGES):
    counts = array('I', [0]) * pages
    train = set()
    for group, rows in trace(args.train, args.train_bounds):
        train.add(group['request_id'])
        for page in {r // 32 for token in rows for r in token}:
            counts[page] += 1
    ranks = order(counts, args.seed, args.policy)
    cuts = sorted({pages - pages * p // 100 for p in args.pct}, reverse=True)
    stats = {cut: {} for cut in cuts}
    for group, rows in trace(args.test, args.test_bounds):
        if group['request_id'] in train:
            raise ValueError('request overlap between training and evaluation')
        token_ranks = [[ranks[r // 32] for r in token] for token in rows]
        touched = set(x for t in token_ranks for x in t)
        for cut, phases in stats.items():
            v = phases.setdefault(group['phase'], Counter())
            blocks = sum(x >= cut for x in touched)
            v.update(groups=1, tokens=len(rows), blocks=blocks, zero_io=int(blocks == 0),
                     full_tokens=sum(max(t) < cut for t in token_ranks))
            v['max_blocks'] = max(v['max_blocks'], blocks)
    if sys.byteorder != 'little':
        ranks.byteswap()
    out = dict(schema='edge-tier-1', policy=args.policy, seed=args.seed,
               rank_sha256=hashlib.sha256(ranks).hexdigest(), index_bytes=len(ranks)*4,
               page_bytes=4096, table_bytes=pages*4096, points=[])
    for cut, phases in stats.items():
        out['points'].append(dict(ddr_pages=cut, ssd_bytes=(pages-cut)*4096, phases=phases))
    args.out.mkdir(parents=True, exist_ok=False)
    with (args.out/'page_rank.u32le').open('xb') as f:
        ranks.tofile(f)
    (args.out/'sweep.json').write_text(json.dumps(out, indent=2)+'\n')
    return out


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    for name in ('train','train_bounds','test','test_bounds','out'):
        p.add_argument(name, type=Path)
    p.add_argument('--policy', choices=['hot','control'], default='hot')
    p.add_argument('--pct', nargs='+', type=int, default=[0,25,50,75,90,95,100])
    p.add_argument('--seed', type=int, default=17)
    a = p.parse_args()
    if not all(0 <= v <= 100 for v in a.pct):
        p.error('SSD percentage must be 0..100')
    result = sweep(a)
    for point in result['points']:
        print(round(point['ssd_bytes']/GIB, 4), 'GiB SSD', dict(
            (k, v['blocks']) for k, v in point['phases'].items()))
