"""TP1 controlled comparisons, slot audit and online sidecar evidence. No server access."""
import argparse
import csv
import hashlib
import json
import random
import re
from collections import Counter, defaultdict
from math import ceil
from pathlib import Path
from statistics import fmean, median

from edge_report import demand
from ple_groups import header, records

CASES = ('normal','late','cancel','timeout','stale','poison')
ARMS = ('D0','SYNC','SAFE','LIFE','TAP','EARLY','SHADOW','NATIVE','DIRECT','MIXED','SSD0','SSD_CACHE','REF')
IDENTITY = header('r09_runs')[:7]


def csv_out(path, schema, rows):
    with path.open('x', newline='') as f:
        writer = csv.DictWriter(f,header(schema),lineterminator='\n')
        writer.writeheader()
        writer.writerows(rows)


def distribution(v):
    if not v:
        return None
    s = sorted(v)
    return dict(n=len(s),mean=fmean(s),p05=s[ceil(.05*len(s))-1],p50=median(s),p95=s[ceil(.95*len(s))-1],
                p99=s[ceil(.99*len(s))-1],maximum=s[-1])


def schedule(case, device, base, candidate, blocks, seed, probe):
    demand(case.strip() and device.strip() and base in ARMS and candidate in ARMS
           and base!=candidate and blocks>=2 and blocks%2==0 and type(probe) is bool,'bad plan')
    rng = random.Random(seed)
    rows = []
    for b in range(1,blocks+1):
        if b%2:
            seq = [(a,n) for a in (base,candidate) for n in (256,512)]
            rng.shuffle(seq)
        else:
            seq.reverse()
        for pos,(arm,n) in enumerate(seq,1):
            rows.append(dict(run=f'{base}-{candidate}-{b:03}-{pos}',block=str(b),position=str(pos),
                             case=case,device=device,arm=arm,tokens=str(n)))
    return rows


def init(args):
    config = {k:getattr(args,k) for k in ('case','device','base','candidate','blocks','seed','probe')}
    rows = schedule(**config)
    args.out.mkdir(parents=True,exist_ok=False)
    (args.out/'plan.json').write_text(json.dumps(dict(config=config,rows=rows),indent=2)+'\n')
    csv_out(args.out/'runs.csv','r09_runs',rows)
    if args.probe:
        csv_out(args.out/'steps.csv','r09_steps',[])


