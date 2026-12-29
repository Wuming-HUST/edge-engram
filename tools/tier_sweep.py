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

from ple_groups import ROWS, TOKEN, grouped, records

PAGES = ROWS // 32
GIB = 2**30
POLICIES = ('control','hot','decode','bundle','deadline')


def fingerprint(path, bounds):
    h = hashlib.sha256()
    for source in (path,bounds):
        with open(source,'rb') as f:
            part = hashlib.sha256()
            for chunk in iter(lambda:f.read(1<<20),b''):
                part.update(chunk)
            h.update(part.digest())
    return h.hexdigest()


def risk_map(path):
    result = {}
    for row in records(path, 'train_risk'):
        key = tuple(row[k] for k in ('trace_id','request_id','group_id'))
        loss = float(row['exposed_low_us'])
        if key in result or not math.isfinite(loss) or loss<0:
            raise ValueError('invalid or duplicate training risk')
        result[key] = (row['group_digest'],loss)
    return result


def promote(ranks, bundles):
    # Priority is frequency (or conservative delay) per page, with nested cuts.
    # The greedy bundle order is a heuristic, not a solved cache optimum.
    if not bundles:
        raise ValueError('need training Decode bundles with positive weight')
    front = {}
    for bundle in sorted(bundles, key=lambda b:(-bundles[b]/len(b),b)):
        for page in bundle:
            front.setdefault(page,len(front))
    if len(front)==len(ranks):
        for p,i in front.items():
            ranks[p] = i
        return
    drop = bytearray(len(ranks))
    for page in front:
        drop[ranks[page]] = 1
    positions = array('I',[0])*len(ranks)
    current = len(front)
    for i,skip in enumerate(drop):
        if not skip:
            positions[i] = current
            current += 1
    for p,i in enumerate(ranks):
        ranks[p] = front[p] if p in front else positions[i]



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
    if args.policy not in POLICIES:
        raise ValueError('unknown policy')
    if bool(getattr(args,'risk',None)) != (args.policy=='deadline'):
        raise ValueError('provide --risk only and always for deadline')
    risk = risk_map(args.risk) if args.policy=='deadline' else {}
    bundles = Counter()
    decode_count = 0
    for group, rows in trace(args.train, args.train_bounds):
        train.add(group['request_id'])
        pages_used = {r // 32 for token in rows for r in token}
        for page in pages_used:
            counts[page] += 1
        if group['phase']=='decode':
            decode_count += 1
            if args.policy=='decode':
                for page in pages_used:
                    counts[page] += 15
            if args.policy in ('bundle','deadline'):
                weight = 1
                if args.policy=='deadline':
                    key = tuple(group[k] for k in ('trace_id','request_id','group_id'))
                    digest, weight = risk.pop(key, (None,None))
                    if hashlib.sha256(TOKEN.pack(*rows[0])).hexdigest()!=digest:
                        raise ValueError(f'missing training risk or digest mismatch {key}')
                if weight:
                    bundles[tuple(sorted(pages_used))] += weight
    if risk or (args.policy in ('decode','bundle','deadline') and not decode_count):
        raise ValueError('extra training risk or missing Decode')
    ranks = order(counts,args.seed,'control' if args.policy=='control' else 'hot')
    if args.policy in ('bundle','deadline'):
        promote(ranks,bundles)
    cuts = sorted({pages - pages * p // 100 for p in args.pct}, reverse=True)
    stats = {cut: {} for cut in cuts}
    eval_decode = False
    for group, rows in trace(args.test, args.test_bounds):
        eval_decode |= group['phase']=='decode'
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
    if args.policy in ('decode','bundle','deadline') and not eval_decode:
        raise ValueError('missing evaluation Decode')
    if sys.byteorder != 'little':
        ranks.byteswap()
    out = dict(schema='edge-tier-1', policy=args.policy, seed=args.seed,
               train_sha256=fingerprint(args.train,args.train_bounds),
               eval_sha256=fingerprint(args.test,args.test_bounds),
               rank_sha256=hashlib.sha256(ranks).hexdigest(), index_bytes=len(ranks)*4,
               page_bytes=4096, table_bytes=pages*4096, points=[])
    for cut, phases in stats.items():
        out['points'].append(dict(ddr_pages=cut, ssd_bytes=(pages-cut)*4096, phases=phases))
    if args.policy=='deadline':
        out['risk_sha256'] = hashlib.sha256(args.risk.read_bytes()).hexdigest()
    args.out.mkdir(parents=True, exist_ok=False)
    with (args.out/'page_rank.u32le').open('xb') as f:
        ranks.tofile(f)
    (args.out/'sweep.json').write_text(json.dumps(out, indent=2)+'\n')
    return out


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    for name in ('train','train_bounds','test','test_bounds','out'):
        p.add_argument(name, type=Path)
    p.add_argument('--risk', type=Path)
    p.add_argument('--policy', choices=POLICIES, default='hot')
    p.add_argument('--pct', nargs='+', type=int, default=[0,25,50,75,90,95,100])
    p.add_argument('--seed', type=int, default=17)
    a = p.parse_args()
    if not all(0 <= v <= 100 for v in a.pct):
        p.error('SSD percentage must be 0..100')
    result = sweep(a)
    for point in result['points']:
        print(round(point['ssd_bytes']/GIB, 4), 'GiB SSD', dict(
            (k, v['blocks']) for k, v in point['phases'].items()))
