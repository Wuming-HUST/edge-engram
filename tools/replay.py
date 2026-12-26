"""Replay 16-row groups against aligned flat code files, or run cache-only simulation."""
import argparse,os,time,threading,mmap,sys,csv
from collections import OrderedDict,Counter
from concurrent.futures import ThreadPoolExecutor
p=argparse.ArgumentParser()
p.add_argument('trace')
p.add_argument('--table',help='flat 160003584 x 128 byte INT8 table, padded to 4 KiB')
p.add_argument('--cache-mb',type=float,default=0)
p.add_argument('--workers',type=int,default=16)
p.add_argument('--chunk',type=int,default=1)
p.add_argument('--reset',action='store_true',help='clear user row cache per request')
p.add_argument('--buffered',action='store_true',help='permit page cache for control')
a=p.parse_args()
assert a.chunk>0 and a.cache_mb>=0 and a.workers>0
cap=int(a.cache_mb*1e6/128)
cache=OrderedDict()
local=threading.local()
if a.table:
    flags=os.O_RDONLY
    if not a.buffered: flags|=os.O_DIRECT
    fd=os.open(a.table,flags)
    st=os.fstat(fd)
    assert st.st_size==160003584*128 and st.st_blocks*512>=st.st_size, 'require populated flat table'
def read(i):
    if not hasattr(local,'buf'):local.buf=mmap.mmap(-1,4096)
    if os.preadv(fd,[local.buf],i*4096)!=4096:raise IOError('short read')
    return local.buf[:]
def groups():
    key=None
    group=[]
    with open(a.trace) as f:
        for line in f:
            req,phase,*data=line.split()
            ids=list(map(int,data))
            assert len(ids)==16 and min(ids)>=0 and max(ids)<160003584
            if group and (key!=(req,phase) or len(group)>=(a.chunk if phase=='P' else 1)):
                yield key,group
                group=[]
            key=req,phase
            group.append(ids)
    if group:yield key,group
stats=Counter()
misses=Counter()
last=None
writer=csv.writer(sys.stdout)
if a.table: writer.writerow(['req','phase','tokens','blocks','submit_to_last_us','lookup_us'])
with ThreadPoolExecutor(a.workers) as pool:
    for (req,phase),group in groups():
        if last!=req and a.reset: cache.clear()
        last=req
        t=time.perf_counter_ns()
        missing={}
        hits={}
        for ids in group:
            m=0
            for r in ids:
                if r in cache:hits[r]=cache[r]
                else:
                    missing[r]=None
                    m+=1
            misses[m]+=1
        blocks=list(dict.fromkeys(r//32 for r in missing))
        begin=time.perf_counter_ns()
        pages=dict(zip(blocks,pool.map(read,blocks))) if a.table else {}
        end=time.perf_counter_ns()
        for r in missing:
            if a.table: missing[r]=pages[r//32][r%32*128:(r%32+1)*128]
        for ids in group:
            for r in ids:
                value=hits[r] if r in hits else missing[r]
                if cap:
                    cache[r]=value
                    cache.move_to_end(r)
                    if len(cache)>cap: cache.popitem(last=False)
        if a.table:writer.writerow([req,phase,len(group),len(blocks),(end-begin)/1000,(time.perf_counter_ns()-t)/1000])
        stats['blocks']+=len(blocks)
        stats['tokens']+=len(group)
n=stats['tokens']
print(a.trace,a.cache_mb,a.reset,n,round(100*(1-sum(k*v for k,v in misses.items())/(16*n)),2),round(100*misses[0]/n,2),round(stats['blocks']/n,3),misses[16],sum(misses[i] for i in range(1,5)),sum(misses[i] for i in range(5,16)),file=sys.stderr)