def paired(path):
    raw = (path/'plan.json').read_bytes()
    plan = json.loads(raw)
    cfg = plan['config']
    rows = schedule(**cfg)
    demand(rows==plan['rows'],'plan differs from seeded design')
    runs = list(records(path/'runs.csv','r09_runs'))
    demand(len(runs)==len(rows),'wrong run count, leave missing runs in place')
    intervals = defaultdict(list)
    known = {p['run'] for p in rows}
    if cfg['probe']:
        for s in records(path/'steps.csv','r09_steps'):
            v = intervals[s['run']]
            demand(s['run'] in known and int(s['step'])==len(v)+1 and int(s['itl_ns'])>0,
                   'unexpected run, duplicate or missing interval')
            v.append(int(s['itl_ns']))
    failures, values, bins = [], {}, {}
    digests = {}
    for p,r in zip(rows,runs):
        run,n = p['run'],int(p['tokens'])
        why = None
        if any(p[k]!=r[k] for k in IDENTITY):
            why = 'identity/order'
        elif r['status']!='ok':
            why = r['status'] or 'not_run'
        elif r['path_ok']!='1' or r['ids_ok']!='1' or r['probe']!=str(int(cfg['probe'])):
            why = 'path/ids/probe'
        elif int(r['itl_count'])!=n-1 or int(r['itl_sum_ns'])<=0:
            why = 'counts'
        else:
            for size,key in ((256,'prefix256_sha256'),(n,'output_sha256')):
                h = r[key]
                if not re.fullmatch('[a-f0-9]{64}',h) or digests.setdefault(size,h)!=h:
                    why = 'output/prefix mismatch'
            v = intervals[run]
            # Interval sums originate in the very same server metric stream.
            if cfg['probe'] and (len(v)!=n-1 or abs(sum(v)-int(r['itl_sum_ns']))>n):
                why = 'incomplete or inconsistent step series'
        if why:
            failures.append(dict(run=run,reason=why))
            continue
        k = int(p['block']),n,p['arm']
        values[k] = int(r['itl_sum_ns'])/(n-1)/1000
        if cfg['probe']:
            bins[k] = [fmean(v[max(i-1,0):i+127])/1000 for i in range(0,n,128)]
    out = dict(config=cfg,plan_sha256=hashlib.sha256(raw).hexdigest(),failed=failures,results=[])
    if failures:
        return out
    base,cand = cfg['base'],cfg['candidate']
    ds = {}
    for n in (256,512):
        keys = [(b,n) for b in range(1,cfg['blocks']+1)]
        a,c = ([values[b,n,arm] for b,n in keys] for arm in (base,cand))
        ds[n] = [y-x for x,y in zip(a,c)]
        segments = []
        if cfg['probe']:
            for i in range(n//128):
                diff = [bins[b,n,cand][i]-bins[b,n,base][i] for b,n in keys]
                segments.append(fmean(diff))
        out['results'].append(dict(tokens=n,base_us=fmean(a),test_us=fmean(c),
            loss_pct=100*(fmean(c)/fmean(a)-1),delta_us=fmean(ds[n]),positive=sum(d>0 for d in ds[n]),
            blocks=ds[n],segments=segments))
    out['length_delta_us'] = fmean(y-x for x,y in zip(ds[256],ds[512]))
    if cfg['probe']:
        def half(b,arm,start,stop):
            v = intervals[rows_by_key[b,arm]]
            return fmean(v[start:stop])/1000
        rows_by_key = {(int(r['block']),r['arm']):r['run'] for r in rows if r['tokens']=='512'}
        # Use actual interval counts (255 and 256), not an unweighted mean of bins.
        out['within_512_us'] = fmean(
            (half(b,cand,255,511)-half(b,base,255,511))-
            (half(b,cand,0,255)-half(b,base,0,255)) for b in range(1,cfg['blocks']+1))
    return out


def slots(path, expected):
    # One process, lifetime-unique tickets and a shared monotonically increasing
    # sequence allocated at observation, never reconstructed from wall timestamps.
    rows = list(records(path,'r09_slots'))
    demand(len(rows)==expected and expected>0,'ticket count')
    last, seen, stamps, counts, bad = {}, set(), set(), Counter(), []
    for r in rows:
        ticket,c = r['ticket'],r['case']
        slot,gen = int(r['slot']),int(r['generation'])
        seq = [int(r[k+'_seq']) for k in ('reserve','producer_done','consumer_done','reclaim')]
        a,p,q,z = seq
        prev_gen,prev_z = last.get(slot,(0,0))
        ok = (ticket.strip() and ticket not in seen and slot>=0 and gen==prev_gen+1 and c in CASES
              and len(set(seq))==4 and stamps.isdisjoint(seq)
              and prev_z<a<min(p,q) and max(p,q)<z and r['canary_ok']=='1' and r['stale_writes']=='0')
        if not ok:
            bad.append(ticket)
        counts[c]+=1
        seen.add(ticket)
        stamps.update(seq)
        last[slot] = gen,z
    missing = sorted(set(CASES)-counts.keys())
    return dict(count=len(rows),counts=counts,bad=bad,missing=missing,
                reused=any(g>1 for g,_ in last.values()))


def shadow(path, expected, mode):
    rows = list(records(path,'r09_shadow'))
    demand(len(rows)==expected and expected>0, 'keep every issued position including drops')
    times = defaultdict(list)
    counts, buckets, errors = Counter(),defaultdict(list),[]
    for i,r in enumerate(rows):
        demand(int(r['step'])==i,'step gap or duplicate')
        if r['status']!='ok' or r['ids_ok']!='1':
            errors.append(dict(step=i,reason=r['status'] if r['status']!='ok' else 'ids'))
            continue
        visible,h,obs = (int(r[k+'_ns']) for k in ('visible','hash','observed'))
        demand(0<=visible<=h and obs>=0,'bad host chronology')
        phase = 'transition' if i==0 else 'steady'
        times[phase+'_lead'].append((obs-h)/1000)
        if i and obs<=h:
            counts['not_ahead']+=1
        if mode=='tap':
            demand(not any(r[k] for k in header('r09_shadow')[6:]),'tap must not perform IO')
            continue
        enq,begin,done = (int(r[k+'_ns']) for k in ('enqueue','begin','done'))
        pages,nbytes = int(r['pages']),int(r['read_bytes'])
        demand(h<=enq<=begin<=done and 0<=pages<=16 and nbytes==4096*pages,'invalid IO')
        if r['direct']!='1' or r['bytes_ok']!='1':
            errors.append(dict(step=i,reason='direct/bytes'))
            continue
        counts['pages']+=pages
        counts['zero_io']+=int(pages==0)
        if i:
            band = '0' if not pages else '1–4' if pages<=4 else '5–8' if pages<=8 else '9–15' if pages<16 else '16'
            buckets[band].append((done-enq)/1000)
            times['queue'].append((begin-enq)/1000)
            times['service'].append((done-begin)/1000)
            times['total'].append((done-enq)/1000)
        if r['deadline_ns'] or r['error_ns']:
            deadline,err = int(r['deadline_ns']),int(r['error_ns'])
            demand(deadline>=0 and err>=0,'invalid reference')
            counts['late' if done-err>deadline else 'early' if done+err<=deadline else 'uncertain']+=1
        else:
            counts['unknown']+=1
    return dict(mode=mode,expected=expected,failed=errors,counts=counts,
                times={k:distribution(v) for k,v in times.items()},
                bands={k:distribution(v) for k,v in buckets.items()})


def cli():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='op',required=True)
    make = sub.add_parser('init')
    make.add_argument('out',type=Path)
    for flag in ('case','device'):
        make.add_argument('--'+flag,required=True)
    for flag in ('base','candidate'):
        make.add_argument('--'+flag,required=True,choices=ARMS)
    make.add_argument('--blocks',type=int,default=4)
    make.add_argument('--seed',type=int,default=17)
    make.add_argument('--probe',action='store_true')
    rep = sub.add_parser('report')
    rep.add_argument('out',type=Path)
    rep.add_argument('--platform',required=True,choices=('proxy','soc','demo'))
    rep.add_argument('--paired',type=Path)
    rep.add_argument('--slots',type=Path)
    rep.add_argument('--tickets',type=int)
    rep.add_argument('--trace',type=Path)
    rep.add_argument('--mode',choices=('tap','shadow'))
    rep.add_argument('--steps',type=int)
    args = parser.parse_args()
    try:
        if args.op=='init':
            return init(args)
        demand(args.paired or args.slots or args.trace,'no input')
        demand(bool(args.slots)==(args.tickets is not None) and bool(args.trace)==bool(args.mode)
               and bool(args.trace)==(args.steps is not None),'missing or unused trace controls')
        data = dict(schema='edge-09',platform=args.platform)
        bad = []
        if args.paired:
            p = data['paired'] = paired(args.paired)
            if p['failed']:
                bad.append('paired')
        if args.slots:
            s = data['slots'] = slots(args.slots,args.tickets)
            if s['bad'] or s['missing'] or not s['reused']:
                bad.append('slots')
        if args.trace:
            t = data['trace'] = shadow(args.trace,args.steps,args.mode)
            if t['failed'] or (args.mode=='shadow' and not t['counts']['pages']):
                bad.append('trace')
        data['incomplete'] = bad
        with args.out.open('x') as f:
            json.dump(data,f,allow_nan=False,ensure_ascii=False)
        return 2 if bad else 0
    except (ValueError,OSError,KeyError,TypeError,csv.Error) as e:
        parser.error(str(e))


if __name__=='__main__':
    raise SystemExit(cli())
