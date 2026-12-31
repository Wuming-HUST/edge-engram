"""Freeze one BS1 comparison matrix before collecting candidate results."""
import argparse
import csv
import json
import random
from pathlib import Path

from ple_groups import header, records, ROWS
from tier_sweep import POLICIES


def generate(a):
    source = json.loads(a.sweep.read_text())
    if (source['schema'] != 'edge-tier-1' or source['table_bytes'] != ROWS*128
            or source['policy'] not in POLICIES):
        raise ValueError('unexpected tier sweep')
    sessions = {}
    for row in records(a.sessions,'edge_sessions'):
        name, session = row['scenario'], row['session']
        if not name.strip() or not session.strip() or session in sessions.setdefault(name, set()):
            raise ValueError('invalid or duplicate session')
        sessions[name].add(session)
    if not sessions or a.repeats < 1 or a.cache_mb < 0:
        raise ValueError('need sessions, positive repeats and nonnegative cache')
    rng = random.Random(a.seed)
    result = []
    kib = getattr(a, 'cache_kib', None)
    budgets = kib if kib is not None else getattr(a, 'cache_mib', None)
    factor, unit_name = (1024, 'KiB') if kib is not None else (2**20, 'MiB')
    if budgets is not None and (not budgets or min(budgets)<0 or len(set(budgets))!=len(budgets)):
        raise ValueError('need distinct nonnegative cache budgets')
    for pct in a.pct:
        size = (ROWS//32*pct//100)*4096
        if not (0 <= pct <= 100 and size in {p['ssd_bytes'] for p in source['points']}):
            raise ValueError('select a measured page cut in this sweep')
        for value in (budgets if budgets and size else [a.cache_mb]):
            cache = value * (factor if budgets else 1000000) if size else 0
            if cache > size:
                raise ValueError('cache exceeds cold set')
            suffix = f'{a.strategy}-{value}{unit_name}' if budgets else f'C{value}'
            arm = 'DDR' if not size else f"{source['policy']}{pct}-{suffix}"
            for name, group in sessions.items():
                ids = sorted(group)
                if len(ids)*a.repeats < 2:
                    raise ValueError('need at least one AB and one BA pair per scenario')
                rng.shuffle(ids)
                offset = rng.randrange(2)
                for repeat in range(a.repeats):
                    for i, session in enumerate(ids):
                        result.append(dict(scenario=name, session=session, pair=repeat+1,
                                           order=('AB','BA')[(i+repeat+offset)%2],
                                           candidate=arm, ssd_bytes=size, cache_bytes=cache))
    rng.shuffle(result)
    with a.out.open('x',newline='') as f:
        w = csv.DictWriter(f,header('edge_plan'),lineterminator='\n')
        w.writeheader()
        w.writerows(result)


if __name__ == '__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for name in ('sweep','sessions','out'):
        p.add_argument(name,type=Path)
    p.add_argument('--pct',type=int,nargs='+',default=[0,50,100])
    unit = p.add_mutually_exclusive_group()
    unit.add_argument('--cache-mb',type=int,default=0)
    unit.add_argument('--cache-kib',type=int,nargs='+')
    unit.add_argument('--cache-mib',type=int,nargs='+')
    p.add_argument('--strategy',choices=('row','page','hybrid','decode'),default='row')
    p.add_argument('--repeats',type=int,default=2)
    p.add_argument('--seed',type=int,default=17)
    args=p.parse_args()
    if args.strategy != "row" and not (args.cache_mib or args.cache_kib):
        p.error("--strategy requires --cache-mib or --cache-kib")
    if len(set(args.pct))!=len(args.pct):
        p.error('duplicate percentage')
    generate(args)
