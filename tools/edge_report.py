"""Build a local edge workbench report. Never infer end-to-end parity from a trace."""
import argparse
import json
import math
from collections import Counter, defaultdict
from pathlib import Path
from statistics import fmean

from paired_effect import paired_interval
from ple_groups import ROWS, records

TABLE = ROWS * 128
METRICS = ('ttft_ms', 'tpot_ms', 'tail_ms', 'tps')
KEY = ('scenario', 'session', 'pair', 'candidate')
STAMPS = 'host enqueue begin staged submit data signal entry pre post end'.split()


def demand(ok, message):
    if not ok:
        raise ValueError(message)


def keyed(path, schema):
    out = {}
    for row in records(path, schema):
        k = tuple(row[name] for name in KEY)
        demand(all(x.strip() for x in k) and k not in out and row['order'] in ('AB','BA'),
               f'bad key/order or duplicate {k}')
        out[k] = row
    return out


def assess(plan_file, result_file, min_sessions, margin, draws, seed):
    plan = keyed(plan_file, 'edge_plan')
    obs = keyed(result_file, 'edge_results')
    demand(plan and obs.keys() <= plan.keys(), 'empty plan or out-of-plan observations')
    config, groups, manifests = {}, defaultdict(list), defaultdict(set)
    for k, row in plan.items():
        scenario, session, pair, arm = k
        size, cache = int(row['ssd_bytes']), int(row['cache_bytes'])
        demand(0 <= size <= TABLE and size % 4096 == 0 and 0 <= cache <= size
               and config.setdefault(arm, (size, cache)) == (size, cache),
               f'inconsistent capacity {arm}')
        manifests[arm].add((scenario, session, pair))
        got = obs.get(k)
        demand(not got or row['order'] == got['order'], f'order mismatch {k}')
        groups[arm, scenario].append((session, row['order'], got))
    demand(len({frozenset(m) for m in manifests.values()}) == 1,
           'all candidates must cover the same planned scenario/session/pair keys')
    candidates = []
    for arm, (size, cache) in config.items():
        scenarios = []
        for name in sorted({k[0] for k in manifests[arm]}):
            rows = groups[arm, name]
            sessions = defaultdict(list)
            orders, failures = Counter(), Counter()
            savings = []
            for session, order, row in rows:
                orders[order] += 1
                if not row:
                    failures['missing'] += 1
                    continue
                if any(row[s] != 'ok' for s in ('base_status','test_status','correct','resources')):
                    failures['invalid'] += 1
                    continue
                saved = [int(row[side+'_peak_bytes']) for side in ('base','test')]
                demand(min(saved) > 0, 'expected positive physical peak bytes')
                savings.append(saved[0]-saved[1])
                values = [(float(row['base_'+m]), float(row['test_'+m])) for m in METRICS]
                demand(all(math.isfinite(x) and x>0 for pair in values for x in pair),
                       f'invalid measurements {name}/{arm}')
                sessions[session].append(values)
            complete = (not failures and len(sessions) >= min_sessions and
                        min(orders['AB'], orders['BA']) > 0 and abs(orders['AB']-orders['BA']) <= 1)
            stats = {}
            for i, metric in enumerate(METRICS):
                if not sessions:
                    break
                means = [tuple(map(fmean, zip(*(v[i] for v in sessions[s])))) for s in sorted(sessions)]
                point, bounds = paired_interval(means, 'throughput' if metric == 'tps' else 'latency',
                                                draws if complete else 0, seed)
                stats[metric] = dict(base=fmean(a for a,b in means), test=fmean(b for a,b in means),
                                     loss=point, ci=bounds)
            state = 'incomplete'
            if complete:
                state = ('within' if all(m['ci'][1] <= margin for m in stats.values()) else
                         'above' if any(m['ci'][0] > margin for m in stats.values()) else 'uncertain')
            scenarios.append(dict(name=name, state=state, sessions=len(sessions), planned=len(rows),
                                  orders=orders, failures=failures, metrics=stats,
                                  min_net=min(savings, default=None)))
        state = next((x for x in ('incomplete','above','uncertain')
                      if any(s['state']==x for s in scenarios)), 'within')
        net = None if state == 'incomplete' else min(s['min_net'] for s in scenarios)
        candidates.append(dict(arm=arm, ssd_bytes=size, cache_bytes=cache, state=state,
                               min_net=net, scenarios=scenarios))
    return sorted(candidates, key=lambda x:x['ssd_bytes'])


