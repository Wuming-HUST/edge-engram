"""Version 08: balanced TP1 experiments and diagnostic summaries. No service calls."""
import argparse
import csv
import json
import math
import random
from collections import defaultdict
from pathlib import Path
from statistics import fmean, median

from edge_report import demand, flow_rows
from ple_groups import header, records, ROWS

ARMS = tuple(f'D{i}' for i in range(8))
DELAYS = (0, 50, 100, 200, 300, 500, 1000)
SEGMENTS = [('to_host','zero','host'),('prepare','host','enqueue'),('queue','enqueue','begin'),
            ('worker','begin','staged'),('pack','staged','submit'),('transfer','submit','data'),
            ('release','data','signal'),('to_entry','zero','entry'),('trunk','entry','pre'),
            ('wait','pre','post'),('after','post','end')]


def arms(mode):
    if mode == 'ablation':
        return [(x, 0) for x in ARMS]
    if mode == 'baseline':
        return [('D0',0), ('D7',0)]
    demand(mode in ('worker','gate'), 'unknown mode')
    return [(mode, v) for v in DELAYS]


def write_csv(path, schema, rows):
    with path.open('x', newline='') as f:
        w = csv.DictWriter(f, header(schema), lineterminator='\n')
        w.writeheader()
        w.writerows(rows)


def init(a):
    demand(a.blocks >= 2 and a.blocks % 2 == 0 and a.tokens >= 3, 'need even blocks >=2 and tokens >=3')
    demand(a.case.strip() and a.device.strip(), 'missing case or device')
    rng = random.Random(a.seed)
    plan = []
    for b in range(1, a.blocks+1):
        if b%2:
            seq = arms(a.mode)
            rng.shuffle(seq)
        else:
            seq.reverse()
        for pos, (arm, delay) in enumerate(seq,1):
            plan.append(dict(case=a.case, device=a.device, mode=a.mode, block=b, position=pos,
                             run=f'{a.mode}-{b:03d}-{pos}', arm=arm, delay_us=delay, output_tokens=a.tokens))
    a.out.mkdir(parents=True, exist_ok=False)
    write_csv(a.out/'plan.csv','diag_plan',plan)
    write_csv(a.out/'results.csv','diag_results',[
        {k:r[k] for k in ('run','case','device','arm','delay_us','position')} for r in plan])


def by_run(path, schema):
    out = {}
    for r in records(path, schema):
        key = r['run']
        demand(key.strip() and key not in out, f'duplicate/empty run {key}')
        out[key] = r
    return out


def experiment(plan_path, results_path, flow):
    plan = by_run(plan_path, 'diag_plan')
    obs = by_run(results_path, 'diag_results')
    demand(plan and obs.keys() <= plan.keys(), 'empty plan or unexpected runs')
    first = next(iter(plan.values()))
    mode = first['mode']
    injection = mode in ('worker','gate')
    want = arms(mode)
    blocks, series = defaultdict(dict), defaultdict(list)
    requests = defaultdict(set)
    if injection:
        for r in flow:
            requests[r['run']].add(r['request'])
            demand(r['run'] in plan, 'unplanned injection event')
            demand(r['arm']==mode and (r['phase']=='decode' or
                   (r['phase']=='transition' and r['step']==0)), 'unexpected injection event')
            if r['phase']=='decode':
                series[r['run']].append(r)
    failed, good = [], []
    for key, p in plan.items():
        demand(all(v.strip() for v in p.values()) and all(
            p[k]==first[k] for k in ('case','mode','device','output_tokens')), 'mixed plan')
        block, pos = int(p['block']), int(p['position'])
        demand(block>0 and pos not in blocks[block], 'bad block or duplicate position')
        blocks[block][pos] = key
    demand(len(blocks)>=2 and len(blocks)%2==0 and set(blocks)==set(range(1,len(blocks)+1)),
           'expected contiguous even number of blocks')
    for b in range(1,len(blocks)+1):
        rows = blocks[b]
        demand(sorted(rows)==list(range(1,len(want)+1)),f'planned positions in block {b}')
        seq = [(plan[rows[i]]['arm'],int(plan[rows[i]]['delay_us'])) for i in sorted(rows)]
        demand(sorted(seq)==sorted(want),f'bad arms in block {b}')
        if b%2:
            previous = seq
        else:
            demand(previous==seq[::-1], 'expected mirror order')
        values = {}
        for key in rows.values():
            p, r = plan[key], obs.get(key)
            reason = ''
            if not r:
                reason = 'missing'
            elif any(p[k]!=r[k] for k in ('case','device','position','arm','delay_us')):
                reason = 'identity'
            elif r['status']!='ok':
                reason = r['status'] or 'not_run'
            elif r['ids_ok']!='1' or r['path_ok']!='1' or r['probe']!=str(int(injection)):
                reason = 'correctness/path/probe'
            elif (p['output_tokens']!=r['output_tokens'] or int(p['output_tokens'])<3 or
                  int(r['itl_count'])!=int(p['output_tokens'])-1 or int(r['itl_sum_ns'])<=0):
                reason = 'token/count'
            if reason:
                failed.append(dict(block=b,run=key,reason=reason))
                continue
            sample = dict(itl=int(r['itl_sum_ns'])/int(r['itl_count'])/1000)
            if injection:
                steps = series[key]
                if (len(steps)!=int(p['output_tokens'])-2 or
                    [s['step'] for s in steps]!=list(range(1,len(steps)+1)) or
                    len(requests[key])!=1 or
                    any(s['arm']!=p['arm'] or not {'signal','entry','data','end'}<=s['us'].keys()
                        for s in steps) or not r['signal_error_ns'] or int(r['signal_error_ns'])<0):
                    failed.append(dict(block=b,run=key,reason='incomplete_injection_trace'))
                    continue
                sample.update({k: fmean(s['us'][k] for s in steps) for k in ('signal','entry','pre','end')})
                sample.update(wait=fmean(s['wait'] for s in steps), error=int(r['signal_error_ns'])/1000)
            values[p['arm'],int(p['delay_us'])] = sample
        if len(values)==len(want):
            good.append(values)
    summary = dict(mode=mode, case=first['case'], device=first['device'], planned=len(blocks),
                   complete=len(good), failures=failed, points=[])
    # Exclude both sides of any broken design from published comparisons.
    if failed:
        return summary
    for i,k in enumerate(want):
        ref = want[0 if injection else max(0,i-1)]
        delta = [g[k]['itl']-g[ref]['itl'] for g in good]
        point = dict(arm=k[0],delay=k[1],mean=fmean(g[k]['itl'] for g in good),
                     delta=fmean(delta), low=min(delta), high=max(delta),
                     positive=sum(v>0 for v in delta))
        if injection:
            for m in ('signal','entry','wait','pre','end'):
                point[m] = fmean(g[k][m]-g[ref][m] for g in good)
            point['error'] = max(g[k]['error']+g[ref]['error'] for g in good)
        summary['points'].append(point)
    summary['total_delta'] = summary['points'][-1]['mean']-summary['points'][0]['mean']
    return summary


