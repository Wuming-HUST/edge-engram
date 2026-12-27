"""Integrate normalized HBM samples from isolated repeated-stage runs."""
import argparse,csv,math
from collections import defaultdict
def integrate(samples):
    group=defaultdict(list)
    for r in samples:
        group[r['run'],r['rank'],r['stage'],r['trial']].append(r)
    for (run,rank,stage,trial),rows in group.items():
        reps={int(x['repeats']) for x in rows}
        if len(reps)!=1 or min(reps)<=0:raise ValueError('inconsistent repeat count')
        read=write=0.
        last=None
        for r in sorted(rows,key=lambda x:int(x['start_ns'])):
            a,b=int(r['start_ns']),int(r['end_ns'])
            if b<=a or (last is not None and a!=last):raise ValueError('gapped or overlapping interval')
            rates=[float(r[x]) for x in ['read_Bps','write_Bps','idle_read_Bps','idle_write_Bps']]
            if not all(math.isfinite(v) and v>=0 for v in rates):raise ValueError('invalid rate')
            read+=(rates[0]-rates[2])*(b-a)/1e9
            write+=(rates[1]-rates[3])*(b-a)/1e9
            last=b
        if min(read,write)<0:raise ValueError('negative after idle subtraction')
        yield run,rank,stage,trial,round(read/min(reps)),round(write/min(reps))
if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('samples')
    p.add_argument('out')
    a=p.parse_args()
    with open(a.samples,encoding='utf-8-sig') as f,open(a.out,'x',newline='') as out:
        w=csv.writer(out)
        w.writerow('run rank stage trial read_B write_B'.split())
        w.writerows(integrate(csv.DictReader(f)))
