"""Read-only Linux CPU accounting for one isolated inference cgroup (v2)."""
import argparse
import csv
import json
import time
from collections import Counter, defaultdict
from pathlib import Path

from edge_report import demand
from ple_groups import records

SYS = Path('/sys/devices/system/cpu')


def cpus(value):
    ids = set()
    for field in value.strip().split(','):
        limits = field.split('-')
        lo, hi = int(limits[0]), int(limits[-1])
        demand(len(limits) <= 2 and 0 <= lo <= hi < 2**20, 'bad CPU range')
        ids.update(range(lo, hi+1))
    return ids


def topology(mask, sys=SYS):
    demand(mask and mask <= cpus((sys/'online').read_text()), 'empty/offline CPU mask')
    groups = {}
    owner = {}
    for cpu in sorted(mask):
        d = sys/f'cpu{cpu}'/'topology'
        path = d/'core_cpus_list'
        siblings = cpus((path if path.exists() else d/'thread_siblings_list').read_text())
        demand(cpu in siblings, 'CPU not in own sibling list')
        key = tuple(sorted(siblings))
        for sibling in siblings:
            demand(owner.setdefault(sibling, key) == key, 'inconsistent sibling lists')
        groups.setdefault(key, []).append(cpu)
    return list(groups.values())


def plan(pool, cores, smt, sys=SYS):
    demand(1 <= cores <= 8 and smt in (1, 2), 'exceeds target 8C/16T')
    selected = [g[:smt] for g in topology(pool, sys) if len(g) >= smt][:cores]
    demand(len(selected) == cores, 'not enough distinct cores with requested SMT width')
    return dict(schema='cpu11-plan', cores=cores, smt=smt, groups=selected,
                mask=','.join(str(c) for g in selected for c in g))


