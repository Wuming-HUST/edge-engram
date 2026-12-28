"""Turn calibrated BS1 rank anchors into E2 windows and conservative E5 bounds."""
import argparse
import csv
import math
import sys
from collections import defaultdict
from pathlib import Path

from join_windows import KEY, columns
from ple_groups import records


def key(row):
    return tuple(row[k] for k in ('trace_id', 'request_id', 'group_id'))


def load(path, schema, plan, ranks):
    result = {}
    for row in records(path, schema):
        idx = key(row)
        rank = row['rank']
        if idx not in plan or rank not in ranks or plan[idx]['group_digest'] != row['group_digest']:
            raise ValueError(f'{schema}: unexpected group, rank or content {idx}/{rank}')
        if (idx, rank) in result:
            raise ValueError(f'{schema}: duplicate {idx}/{rank}')
        result[idx, rank] = row
    return result


def ns(row, *names):
    if not row['clock_id'].strip():
        raise ValueError(f'unverified clock {key(row)}')
    values = [int(row[name + '_ns']) for name in names]
    if min(values) < 0:
        raise ValueError(f'negative timestamps or errors {key(row)}')
    return values


def save(folder, name, fields, rows):
    with (folder / (name + '.csv')).open('x', newline='') as f:
        w = csv.DictWriter(f, fields, lineterminator='\n')
        w.writeheader()
        w.writerows(rows)


def decision(lo, hi):
    return 'late' if lo > 0 else 'on_time' if hi <= 0 else 'uncertain'


def analyze(args):
    plan = {}
    for g in records(args.plan, 'group_counts'):
        if (not all(g[k].strip() for k in KEY[:6]) or not g['group_digest']
                or key(g) in plan or '~' in g['group_id']):
            raise ValueError('need unique unsplit plan with nonempty keys and digests')
        plan[key(g)] = g
    if not plan or len({k[0] for k in plan}) != 1:
        raise ValueError('one nonempty trace required')
    ranks = args.ranks
    if len(set(ranks)) != len(ranks) or any(not r.isdecimal() for r in ranks):
        raise ValueError('specify distinct numeric rank IDs')
    anchors = load(args.anchors, 'anchors', plan, ranks)
    events = load(args.events, 'events', plan, ranks) if args.events else {}
    if len({r['source'] for r in events.values() if r['status']=='ok'}) > 1:
        raise ValueError('do not mix observation sources')
    windows, ready, details, merged = [], [], [], []
    for idx, g in plan.items():
        base = {k: g[k] for k in KEY[:6] + ['group_digest']}
        base.update(scenario=args.scenario, arm=args.arm)
        bounds = []
        for rank in ranks:
            a = anchors.get((idx, rank))
            if not a or a['reference'] not in ('pre_wait', 'no_wait'):
                raise ValueError(f'missing or invalid reference {idx}/{rank}')
            t, eligible, need, ready0, dw = ns(a, 't0', 'eligible', 'need', 'ref_ready', 'w_error')
            if min(eligible, need) < t or ready0 > need:
                raise ValueError(f'blocked reference or reversed clock {idx}/{rank}')
            w = need - t
            low, high = max(0, w - dw), w + dw
            row = dict(base, scenario=f'{args.scenario}@r{rank}')
            windows.append(dict(row, window_low_us=low/1000, window_us=w/1000,
                                window_high_us=high/1000))
            detail = dict(base, rank=rank, window_us=w/1000, w_error_us=dw/1000,
                          release_us=(eligible-t)/1000, usable_us=(need-eligible)/1000)
            details.append(detail)
            if not args.events:
                continue
            e = events.get((idx, rank))
            status = e['status'].strip() if e else 'missing'
            if not status:
                raise ValueError(f'empty status {idx}/{rank}')
            detail['status'] = status
            if status != 'ok':
                ready.append(dict(row, status=status))
                continue
            start, allowed, enqueue, slot, finish, dr = ns(
                e, 't0', 'eligible', 'enqueue', 'slot', 'ready', 'r_error')
            if not start <= allowed <= enqueue <= slot <= finish or not e['source'].strip():
                raise ValueError(f'bad observation sequence or source {idx}/{rank}')
            costs = {k:e[k] for k in ('miss_rows','unique_blocks','device_bytes','cache_bytes')}
            if any(v and int(v)<0 for v in costs.values()):
                raise ValueError(f'negative read statistics {idx}/{rank}')
            r = finish - start
            f, l, x = enqueue-start, slot-enqueue, finish-slot
            lo, mid, hi = max(0, r-dr)-high, r-w, r+dr-low
            bounds.append((lo, mid, hi))
            detail.update(ready_us=r/1000, r_error_us=dr/1000, f_us=f/1000, l_us=l/1000,
                          x_us=x/1000, reader_budget_us=(w-f-x)/1000,
                          residual_us=mid/1000, decision=decision(lo, hi))
            ready.append(dict(row, **costs, status=status, mode='event',
                              pre_enqueue_us=f/1000, reader_us=l/1000, post_reader_us=x/1000,
                              ready_relative_us=r/1000, source=e['source']))
        if args.events:
            item = dict(base, decision='failed')
            if len(bounds) == len(ranks):
                lo, mid, hi = map(max, zip(*bounds))
                item.update(decision=decision(lo, hi), exposed_low_us=max(0, lo)/1000,
                            exposed_us=max(0, mid)/1000, exposed_high_us=max(0, hi)/1000)
            merged.append(item)
    args.out.mkdir(parents=True, exist_ok=False)
    common = KEY + ['group_digest']
    save(args.out, 'windows', columns('windows'), windows)
    save(args.out, 'rank_detail', common + ['rank','window_us','w_error_us','release_us',
         'usable_us','status','ready_us','r_error_us','f_us','l_us','x_us','reader_budget_us',
         'residual_us','decision'], details)
    if not args.events:
        return 0
    save(args.out, 'ready', columns('ready'), ready)
    save(args.out, 'exposure', common + ['decision','exposed_low_us','exposed_us',
                                        'exposed_high_us'], merged)
    buckets = defaultdict(list)
    for row in merged:
        buckets[row['phase']].append(row)
    summary = []
    for phase, rows in buckets.items():
        values = sorted(r['exposed_us'] for r in rows if r['decision'] != 'failed')
        n = len(values)
        late = sum(r['decision'] == 'late' for r in rows)
        unsure = sum(r['decision'] == 'uncertain' for r in rows)
        item = dict(phase=phase, planned=len(rows), valid=n, failed=len(rows)-n,
                    late=late, uncertain=unsure)
        if n:
            item.update(definite_fraction=late/n, possible_fraction=(late+unsure)/n,
                        e_max_us=values[-1], e_p50_us=values[math.ceil(.5*n)-1])
            if n >= 10000:
                item['e_p99_us'] = values[math.ceil(.99*n)-1]
        summary.append(item)
    save(args.out, 'summary', ['phase','planned','valid','failed','late','uncertain',
         'definite_fraction','possible_fraction','e_p50_us','e_p99_us','e_max_us'], summary)
    if any(s['failed'] for s in summary):
        print('failed or missing ranks, see rank_detail.csv', file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('plan')
    p.add_argument('anchors')
    p.add_argument('out', type=Path, help='must be a new directory')
    p.add_argument('--scenario', required=True)
    p.add_argument('--arm', required=True)
    p.add_argument('--ranks', nargs='+', default=['0', '1'])
    p.add_argument('--events', help='optional, independent candidate measurements')
    sys.exit(analyze(p.parse_args()))