def selection(candidates):
    positive = [c for c in candidates if c['state']=='within' and c['min_net'] > 0]
    def winner(first, second):
        if not positive:
            return None
        c = max(positive, key=lambda x: (x[first], x[second]))
        return {k: c[k] for k in ('arm','ssd_bytes','cache_bytes','min_net')}
    full = [c for c in positive if c['ssd_bytes'] == TABLE]
    smallest = min(full, key=lambda c: (c['cache_bytes'], -c['min_net']), default=None)
    return dict(min_full_cache=({k:smallest[k] for k in ('arm','cache_bytes','min_net')}
                                if smallest else None),
                max_offload=winner('ssd_bytes','min_net'),
                max_min_net=winner('min_net','ssd_bytes'),
                scope='screening_only')


def flow_rows(path, tick_rate=None):
    seen, series, rows = set(), {}, []
    for row in records(path, 'edge_flow'):
        run, req, arm, phase, clock = (row[k] for k in ('run','request','arm','phase','clock_id'))
        step = int(row['step'])
        k = run, req, arm, phase, step
        demand(all(s.strip() for s in (run,req,arm,clock)) and step>=0 and k not in seen and
               phase in ('first','next','transition','decode'), f'invalid flow identity {k}')
        demand(series.setdefault((run,req), (arm,clock)) == (arm,clock), f'mixed run {k}')
        seen.add(k)
        t0 = int(row['t0_ns'])
        vals = {s: int(row[s+'_ns'])-t0 for s in STAMPS if row[s+'_ns']}
        demand(t0>=0 and {'pre','post'} <= vals.keys() and min(vals.values())>=0, f'missing/reversed {k}')
        for chain in ('host enqueue begin staged submit data signal post end', 'entry pre post end'):
            seq = [vals[x] for x in chain.split() if x in vals]
            demand(seq == sorted(seq), f'causality {k}: {chain}')
        nominal = tick_rate is not None
        if nominal:
            demand(not any(s in vals for s in STAMPS[:5]) and not row['wref_ns']
                   and not row['bound_ns'], 'raw device ticks cannot mix Host, Wref or calibrated ns')
        scale = tick_rate if nominal else 1000
        ts = {s: x/scale for s,x in vals.items()}
        lag = status = None
        if row['wref_ns'] or row['bound_ns']:
            w, bound = int(row['wref_ns']), int(row['bound_ns'])
            demand(w>=0 and bound>=0, 'negative reference/error')
            ts['wref'] = w/scale
            if 'signal' in vals:
                delta = vals['signal']-w
                lag = delta/scale
                status = 'late' if delta>bound else 'on_time' if delta<=-bound else 'uncertain'
        rows.append(dict(run=run, request=req, arm=arm, phase=phase, step=step, us=ts,
                         wait=(vals['post']-vals['pre'])/scale, lag=lag, status=status))
    demand(rows, 'empty trace')
    return sorted(rows, key=lambda r:(r['run'],r['request'],r['step']))


def build(a):
    demand(math.isfinite(a.margin_pct) and a.margin_pct>=0 and a.min_sessions>=2 and a.draws>=1000,
           'invalid screening settings')
    demand(a.device_ticks_per_us is None or (a.flow and math.isfinite(a.device_ticks_per_us)
           and a.device_ticks_per_us>0), 'invalid tick rate')
    demand(bool(a.plan)==bool(a.results) and (a.plan or a.flow or a.sweep),
           'supply --plan with --results, or --flow, or --sweep')
    report = dict(schema='edge-7', platform=a.platform, margin=a.margin_pct, min_sessions=a.min_sessions,
                  table=TABLE, draws=a.draws, seed=a.seed, tick_rate=a.device_ticks_per_us,
                  candidates=[], steps=[], sweep=None)
    if a.plan:
        report['candidates'] = assess(a.plan,a.results,a.min_sessions,a.margin_pct,a.draws,a.seed)
    report['selection'] = selection(report['candidates'])
    if a.flow:
        report['steps'] = flow_rows(a.flow,a.device_ticks_per_us)
    if a.sweep:
        report['sweep'] = json.loads(a.sweep.read_text())
        demand(report['sweep']['schema']=='edge-tier-1' and report['sweep']['table_bytes']==TABLE,
               'wrong sweep schema or table')
    encoded = json.dumps(report, allow_nan=False, ensure_ascii=False)
    with a.out.open('x') as f:
        f.write(encoded+"\n")
    return 2 if any(x['state']=='incomplete' for x in report['candidates']) else 0


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('out', type=Path)
    for name in ('plan','results','flow','sweep'):
        p.add_argument('--'+name,type=Path)
    p.add_argument('--platform',required=True,choices=('proxy','soc','model','demo'))
    p.add_argument('--device-ticks-per-us',type=float)
    p.add_argument('--margin-pct',type=float,default=0)
    p.add_argument('--min-sessions',required=True,type=int)
    p.add_argument('--draws',type=int,default=10000)
    p.add_argument('--seed',type=int,default=17)
    args = p.parse_args()
    try:
        raise SystemExit(build(args))
    except (ValueError, OSError, KeyError) as err:
        p.error(str(err))