def snapshot(cg, layout, sys=SYS):
    cg = cg.resolve(strict=True)
    ident = cg.stat()
    allowed = cpus((cg/'cpuset.cpus.effective').read_text())
    demand(layout == plan(allowed, layout['cores'], layout['smt'], sys)
           and allowed == cpus(layout['mask']), 'effective cpuset does not match frozen plan')
    quota = {}
    for parent in (cg, *cg.parents):
        if not (parent/'cgroup.procs').exists():
            break
        if (parent/'cpu.max').exists():
            quota[str(parent)] = (parent/'cpu.max').read_text().strip()
    t = time.monotonic_ns()
    counts = {k:int(v) for k,v in (l.split() for l in (cg/'cpu.stat').read_text().splitlines())}
    u = time.monotonic_ns()
    demand('usage_usec' in counts, 'missing cgroup CPU accounting')
    return dict(schema='cpu11-snapshot', layout=layout, path=str(cg), inode=ident.st_ino,
                boot=Path('/proc/sys/kernel/random/boot_id').read_text().strip(),
                quota=quota, stat=counts, ns=(t+u)//2, span_ns=u-t)


def occupancy(intervals, layout, start, end):
    """Union overlapping sibling slices, retain idle wall time for weighted percentiles."""
    group = {cpu:i for i,g in enumerate(layout['groups']) for cpu in g}
    events = []
    touched = set()
    for row in intervals:
        tid,cpu,b,e = (int(row[k]) for k in ('tid','cpu','start_ns','end_ns'))
        demand(tid > 0 and 0 <= b < e, 'bad scheduler slice')
        b, e = max(b,start), min(e,end)
        if b >= e:
            continue
        demand(cpu in group, 'out of budget CPU in trace')
        touched.add(cpu)
        events.extend(((b,1,cpu,tid),(e,-1,cpu,tid)))
    demand(events and end > start, 'no running threads within window')
    active, tids, cores, hist = set(), set(), Counter(), Counter()
    last = start
    for stamp, sign, cpu, tid in sorted(events):
        hist[len(cores),len(active)] += stamp-last
        last = stamp
        key = group[cpu]
        if sign > 0:
            demand(cpu not in active and tid not in tids, 'overlapping CPU or TID slices')
            active.add(cpu)
            tids.add(tid)
        else:
            active.remove(cpu)
            tids.remove(tid)
        cores[key] += sign
        if cores[key] == 0:
            del cores[key]
    hist[0,0] += end-last
    wall = end-start
    dist = Counter()
    for (p,l),ns in hist.items():
        dist[p] += ns
    def quantile(q):
        n = 0
        for p in sorted(dist):
            n += dist[p]
            if 100*n >= wall*q:
                return p
    return dict(touched_logical=sorted(touched), touched_physical=len({group[c] for c in touched}),
                peak_physical=quantile(100), p95_physical=quantile(95), p99_physical=quantile(99),
                avg_physical=sum(p*v for p,v in dist.items())/wall,
                saturated_fraction=dist[len(layout['groups'])]/wall,
                logical_ns=sum(l*v for (p,l),v in hist.items()),
                peak_logical=max(l for (p,l),v in hist.items() if v),
                any_smt_overlap_fraction=sum(v for (p,l),v in hist.items() if l>p)/wall,
                physical_hist_ns=dict(dist))


def report(a, b, slices=None):
    demand(a['schema']=='cpu11-snapshot' and
           all(a[k]==b[k] for k in ('schema','boot','layout','path','inode','quota')),
           'cgroup, host, mask or quota changed')
    wall = b['ns']-a['ns']
    demand(wall > 0 and a['stat'].keys()==b['stat'].keys(), 'bad window or counters')
    delta = {k:b['stat'][k]-v for k,v in a['stat'].items()}
    demand(min(delta.values())>=0, 'counter reset')
    usage = delta['usage_usec']*1000
    out = dict(schema='cpu11-report', layout=a['layout'], duration_ns=wall, stat_delta=delta,
               read_span_ns=a['span_ns']+b['span_ns'], logical_cpu_equiv=usage/wall,
               quota=a['quota'], observed_slices=None)
    if slices is not None:
        observed = occupancy(slices,a['layout'],a['ns'],b['ns'])
        observed['trace_minus_accounted_ns'] = observed['logical_ns']-usage
        observed['accounting_alert'] = abs(observed['trace_minus_accounted_ns']) > max(2_000_000, usage*.05)
        out['observed_slices'] = observed
    return out


def main():
    p = argparse.ArgumentParser(description=__doc__)
    cmd = p.add_subparsers(dest='mode', required=True)
    make = cmd.add_parser('plan')
    make.add_argument('--pool', required=True, help='approved online CPU list from one NUMA node')
    make.add_argument('--cores', type=int, default=8)
    make.add_argument('--smt', type=int, choices=(1,2), default=2)
    snap = cmd.add_parser('snap')
    snap.add_argument('cgroup', type=Path)
    snap.add_argument('plan', type=Path)
    diff = cmd.add_parser('report')
    diff.add_argument('start', type=Path)
    diff.add_argument('end', type=Path)
    diff.add_argument('--oncpu', type=Path, help='verified scheduler intervals, r11_oncpu.csv')
    for sub in (make,snap,diff):
        sub.add_argument('out', type=Path)
    a = p.parse_args()
    try:
        if a.mode == 'plan':
            result = plan(cpus(a.pool),a.cores,a.smt)
        elif a.mode == 'snap':
            result = snapshot(a.cgroup,json.loads(a.plan.read_text()))
        else:
            result = report(json.loads(a.start.read_text()), json.loads(a.end.read_text()),
                            records(a.oncpu,'r11_oncpu') if a.oncpu else None)
        with a.out.open('x') as f:
            json.dump(result, f, indent=2, allow_nan=False)
            f.write('\n')
        if (result.get('observed_slices') or {}).get('accounting_alert'):
            return 2
    except (OSError,ValueError,KeyError,TypeError,csv.Error) as err:
        p.error(str(err))


if __name__ == '__main__':
    raise SystemExit(main())
