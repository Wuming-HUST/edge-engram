"""Generate synthetic v09 records and pass them through the same CLI as real data."""
import hashlib
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import round09 as r


def demo(path):
    path.mkdir(parents=True,exist_ok=False)
    d = path/'pair'
    r.init(SimpleNamespace(out=d,case='synthetic',device='demo',base='D0',candidate='SAFE',
                           blocks=4,seed=17,probe=True))
    records = list(r.records(d/'runs.csv','r09_runs'))
    steps = []
    for row in records:
        n = int(row['tokens'])
        total = 0
        for i in range(1,n):
            us = 10000+i%19
            if row['arm']=='SAFE':
                us += [210,270,320,650][i//128]+int(row['block'])*20
            total += us*1000
            steps.append(dict(run=row['run'],step=i,itl_ns=us*1000))
        def digest(length):
            return hashlib.sha256(b'\x01\0\0\0'*length).hexdigest()
        row.update(status='ok',path_ok=1,ids_ok=1,probe=1,output_sha256=digest(n),
                   prefix256_sha256=digest(256),itl_count=n-1,itl_sum_ns=total)
    for name,schema,data in [('runs','r09_runs',records),('steps','r09_steps',steps)]:
        f = d/(name+'.csv')
        f.unlink()  # empty templates just created in a new directory
        r.csv_out(f,schema,data)
    tickets = []
    for i,c in enumerate(r.CASES):
        a = 1+i*5
        tickets.append(dict(ticket=i,case=c,slot=i%2,generation=1+i//2,reserve_seq=a,
                            producer_done_seq=a+1,consumer_done_seq=a+3,reclaim_seq=a+4,
                            canary_ok=1,stale_writes=0))
    r.csv_out(path/'slots.csv','r09_slots',tickets)
    trace = []
    for i in range(255):
        p = [0,1,4,6,12,16][i%6]
        start = (i+1)*10000000
        trace.append(dict(step=i,status='ok',ids_ok=1,visible_ns=start,hash_ns=start+10000,
                          observed_ns=start+140000,enqueue_ns=start+12000,begin_ns=start+14000,
                          done_ns=start+18000+p*50000+(i%13)*5000,pages=p,read_bytes=4096*p,
                          bytes_ok=1,direct=1,deadline_ns=start+350000,error_ns=12000))
    r.csv_out(path/'shadow.csv','r09_shadow',trace)
    subprocess.run([sys.executable,'-B',Path(r.__file__),'report',path/'demo.json','--platform','demo',
                    '--paired',d,'--slots',path/'slots.csv','--tickets','6','--mode','shadow',
                    '--trace',path/'shadow.csv','--steps','255'],check=True)


if __name__=='__main__':
    demo(Path(sys.argv[1]))
