"""Audit paired device-clock samples in raw ticks. No host time or cross-run epoch subtraction."""
import argparse
import csv
import json
from collections import Counter
from pathlib import Path

from edge_report import demand
from ple_groups import records
from round09 import distribution


def analyze(path, steps):
    pairs = set()
    result = []
    previous = {}
    for i,r in enumerate(records(path,'r11_window')):
        demand(int(r['step'])==i and int(r['token_index'])==i and
               int(r['forward_index'])==i+1, 'expected token i -> forward i+1, contiguous from 0')
        ids = (r['ref_id'].strip(),r['run_id'].strip())
        pairs.add(ids)
        demand(all(ids) and ids[0]!=ids[1] and len(pairs)==1, 'need one distinct run pair')
        demand(r['status'].strip(), 'missing status')
        if r['status']!='ok' or r['verified']!='1':
            result.append(dict(step=i,state='failed',reason=r['status'] if r['status']!='ok' else 'verification'))
            continue
        times = []
        for prefix in ('ref_', ''):
            stamps = [int(r[prefix+k]) for k in ('t0','entry','pre','post','end')]
            demand(min(stamps)>=0 and stamps==sorted(stamps) and stamps[0]>previous.get(prefix,-1),
                   f'check causal order / clock at step {i}')
            previous[prefix] = stamps[0]
            t0,entry,pre,post,end = stamps
            times.append(dict(entry=entry-t0,pre=pre-t0,wait=post-pre,end=end-t0))
        ref,run = times
        row = dict(step=i,state='unknown',wref=ref['pre'],floor=ref['wait'],
                   **{'delta_'+k:run[k]-ref[k] for k in ref})
        if r['release_lo'] or r['release_hi']:
            lo,hi = int(r['release_lo']),int(r['release_hi'])
            t0 = int(r['t0'])
            demand(t0<=lo<=hi and lo<=int(r['post']), f'invalid release bracket at {i}')
            row.update(release_lo_rel=lo-t0, release_hi_rel=hi-t0)
            if r['error']:
                error = int(r['error'])
                demand(error>=0,'negative bound')
                early = row['wref']-(hi-t0)-error
                late = row['wref']-(lo-t0)+error
                row.update(slack_min=early,slack_max=late,
                           state='on_time' if early>=0 else 'late' if late<0 else 'uncertain')
        else:
            demand(not r['error'], 'error without release bracket')
        result.append(row)
    demand(len(result)==steps and steps>1, 'missing steps, keep failures')

    def summary(rows):
        counts = Counter(r['state'] for r in rows)
        n = len(rows)
        offsets = [r for r in rows if 'slack_min' in r]
        streak = longest = 0
        for r in rows:
            streak = streak+1 if r['state']=='late' else 0
            longest = max(longest,streak)
        metrics = ('wref','floor','delta_entry','delta_pre','delta_wait','delta_end','slack_min','slack_max')
        stats = {k:distribution([r[k] for r in rows if k in r]) for k in metrics}
        return dict(n=n,counts=counts,longest_definite_late=longest,ticks=stats,
                    late_or_failed_bounds=[(counts['failed']+counts['late'])/n,
                                           1-counts['on_time']/n] if offsets else None)
    return dict(schema='window11',unit='ticks',pair=pairs.pop(),transition=summary(result[:1]),
                steady=summary(result[1:]),all=summary(result),rows=result)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('csv',type=Path)
    p.add_argument('out',type=Path)
    p.add_argument('--steps',type=int,required=True)
    a = p.parse_args()
    try:
        result = analyze(a.csv,a.steps)
        with a.out.open('x') as f:
            json.dump(result,f,indent=2,allow_nan=False)
        counts = result['all']['counts']
        return 2 if counts['unknown'] or counts['failed'] else 0
    except (OSError,ValueError,csv.Error) as err:
        p.error(str(err))


if __name__ == '__main__':
    raise SystemExit(main())
