"""BS1 address replay. No service times, physical memory or acceptance inferred."""
import argparse
import csv
import json
from collections import Counter, OrderedDict
from math import ceil
from pathlib import Path
from types import SimpleNamespace

from ple_groups import ROWS, grouped
from tier_sweep import fingerprint

MIB = 1 << 20
POLICIES = ('row', 'page', 'hybrid', 'decode')
LAYOUTS = ('code', 'packed')


def read_groups(trace, bounds, decode_only=False):
    return grouped(SimpleNamespace(trace=trace, boundaries=bounds, split=0, decode_only=decode_only))


class Cache:
    def __init__(self, policy, layout, budget, ranked):
        self.policy = policy
        self.layout = layout
        self.budget = budget
        self.width = 128 if layout == 'code' else 144
        self.per_page = 4096 // self.width
        self.unit = 4096 if policy == 'page' else self.width
        self.capacity = budget // self.unit
        self.hot = set(ranked[:self.capacity // 2]) if policy == 'hybrid' else set()
        self.lru = OrderedDict()
        self.stats = {}

    def observe(self, phase, rows):
        stats = self.stats.setdefault(phase, dict(tokens=0, groups=0, misses=[0]*17,
                                                  pages=0, zero=0, page_hist=Counter()))
        needed = OrderedDict()
        pages = set()
        # Snapshot the whole consumption group before admitting new objects.
        for ids in rows:
            misses = 0
            for row in ids:
                page = row // self.per_page
                key = page if self.policy == 'page' else row
                if key in self.hot:
                    continue
                if key not in self.lru:
                    pages.add(page)
                    misses += 1
                if self.capacity:
                    needed[key] = None
                    # Keep final access order including duplicates.
                    needed.move_to_end(key)
            stats['misses'][misses] += 1
        if self.policy != 'decode' or phase in ('decode', 'transition'):
            for key in needed:
                self.lru[key] = None
                self.lru.move_to_end(key)
                if len(self.lru) > self.capacity - len(self.hot):
                    self.lru.popitem(last=False)
        stats['tokens'] += len(rows)
        stats['groups'] += 1
        stats['pages'] += len(pages)
        stats['zero'] += not pages
        stats['page_hist'][len(pages)] += 1
        return len(pages)

    def summary(self):
        for phase, s in self.stats.items():
            hist = s['page_hist']
            n = 0
            for pages in sorted(hist):
                n += hist[pages]
                if n >= ceil(.99*s['groups']):
                    break
            yield dict(policy=self.policy, layout=self.layout, budget=self.budget,
                       phase=phase, capacity=self.capacity, hot=len(self.hot),
                       fixed_scale=ROWS*16 if self.layout == 'code' else 0,
                       table_pages=(ROWS+self.per_page-1)//self.per_page,
                       p99_pages=pages, max_pages=max(hist),
                       **{k:v for k,v in s.items() if k != 'page_hist'})


def sweep(a, out):
    freq = Counter()
    train_ids = set()
    train_hash = None
    if 'hybrid' in a.policies:
        if not a.train:
            raise ValueError('hybrid requires --train TRACE BOUNDARIES')
        train_hash = fingerprint(*a.train)
        for g, rows in read_groups(*a.train):
            train_ids.add(g['request_id'])
            freq.update({r for ids in rows for r in ids})
    ranked = sorted(freq, key=lambda r: (-freq[r], r))
    del freq
    caches = [Cache(p, layout, b, ranked) for layout in a.layouts for b in a.budgets
              for p in (a.policies if b else ['row'])]
    writer = csv.writer(out)
    writer.writerow('trace_id request_id group_id phase tokens layout policy budget_bytes pages'.split())
    for g, rows in read_groups(a.trace, a.bounds, a.decode_only):
        if a.decode_only and int(g['step']) == 0:
            g['phase'] = 'transition'
        if g['request_id'] in train_ids:
            raise ValueError('training request in evaluation set')
        for cache in caches:
            pages = cache.observe(g['phase'], rows)
            writer.writerow([g[k] for k in ('trace_id','request_id','group_id','phase','tokens')]
                            + [cache.layout,cache.policy,cache.budget,pages])
    return dict(schema='cache-1', source='address', decode_only=a.decode_only, trace=fingerprint(a.trace,a.bounds),
                train=train_hash, rows=[s for c in caches for s in c.summary()])


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('trace')
    p.add_argument('bounds')
    p.add_argument('out', type=Path)
    p.add_argument('--train', nargs=2)
    unit = p.add_mutually_exclusive_group()
    unit.add_argument('--mib', nargs='+', type=int)
    unit.add_argument('--kib', nargs='+', type=int)
    p.add_argument('--decode-only', action='store_true', help='eval D groups from step 0, no Prefill')
    p.add_argument('--policies', nargs='+', choices=POLICIES, default=['row','page','decode'])
    p.add_argument('--layouts', nargs='+', choices=LAYOUTS, default=['code'])
    a = p.parse_args()
    values = a.kib or a.mib or [0,1,4,16,32,64,128]
    if min(values)<0 or any(len(set(x))!=len(x) for x in (values,a.layouts,a.policies)):
        p.error('use distinct, nonnegative budgets and distinct policies/layouts')
    a.budgets = sorted({0} | {v*(1024 if a.kib else MIB) for v in values})
    try:
        a.out.mkdir(parents=True,exist_ok=False)
        with (a.out/'groups.csv').open('x',newline='') as f:
            report = sweep(a,f)
        (a.out/'cache.json').write_text(json.dumps(report,allow_nan=False)+'\n')
    except (ValueError,OSError,csv.Error) as err:
        p.error(str(err))


if __name__ == '__main__':
    main()
