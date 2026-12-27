"""Join explicit stage windows with kernel_details, without guessing tensor traffic."""
import argparse, csv, json
from decimal import Decimal
from collections import defaultdict
from pathlib import Path

def read(file):
    with open(file,encoding='utf-8-sig',newline='') as f:
        return list(csv.DictReader(f))

def ns(x):
    return int(Decimal(x.strip())*1000)

def union(spans):
    total=0
    last=-1
    for a,b in sorted(spans):
        total+=max(0,b-max(a,last))
        last=max(b,last)
    return total

def prepare(rows, kernel_files, start, duration):
    # Each export belongs to a single run and rank. Windows share the export time origin.
    tasks=defaultdict(list)
    for run,rank,file in kernel_files:
        if (run,rank) in tasks: raise ValueError('duplicated run/rank export')
        for k in read(file):
            t=ns(k[start]); d=ns(k[duration])
            if d<0: raise ValueError('negative kernel duration')
            tasks[run,rank].append((t,t+d,k.get('Name',k.get('Op Name','?'))))
    for row in rows:
        a,b=int(row['start_ns']),int(row['end_ns'])
        if not 0<=a<=b: raise ValueError(row['stage'])
        if row.get('kernel_scope')=='device':
            pool=tasks[row['run'],row['rank']]
            if not pool: raise ValueError('missing kernel export for '+row['run']+'/'+row['rank'])
            spans=[(max(x,a),min(y,b),n) for x,y,n in pool if x<b and y>a]
            row['covered_us']=union([(x,y) for x,y,n in spans])/1000
            row['top_kernels']=' | '.join(f'{n} {(y-x)/1000:.2f}us' for x,y,n in
                sorted(spans,key=lambda t:t[1]-t[0],reverse=True)[:4])
    return rows

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('stages')
    p.add_argument('output')
    p.add_argument('--kernel',nargs=3,action='append',metavar=('RUN','RANK','FILE'),default=[])
    p.add_argument('--start',default='Start Time(us)')
    p.add_argument('--duration',default='Duration(us)')
    a=p.parse_args()
    rows=prepare(read(a.stages),a.kernel,a.start,a.duration)
    if not rows: p.error('empty stage file')
    Path(a.output).write_text(json.dumps(rows,ensure_ascii=False),encoding='utf8')