def tails(flow, threshold):
    demand(math.isfinite(threshold) and threshold>0,'bad threshold')
    series = defaultdict(list)
    for r in flow:
        if r['phase']=='decode':
            series[r['run'],r['request'],r['arm']].append(r)
    cases = []
    for key, rows in series.items():
        def measures(row):
            t = dict(row['us'],zero=0)
            return {name:t[end]-t[start] for name,start,end in SEGMENTS
                    if start in t and end in t}
        def extreme(row):
            return row['us']['pre']>threshold or row['wait']>threshold
        controls = [measures(r) for r in rows if not extreme(r)]
        typical = {}
        for name,_,_ in SEGMENTS:
            values = [x[name] for x in controls if name in x]
            if len(values)>=3:
                typical[name] = median(values)
        spikes, longest, streak, last = [], 0, 0, None
        for r in rows:
            if not extreme(r):
                streak = 0
                continue
            step = r['step']
            streak = streak+1 if step==last else 1
            longest, last = max(streak,longest), step+1
            excess = {}
            for name, duration in measures(r).items():
                if name in typical:
                    excess[name] = duration-typical[name]
            def peak(keys):
                return max((k for k in keys if excess.get(k,0)>0),key=excess.get,default=None)
            spikes.append(dict(step=step,pre=r['us']['pre'],wait=r['wait'],excess=excess,
                               main=peak(['to_entry','trunk','wait']),reader=peak([s[0] for s in SEGMENTS[:7]])))
        cases.append(dict(run=key[0],request=key[1],arm=key[2],samples=len(rows),
                          longest=longest,spikes=spikes))
    return cases


def compare(paths):
    result, seen, fingerprint = [],set(),None
    risk_id = None
    for path in paths or []:
        s = json.loads(path.read_text())
        demand(s['schema']=='edge-tier-1' and s['table_bytes']==ROWS*128, 'invalid layout')
        key = (s['policy'],s['seed'])
        demand(key not in seen and s.get('eval_sha256') and s.get('train_sha256'),
               'duplicate policy/seed or missing trace fingerprints: regenerate v08 sweeps')
        if s['policy']=='deadline':
            risk_id = risk_id or s.get('risk_sha256')
            demand(risk_id and s.get('risk_sha256')==risk_id,'different training risk')
        seen.add(key)
        identity = (s['train_sha256'],s['eval_sha256'], [p['ssd_bytes'] for p in s['points']])
        fingerprint = fingerprint or identity
        demand(identity==fingerprint, 'different traces, boundaries or capacity cuts')
        result.append(s)
    return result


def report(a):
    demand(bool(a.plan)==bool(a.results) and (a.flow or a.plan or a.sweep),'missing inputs')
    flow = flow_rows(a.flow) if a.flow else []
    exp = experiment(a.plan,a.results,flow) if a.plan else None
    data = dict(schema='edge-8',platform=a.platform,experiment=exp,
                threshold=a.tail_us,tails=tails(flow,a.tail_us),sweeps=compare(a.sweep))
    with a.out.open('x') as f:
        f.write(json.dumps(data,ensure_ascii=False,allow_nan=False)+'\n')
    return 2 if exp and exp['failures'] else 0


if __name__=='__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    commands = cli.add_subparsers(required=True)
    p = commands.add_parser('init')
    p.add_argument('out',type=Path)
    p.add_argument('--mode',choices=['baseline','ablation','worker','gate'],required=True)
    p.add_argument('--case',required=True)
    p.add_argument('--device',required=True)
    p.add_argument('--blocks',type=int,default=4)
    p.add_argument('--tokens',type=int,default=256)
    p.add_argument('--seed',type=int,default=17)
    p.set_defaults(func=init)
    p = commands.add_parser('report')
    p.add_argument('out',type=Path)
    for name in ('plan','results','flow'):
        p.add_argument('--'+name,type=Path)
    p.add_argument('--sweep',nargs='+',type=Path)
    p.add_argument('--platform',choices=['demo','proxy','soc'],required=True)
    p.add_argument('--tail-us',type=float,default=20000)
    p.set_defaults(func=report)
    args = cli.parse_args()
    try:
        raise SystemExit(args.func(args) or 0)
    except (ValueError,KeyError,OSError,csv.Error) as err:
        cli.error(str(err))
