"""Convert an authorized perf script sched_switch export to owned run slices (fixed TID cohort)."""
import argparse
import csv
import json
import re
from pathlib import Path

from cpu11 import cpus, report
from edge_report import demand
from ple_groups import header

# perf script -F cpu,time,event,trace --ns, in CLOCK_MONOTONIC.
LINE = re.compile(r'\s*\[\s*(\d+)\]\s+(\d+)\.(\d{9}):\s+sched:sched_switch:\s+(.*)')
RAW = re.compile(r'.*\bprev_pid=(\d+)\s+prev_prio=.*?==>.*\bnext_pid=(\d+)\s+next_prio=.*')
PRETTY = re.compile(r'.*:(\d+)\s+\[\d+\]\s+\S+\s+==>\s+.*:(\d+)\s+\[\d+\].*')


def convert(lines, mask, tids, start, end):
    demand(tids and min(tids)>0 and start<end, 'need stable owned non-idle TIDs and window')
    last = {}
    out = []
    for i,line in enumerate(lines,1):
        if not line.strip() or line.startswith('#'):
            continue
        match = LINE.fullmatch(line.rstrip())
        demand(match, f'unparsed switch/loss marker, line {i}')
        cpu,sec,frac,body = match.groups()
        cpu = int(cpu)
        demand(cpu in mask, 'unexpected CPU')
        stamp = int(sec)*10**9+int(frac)
        event = RAW.fullmatch(body) or PRETTY.fullmatch(body)
        demand(event, f'unsupported event format, line {i}')
        prev,nxt = map(int,event.groups())
        if cpu in last:
            begin,tid = last[cpu]
            demand(tid == prev and begin<=stamp, f'discontinuity on CPU {cpu}')
            if tid in tids and max(start,begin)<min(end,stamp):
                out.append(dict(tid=tid,cpu=cpu,start_ns=max(start,begin),end_ns=min(end,stamp)))
        else:
            demand(stamp<=start, f'missing start bracket on CPU {cpu}')
        last[cpu] = (stamp,nxt)
    demand(set(last)==mask and all(t>=end for t,_ in last.values()), 'missing CPU/end bracket')
    demand(out, 'no owned running slices')
    return out


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for name in ('start','end','tids','switches','out'):
        p.add_argument(name,type=Path)
    a = p.parse_args()
    try:
        b,e = (json.loads(f.read_text()) for f in (a.start,a.end))
        tids = {int(x) for x in a.tids.read_text().split()}
        with a.switches.open() as f:
            rows = convert(f,cpus(b['layout']['mask']),tids,b['ns'],e['ns'])
        report(b,e,rows)
        with a.out.open('x',newline='') as f:
            w = csv.DictWriter(f,header('r11_oncpu'))
            w.writeheader()
            w.writerows(rows)
    except (OSError,ValueError,KeyError,TypeError,csv.Error) as err:
        p.error(str(err))


if __name__ == '__main__':
    main()
