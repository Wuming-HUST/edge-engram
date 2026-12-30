"""Audit one TP1 Decode request, keeping misses, incomplete timing and transition separate."""
import argparse
import csv
import json
from collections import Counter
from pathlib import Path

from edge_report import demand
from ple_groups import records
from round09 import distribution

ORDER = ('trigger','publish','receive','enqueue','begin','done','signal')
STAGES = ('hash_publish','transport','admission','queue','service','delivery')


def ticket(r, mode):
    step = int(r['step'])
    demand(r['status'].strip(), f'missing status at {step}')
    if r['status'] != 'ok':
        return dict(step=step, failure=r['status'])
    pages = int(r['pages'])
    demand(0 <= pages <= 16 and int(r['read_bytes']) == pages*4096, f'page accounting at {step}')
    code = 'bytes_ok' if mode == 'legacy' else 'code_ok'
    if r['ids_ok'] != '1' or r[code] != '1' or (pages and r['direct'] != '1'):
        return dict(step=step, failure='id/code/direct')
    if mode == 'consumer' and r['bf16_ok'] != '1':
        return dict(step=step, failure='BF16')
    if mode != 'consumer':
        demand(not r.get('signal_ns'), 'shadow cannot supply a device signal')
    names = ORDER[3:6] if mode == 'legacy' else ORDER if mode == 'consumer' else ORDER[:-1]
    stamps = {k:int(r[k+'_ns']) for k in names}
    times = list(stamps.values())
    demand(min(times)>=0 and times==sorted(times),f'clock order at {step}')
    us = {stage:(stamps[b]-stamps[a])/1000 for a,b,stage in zip(ORDER,ORDER[1:],STAGES)
          if a in stamps and b in stamps}
    us['enqueue_done'] = (stamps['done']-stamps['enqueue'])/1000
    if mode != 'legacy':
        us['trigger_endpoint'] = (times[-1]-times[0])/1000
    state, gap = 'unknown', None
    if r['deadline_ns'] or r['error_ns']:
        deadline, err = int(r['deadline_ns']),int(r['error_ns'])
        demand(min(deadline,err)>=0,'invalid deadline/error bound')
        delta = times[-1]-deadline
        state = 'late' if delta>err else 'on_time' if delta<=-err else 'uncertain'
        gap = delta/1000
    return dict(step=step,pages=pages,us=us,state=state,gap_us=gap)


def summary(group):
    valid = [r for r in group if 'failure' not in r]
    states = Counter(r.get('state','failed') for r in group)
    n = len(group)
    streak = longest = 0
    for row in group:
        streak = streak+1 if row.get('state')=='late' else 0
        longest = max(streak,longest)
    result = dict(expected=n,valid=len(valid),counts=states,longest_definite_late=longest,
                  success_pages=sum(t['pages'] for t in valid),
                  zero_reads=sum(t['pages']==0 for t in valid))
    # No deadline support means no rate. Unresolved slots stay in the upper bound.
    known = states['on_time']+states['late']+states['uncertain']
    result['bounded_steps'] = known
    result['late_or_failure_fraction'] = (
        [(states['late']+states['failed'])/n,1-states['on_time']/n] if known else None)
    if valid:
        result['distributions_us'] = {k:distribution([r['us'][k] for r in valid]) for k in valid[0]['us']}
        metric = 'trigger_endpoint' if 'trigger_endpoint' in valid[0]['us'] else 'enqueue_done'
        result['tail_metric'] = metric
        result['slowest'] = sorted(valid,key=lambda r:-r['us'][metric])[:5]
        result['p99_rank_from_slowest'] = len(valid)//100+1
    return result


def audit(path, steps, mode):
    demand(mode in ('legacy','shadow','consumer') and steps>1,'select mode and at least two steps')
    rows = [ticket(r,mode) for r in records(path,'r09_shadow' if mode=='legacy' else 'r10_decode')]
    demand([r['step'] for r in rows]==list(range(steps)),'require contiguous 0..N-1, retain drops')
    endpoint = 'device_signal' if mode=='consumer' else 'host_done'
    return dict(schema='edge-10',mode=mode,endpoint=endpoint,all=summary(rows),
                transition=summary(rows[:1]),steady=summary(rows[1:]),
                failures=[r for r in rows if 'failure' in r])


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('trace',type=Path)
    p.add_argument('output',type=Path)
    p.add_argument('--steps',type=int,required=True)
    p.add_argument('--mode',choices=('legacy','shadow','consumer'),required=True)
    p.add_argument('--platform',choices=('demo','proxy','soc'),required=True)
    p.add_argument('--require-bounds',action='store_true')
    p.add_argument('--require-reads',action='store_true')
    a = p.parse_args()
    try:
        data = audit(a.trace,a.steps,a.mode)
        data['platform'] = a.platform
        blocked = []
        if data['failures']:
            blocked.append('failed tickets')
        if a.require_bounds and data['all']['bounded_steps']!=a.steps:
            blocked.append('missing time bounds')
        if a.require_reads and not data['all']['success_pages']:
            blocked.append('no successful page reads')
        data['incomplete'] = blocked
        with a.output.open('x') as f:
            json.dump(data,f,indent=2,allow_nan=False)
        return 2 if blocked else 0
    except (ValueError,OSError,csv.Error) as e:
        p.error(str(e))


if __name__ == '__main__':
    raise SystemExit(main())
